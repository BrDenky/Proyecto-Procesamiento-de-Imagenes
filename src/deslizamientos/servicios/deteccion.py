"""Servicios de detección, cobertura, estadísticas por par, candidatos y análisis de región."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import ee
from pyproj import Geod
from shapely.geometry import LineString, shape

from deslizamientos import store
from deslizamientos.config import PROJECT_ROOT, Settings
from deslizamientos.domain import ml
from deslizamientos.domain.quality import (
    Quality,
    YearCoverage,
    YearPair,
    classify_years,
    consecutive_pairs,
    custom_pair,
    usable_years,
)
from deslizamientos.domain.results import WORLDCOVER_NAMES, PairStats
from deslizamientos.domain.validation import Stratum
from deslizamientos.gee import audit, export, stats
from deslizamientos.gee import validation as gee_validation
from deslizamientos.gee.analysis import Analysis

from . import CACHE_TTL_S, gee_slot, memo
from .contexto import get_analysis, only_sections, pair_settings
from .zonas import point_zone, zone_intersections

MAX_REGION_AREA_KM2 = 150.0
AREAS_DIR = PROJECT_ROOT / "data" / "areas"
_GEOD = Geod(ellps="WGS84")


class RegionTooLargeError(ValueError):
    """La región seleccionada excede el límite de 150 km² para análisis a 10 m."""

    def __init__(self, area_km2: float, limit_km2: float = MAX_REGION_AREA_KM2) -> None:
        self.area_km2 = area_km2
        self.limit_km2 = limit_km2
        super().__init__(
            f"La región mide {area_km2:.1f} km² y supera el límite de {limit_km2:.0f} km² "
            "para análisis detallado a 10 m."
        )


def geometry_area_m2(geometry: dict[str, Any]) -> float:
    """Área geodésica en m² de un GeoJSON Polygon/MultiPolygon en WGS84."""
    geom = shape(geometry)
    if geom.is_empty:
        return 0.0
    area, _ = _GEOD.geometry_area_perimeter(geom)
    return abs(float(area))


# --- Cobertura y pares ------------------------------------------------------------------------


@memo(ttl=CACHE_TTL_S, maxsize=16)
@store.disk_cached("cobertura")
def _coverages(settings: Settings, aoi_key: str) -> list[YearCoverage]:
    with gee_slot():
        return stats.year_coverages(get_analysis(settings, aoi_key), settings.periodo.years)


def coverages(settings: Settings, aoi_key: str) -> list[YearCoverage]:
    return _coverages(only_sections(settings, "periodo", "sentinel2", "calidad"), aoi_key)


def pairs_series(
    settings: Settings, covs: list[YearCoverage]
) -> tuple[dict[int, Quality], tuple[YearPair, ...]]:
    qualities = classify_years(covs, settings.calidad)
    chosen = usable_years(qualities, include_caution=True)
    overrides = {y: y in chosen for y in qualities}
    series = tuple(consecutive_pairs(qualities, overrides=overrides))
    return qualities, series


def parse_pair_id(pair_str: str) -> tuple[int, int]:
    """Acepta ``'2019-2020'``, ``'2019→2020'`` o ``'2019_2020'``."""
    parts = re.split(r"[-→_]", pair_str.strip())
    if len(parts) != 2:
        raise ValueError(f"Identificador de par inválido: {pair_str!r}")
    y0, y1 = int(parts[0]), int(parts[1])
    if y1 <= y0:
        raise ValueError(f"El año final debe ser mayor que el inicial: {pair_str!r}")
    return y0, y1


def resolve_pair(
    settings: Settings, covs: list[YearCoverage], pair_str: str
) -> YearPair:
    y0, y1 = parse_pair_id(pair_str)
    qualities, series = pairs_series(settings, covs)
    for p in series:
        if p.year_from == y0 and p.year_to == y1:
            return p
    chosen = usable_years(qualities, include_caution=True)
    if y0 in qualities and y1 in qualities:
        return custom_pair(y0, y1, qualities, chosen)
    return YearPair(y0, y1, Quality.CAUTION, None)


# --- Estadísticas por par y candidatos --------------------------------------------------------


@memo(ttl=CACHE_TTL_S, maxsize=64)
@store.disk_cached("estadisticas_par")
def _pair_stats(settings: Settings, aoi_key: str, pair: YearPair) -> PairStats:
    analysis = get_analysis(settings, aoi_key)
    change = analysis.pair_change(pair)
    scale = (
        settings.variante_b2.stats_scale
        if settings.deteccion.variant_mode in ("B2", "B2Z")
        else settings.deteccion.stats_scale
    )
    with gee_slot():
        return stats.change_stats(change, analysis.aoi, scale, pair.label)


def pair_stats(
    settings: Settings, aoi_key: str, pair: YearPair, variant: str | None = None
) -> PairStats:
    return _pair_stats(pair_settings(settings, variant), aoi_key, pair)


def _polygons(analysis: Analysis, pair: YearPair, scale: int, min_area_m2: float, variant: str):
    var_arg = variant if variant in ("B2", "B2Z") else None
    change = analysis.pair_change(pair, variant=var_arg)
    extra_bands = analysis.pair_polygon_extras(pair, change) if variant in ("B2", "B2Z") else None
    return export.candidate_polygons(
        change,
        analysis.terrain,
        analysis.aoi,
        pair.label,
        scale,
        min_area_m2,
        confounders=analysis.pair_confounders(pair),
        variant=variant,
        extra_bands=extra_bands,
    )


@memo(ttl=CACHE_TTL_S, maxsize=64)
@store.disk_cached("poligonos")
def _candidate_features(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    scale: int,
    min_area_m2: float,
    limit: int,
    variant: str = "B",
) -> dict[str, Any]:
    analysis = get_analysis(settings, aoi_key)
    fc = _polygons(analysis, pair, scale, min_area_m2, variant)
    with gee_slot():
        return export.fetch_features(fc, limit)


def candidate_features(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    scale: int = 10,
    min_area_m2: float = 500.0,
    limit: int = 2000,
    variant: str = "B",
) -> dict[str, Any]:
    return _candidate_features(
        pair_settings(settings, variant), aoi_key, pair, scale, min_area_m2, limit, variant
    )


def enrich_candidate_collection(
    geojson: dict[str, Any], settings: Settings, pair: YearPair, variant: str
) -> dict[str, Any]:
    """Enriquece el FeatureCollection con IDs estables, probabilidad ML, zona y cobertura."""
    raw_features = list(geojson.get("features") or [])
    if not raw_features:
        return {"type": "FeatureCollection", "features": []}

    model_bundle = ml.load_probability_model()
    if model_bundle is not None:
        raw_features = ml.score_polygon_features(raw_features, model_bundle=model_bundle)

    enriched = []
    for idx, feat in enumerate(raw_features, start=1):
        props = dict(feat.get("properties") or {})
        props.setdefault("id", f"{pair.year_from}{pair.year_to}-{variant}-{idx:04d}")
        props.setdefault("variant", variant)
        props.setdefault("pair", pair.label)
        lat = props.get("lat")
        lon = props.get("lon")
        if lat is not None and lon is not None and "zona" not in props:
            zid, zname = point_zone(settings.zonificacion, float(lat), float(lon))
            props["zona"] = zid
            props["zona_nombre"] = zname
        lc = props.get("landcover")
        if lc is not None and "cobertura_nombre" not in props:
            props["cobertura_nombre"] = WORLDCOVER_NAMES.get(round(float(lc)), "sin dato")
        enriched.append({**feat, "properties": props})

    return {"type": "FeatureCollection", "features": enriched}


# --- Auditoría de escenas y estratos ----------------------------------------------------------


@memo(ttl=CACHE_TTL_S, maxsize=32)
@store.disk_cached("auditoria_escenas")
def _scene_audit(settings: Settings, aoi_key: str, start: str, end: str) -> list[dict[str, Any]]:
    analysis = get_analysis(settings, aoi_key)
    with gee_slot():
        return audit.scene_audit(analysis.aoi, start, end, settings.sentinel2)


def scene_audit(settings: Settings, aoi_key: str, start: str, end: str) -> list[dict[str, Any]]:
    return _scene_audit(only_sections(settings, "sentinel2"), aoi_key, start, end)


@memo(ttl=CACHE_TTL_S, maxsize=32)
@store.disk_cached("areas_estrato")
def _stratum_areas(settings: Settings, aoi_key: str, pair: YearPair) -> dict[Stratum, float]:
    analysis = get_analysis(settings, aoi_key)
    with gee_slot():
        return gee_validation.stratum_areas(
            analysis.pair_change(pair), analysis.aoi, settings.deteccion.stats_scale
        )


def stratum_areas(settings: Settings, aoi_key: str, pair: YearPair) -> dict[Stratum, float]:
    return _stratum_areas(pair_settings(settings), aoi_key, pair)


# --- Región (resumen <5 s, análisis 10 m con progreso, perfil topográfico) --------------------


def _hist_bins(hist_raw: Any, edges: list[float]) -> list[dict[str, Any]]:
    """Normaliza la salida de ``ee.Reducer.fixedHistogram`` a bins ``[{desde, hasta, conteo}]``."""
    if not isinstance(hist_raw, list):
        return [
            {"desde": edges[i], "hasta": edges[i + 1], "conteo": 0}
            for i in range(len(edges) - 1)
        ]
    out = []
    for i, entry in enumerate(hist_raw):
        if isinstance(entry, list | tuple) and len(entry) >= 2:
            lo = float(entry[0])
            step = (edges[-1] - edges[0]) / max(len(hist_raw), 1)
            out.append({"desde": round(lo, 1), "hasta": round(lo + step, 1), "conteo": round(float(entry[1]), 1)})
        elif i < len(edges) - 1:
            out.append({"desde": edges[i], "hasta": edges[i + 1], "conteo": 0})
    return out


def region_summary(
    settings: Settings, aoi_key: str, geometry: dict[str, Any], pair: YearPair
) -> dict[str, Any]:
    """Resumen de terreno y cobertura en un área seleccionada (< 5 s, reduceRegion a 30 m)."""
    area_m2 = geometry_area_m2(geometry)
    area_km2 = area_m2 / 1e6
    zonas = zone_intersections(settings.zonificacion, geometry)

    region_ee = ee.Geometry(geometry)
    analysis_b2 = get_analysis(pair_settings(settings, "B2"), aoi_key)
    change_b2 = analysis_b2.pair_change(pair, variant="B2")
    change_b = get_analysis(pair_settings(settings), aoi_key).pair_change(pair)
    lc = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    px_area = ee.Image.pixelArea()

    slope_hist = analysis_b2.terrain.slope.reduceRegion(
        ee.Reducer.fixedHistogram(0, 60, 12), region_ee, 30, maxPixels=1e9, tileScale=4
    ).get("slope")
    elev_hist = analysis_b2.terrain.elevation.reduceRegion(
        ee.Reducer.fixedHistogram(200, 4800, 12), region_ee, 30, maxPixels=1e9, tileScale=4
    ).get("elevation")
    lc_hist = lc.reduceRegion(
        ee.Reducer.frequencyHistogram(), region_ee, 30, maxPixels=1e9, tileScale=4
    ).get("Map")
    area_a = px_area.updateMask(change_b.mask_a).reduceRegion(
        ee.Reducer.sum(), region_ee, 30, maxPixels=1e9, tileScale=4
    ).get("area")
    area_b = px_area.updateMask(change_b.mask_b).reduceRegion(
        ee.Reducer.sum(), region_ee, 30, maxPixels=1e9, tileScale=4
    ).get("area")
    area_b2 = px_area.updateMask(change_b2.mask_b).reduceRegion(
        ee.Reducer.sum(), region_ee, 30, maxPixels=1e9, tileScale=4
    ).get("area")
    no_ev = px_area.updateMask(change_b2.no_evidence).reduceRegion(
        ee.Reducer.sum(), region_ee, 30, maxPixels=1e9, tileScale=4
    ).get("area")

    with gee_slot():
        raw = ee.Dictionary(
            {
                "slope_hist": slope_hist,
                "elev_hist": elev_hist,
                "lc_hist": lc_hist,
                "area_a": area_a,
                "area_b": area_b,
                "area_b2": area_b2,
                "no_ev": no_ev,
            }
        ).getInfo()

    lc_map = raw.get("lc_hist") or {}
    lc_total = sum(float(v) for v in lc_map.values()) or 1.0
    cobertura = sorted(
        [
            {
                "codigo": int(float(k)),
                "nombre": WORLDCOVER_NAMES.get(int(float(k)), f"Clase {k}"),
                "porcentaje": round(100.0 * float(v) / lc_total, 1),
            }
            for k, v in lc_map.items()
        ],
        key=lambda r: r["porcentaje"],
        reverse=True,
    )

    return {
        "par": f"{pair.year_from}-{pair.year_to}",
        "area_m2": round(area_m2, 1),
        "area_km2": round(area_km2, 3),
        "excede_limite_analisis": area_km2 > MAX_REGION_AREA_KM2,
        "zonas": zonas,
        "histograma_pendiente": _hist_bins(raw.get("slope_hist"), [i * 5.0 for i in range(13)]),
        "histograma_altitud": _hist_bins(raw.get("elev_hist"), [200 + i * 383.3 for i in range(13)]),
        "cobertura": cobertura,
        "area_candidata_ha": {
            "A": round(float(raw.get("area_a") or 0.0) / 1e4, 2),
            "B": round(float(raw.get("area_b") or 0.0) / 1e4, 2),
            "B2": round(float(raw.get("area_b2") or 0.0) / 1e4, 2),
            "sin_evidencia": round(float(raw.get("no_ev") or 0.0) / 1e4, 2),
        },
    }


def apply_scenario_overrides(settings: Settings, params: dict[str, Any] | None) -> Settings:
    """Aplica parámetros temporales del modo investigador sin modificar el método congelado."""
    if not params:
        return settings
    s = settings
    det_updates = {k: v for k, v in (params.get("deteccion") or {}).items() if hasattr(s.deteccion, k)}
    if det_updates:
        s = replace(s, deteccion=replace(s.deteccion, **det_updates))
    b2_updates = {k: v for k, v in (params.get("variante_b2") or {}).items() if hasattr(s.variante_b2, k)}
    if b2_updates:
        s = replace(s, variante_b2=replace(s.variante_b2, **b2_updates))
    s2_updates = {k: v for k, v in (params.get("sentinel2") or {}).items() if hasattr(s.sentinel2, k)}
    if s2_updates:
        s = replace(s, sentinel2=replace(s.sentinel2, **s2_updates))
    return s


def region_analysis(
    settings: Settings,
    aoi_key: str,
    geometry: dict[str, Any],
    pair: YearPair,
    variant: str = "B2",
    params_override: dict[str, Any] | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Detección a 10 m solo dentro de ``geometry`` (máx. 150 km²)."""
    area_km2 = geometry_area_m2(geometry) / 1e6
    if area_km2 > MAX_REGION_AREA_KM2:
        raise RegionTooLargeError(area_km2)

    def _step(p: float, msg: str) -> None:
        if cancel_check and cancel_check():
            raise RuntimeError("Trabajo cancelado por el usuario.")
        if progress_cb:
            progress_cb(p, msg)

    _step(0.1, "Validando geometría y preparando escenario…")
    scenario = apply_scenario_overrides(settings, params_override)
    analysis = get_analysis(pair_settings(scenario, variant), aoi_key)
    region_ee = ee.Geometry(geometry)

    _step(0.3, "Calculando cambio espectral y σ por pendiente en la región…")
    var_arg = variant if variant in ("B2", "B2Z") else None
    change = analysis.pair_change(pair, variant=var_arg)

    _step(0.55, "Calculando estadísticas de área a 10 m…")
    with gee_slot():
        st = stats.change_stats(change, region_ee, 10, pair.label)

    _step(0.75, "Vectorizando polígonos candidatos a 10 m…")
    extra = analysis.pair_polygon_extras(pair, change) if variant in ("B2", "B2Z") else None
    fc = export.candidate_polygons(
        change,
        analysis.terrain,
        region_ee,
        pair.label,
        scale=10,
        min_area_m2=float((params_override or {}).get("min_area_m2", 500.0)),
        confounders=analysis.pair_confounders(pair),
        variant=variant,
        extra_bands=extra,
    )
    with gee_slot():
        raw_fc = export.fetch_features(fc, 2000)

    _step(0.92, "Enriqueciendo polígonos con zonas y probabilidad ML…")
    geojson = enrich_candidate_collection(raw_fc, scenario, pair, variant)
    _step(1.0, "Análisis de región terminado.")

    return {
        "par": f"{pair.year_from}-{pair.year_to}",
        "variante": variant,
        "es_escenario_no_oficial": bool(params_override),
        "area_km2": round(area_km2, 3),
        "estadisticas": {
            "total_km2": round(st.total_km2, 4),
            "variante_a_km2": round(st.variant_a_km2, 4),
            "sin_evidencia_km2": round(st.no_evidence_km2, 4),
            "por_confianza_km2": {
                c.label: round(a, 4) for c, a in st.area_km2_by_confidence.items()
            },
        },
        "candidatos": geojson,
    }


