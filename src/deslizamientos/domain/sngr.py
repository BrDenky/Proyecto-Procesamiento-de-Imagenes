"""Registro oficial de eventos de la Secretaría de Gestión de Riesgos (SNGR), 2010–2023.

``Base_Eventos_2010_2023.csv`` es el registro nacional de eventos peligrosos. Aquí se usa como
**fuente de verdad** de los deslizamientos ocurridos en Cotacachi:

1. ``extract_from_base`` filtra la base nacional (≈66 000 filas) al cantón y la guarda como un
   extracto liviano y normalizado (``data/sngr/sngr_cotacachi_2010_2023.csv``).
2. ``load_extract`` lee ese extracto como ``SngrRecord``.
3. ``match_samples`` cruza 1:1 cada punto de la muestra de validación con el evento SNGR más
   cercano del periodo del par (distancia, id, fecha, tipo).
4. ``event_recall`` resume, con los resultados de Earth Engine, cuántos eventos SNGR
   detecta cada variante (exhaustividad sobre eventos registrados).

Advertencias que impone la propia fuente:

- La SNGR registra eventos **con afectación** (vías, viviendas): sirve para medir
  exhaustividad sobre esos eventos, pero la **ausencia de registro no prueba** que no hubo
  deslizamiento. Por eso no se generan etiquetas negativas a partir de ella.
- Las coordenadas son del sector reportado (a menudo un punto de la vía), con error de
  decenas a cientos de metros; el cruce usa un radio de tolerancia (``buffer_m``).
- La base mezcla líneas en UTF-8 y en Windows-1252; se decodifican línea por línea y los
  tipos de evento se normalizan (sin tildes, mayúsculas).
"""

from __future__ import annotations

import csv
import io
import math
import random
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from deslizamientos.config import S2_FIRST_YEAR
from deslizamientos.domain.events import KnownEvent

# Tipos canónicos (sin tildes). Movimientos en masa = objetivo del estudio.
MASS_MOVEMENT = ("DESLIZAMIENTO", "ALUVION", "HUNDIMIENTO")
FOREST_FIRE = "INCENDIO FORESTAL"

EXTRACT_COLUMNS = (
    "id",
    "fecha",
    "tipo",
    "causa",
    "parroquia",
    "sector",
    "lat",
    "lon",
    "metros_via",
    "viviendas_afectadas",
    "descripcion",
)

# Columnas de la base nacional (normalizadas con ``_key``) → columna del extracto.
_BASE_COLUMNS = {
    "ID": "id",
    "FECHADELEVENTO": "fecha",
    "EVENTO": "tipo",
    "CAUSA": "causa",
    "PARROQUIAS": "parroquia",
    "COMUNIDADBARRIOSECTOR": "sector",
    "LATITUD": "lat",
    "LONGITUD": "lon",
    "METROSLINEALESDEVIASAFECTADAS": "metros_via",
    "METROSLINEALESDEVASAFECTADAS": "metros_via",  # variante con la "Í" dañada
    "VIVIENDASAFECTADAS": "viviendas_afectadas",
    "DESCRIPCIONGENERALDELEVENTO": "descripcion",
    "DESCRIPCINGENERALDELEVENTO": "descripcion",
}


class SngrError(ValueError):
    """Archivo SNGR ilegible o incompleto."""


def _key(text: str) -> str:
    """Mayúsculas, sin tildes ni caracteres dañados ni signos: 'Aluvi�n' → 'ALUVIN'."""
    norm = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in norm.upper() if "A" <= ch <= "Z")


# Variantes vistas en la base (tildes perdidas o dañadas) → tipo canónico.
_TYPE_BY_KEY = {
    "DESLIZAMIENTO": "DESLIZAMIENTO",
    "ALUVION": "ALUVION",
    "ALUVIN": "ALUVION",
    "HUNDIMIENTO": "HUNDIMIENTO",
    "SOCAVAMIENTO": "SOCAVAMIENTO",
    "INCENDIOFORESTAL": FOREST_FIRE,
    "INCENDIOESTRUCTURAL": "INCENDIO ESTRUCTURAL",
    "INUNDACION": "INUNDACION",
    "INUNDACIN": "INUNDACION",
    "SISMO": "SISMO",
    "VENDAVAL": "VENDAVAL",
}


def canonical_type(raw: str) -> str:
    key = _key(raw)
    return _TYPE_BY_KEY.get(key, " ".join((raw or "").upper().split()))


def _decode(raw: bytes) -> str:
    """La base mezcla líneas UTF-8 y Windows-1252: se decodifica línea por línea."""
    lines = []
    for line in raw.split(b"\n"):
        try:
            lines.append(line.decode("utf-8"))
        except UnicodeDecodeError:
            lines.append(line.decode("cp1252", errors="replace"))
    return "\n".join(lines).lstrip("﻿")


