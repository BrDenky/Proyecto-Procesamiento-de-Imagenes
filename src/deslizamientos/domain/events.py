"""Eventos conocidos (prensa, informes SNGR/SGR, trabajo de campo).

Implementa el paso a futuro "usar fechas de eventos conocidos para acotar la búsqueda": en
lugar de comparar años completos, se comparan ventanas pre/post alrededor de la fecha y en un
radio alrededor del punto reportado.

Formato CSV esperado (UTF-8, separador coma)::

    nombre,fecha,lat,lon,radio_km,fuente
    Deslizamiento vía X,2023-03-15,0.3012,-78.5021,2,https://...

``radio_km`` y ``fuente`` son opcionales.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from deslizamientos.config import S2_FIRST_YEAR, EventsConfig

REQUIRED_COLUMNS = ("nombre", "fecha", "lat", "lon")
OPTIONAL_COLUMNS = ("radio_km", "fuente")


class EventError(ValueError):
    """Evento mal definido."""


@dataclass(frozen=True)
class KnownEvent:
    name: str
    date: date
    lat: float
    lon: float
    radius_km: float | None = None
    source: str = ""

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise EventError("El evento necesita un nombre.")
        if not -90 <= self.lat <= 90 or not -180 <= self.lon <= 180:
            raise EventError(f"Coordenadas fuera de rango: ({self.lat}, {self.lon}).")
        if self.date.year < S2_FIRST_YEAR:
            raise EventError(f"No hay datos Sentinel-2 SR para {self.date} (< {S2_FIRST_YEAR}).")
        if self.radius_km is not None and not 0 < self.radius_km <= 50:
            raise EventError("radio_km debe estar en (0, 50].")


@dataclass(frozen=True)
class EventWindows:
    pre_start: date
    pre_end: date  # exclusivo
    post_start: date
    post_end: date  # exclusivo

    def as_iso(self) -> tuple[str, str, str, str]:
        return (
            self.pre_start.isoformat(),
            self.pre_end.isoformat(),
            self.post_start.isoformat(),
            self.post_end.isoformat(),
        )


def event_windows(event: KnownEvent, cfg: EventsConfig, today: date | None = None) -> EventWindows:
    """Ventanas pre/post del evento.

    Se deja un margen (``gap_days``) a cada lado de la fecha: las fechas reportadas en prensa
    suelen ser aproximadas y el evento puede haberse desarrollado durante varios días.
    La ventana posterior se recorta a la fecha actual.
    """
    today = today or date.today()
    gap = timedelta(days=cfg.gap_days)
    pre_end = event.date - gap
    post_start = event.date + gap + timedelta(days=1)
    post_end = min(post_start + timedelta(days=cfg.post_days), today)
    if post_end <= post_start:
        raise EventError("El evento es demasiado reciente: aún no hay ventana posterior.")
    return EventWindows(
        pre_start=pre_end - timedelta(days=cfg.pre_days),
        pre_end=pre_end,
        post_start=post_start,
        post_end=post_end,
    )


def bracketing_pair(event_date: date, years: Sequence[int]) -> tuple[int, int] | None:
    """Par de años anuales que encierra limpiamente al evento.

    El composite (mediana) del propio año del evento mezcla escenas previas y posteriores,
    por lo que el par más limpio es (año-1, año+1). Si no existe, se degrada a (año-1, año)
    o (año, año+1).
    """
    y = event_date.year
    available = set(years)
    for candidate in ((y - 1, y + 1), (y - 1, y), (y, y + 1)):
        if set(candidate) <= available:
            return candidate
    return None


def _parse_float(value: str, column: str, line: int) -> float:
    try:
        return float(value.replace(",", ".")) if isinstance(value, str) else float(value)
    except (TypeError, ValueError) as exc:
        raise EventError(f"Línea {line}: '{column}' no es numérico ({value!r}).") from exc


def parse_events_csv(text: str) -> list[KnownEvent]:
    """Lee eventos desde texto CSV. Lanza ``EventError`` con la línea problemática."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    header = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED_COLUMNS if c not in header]
    if missing:
        raise EventError(
            f"Faltan columnas obligatorias: {missing}. Se esperaba {REQUIRED_COLUMNS}."
        )

    events: list[KnownEvent] = []
    for line, raw in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if not any(row.values()):
            continue
        try:
            event_date = date.fromisoformat(row["fecha"])
        except ValueError as exc:
            raise EventError(
                f"Línea {line}: fecha inválida {row['fecha']!r} (use AAAA-MM-DD)."
            ) from exc
        radius = row.get("radio_km")
        try:
            events.append(
                KnownEvent(
                    name=row["nombre"],
                    date=event_date,
                    lat=_parse_float(row["lat"], "lat", line),
                    lon=_parse_float(row["lon"], "lon", line),
                    radius_km=_parse_float(radius, "radio_km", line) if radius else None,
                    source=row.get("fuente", ""),
                )
            )
        except EventError as exc:
            raise EventError(f"Línea {line}: {exc}") from exc
    return events


def events_to_csv(events: Iterable[KnownEvent]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow((*REQUIRED_COLUMNS, *OPTIONAL_COLUMNS))
    for e in events:
        writer.writerow(
            (
                e.name,
                e.date.isoformat(),
                e.lat,
                e.lon,
                "" if e.radius_km is None else e.radius_km,
                e.source,
            )
        )
    return out.getvalue()