def sample_line_points(line_geometry: dict[str, Any], n: int = 256) -> list[tuple[float, float, float]]:
    """Muestrea ``n`` puntos equidistantes ``(dist_m, lat, lon)`` sobre una LineString WGS84."""
    geom = shape(line_geometry)
    if not isinstance(geom, LineString) or len(geom.coords) < 2:
        raise ValueError("La geometría del perfil debe ser una LineString con al menos 2 vértices.")
    n = max(2, min(int(n), 512))
    coords = list(geom.coords)
    cum = [0.0]
    for i in range(1, len(coords)):
        _, _, d = _GEOD.inv(coords[i - 1][0], coords[i - 1][1], coords[i][0], coords[i][1])
        cum.append(cum[-1] + float(d))
    total_m = cum[-1]
    if total_m <= 0:
        return [(0.0, float(coords[0][1]), float(coords[0][0]))]

    pts: list[tuple[float, float, float]] = []
    for k in range(n):
        target = total_m * k / (n - 1)
        # Ubicar segmento
        seg = 0
        while seg < len(cum) - 2 and cum[seg + 1] < target:
            seg += 1
        seg_len = cum[seg + 1] - cum[seg]
        frac = 0.0 if seg_len <= 0 else (target - cum[seg]) / seg_len
        lon = coords[seg][0] + frac * (coords[seg + 1][0] - coords[seg][0])
        lat = coords[seg][1] + frac * (coords[seg + 1][1] - coords[seg][1])
        pts.append((round(target, 1), round(lat, 6), round(lon, 6)))
    return pts