def _parse_date(value: str) -> date | None:
    value = (value or "").strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _float(value: str) -> float | None:
    try:
        return float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class SngrRecord:
    id: str
    date: date
    type: str
    lat: float
    lon: float
    parish: str = ""
    sector: str = ""
    cause: str = ""
    road_m: float | None = None
    houses: float | None = None
    description: str = ""

    @property
    def is_mass_movement(self) -> bool:
        return self.type in MASS_MOVEMENT

    @property
    def label(self) -> str:
        place = self.sector or self.parish
        return f"{self.type.capitalize()} · {place} ({self.parish})" if place else self.type

    def to_known_event(self, radius_km: float | None = None) -> KnownEvent:
        return KnownEvent(
            name=f"SNGR {self.id} · {self.label}",
            date=self.date,
            lat=self.lat,
            lon=self.lon,
            radius_km=radius_km,
            source=f"SNGR Base_Eventos_2010_2023, ID {self.id}",
        )


def extract_from_base(raw: bytes, canton: str = "Cotacachi") -> tuple[str, dict[str, int]]:
    """Filtra la base nacional a un cantón y devuelve (CSV del extracto, conteos)."""
    reader = csv.DictReader(io.StringIO(_decode(raw)))
    if not reader.fieldnames:
        raise SngrError("El archivo está vacío.")
    colmap = {name: _BASE_COLUMNS.get(_key(name)) for name in reader.fieldnames}
    canton_col = next((n for n in reader.fieldnames if _key(n) == "CANTON"), None)
    found = {v for v in colmap.values() if v}
    missing = {"id", "fecha", "tipo", "lat", "lon"} - found
    if canton_col is None or missing:
        raise SngrError(f"No parece la base SNGR: faltan columnas {sorted(missing) or ['CANTON']}.")

    target = _key(canton)
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=EXTRACT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    counts = {"total": 0, "canton": 0, "sin_coordenadas": 0, "sin_fecha": 0}
    for row in reader:
        counts["total"] += 1
        if _key(row.get(canton_col, "")) != target:
            continue
        counts["canton"] += 1
        rec = {colmap[k]: (v or "").strip() for k, v in row.items() if colmap.get(k)}
        rec["tipo"] = canonical_type(rec.get("tipo", ""))
        parsed = _parse_date(rec.get("fecha", ""))
        if parsed is None:
            counts["sin_fecha"] += 1
            continue
        rec["fecha"] = parsed.isoformat()
        if _float(rec.get("lat")) is None or _float(rec.get("lon")) is None:
            counts["sin_coordenadas"] += 1
            continue
        rec["descripcion"] = " ".join(rec.get("descripcion", "").split())
        writer.writerow({c: rec.get(c, "") for c in EXTRACT_COLUMNS})
    return out.getvalue(), counts


