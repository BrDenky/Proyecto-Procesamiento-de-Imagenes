"""Validación B2 vs B2Z con etiquetas (Anexo A de plan_zonificacion.md, diseño por discrepancias).

Idea
----
B2 y B2Z detectan casi lo mismo. Donde **ambas** detectan, o **ninguna**, aportan lo mismo a las
dos variantes y se cancelan al compararlas. La comparación se decide solo donde discrepan:

- ``solo_B2Z`` (lo que B2Z **añade**): si es deslizamiento, B2Z gana un acierto; si no, añade una
  falsa alarma;
- ``solo_B2`` (lo que B2Z **quita**): si es deslizamiento, B2Z pierde un acierto; si no, elimina
  una falsa alarma.

Diseño
------
1. Se toman en Earth Engine **todos** los píxeles de 10 m en discrepancia de cada par (censo), lo
   que da el área exacta de cada estrato (por par y por zona).
2. Se sortean puntos al azar entre esos píxeles, juntando todos los pares: cada píxel tiene la
   misma probabilidad, así que la muestra es **autoponderada por área** (Olofsson et al., 2014).
3. Con la fracción de deslizamientos de cada estrato, ``p``, y su área ``A``:

   ΔTP = A(solo_B2Z)·p(solo_B2Z) − A(solo_B2)·p(solo_B2)            (aciertos netos de B2Z)
   ΔFP = A(solo_B2Z)·(1 − p(solo_B2Z)) − A(solo_B2)·(1 − p(solo_B2))  (falsas alarmas netas)

Unos puntos ``ambas`` sirven de control: estiman la precisión compartida y evitan que quien
etiqueta deduzca que todo lo que ve es una discrepancia. El archivo que se etiqueta no contiene
estrato ni zona (etiquetado ciego); eso va en el archivo de claves.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from deslizamientos.domain.validation import LANDSLIDE, NOT_LANDSLIDE, UNCERTAIN, normalize_label

__all__ = ["LANDSLIDE", "NOT_LANDSLIDE", "UNCERTAIN"]

SOLO_B2 = "solo_B2"
SOLO_B2Z = "solo_B2Z"
AMBAS = "ambas"
CLASS_CODES = {1: SOLO_B2, 2: SOLO_B2Z, 3: AMBAS}
PIXEL_AREA_M2 = 100.0  # 10 m × 10 m

LABEL_FILE_COLUMNS = (
    "id",
    "par",
    "lat",
    "lon",
    "slope",
    "elevation",
    "landcover",
    "etiqueta",
    "causa",
    "interprete",
    "notas",
)
KEY_FILE_COLUMNS = ("id", "par", "estrato", "zona")

# areas[par][estrato][zona] = m²  (solo estratos en discrepancia)
Areas = Mapping[str, Mapping[str, Mapping[int, float]]]


@dataclass(frozen=True)
class LabelObject:
    """Un punto a etiquetar (un píxel de 10 m sorteado)."""

    id: str
    pair: str  # "2019→2020"
    lat: float
    lon: float
    stratum: str  # solo_B2 | solo_B2Z | ambas
    zone: int
    slope: float | None = None
    elevation: float | None = None
    landcover: int | None = None
    label: str | None = None
    cause: str = ""
    interpreter: str = ""
    notes: str = ""

    @property
    def truth(self) -> bool | None:
        if self.label == LANDSLIDE:
            return True
        if self.label == NOT_LANDSLIDE:
            return False
        return None

    @property
    def pair_years(self) -> tuple[int, int]:
        a, b = self.pair.replace("_", "→").split("→")
        return int(a), int(b)

    def labeled(
        self, label: str | None, cause: str = "", interpreter: str = "", notes: str = ""
    ) -> LabelObject:
        return replace(
            self, label=normalize_label(label), cause=cause, interpreter=interpreter, notes=notes
        )


# --- Áreas y muestreo -------------------------------------------------------------------------


def stratum_areas(
    pixels_by_pair: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, dict[str, dict[int, float]]]:
    """Área (m²) por par × estrato en discrepancia × zona, a partir del censo de píxeles."""
    out: dict[str, dict[str, dict[int, float]]] = {}
    for pair, pixels in pixels_by_pair.items():
        out[pair] = {SOLO_B2: {}, SOLO_B2Z: {}}
        for p in pixels:
            s = CLASS_CODES.get(int(p["c"]))
            if s in (SOLO_B2, SOLO_B2Z):
                z = int(p.get("zona") or 0)
                out[pair][s][z] = out[pair][s].get(z, 0.0) + PIXEL_AREA_M2
    return out


def total_area(
    areas: Areas, stratum: str, pairs: Iterable[str] | None = None, zone: int | None = None
) -> float:
    sel = list(pairs) if pairs is not None else list(areas)
    return float(
        sum(
            a
            for p in sel
            for z, a in areas.get(p, {}).get(stratum, {}).items()
            if zone is None or z == zone
        )
    )


def _xy(lat: float, lon: float) -> tuple[float, float]:
    return lon * 111_320.0 * math.cos(math.radians(lat)), lat * 110_574.0


def sample_points(
    pixels_by_pair: Mapping[str, Sequence[Mapping[str, Any]]],
    n_per_stratum: Mapping[str, int],
    seed: int = 20261213,
    min_distance_m: float = 30.0,
) -> list[LabelObject]:
    """Sorteo aleatorio simple de píxeles por estrato, juntando todos los pares.

    Cada píxel en discrepancia tiene la misma probabilidad (muestra autoponderada por área). Dos
    puntos del mismo par quedan a ≥ ``min_distance_m`` (no se etiqueta dos veces la misma mancha).
    Los identificadores se asignan en orden barajado para que no delaten el estrato.
    """
    rng = np.random.default_rng(int(seed))
    chosen: list[LabelObject] = []
    for code, stratum in CLASS_CODES.items():
        pool = [
            (pair, p) for pair, pix in pixels_by_pair.items() for p in pix if int(p["c"]) == code
        ]
        order = rng.permutation(len(pool))
        taken: dict[str, list[tuple[float, float]]] = {}
        n_take = int(n_per_stratum.get(stratum, 0))
        count = 0
        for i in order:
            if count >= n_take:
                break
            pair, p = pool[int(i)]
            x, y = _xy(float(p["lat"]), float(p["lon"]))
            near = taken.setdefault(pair, [])
            if any((x - a) ** 2 + (y - b) ** 2 < min_distance_m**2 for a, b in near):
                continue
            near.append((x, y))
            count += 1
            lc = p.get("landcover")
            chosen.append(
                LabelObject(
                    id="",
                    pair=pair,
                    lat=round(float(p["lat"]), 6),
                    lon=round(float(p["lon"]), 6),
                    stratum=stratum,
                    zone=int(p.get("zona") or 0),
                    slope=round(float(p["slope"]), 1) if p.get("slope") is not None else None,
                    elevation=round(float(p["elevation"]), 0)
                    if p.get("elevation") is not None
                    else None,
                    landcover=int(lc) if lc is not None else None,
                )
            )
    chosen.sort(
        key=lambda o: hashlib.sha256(f"{seed}|{o.pair}|{o.lat}|{o.lon}".encode()).hexdigest()
    )
    return [replace(o, id=f"zb-{i:03d}") for i, o in enumerate(chosen, start=1)]


# --- Archivos ---------------------------------------------------------------------------------


def _num(v: Any) -> str:
    return "" if v is None else str(v)


def to_label_csv(objects: Iterable[LabelObject]) -> str:
    """CSV **ciego** para etiquetar: sin estrato ni zona."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(LABEL_FILE_COLUMNS)
    for o in objects:
        w.writerow(
            [
                o.id,
                o.pair,
                f"{o.lat:.6f}",
                f"{o.lon:.6f}",
                _num(o.slope),
                _num(o.elevation),
                _num(o.landcover),
                o.label or "",
                o.cause,
                o.interpreter,
                o.notes,
            ]
        )
    return buf.getvalue()