def region_profile(
    settings: Settings, aoi_key: str, line_geometry: dict[str, Any], pair: YearPair, n: int = 128
) -> dict[str, Any]:
    """Perfil de altitud, pendiente, ΔNDVI y candidatos a lo largo de una línea."""
    pts = sample_line_points(line_geometry, n=min(n, 256))
    analysis = get_analysis(pair_settings(settings, "B2"), aoi_key)
    change = analysis.pair_change(pair, variant="B2")
    img = ee.Image.cat(
        analysis.terrain.elevation.rename("elevation"),
        analysis.terrain.slope.rename("slope"),
        change.d_ndvi.rename("dNDVI"),
        change.score.unmask(0).rename("score"),
    )
    feats = [
        ee.Feature(ee.Geometry.Point([lon, lat]), {"idx": i})
        for i, (_, lat, lon) in enumerate(pts)
    ]
    fc = ee.FeatureCollection(feats)
    with gee_slot():
        sampled = img.sampleRegions(collection=fc, scale=30, geometries=False).getInfo()

    by_idx: dict[int, dict[str, Any]] = {}
    for f in sampled.get("features", []):
        pr = f.get("properties") or {}
        if "idx" in pr:
            by_idx[int(pr["idx"])] = pr

    samples = []
    for i, (dist_m, lat, lon) in enumerate(pts):
        pr = by_idx.get(i, {})
        samples.append(
            {
                "distancia_m": dist_m,
                "lat": lat,
                "lon": lon,
                "altitud_m": None if pr.get("elevation") is None else round(float(pr["elevation"]), 1),
                "pendiente_deg": None if pr.get("slope") is None else round(float(pr["slope"]), 1),
                "dndvi": None if pr.get("dNDVI") is None else round(float(pr["dNDVI"]), 4),
                "confianza": int(pr.get("score") or 0),
            }
        )
    return {
        "par": f"{pair.year_from}-{pair.year_to}",
        "longitud_m": pts[-1][0] if pts else 0.0,
        "puntos": samples,
    }