def load_extract(text: str) -> list[SngrRecord]:
    """Lee el extracto normalizado (``EXTRACT_COLUMNS``)."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    missing = set(EXTRACT_COLUMNS[:8]) - set(reader.fieldnames or [])
    if missing:
        raise SngrError(f"Extracto SNGR incompleto: faltan {sorted(missing)}.")
    records = []
    for row in reader:
        d = _parse_date(row["fecha"])
        lat, lon = _float(row["lat"]), _float(row["lon"])
        if d is None or lat is None or lon is None:
            continue
        records.append(
            SngrRecord(
                id=row["id"],
                date=d,
                type=canonical_type(row["tipo"]),
                lat=lat,
                lon=lon,
                parish=row.get("parroquia", ""),
                sector=row.get("sector", ""),
                cause=row.get("causa", ""),
                road_m=_float(row.get("metros_via", "")),
                houses=_float(row.get("viviendas_afectadas", "")),
                description=row.get("descripcion", ""),
            )
        )
    return records


def load_extract_file(path: Path) -> list[SngrRecord]:
    return load_extract(path.read_text(encoding="utf-8"))


def select(
    records: Iterable[SngrRecord],
    types: Sequence[str] = MASS_MOVEMENT,
    year_from: int | None = None,
    year_to: int | None = None,
) -> list[SngrRecord]:
    """Registros de los tipos dados con fecha en [year_from, year_to] (años completos)."""
    return [
        r
        for r in records
        if r.type in types
        and (year_from is None or r.date.year >= year_from)
        and (year_to is None or r.date.year <= year_to)
    ]


def known_events(records: Iterable[SngrRecord]) -> list[KnownEvent]:
    """Eventos para la pestaña *Eventos conocidos* (solo con Sentinel-2 disponible)."""
    return [r.to_known_event() for r in records if r.date.year >= S2_FIRST_YEAR]


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearest(
    lat: float, lon: float, records: Sequence[SngrRecord]
) -> tuple[SngrRecord | None, float | None]:
    best, best_d = None, None
    for r in records:
        d = haversine_m(lat, lon, r.lat, r.lon)
        if best_d is None or d < best_d:
            best, best_d = r, d
    return best, best_d


MATCH_COLUMNS = (
    "id",
    "lat",
    "lon",
    "estrato",
    "pred_A",
    "pred_B",
    "particion",
    "sngr_id",
    "sngr_fecha",
    "sngr_tipo",
    "sngr_sector",
    "sngr_dist_m",
    "sngr_coincide",
    "incendio_id",
    "incendio_fecha",
    "incendio_dist_m",
    "incendio_coincide",
    "referencia_sngr",
)


def match_samples(
    samples: Sequence,  # ValidationSample
    records: Sequence[SngrRecord],
    year_from: int,
    year_to: int,
    buffer_m: float,
    fire_buffer_m: float,
) -> list[dict[str, object]]:
    """Cruce 1:1: para cada punto, el movimiento en masa y el incendio SNGR más cercanos.

    ``referencia_sngr``: ``deslizamiento`` si hay un movimiento en masa registrado a
    ≤ ``buffer_m``; ``incendio`` si en su lugar hay un incendio forestal a ≤ ``fire_buffer_m``;
    ``sin_registro`` en otro caso (que **no** equivale a "no hubo deslizamiento").
    """
    mm = select(records, MASS_MOVEMENT, year_from, year_to)
    fires = select(records, (FOREST_FIRE,), year_from, year_to)
    rows = []
    for s in samples:
        ev, d = nearest(s.lat, s.lon, mm)
        fire, fd = nearest(s.lat, s.lon, fires)
        hit = d is not None and d <= buffer_m
        fire_hit = fd is not None and fd <= fire_buffer_m
        rows.append(
            {
                "id": s.id,
                "lat": s.lat,
                "lon": s.lon,
                "estrato": int(s.stratum),
                "pred_A": int(s.pred_a),
                "pred_B": int(s.pred_b),
                "particion": s.split,
                "sngr_id": ev.id if ev else "",
                "sngr_fecha": ev.date.isoformat() if ev else "",
                "sngr_tipo": ev.type if ev else "",
                "sngr_sector": ev.sector if ev else "",
                "sngr_dist_m": round(d) if d is not None else "",
                "sngr_coincide": int(hit),
                "incendio_id": fire.id if fire else "",
                "incendio_fecha": fire.date.isoformat() if fire else "",
                "incendio_dist_m": round(fd) if fd is not None else "",
                "incendio_coincide": int(fire_hit),
                "referencia_sngr": "deslizamiento"
                if hit
                else ("incendio" if fire_hit else "sin_registro"),
            }
        )
    return rows


def rows_to_csv(rows: Sequence[dict[str, object]], columns: Sequence[str] | None = None) -> str:
    out = io.StringIO()
    cols = list(columns or (rows[0].keys() if rows else MATCH_COLUMNS))
    writer = csv.DictWriter(out, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


@dataclass(frozen=True)
class RecallSummary:
    n_events: int
    n_evaluable: int  # con datos válidos alrededor del punto
    hits_a: int
    hits_b: int

    @property
    def recall_a(self) -> float | None:
        return self.hits_a / self.n_evaluable if self.n_evaluable else None

    @property
    def recall_b(self) -> float | None:
        return self.hits_b / self.n_evaluable if self.n_evaluable else None


def event_recall(hits: Sequence[dict[str, object]]) -> RecallSummary:
    """Resume la tabla por evento (``evaluable``, ``detectado_A``, ``detectado_B``)."""
    evaluable = [h for h in hits if h.get("evaluable")]
    return RecallSummary(
        n_events=len(hits),
        n_evaluable=len(evaluable),
        hits_a=sum(1 for h in evaluable if h.get("detectado_A")),
        hits_b=sum(1 for h in evaluable if h.get("detectado_B")),
    )


# --- Línea base al azar ------------------------------------------------------------------------


def ring_points(
    events: Sequence[SngrRecord],
    exclude: Sequence[SngrRecord],
    n_per_event: int = 20,
    r_min_m: float = 1000,
    r_max_m: float = 3000,
    min_sep_m: float = 500,
    seed: int = 42,
) -> list[tuple[str, float, float]]:
    """Controles locales: puntos al azar en un anillo [r_min, r_max] alrededor de cada evento.

    Comparten el entorno del evento (laderas, vías, altitud) pero no tienen un evento
    registrado: se descartan los que caen a menos de ``min_sep_m`` de cualquier evento de
    ``exclude``. Reproducible con ``seed``.
    """
    rng = random.Random(seed)
    points: list[tuple[str, float, float]] = []
    for e in events:
        made, tries = 0, 0
        while made < n_per_event and tries < 50 * n_per_event:
            tries += 1
            r = math.sqrt(rng.uniform(r_min_m**2, r_max_m**2))  # uniforme en área
            theta = rng.uniform(0, 2 * math.pi)
            lat = e.lat + (r * math.cos(theta)) / 111_320
            lon = e.lon + (r * math.sin(theta)) / (111_320 * math.cos(math.radians(e.lat)))
            if any(haversine_m(lat, lon, x.lat, x.lon) < min_sep_m for x in exclude):
                continue
            made += 1
            points.append((f"anillo-{e.id}-{made:02d}", lat, lon))
    return points


def fisher_greater(k1: int, n1: int, k2: int, n2: int) -> float:
    """P unilateral del test exacto de Fisher: ¿la tasa k1/n1 es mayor que k2/n2?"""
    if n1 == 0 or n2 == 0:
        return 1.0
    total_k, total_n = k1 + k2, n1 + n2
    denom = math.comb(total_n, total_k)
    tail = sum(
        math.comb(n1, x) * math.comb(n2, total_k - x) for x in range(k1, min(n1, total_k) + 1)
    )
    return min(1.0, tail / denom)


@dataclass(frozen=True)
class BaselineRow:
    variant: str
    control: str
    hits_events: int
    n_events: int
    hits_control: int
    n_control: int

    @property
    def rate_events(self) -> float | None:
        return self.hits_events / self.n_events if self.n_events else None

    @property
    def rate_control(self) -> float | None:
        return self.hits_control / self.n_control if self.n_control else None

    @property
    def lift(self) -> float | None:
        if not self.rate_control or self.rate_events is None:
            return None
        return self.rate_events / self.rate_control

    @property
    def p_value(self) -> float:
        return fisher_greater(self.hits_events, self.n_events, self.hits_control, self.n_control)

    def as_dict(self) -> dict[str, object]:
        def pct(v: float | None) -> float | None:
            return None if v is None else round(100 * v, 1)

        return {
            "variante": self.variant,
            "control": self.control,
            "eventos_detectados": self.hits_events,
            "eventos_evaluables": self.n_events,
            "tasa_eventos_%": pct(self.rate_events),
            "control_detectados": self.hits_control,
            "control_evaluables": self.n_control,
            "tasa_azar_%": pct(self.rate_control),
            "veces_sobre_azar": None if self.lift is None else round(self.lift, 2),
            "p_fisher": round(self.p_value, 4),
        }


def compare_with_baseline(
    event_rows: Sequence[dict[str, object]],
    controls: dict[str, Sequence[dict[str, object]]],
) -> list[BaselineRow]:
    """Tasa de detección en los eventos frente a cada conjunto de control, para A y B."""
    ev = [r for r in event_rows if r.get("evaluable")]
    rows = []
    for variant in ("A", "B"):
        key = f"detectado_{variant}"
        for name, ctrl in controls.items():
            c = [r for r in ctrl if r.get("evaluable")]
            rows.append(
                BaselineRow(
                    variant=variant,
                    control=name,
                    hits_events=sum(1 for r in ev if r.get(key)),
                    n_events=len(ev),
                    hits_control=sum(1 for r in c if r.get(key)),
                    n_control=len(c),
                )
            )
    return rows


# --- Comparación espacial con el inventario de candidatos --------------------------------------


def nearest_candidates(
    events: Sequence[SngrRecord],
    candidates: Sequence[dict[str, object]],
    variant_b_only: bool = False,
) -> dict[str, tuple[dict[str, object] | None, float | None]]:
    """Para cada evento, el polígono candidato con el centroide más cercano y su distancia (m).

    ``candidates`` son filas de ``features_to_rows`` (``lat``, ``lon``, ``confianza``). Con
    ``variant_b_only`` se ignoran los polígonos que solo marca la variante A. La distancia es al
    centroide, no al borde: en polígonos grandes sobreestima la separación.
    """
    pool = [
        c
        for c in candidates
        if c.get("lat") is not None
        and (not variant_b_only or c.get("confianza") not in ("solo variante A", ""))
    ]
    out = {}
    for e in events:
        best, best_d = None, None
        for c in pool:
            d = haversine_m(e.lat, e.lon, float(c["lat"]), float(c["lon"]))
            if best_d is None or d < best_d:
                best, best_d = c, d
        out[e.id] = (best, best_d)
    return out


def candidates_near_events(
    candidates: Sequence[dict[str, object]], events: Sequence[SngrRecord], radius_m: float
) -> int:
    """Cuántos polígonos tienen su centroide a ≤ ``radius_m`` de algún evento SNGR."""
    return sum(
        1
        for c in candidates
        if c.get("lat") is not None
        and any(
            haversine_m(float(c["lat"]), float(c["lon"]), e.lat, e.lon) <= radius_m for e in events
        )
    )
