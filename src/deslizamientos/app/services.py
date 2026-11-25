"""Servicios de la app: llamadas a Earth Engine envueltas en caché de Streamlit.

Reglas:

- Toda función cacheada recibe solo argumentos inmutables y serializables (dataclasses
  congeladas, tuplas, strings) y devuelve datos de Python, nunca objetos ``ee``.
- Cada servicio "proyecta" la configuración a las secciones de las que depende realmente,
  para que cambiar, p. ej., un umbral de Sentinel-1 no invalide el diagnóstico de cobertura.
- El AOI se identifica por ``AoiSource.key`` (hash de contenido) para no rehashear la
  geometría completa en cada consulta.
"""

from __future__ import annotations

from dataclasses import fields, replace
from datetime import date
from typing import Any

import ee
import streamlit as st

from deslizamientos import store
from deslizamientos.config import AoiConfig, Settings
from deslizamientos.domain.events import KnownEvent, event_windows
from deslizamientos.domain.quality import YearCoverage, YearPair
from deslizamientos.domain.results import PairStats
from deslizamientos.domain.validation import SampleDesign, Stratum, ValidationSample
from deslizamientos.gee import audit, export, session, stats
from deslizamientos.gee import validation as gee_validation
from deslizamientos.gee.analysis import Analysis
from deslizamientos.gee.aoi import AoiSource, resolve_aoi
from deslizamientos.gee.detection import first_detection_year, recurrence

from . import maps

CACHE_TTL_S = 6 * 3600
TILE_TTL_S = 2 * 3600  # los map IDs de Earth Engine caducan; se regeneran periódicamente

_AOIS: dict[str, AoiSource] = {}


def _only(settings: Settings, *sections: str) -> Settings:
    """Copia de ``settings`` donde solo se conservan las secciones indicadas (+ ``gee``)."""
    keep = {"gee", *sections}
    return Settings(
        **{f.name: getattr(settings, f.name) for f in fields(Settings) if f.name in keep}
    )


# --- Conexión y AOI ------------------------------------------------------------------------


@st.cache_resource(show_spinner="Conectando con Google Earth Engine…")
def connect(project: str) -> str:
    session.initialize(project)
    return project


def register_aoi(aoi: AoiSource) -> str:
    _AOIS[aoi.key] = aoi
    return aoi.key


def get_aoi(key: str) -> AoiSource:
    return _AOIS[key]


def default_aoi(aoi_cfg: AoiConfig, project: str) -> AoiSource:
    """AOI del cantón; la fecha del shapefile entra en la clave (si se agrega o cambia, se recarga)."""
    path = aoi_cfg.shapefile_path()
    stamp = path.stat().st_mtime if path.exists() else None
    return _default_aoi(aoi_cfg, project, stamp)


@st.cache_data(show_spinner="Cargando el área de interés…", ttl=CACHE_TTL_S)
@store.disk_cached("aoi")
def _default_aoi(aoi_cfg: AoiConfig, project: str, shapefile_mtime: float | None) -> AoiSource:
    del project, shapefile_mtime  # solo forman parte de la clave de caché
    return resolve_aoi(aoi_cfg)


@st.cache_resource(show_spinner=False, max_entries=32)
def _analysis(settings: Settings, aoi_key: str) -> Analysis:
    return Analysis(settings, get_aoi(aoi_key))


# --- Cobertura ------------------------------------------------------------------------------


@st.cache_data(show_spinner="Diagnosticando cobertura de datos válidos por año…", ttl=CACHE_TTL_S)
@store.disk_cached("cobertura")
def _coverages(settings: Settings, aoi_key: str) -> list[YearCoverage]:
    return stats.year_coverages(_analysis(settings, aoi_key), settings.periodo.years)


def coverages(settings: Settings, aoi_key: str) -> list[YearCoverage]:
    return _coverages(_only(settings, "periodo", "sentinel2", "calidad"), aoi_key)


@st.cache_data(show_spinner="Publicando capas del año…", ttl=TILE_TTL_S)
def _year_layers(settings: Settings, aoi_key: str, year: int) -> list[maps.TileLayerSpec]:
    comp = _analysis(settings, aoi_key).annual(year)
    return [
        maps.ee_layer(comp, maps.VIS_RGB, f"RGB {year}"),
        maps.ee_layer(comp, maps.VIS_NOBS, f"Observaciones limpias {year}", opacity=0.75),
    ]


def year_layers(settings: Settings, aoi_key: str, year: int) -> list[maps.TileLayerSpec]:
    return _year_layers(_only(settings, "sentinel2"), aoi_key, year)