# --- Áreas guardadas (data/areas/*.geojson) ---------------------------------------------------


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip().lower()).strip("_")
    return slug[:64] or f"area_{int(datetime.now(UTC).timestamp())}"


def list_saved_areas(areas_dir: Path = AREAS_DIR) -> list[dict[str, Any]]:
    if not areas_dir.exists():
        return []
    items = []
    for path in sorted(areas_dir.glob("*.geojson")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            props = data.get("properties") or {}
            geom = data.get("geometry") or data
            items.append(
                {
                    "id": path.stem,
                    "nombre": props.get("nombre") or path.stem,
                    "creado_utc": props.get("creado_utc"),
                    "area_km2": props.get("area_km2") or round(geometry_area_m2(geom) / 1e6, 3),
                    "geometria": geom,
                }
            )
        except Exception:
            continue
    return items


def save_area(
    nombre: str, geometry: dict[str, Any], areas_dir: Path = AREAS_DIR
) -> dict[str, Any]:
    areas_dir.mkdir(parents=True, exist_ok=True)
    area_id = _slugify(nombre)
    area_km2 = round(geometry_area_m2(geometry) / 1e6, 3)
    created = datetime.now(UTC).isoformat(timespec="seconds")
    feature = {
        "type": "Feature",
        "properties": {"id": area_id, "nombre": nombre.strip(), "creado_utc": created, "area_km2": area_km2},
        "geometry": geometry,
    }
    path = areas_dir / f"{area_id}.geojson"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(feature, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return {
        "id": area_id,
        "nombre": nombre.strip(),
        "creado_utc": created,
        "area_km2": area_km2,
        "geometria": geometry,
    }


def delete_area(area_id: str, areas_dir: Path = AREAS_DIR) -> bool:
    safe_id = _slugify(area_id)
    path = areas_dir / f"{safe_id}.geojson"
    if path.exists():
        path.unlink()
        return True
    return False