def to_key_csv(objects: Iterable[LabelObject]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(KEY_FILE_COLUMNS)
    for o in objects:
        w.writerow([o.id, o.pair, o.stratum, o.zone])
    return buf.getvalue()


def _f(v: str | None) -> float | None:
    return float(v) if str(v or "").strip() not in ("", "nan", "None") else None


def from_csv(label_text: str, key_text: str) -> list[LabelObject]:
    keys = {r["id"]: r for r in csv.DictReader(io.StringIO(key_text))}
    out: list[LabelObject] = []
    for r in csv.DictReader(io.StringIO(label_text)):
        k = keys.get(r["id"])
        if k is None:
            raise ValueError(f"El punto {r['id']} no está en el archivo de claves.")
        lc = _f(r.get("landcover"))
        out.append(
            LabelObject(
                id=r["id"],
                pair=r["par"],
                lat=float(r["lat"]),
                lon=float(r["lon"]),
                stratum=k["estrato"],
                zone=int(k["zona"]),
                slope=_f(r.get("slope")),
                elevation=_f(r.get("elevation")),
                landcover=int(lc) if lc is not None else None,
                label=normalize_label(r.get("etiqueta")),
                cause=r.get("causa", ""),
                interpreter=r.get("interprete", ""),
                notes=r.get("notas", ""),
            )
        )
    return out


def progress(objects: Sequence[LabelObject]) -> dict[str, int]:
    done = sum(1 for o in objects if o.label)
    return {"total": len(objects), "etiquetados": done, "pendientes": len(objects) - done}


# --- Evaluación -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Comparison:
    n_labeled: int  # puntos en discrepancia con etiqueta definida
    n_uncertain: int
    p_added: float | None  # fracción de deslizamientos en lo que B2Z añade
    p_removed: float | None  # fracción de deslizamientos en lo que B2Z quita
    area_added_m2: float
    area_removed_m2: float
    shared_precision: float | None  # en los controles «ambas»
    n_controls: int
    delta_tp_ci: tuple[float, float] | None
    delta_fp_ci: tuple[float, float] | None
    verdict: str

    @property
    def gained_tp_m2(self) -> float:
        return self.area_added_m2 * (self.p_added or 0.0)

    @property
    def added_fp_m2(self) -> float:
        return self.area_added_m2 * (1 - self.p_added) if self.p_added is not None else 0.0

    @property
    def lost_tp_m2(self) -> float:
        return self.area_removed_m2 * (self.p_removed or 0.0)

    @property
    def removed_fp_m2(self) -> float:
        return self.area_removed_m2 * (1 - self.p_removed) if self.p_removed is not None else 0.0

    @property
    def delta_tp_m2(self) -> float:
        """Aciertos netos que gana B2Z (m²). Positivo = B2Z encuentra más deslizamientos."""
        return self.gained_tp_m2 - self.lost_tp_m2

    @property
    def delta_fp_m2(self) -> float:
        """Falsas alarmas netas que añade B2Z (m²). Negativo = B2Z tiene menos falsas alarmas."""
        return self.added_fp_m2 - self.removed_fp_m2


def _frac(objs: Sequence[LabelObject]) -> float | None:
    vals = [o.truth for o in objs if o.truth is not None]
    return sum(vals) / len(vals) if vals else None


def _deltas(
    p_add: float | None, p_rem: float | None, a_add: float, a_rem: float
) -> tuple[float, float]:
    pa = p_add if p_add is not None else 0.0
    pr = p_rem if p_rem is not None else 0.0
    fa = (1 - p_add) if p_add is not None else 0.0
    fr = (1 - p_rem) if p_rem is not None else 0.0
    return a_add * pa - a_rem * pr, a_add * fa - a_rem * fr


def compare(
    objects: Sequence[LabelObject],
    areas: Areas,
    pairs: Iterable[str] | None = None,
    zone: int | None = None,
    n_boot: int = 2000,
    seed: int = 20261213,
    min_labeled: int = 10,
) -> Comparison:
    """Compara B2Z con B2 (opcionalmente solo en ``pairs`` y/o ``zone``). Excluye inciertos.

    Veredicto (con el signo de las estimaciones puntuales; ver también los intervalos):

    - ``B2Z_mejor``: ΔTP ≥ 0 y ΔFP ≤ 0 (no pierde aciertos y no añade falsas alarmas);
    - ``B2_mejor``: ΔTP ≤ 0 y ΔFP ≥ 0;
    - ``compromiso``: gana en una y pierde en otra;
    - ``insuficiente``: menos de ``min_labeled`` puntos en discrepancia etiquetados.
    """
    sel_pairs = list(pairs) if pairs is not None else list(areas)
    pts = [o for o in objects if o.pair in sel_pairs and (zone is None or o.zone == zone)]
    added = [o for o in pts if o.stratum == SOLO_B2Z and o.truth is not None]
    removed = [o for o in pts if o.stratum == SOLO_B2 and o.truth is not None]
    uncertain = [o for o in pts if o.stratum != AMBAS and o.label is not None and o.truth is None]
    controls = [o for o in pts if o.stratum == AMBAS and o.truth is not None]
    a_add = total_area(areas, SOLO_B2Z, sel_pairs, zone)
    a_rem = total_area(areas, SOLO_B2, sel_pairs, zone)
    p_add, p_rem = _frac(added), _frac(removed)

    tp_ci = fp_ci = None
    if n_boot > 0 and (len(added) + len(removed)) >= 2:
        rng = np.random.default_rng(seed)
        ta = np.array([o.truth for o in added], dtype=float)
        tr = np.array([o.truth for o in removed], dtype=float)
        dtp, dfp = [], []
        for _ in range(int(n_boot)):
            pa = float(ta[rng.integers(0, len(ta), len(ta))].mean()) if len(ta) else None
            pr = float(tr[rng.integers(0, len(tr), len(tr))].mean()) if len(tr) else None
            d1, d2 = _deltas(pa, pr, a_add, a_rem)
            dtp.append(d1)
            dfp.append(d2)
        tp_ci = (float(np.percentile(dtp, 2.5)), float(np.percentile(dtp, 97.5)))
        fp_ci = (float(np.percentile(dfp, 2.5)), float(np.percentile(dfp, 97.5)))

    d_tp, d_fp = _deltas(p_add, p_rem, a_add, a_rem)
    n_lab = len(added) + len(removed)
    if n_lab < min_labeled:
        verdict = "insuficiente"
    elif d_tp >= 0 and d_fp <= 0:
        verdict = "B2Z_mejor"
    elif d_tp <= 0 and d_fp >= 0:
        verdict = "B2_mejor"
    else:
        verdict = "compromiso"
    return Comparison(
        n_labeled=n_lab,
        n_uncertain=len(uncertain),
        p_added=p_add,
        p_removed=p_rem,
        area_added_m2=a_add,
        area_removed_m2=a_rem,
        shared_precision=_frac(controls),
        n_controls=len(controls),
        delta_tp_ci=tp_ci,
        delta_fp_ci=fp_ci,
        verdict=verdict,
    )


def by_group(objects: Sequence[LabelObject], areas: Areas, key: str) -> dict[Any, Comparison]:
    """``compare`` por par (``key='pair'``) o por zona (``key='zone'``), sin bootstrap."""
    if key == "pair":
        return {p: compare(objects, areas, pairs=[p], n_boot=0, min_labeled=1) for p in areas}
    zones = sorted({z for p in areas.values() for s in p.values() for z in s})
    return {z: compare(objects, areas, zone=z, n_boot=0, min_labeled=1) for z in zones}