# --- Pares de años --------------------------------------------------------------------------

_PAIR_SECTIONS = ("sentinel2", "calidad", "deteccion")


def _pair_settings(settings: Settings, variant_override: str | None = None) -> Settings:
    if variant_override == "B2" and settings.deteccion.variant_mode != "B2":
        settings = replace(settings, deteccion=replace(settings.deteccion, variant_mode="B2"))
    if settings.deteccion.variant_mode == "B2":
        return _only(settings, *_PAIR_SECTIONS, "variante_b2")
    return _only(settings, *_PAIR_SECTIONS)


@st.cache_data(show_spinner=False, ttl=CACHE_TTL_S)
@store.disk_cached("estadisticas_par")
def _pair_stats(settings: Settings, aoi_key: str, pair: YearPair) -> PairStats:
    analysis = _analysis(settings, aoi_key)
    change = analysis.pair_change(pair)
    scale = (
        settings.variante_b2.stats_scale
        if settings.deteccion.variant_mode == "B2"
        else settings.deteccion.stats_scale
    )
    return stats.change_stats(change, analysis.aoi, scale, pair.label)


def pair_stats(settings: Settings, aoi_key: str, pair: YearPair) -> PairStats:
    return _pair_stats(_pair_settings(settings), aoi_key, pair)


@st.cache_data(show_spinner="Publicando capas del par…", ttl=TILE_TTL_S)
def _pair_layers(settings: Settings, aoi_key: str, pair: YearPair) -> list[maps.TileLayerSpec]:
    analysis = _analysis(settings, aoi_key)
    change = analysis.pair_change(pair)
    terrain = analysis.terrain
    y0, y1 = pair.year_from, pair.year_to
    label_b = (
        f"Variante B2 (candidatos v2) {pair.label}"
        if settings.deteccion.variant_mode == "B2"
        else f"Variante B (candidatos) {pair.label}"
    )
    return [
        maps.ee_layer(terrain.hillshade, maps.VIS_HILLSHADE, "Sombreado (DEM)", shown=False),
        maps.ee_layer(terrain.slope, maps.VIS_SLOPE, "Pendiente (°)", shown=False, opacity=0.7),
        maps.ee_layer(analysis.annual(y0), maps.VIS_RGB, f"RGB {y0}", shown=False),
        maps.ee_layer(analysis.annual(y1), maps.VIS_RGB, f"RGB {y1}", shown=False),
        maps.ee_layer(
            change.d_ndvi, maps.VIS_DNDVI, f"ΔNDVI {pair.label}", shown=False, opacity=0.8
        ),
        maps.ee_layer(
            change.no_evidence, maps.VIS_NO_EVIDENCE, f"Sin evidencia {pair.label}", opacity=0.5
        ),
        maps.ee_layer(
            change.mask_a.selfMask(),
            maps.VIS_VARIANT_A,
            f"Variante A (solo cambio espectral) {pair.label}",
            shown=False,
            opacity=0.8,
        ),
        maps.ee_layer(
            analysis.pair_burned(pair).selfMask(),
            maps.VIS_BURNED,
            "Quemas MODIS en el periodo",
            shown=False,
            opacity=0.6,
        ),
        maps.ee_layer(change.score, maps.VIS_SCORE, label_b),
    ]


def pair_layers(settings: Settings, aoi_key: str, pair: YearPair) -> list[maps.TileLayerSpec]:
    return _pair_layers(_pair_settings(settings), aoi_key, pair)


@st.cache_data(show_spinner="Publicando capas de la serie completa…", ttl=TILE_TTL_S)
def _series_layers(
    settings: Settings, aoi_key: str, pairs: tuple[YearPair, ...]
) -> list[maps.TileLayerSpec]:
    if not pairs:
        return []
    analysis = _analysis(settings, aoi_key)
    scores = {p.year_to: analysis.pair_change(p).score for p in pairs}
    years = [p.year_to for p in pairs]
    return [
        maps.ee_layer(
            first_detection_year(scores),
            maps.vis_first_year(min(years), max(years)),
            "Año de primera detección",
            shown=False,
        ),
        maps.ee_layer(
            recurrence(list(scores.values())),
            maps.VIS_RECURRENCE,
            "Recurrencia (n.º de pares)",
            shown=False,
        ),
    ]


def series_layers(
    settings: Settings, aoi_key: str, pairs: tuple[YearPair, ...]
) -> list[maps.TileLayerSpec]:
    return _series_layers(_pair_settings(settings), aoi_key, pairs)


