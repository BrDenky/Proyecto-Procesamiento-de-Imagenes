"""Servicios de contraste con el registro oficial SNGR y resúmenes precalculados."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from deslizamientos import store
from deslizamientos.config import PROJECT_ROOT, Settings
from deslizamientos.domain import sngr
from deslizamientos.domain.experiments import load_registry
from deslizamientos.domain.quality import YearPair
from deslizamientos.domain.validation import samples_from_csv
from deslizamientos.gee import validation as gee_validation

from . import CACHE_TTL_S, gee_slot, memo
from .contexto import get_analysis, pair_settings
from .zonas import point_zone

RESULTS_DIR = PROJECT_ROOT / "resultados"
REGISTRY_PATH = RESULTS_DIR / "experimentos" / "registro.csv"
VALIDATION_DIR = PROJECT_ROOT / "data" / "validacion"


@memo(ttl=CACHE_TTL_S, maxsize=8)
def _load_records_cached(path_str: str, mtime: float) -> list[sngr.SngrRecord]:
    del mtime
    return sngr.load_extract_file(Path(path_str))


def load_sngr_records(settings: Settings) -> list[sngr.SngrRecord]:
    path = settings.sngr.extract_path()
    if not path.exists():
        return []
    return _load_records_cached(str(path), path.stat().st_mtime)


@memo(ttl=CACHE_TTL_S, maxsize=32)
@store.disk_cached("sngr_eventos")
def _sngr_event_hits(
    settings: Settings, aoi_key: str, pair: YearPair, events: tuple, buffer_m: float
) -> list[dict[str, Any]]:
    analysis = get_analysis(settings, aoi_key)
    with gee_slot():
        return gee_validation.event_hits(analysis.pair_change(pair), list(events), buffer_m)


def sngr_event_hits(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    events: tuple,
    buffer_m: float,
    variant: str | None = None,
) -> list[dict[str, Any]]:
    """Detección de A/B/B2/B2Z alrededor de cada evento SNGR del par."""
    return _sngr_event_hits(pair_settings(settings, variant), aoi_key, pair, events, buffer_m)


@memo(ttl=CACHE_TTL_S, maxsize=32)
@store.disk_cached("sngr_controles")
def _sngr_controls(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    events: tuple,
    nearby: tuple,
    n_azar: int,
    n_anillo: int,
    buffer_m: float,
) -> dict[str, list[dict[str, Any]]]:
    analysis = get_analysis(settings, aoi_key)
    with gee_slot():
        points = {
            "azar_canton": gee_validation.random_points(analysis.aoi, n_azar),
            "anillo_1_3km": sngr.ring_points(list(events), list(nearby), n_anillo),
        }
        return gee_validation.control_hits(analysis.pair_change(pair), points, buffer_m)


def sngr_controls(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    events: tuple,
    nearby: tuple,
    n_azar: int,
    n_anillo: int,
    buffer_m: float,
    variant: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Círculos de control (azar en el cantón y anillo 1–3 km) para prueba exacta de Fisher."""
    return _sngr_controls(
        pair_settings(settings, variant),
        aoi_key,
        pair,
        events,
        nearby,
        n_azar,
        n_anillo,
        buffer_m,
    )


def event_status(hit: dict[str, Any]) -> str:
    if not hit.get("evaluable"):
        return "sin_dato"
    if hit.get("detectado_B"):
        return "B"
    if hit.get("detectado_A"):
        return "A"
    return "no"


def sngr_events_geojson(
    settings: Settings,
    pair: YearPair | None = None,
    *,
    include_fires: bool = False,
) -> dict[str, Any]:
    """Eventos SNGR como GeoJSON enriquecidos con zona."""
    records = load_sngr_records(settings)
    y0 = pair.year_from if pair else 2010
    y1 = pair.year_to if pair else 2100
    events = sngr.select(records, sngr.MASS_MOVEMENT, y0, y1)
    fires = sngr.select(records, (sngr.FOREST_FIRE,), y0, y1) if include_fires else []
    features = []
    for e in (*events, *fires):
        zid, zname = point_zone(settings.zonificacion, e.lat, e.lon)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [e.lon, e.lat]},
                "properties": {
                    "id": e.id,
                    "fecha": e.date.isoformat(),
                    "tipo": e.type,
                    "parroquia": e.parish,
                    "sector": e.sector,
                    "lat": e.lat,
                    "lon": e.lon,
                    "metros_via": e.road_m,
                    "es_incendio": e.type == sngr.FOREST_FIRE,
                    "zona": zid,
                    "zona_nombre": zname,
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def sngr_summary_tables() -> dict[str, Any]:
    """Lee tablas precalculadas de SNGR y de experimentos para la sección Resultados."""
    sngr_b2 = RESULTS_DIR / "sngr_resumen_B_vs_B2.csv"
    sngr_v1 = RESULTS_DIR / "sngr_resumen_pares.csv"
    b_vs_b2 = RESULTS_DIR / "variantes_B_vs_B2_por_par.csv"

    def _clean(df: pd.DataFrame) -> list[dict[str, Any]]:
        return df.where(pd.notna(df), None).to_dict(orient="records")

    resumen_sngr = _clean(pd.read_csv(sngr_b2)) if sngr_b2.exists() else (
        _clean(pd.read_csv(sngr_v1)) if sngr_v1.exists() else []
    )
    serie_b_vs_b2 = _clean(pd.read_csv(b_vs_b2)) if b_vs_b2.exists() else []

    linea_base: dict[str, list[dict[str, Any]]] = {}
    for p in sorted(RESULTS_DIR.glob("sngr_linea_base_*.csv")):
        pair_key = p.stem.replace("sngr_linea_base_", "").replace("_", "-")
        linea_base[pair_key] = _clean(pd.read_csv(p))

    reg_rows = load_registry(REGISTRY_PATH) if REGISTRY_PATH.exists() else []
    experimentos_destacados = [
        r
        for r in reg_rows
        if r["id"].startswith(("V1-", "E09-", "E15-", "FINAL-"))
        or r.get("decision") in ("linea_base", "adoptar", "modelo_final")
    ]

    return {
        "resumen_sngr": resumen_sngr,
        "linea_base_precalculada": linea_base,
        "serie_b_vs_b2": serie_b_vs_b2,
        "experimentos": experimentos_destacados,
    }


def sngr_one_to_one_match(settings: Settings, pair: YearPair) -> dict[str, Any] | None:
    """Cruce 1:1 entre los puntos de muestra del par y eventos SNGR."""
    sample_csv = VALIDATION_DIR / f"muestra_{pair.year_from}_{pair.year_to}.csv"
    if not sample_csv.exists():
        return None
    records = load_sngr_records(settings)
    samples = samples_from_csv(sample_csv.read_text(encoding="utf-8-sig"))
    cfg = settings.sngr
    rows = sngr.match_samples(
        samples, records, pair.year_from, pair.year_to, cfg.buffer_m, cfg.fire_buffer_m
    )
    counts: dict[str, int] = {}
    crosstab: dict[str, dict[str, int]] = {}
    for r in rows:
        ref = str(r["referencia_sngr"])
        est = str(r["estrato"])
        counts[ref] = counts.get(ref, 0) + 1
        crosstab.setdefault(est, {})[ref] = crosstab.setdefault(est, {}).get(ref, 0) + 1
    return {"conteos": counts, "tabla_cruzada": crosstab, "filas": rows}
