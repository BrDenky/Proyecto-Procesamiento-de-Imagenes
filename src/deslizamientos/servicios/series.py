"""Serie temporal de NDVI y contexto geográfico completo en un punto."""

from __future__ import annotations

from typing import Any

import ee

from deslizamientos.config import Settings
from deslizamientos.domain.precipitation import pair_rain_summary
from deslizamientos.domain.quality import YearPair
from deslizamientos.domain.results import WORLDCOVER_NAMES
from deslizamientos.gee import stats

from . import CACHE_TTL_S, gee_slot, memo
from .contexto import get_analysis, only_sections, pair_settings
from .lluvia import rain_climatology, rain_grid
from .zonas import pair_zone_sigmas_table, point_zone


@memo(ttl=CACHE_TTL_S, maxsize=256)
def _point_series(settings: Settings, aoi_key: str, lat: float, lon: float) -> dict[str, Any]:
    with gee_slot():
        return stats.point_ndvi_series(
            get_analysis(settings, aoi_key), lat, lon, settings.periodo.years
        )


def point_series(settings: Settings, aoi_key: str, lat: float, lon: float) -> dict[str, Any]:
    return _point_series(
        only_sections(settings, "periodo", "sentinel2"), aoi_key, round(lat, 5), round(lon, 5)
    )


def _lookup_applied_threshold(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    slope: float | None,
    zone_id: int | None,
) -> dict[str, Any]:
    """Determina el umbral de ΔNDVI aplicado en el punto según su pendiente y zona."""
    b2 = settings.variante_b2
    if b2.threshold_mode == "fijo":
        return {"modo": "fijo", "umbral_dndvi": b2.ndvi_drop, "sigma": None, "k": None}

    sigmas = pair_zone_sigmas_table(settings, aoi_key, pair)
    matched = None
    if sigmas and slope is not None:
        for row in sigmas:
            z_ok = zone_id is None or row.get("zona") in (None, zone_id, 0)
            s_min = row.get("pendiente_min", 0)
            s_max = row.get("pendiente_max", 90)
            if z_ok and s_min <= slope < s_max:
                matched = row
                break
        if matched is None:
            for row in sigmas:
                if row.get("zona") in (None, zone_id, 0):
                    matched = row
                    break
    if matched and matched.get("sigma") is not None:
        sigma = float(matched["sigma"])
        umbral = min(float(b2.adaptive_min_drop), -float(b2.adaptive_k) * sigma)
        return {
            "modo": "adaptativo",
            "umbral_dndvi": round(umbral, 4),
            "sigma": round(sigma, 4),
            "k": float(b2.adaptive_k),
            "clase_pendiente": matched.get("clase_pendiente"),
        }
    return {
        "modo": "adaptativo",
        "umbral_dndvi": float(b2.adaptive_min_drop),
        "sigma": None,
        "k": float(b2.adaptive_k),
    }


@memo(ttl=CACHE_TTL_S, maxsize=256)
def _point_context_gee(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> dict[str, Any]:
    analysis = get_analysis(settings, aoi_key)
    change = analysis.pair_change(pair, variant="B2")
    conf = analysis.pair_confounders(pair)
    pt = ee.Geometry.Point([lon, lat]).buffer(15)
    img = ee.Image.cat(
        analysis.terrain.elevation.rename("elevation"),
        analysis.terrain.slope.rename("slope"),
        change.d_ndvi.rename("dNDVI"),
        change.d_bsi.rename("dBSI"),
        change.ndvi_pre.rename("ndvi_pre"),
        change.score.unmask(0).rename("score"),
        conf.select("landcover"),
        conf.select("burned"),
        conf.select("forest_loss"),
    )
    with gee_slot():
        raw = img.reduceRegion(ee.Reducer.first(), pt, 10).getInfo() or {}
    return raw


def point_context(
    settings: Settings, aoi_key: str, lat: float, lon: float, pair: YearPair
) -> dict[str, Any]:
    """Contexto completo de un píxel: terreno, cobertura, zona, ΔNDVI, umbral aplicado y lluvia."""
    rlat, rlon = round(lat, 5), round(lon, 5)
    raw = _point_context_gee(pair_settings(settings, "B2"), aoi_key, pair, rlat, rlon)

    slope = float(raw["slope"]) if raw.get("slope") is not None else None
    elevation = float(raw["elevation"]) if raw.get("elevation") is not None else None
    lc_code = int(raw["landcover"]) if raw.get("landcover") is not None else None
    zone_id, zone_name = point_zone(settings.zonificacion, rlat, rlon)
    umbral = _lookup_applied_threshold(settings, aoi_key, pair, slope, zone_id)

    lluvia: dict[str, Any] | None = None
    try:
        pc = settings.precipitacion
        grid = rain_grid(pc, aoi_key, pc.producto_principal, pair.year_from, pair.year_to)
        clim = rain_climatology(pc, aoi_key, pc.producto_principal)
        lluvia = pair_rain_summary(
            grid, clim, rlat, rlon, pair.year_from, pair.year_to, pc.ventana_episodio_dias
        )
    except Exception:
        lluvia = None

    return {
        "lat": rlat,
        "lon": rlon,
        "par": f"{pair.year_from}-{pair.year_to}",
        "pendiente_deg": None if slope is None else round(slope, 1),
        "altitud_m": None if elevation is None else round(elevation, 0),
        "cobertura_codigo": lc_code,
        "cobertura_nombre": WORLDCOVER_NAMES.get(lc_code or -1, "sin dato"),
        "zona": zone_id,
        "zona_nombre": zone_name,
        "dndvi": None if raw.get("dNDVI") is None else round(float(raw["dNDVI"]), 4),
        "dbsi": None if raw.get("dBSI") is None else round(float(raw["dBSI"]), 4),
        "ndvi_previo": None if raw.get("ndvi_pre") is None else round(float(raw["ndvi_pre"]), 4),
        "confianza": int(raw.get("score") or 0),
        "quemado": bool(raw.get("burned")),
        "perdida_bosque": bool(raw.get("forest_loss")),
        "umbral_aplicado": umbral,
        "lluvia": lluvia,
    }