@st.cache_data(show_spinner="Consultando la serie de NDVI en el punto…", ttl=CACHE_TTL_S)
def _point_series(settings: Settings, aoi_key: str, lat: float, lon: float) -> dict[str, Any]:
    return stats.point_ndvi_series(_analysis(settings, aoi_key), lat, lon, settings.periodo.years)


def point_series(settings: Settings, aoi_key: str, lat: float, lon: float) -> dict[str, Any]:
    return _point_series(
        _only(settings, "periodo", "sentinel2"), aoi_key, round(lat, 5), round(lon, 5)
    )


# --- Inventario -----------------------------------------------------------------------------


@st.cache_data(show_spinner="Vectorizando candidatos…", ttl=CACHE_TTL_S)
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
    analysis = _analysis(settings, aoi_key)
    fc = _polygons(analysis, pair, scale, min_area_m2, variant)
    return export.fetch_features(fc, limit)


def _polygons(analysis: Analysis, pair: YearPair, scale: int, min_area_m2: float, variant: str):
    change = analysis.pair_change(pair, variant="B2" if variant == "B2" else None)
    extra_bands = analysis.pair_polygon_extras(pair, change) if variant == "B2" else None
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


def candidate_features(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    scale: int,
    min_area_m2: float,
    limit: int,
    variant: str = "B",
) -> dict[str, Any]:
    return _candidate_features(
        _pair_settings(settings, variant), aoi_key, pair, scale, min_area_m2, limit, variant
    )


def start_vector_export(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    scale: int,
    min_area_m2: float,
    folder: str,
    file_format: str,
) -> export.StartedTask:
    variant = "B2" if settings.deteccion.variant_mode == "B2" else "B"
    analysis = _analysis(_pair_settings(settings), aoi_key)
    fc = _polygons(analysis, pair, scale, min_area_m2, variant)
    return export.export_vectors_to_drive(
        fc, f"deslizamientos_candidatos_{variant}_{pair.year_from}_{pair.year_to}", folder, file_format
    )


def start_raster_export(
    settings: Settings, aoi_key: str, pair: YearPair, folder: str
) -> export.StartedTask:
    analysis = _analysis(_pair_settings(settings), aoi_key)
    change = analysis.pair_change(pair)
    image = ee.Image.cat(change.score.unmask(0), change.mask_a.unmask(0), change.d_ndvi).toFloat()
    return export.export_raster_to_drive(
        image, analysis.aoi, f"deslizamientos_confianza_{pair.year_from}_{pair.year_to}", folder
    )


# --- Eventos conocidos -------------------------------------------------------------------------

_EVENT_SECTIONS = ("sentinel2", "deteccion", "sentinel1", "eventos")


@st.cache_data(show_spinner="Analizando el evento (Sentinel-2 y Sentinel-1)…", ttl=TILE_TTL_S)
def _event_analysis(settings: Settings, aoi_key: str, event: KnownEvent) -> dict[str, Any]:
    analysis = _analysis(settings, aoi_key)
    windows = event_windows(event, settings.eventos)
    region = analysis.event_region(event)
    pre, post = analysis.event_composites(event, windows)
    change = analysis.event_change(event, windows)
    sar = analysis.event_sar_change(event, windows)
    n_pre, n_post = stats.sar_scene_counts(sar.n_pre, sar.n_post)

    layers = [
        maps.ee_layer(pre, maps.VIS_RGB, "RGB pre-evento", shown=False),
        maps.ee_layer(post, maps.VIS_RGB, "RGB post-evento", shown=False),
        maps.ee_layer(
            change.d_ndvi.clip(region), maps.VIS_DNDVI, "ΔNDVI pre/post", shown=False, opacity=0.8
        ),
        maps.ee_layer(
            change.no_evidence.clip(region),
            maps.VIS_NO_EVIDENCE,
            "Sin evidencia óptica",
            opacity=0.5,
        ),
        maps.ee_layer(change.score.clip(region), maps.VIS_SCORE, "Candidatos ópticos"),
    ]
    if n_pre and n_post:
        layers += [
            maps.ee_layer(sar.d_vh, maps.VIS_DVH, "ΔVH Sentinel-1 (dB)", shown=False, opacity=0.8),
            maps.ee_layer(sar.candidates, maps.VIS_SAR_CANDIDATE, "Candidatos radar (|ΔVH|)"),
        ]
    return {
        "windows": windows,
        "optical": stats.change_stats(change, region, 10, event.name),
        "pre": stats.composite_summary(pre, region),
        "post": stats.composite_summary(post, region),
        "sar_counts": (n_pre, n_post),
        "layers": layers,
    }


def event_analysis(settings: Settings, aoi_key: str, event: KnownEvent) -> dict[str, Any]:
    return _event_analysis(_only(settings, *_EVENT_SECTIONS), aoi_key, event)


# --- Sentinel-1 sobre el AOI -------------------------------------------------------------------


@st.cache_data(show_spinner="Calculando cambio de retrodispersión Sentinel-1…", ttl=TILE_TTL_S)
def _sar_analysis(
    settings: Settings,
    aoi_key: str,
    pre: tuple[date, date],
    post: tuple[date, date],
    optical_pair: YearPair | None,
) -> dict[str, Any]:
    analysis = _analysis(settings, aoi_key)
    sar = analysis.sar_change(pre, post)
    n_pre, n_post = stats.sar_scene_counts(sar.n_pre, sar.n_post)
    if not (n_pre and n_post):
        return {"sar_counts": (n_pre, n_post), "layers": []}

    layers = [maps.ee_layer(sar.d_vh, maps.VIS_DVH, "ΔVH (dB)", opacity=0.8)]
    if optical_pair is not None:
        gaps = analysis.pair_change(optical_pair).no_evidence
        layers.append(
            maps.ee_layer(
                gaps,
                maps.VIS_NO_EVIDENCE,
                f"Sin evidencia óptica {optical_pair.label}",
                opacity=0.4,
            )
        )
        layers.append(
            maps.ee_layer(
                sar.candidates.updateMask(gaps),
                maps.VIS_SAR_CANDIDATE,
                "Candidatos radar en huecos ópticos",
            )
        )
    layers.append(
        maps.ee_layer(
            sar.candidates,
            maps.VIS_SAR_CANDIDATE,
            "Candidatos radar (todos)",
            shown=optical_pair is None,
        )
    )
    return {"sar_counts": (n_pre, n_post), "layers": layers}


def sar_analysis(
    settings: Settings,
    aoi_key: str,
    pre: tuple[date, date],
    post: tuple[date, date],
    optical_pair: YearPair | None,
) -> dict[str, Any]:
    sections = ("sentinel1", *_PAIR_SECTIONS)
    return _sar_analysis(_only(settings, *sections), aoi_key, pre, post, optical_pair)


def tasks(limit: int = 10) -> list[dict[str, Any]]:
    return export.recent_tasks(limit)


# --- Auditoría de imágenes --------------------------------------------------------------------


@st.cache_data(show_spinner="Auditando escenas Sentinel-2…", ttl=CACHE_TTL_S)
@store.disk_cached("auditoria_escenas")
def _scene_audit(settings: Settings, aoi_key: str, start: str, end: str) -> list[dict[str, Any]]:
    analysis = _analysis(settings, aoi_key)
    return audit.scene_audit(analysis.aoi, start, end, settings.sentinel2)


def scene_audit(settings: Settings, aoi_key: str, start: str, end: str) -> list[dict[str, Any]]:
    return _scene_audit(_only(settings, "sentinel2"), aoi_key, start, end)


# --- Validación -------------------------------------------------------------------------------


@st.cache_data(show_spinner="Calculando el área de cada estrato…", ttl=CACHE_TTL_S)
@store.disk_cached("areas_estrato")
def _stratum_areas(settings: Settings, aoi_key: str, pair: YearPair) -> dict[Stratum, float]:
    analysis = _analysis(settings, aoi_key)
    return gee_validation.stratum_areas(
        analysis.pair_change(pair), analysis.aoi, settings.deteccion.stats_scale
    )


def stratum_areas(settings: Settings, aoi_key: str, pair: YearPair) -> dict[Stratum, float]:
    return _stratum_areas(_pair_settings(settings), aoi_key, pair)


def draw_sample(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    n_per_stratum: dict[Stratum, int],
    seed: int,
    block_km: float,
    test_fraction: float,
) -> tuple[list[ValidationSample], SampleDesign]:
    """Muestra estratificada nueva (no se cachea: cada sorteo es una decisión explícita)."""
    settings = _pair_settings(settings)
    analysis = _analysis(settings, aoi_key)
    samples = gee_validation.stratified_sample(
        analysis.pair_change(pair),
        analysis.terrain,
        analysis.pair_confounders(pair),
        analysis.aoi,
        n_per_stratum,
        pair.label,
        seed=seed,
        block_km=block_km,
        test_fraction=test_fraction,
    )
    design = SampleDesign(
        pair_label=pair.label,
        stratum_area_km2=stratum_areas(settings, aoi_key, pair),
        n_requested=n_per_stratum,
        seed=seed,
        block_km=block_km,
        test_fraction=test_fraction,
    )
    return samples, design


@st.cache_data(show_spinner=False, ttl=TILE_TTL_S)
def _thumbnails(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> tuple[str, str]:
    analysis = _analysis(settings, aoi_key)
    return (
        gee_validation.rgb_thumbnail_url(analysis.annual(pair.year_from), lat, lon),
        gee_validation.rgb_thumbnail_url(analysis.annual(pair.year_to), lat, lon),
    )


def thumbnails(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> tuple[str, str]:
    return _thumbnails(_only(settings, "sentinel2"), aoi_key, pair, round(lat, 6), round(lon, 6))


def reference_iou(
    settings: Settings, aoi_key: str, pair: YearPair, reference_geojson: dict[str, Any]
) -> dict[str, Any]:
    analysis = _analysis(_pair_settings(settings), aoi_key)
    return gee_validation.reference_iou(analysis.pair_change(pair), reference_geojson)


# --- Referencia SNGR --------------------------------------------------------------------------


@st.cache_data(show_spinner="Buscando candidatos alrededor de cada evento SNGR…", ttl=CACHE_TTL_S)
@store.disk_cached("sngr_eventos")
def _sngr_event_hits(
    settings: Settings, aoi_key: str, pair: YearPair, events: tuple, buffer_m: float
) -> list[dict[str, Any]]:
    analysis = _analysis(settings, aoi_key)
    return gee_validation.event_hits(analysis.pair_change(pair), list(events), buffer_m)


def sngr_event_hits(
    settings: Settings, aoi_key: str, pair: YearPair, events: tuple, buffer_m: float
) -> list[dict[str, Any]]:
    """Detección de A/B alrededor de cada evento SNGR del par (``events``: SngrRecord)."""
    return _sngr_event_hits(_pair_settings(settings), aoi_key, pair, events, buffer_m)


@st.cache_data(show_spinner="Calculando círculos de control al azar…", ttl=CACHE_TTL_S)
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
    from deslizamientos.domain import sngr

    analysis = _analysis(settings, aoi_key)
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
) -> dict[str, list[dict[str, Any]]]:
    """Círculos de control (azar en el cantón y anillo 1–3 km) para la línea base SNGR."""
    return _sngr_controls(
        _pair_settings(settings), aoi_key, pair, events, nearby, n_azar, n_anillo, buffer_m
    )


# --- Imágenes de alta resolución (Esri Wayback) -----------------------------------------------


@st.cache_data(show_spinner=False, ttl=24 * 3600)
def wayback_releases() -> list:
    from deslizamientos.imagery import wayback

    return wayback.fetch_releases()


@st.cache_data(
    show_spinner="Buscando imágenes de alta resolución con fecha (Esri Wayback)…", ttl=7 * 24 * 3600
)
@store.disk_cached("wayback")
def wayback_captures(lat: float, lon: float, year_from: int, year_to: int) -> list:
    """Capturas distintas en el punto (fecha real de la imagen, resolución, proveedor)."""
    from deslizamientos.imagery import wayback

    return wayback.captures_at(lat, lon, year_from, year_to, wayback_releases())


@st.cache_data(show_spinner=False, max_entries=512)
@store.disk_cached("wayback_imagen")
def wayback_snapshot(tile_url: str, lat: float, lon: float) -> bytes:
    """Imagen fija (PNG) de 600 m alrededor del punto con una versión de Wayback."""
    from deslizamientos.imagery import wayback

    return wayback.snapshot(tile_url, lat, lon)


@st.cache_data(show_spinner=False, max_entries=512)
@store.disk_cached("miniatura_s2")
def _thumbnail_images(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> tuple[bytes, bytes]:
    from deslizamientos.imagery.wayback import _get_bytes

    pre_url, post_url = _thumbnails(settings, aoi_key, pair, lat, lon)
    return _get_bytes(pre_url), _get_bytes(post_url)


def thumbnail_images(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> tuple[bytes, bytes]:
    """Miniaturas Sentinel-2 antes/después como PNG (guardadas en disco, carga instantánea)."""
    return _thumbnail_images(
        _only(settings, "sentinel2"), aoi_key, pair, round(lat, 6), round(lon, 6)
    )
