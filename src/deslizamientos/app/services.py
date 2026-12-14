"""Capa delgada de transición sobre ``deslizamientos.servicios`` para Streamlit.

Mientras dure la transición hacia la aplicación web (fase 9), Streamlit sigue funcionando
reutilizando exactamente la misma lógica y las mismas huellas de disco de ``servicios/``.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from deslizamientos.config import AoiConfig, PrecipitationConfig, Settings, ZoningConfig
from deslizamientos.domain.events import KnownEvent
from deslizamientos.domain.precipitation import (
    RainClimatology,
    RainEpisode,
    RainGrid,
    annual_summary,
    detect_episodes,
    pixel_mask_for_aoi,
    rain_at_many,
)
from deslizamientos.domain.precipitation import climatology as compute_rain_climatology
from deslizamientos.domain.quality import YearCoverage, YearPair
from deslizamientos.domain.results import PairStats
from deslizamientos.domain.validation import SampleDesign, Stratum, ValidationSample
from deslizamientos.gee.analysis import Analysis
from deslizamientos.gee.aoi import AoiSource
from deslizamientos.gee.export import StartedTask
from deslizamientos.servicios import (
    CACHE_TTL_S,
    TILE_TTL_S,
    capas,
    contexto,
    deteccion,
    eventos,
    exportacion,
    imagenes,
    lluvia,
    series,
    sngr,
    validacion,
    zonas,
)

# Re-exportaciones internas usadas por CLI, precálculo y pruebas durante la transición
_only = contexto.only_sections
_pair_settings = contexto.pair_settings
_rain_product_collection = lluvia._rain_product_collection
_rain_grid_year_disk = lluvia._rain_grid_year_disk


@st.cache_resource(show_spinner="Conectando con Google Earth Engine…")
def connect(project: str) -> str:
    return contexto.connect(project)


def register_aoi(aoi: AoiSource) -> str:
    return contexto.register_aoi(aoi)


def get_aoi(key: str) -> AoiSource:
    return contexto.get_aoi(key)


@st.cache_data(show_spinner="Cargando el área de interés…", ttl=CACHE_TTL_S)
def _default_aoi(aoi_cfg: AoiConfig, project: str, shapefile_mtime: float | None) -> AoiSource:
    return contexto._default_aoi(aoi_cfg, project, shapefile_mtime)


def default_aoi(aoi_cfg: AoiConfig, project: str) -> AoiSource:
    path = aoi_cfg.shapefile_path()
    stamp = path.stat().st_mtime if path.exists() else None
    aoi = _default_aoi(aoi_cfg, project, stamp)
    register_aoi(aoi)
    return aoi


@st.cache_resource(show_spinner=False, max_entries=32)
def _analysis(settings: Settings, aoi_key: str) -> Analysis:
    return contexto.get_analysis(settings, aoi_key)


@st.cache_data(show_spinner="Diagnosticando cobertura de datos válidos por año…", ttl=CACHE_TTL_S)
def _coverages(settings: Settings, aoi_key: str) -> list[YearCoverage]:
    return deteccion._coverages(settings, aoi_key)


def coverages(settings: Settings, aoi_key: str) -> list[YearCoverage]:
    return _coverages(_only(settings, "periodo", "sentinel2", "calidad"), aoi_key)


@st.cache_data(show_spinner="Publicando capas del año…", ttl=TILE_TTL_S)
def _year_layers(settings: Settings, aoi_key: str, year: int) -> list[capas.TileLayerSpec]:
    return capas._year_layers(settings, aoi_key, year)


def year_layers(settings: Settings, aoi_key: str, year: int) -> list[capas.TileLayerSpec]:
    return _year_layers(_only(settings, "sentinel2"), aoi_key, year)


@st.cache_data(show_spinner=False, ttl=CACHE_TTL_S)
def _pair_stats(settings: Settings, aoi_key: str, pair: YearPair) -> PairStats:
    return deteccion._pair_stats(settings, aoi_key, pair)


def pair_stats(settings: Settings, aoi_key: str, pair: YearPair) -> PairStats:
    return _pair_stats(_pair_settings(settings), aoi_key, pair)


@st.cache_data(show_spinner="Publicando capas del par…", ttl=TILE_TTL_S)
def _pair_layers(settings: Settings, aoi_key: str, pair: YearPair) -> list[capas.TileLayerSpec]:
    return capas._pair_layers(settings, aoi_key, pair)


def pair_layers(settings: Settings, aoi_key: str, pair: YearPair) -> list[capas.TileLayerSpec]:
    return _pair_layers(_pair_settings(settings), aoi_key, pair)


@st.cache_data(show_spinner="Publicando capas de la serie completa…", ttl=TILE_TTL_S)
def _series_layers(
    settings: Settings, aoi_key: str, pairs: tuple[YearPair, ...]
) -> list[capas.TileLayerSpec]:
    return capas._series_layers(settings, aoi_key, pairs)


def series_layers(
    settings: Settings, aoi_key: str, pairs: tuple[YearPair, ...]
) -> list[capas.TileLayerSpec]:
    return _series_layers(_pair_settings(settings), aoi_key, pairs)


@st.cache_data(show_spinner="Consultando la serie de NDVI en el punto…", ttl=CACHE_TTL_S)
def _point_series(settings: Settings, aoi_key: str, lat: float, lon: float) -> dict[str, Any]:
    return series._point_series(settings, aoi_key, lat, lon)


def point_series(settings: Settings, aoi_key: str, lat: float, lon: float) -> dict[str, Any]:
    return _point_series(
        _only(settings, "periodo", "sentinel2"), aoi_key, round(lat, 5), round(lon, 5)
    )


@st.cache_data(show_spinner="Vectorizando candidatos…", ttl=CACHE_TTL_S)
def _candidate_features(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    scale: int,
    min_area_m2: float,
    limit: int,
    variant: str = "B",
) -> dict[str, Any]:
    return deteccion._candidate_features(settings, aoi_key, pair, scale, min_area_m2, limit, variant)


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
) -> StartedTask:
    return exportacion.start_vector_export(
        settings, aoi_key, pair, scale, min_area_m2, folder, file_format
    )


def start_raster_export(
    settings: Settings, aoi_key: str, pair: YearPair, folder: str
) -> StartedTask:
    return exportacion.start_raster_export(settings, aoi_key, pair, folder)


@st.cache_data(show_spinner="Analizando el evento (Sentinel-2 y Sentinel-1)…", ttl=TILE_TTL_S)
def _event_analysis(settings: Settings, aoi_key: str, event: KnownEvent) -> dict[str, Any]:
    return eventos._event_analysis(settings, aoi_key, event)


def event_analysis(settings: Settings, aoi_key: str, event: KnownEvent) -> dict[str, Any]:
    return _event_analysis(_only(settings, *eventos._EVENT_SECTIONS), aoi_key, event)


@st.cache_data(show_spinner="Calculando cambio de retrodispersión Sentinel-1…", ttl=TILE_TTL_S)
def _sar_analysis(
    settings: Settings,
    aoi_key: str,
    pre: tuple[date, date],
    post: tuple[date, date],
    optical_pair: YearPair | None,
) -> dict[str, Any]:
    return eventos._sar_analysis(settings, aoi_key, pre, post, optical_pair)


def sar_analysis(
    settings: Settings,
    aoi_key: str,
    pre: tuple[date, date],
    post: tuple[date, date],
    optical_pair: YearPair | None,
) -> dict[str, Any]:
    return _sar_analysis(_only(settings, "sentinel1", *eventos._PAIR_SECTIONS), aoi_key, pre, post, optical_pair)


def tasks(limit: int = 10) -> list[dict[str, Any]]:
    return exportacion.tasks(limit)


@st.cache_data(show_spinner="Auditando escenas Sentinel-2…", ttl=CACHE_TTL_S)
def _scene_audit(settings: Settings, aoi_key: str, start: str, end: str) -> list[dict[str, Any]]:
    return deteccion._scene_audit(settings, aoi_key, start, end)


def scene_audit(settings: Settings, aoi_key: str, start: str, end: str) -> list[dict[str, Any]]:
    return _scene_audit(_only(settings, "sentinel2"), aoi_key, start, end)


@st.cache_data(show_spinner="Calculando el área de cada estrato…", ttl=CACHE_TTL_S)
def _stratum_areas(settings: Settings, aoi_key: str, pair: YearPair) -> dict[Stratum, float]:
    return deteccion._stratum_areas(settings, aoi_key, pair)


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
    return validacion.draw_sample(
        settings, aoi_key, pair, n_per_stratum, seed, block_km, test_fraction
    )


@st.cache_data(show_spinner=False, ttl=TILE_TTL_S)
def _thumbnails(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> tuple[str, str]:
    return imagenes._thumbnails(settings, aoi_key, pair, lat, lon)


def thumbnails(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> tuple[str, str]:
    return _thumbnails(_only(settings, "sentinel2"), aoi_key, pair, round(lat, 6), round(lon, 6))


def reference_iou(
    settings: Settings, aoi_key: str, pair: YearPair, reference_geojson: dict[str, Any]
) -> dict[str, Any]:
    return validacion.reference_iou(settings, aoi_key, pair, reference_geojson)


@st.cache_data(show_spinner="Buscando candidatos alrededor de cada evento SNGR…", ttl=CACHE_TTL_S)
def _sngr_event_hits(
    settings: Settings, aoi_key: str, pair: YearPair, events: tuple, buffer_m: float
) -> list[dict[str, Any]]:
    return sngr._sngr_event_hits(settings, aoi_key, pair, events, buffer_m)


def sngr_event_hits(
    settings: Settings, aoi_key: str, pair: YearPair, events: tuple, buffer_m: float
) -> list[dict[str, Any]]:
    return _sngr_event_hits(_pair_settings(settings), aoi_key, pair, events, buffer_m)


@st.cache_data(show_spinner="Calculando círculos de control al azar…", ttl=CACHE_TTL_S)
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
    return sngr._sngr_controls(settings, aoi_key, pair, events, nearby, n_azar, n_anillo, buffer_m)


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
    return _sngr_controls(
        _pair_settings(settings), aoi_key, pair, events, nearby, n_azar, n_anillo, buffer_m
    )


@st.cache_data(show_spinner=False, ttl=24 * 3600)
def wayback_releases() -> list:
    return imagenes.wayback_releases()


@st.cache_data(
    show_spinner="Buscando imágenes de alta resolución con fecha (Esri Wayback)…", ttl=7 * 24 * 3600
)
def wayback_captures(lat: float, lon: float, year_from: int, year_to: int) -> list:
    return imagenes.wayback_captures(lat, lon, year_from, year_to)


@st.cache_data(show_spinner=False, max_entries=512)
def wayback_snapshot(tile_url: str, lat: float, lon: float) -> bytes:
    return imagenes.wayback_snapshot(tile_url, lat, lon)


@st.cache_data(show_spinner=False, max_entries=512)
def _thumbnail_images(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> tuple[bytes, bytes]:
    return imagenes._thumbnail_images(settings, aoi_key, pair, lat, lon)


def thumbnail_images(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> tuple[bytes, bytes]:
    return _thumbnail_images(
        _only(settings, "sentinel2"), aoi_key, pair, round(lat, 6), round(lon, 6)
    )


def rain_grid(
    cfg: PrecipitationConfig,
    aoi_key: str,
    product: str | None = None,
    start_year: int | None = None,
    end_year: int | None = None,
) -> RainGrid:
    return lluvia.rain_grid(cfg, aoi_key, product, start_year, end_year)


_UNPATCHED_RAIN_GRID = rain_grid


def rain_climatology(
    cfg: PrecipitationConfig, aoi_key: str, product: str | None = None
) -> RainClimatology:
    if rain_grid is not _UNPATCHED_RAIN_GRID:
        prod = product or cfg.producto_principal
        grid = rain_grid(cfg, aoi_key, prod, cfg.base_inicio, cfg.base_fin)
        return compute_rain_climatology(grid, (cfg.base_inicio, cfg.base_fin), cfg.ventanas_dias)
    return lluvia.rain_climatology(cfg, aoi_key, product)


def rain_episodes(
    cfg: PrecipitationConfig,
    aoi_key: str,
    product: str | None = None,
    start_year: int = 2017,
    end_year: int | None = None,
) -> list[RainEpisode]:
    if rain_grid is not _UNPATCHED_RAIN_GRID:
        prod = product or cfg.producto_principal
        grid = rain_grid(cfg, aoi_key, prod, start_year, end_year)
        clim = rain_climatology(cfg, aoi_key, prod)
        aoi_mask = pixel_mask_for_aoi(grid, get_aoi(aoi_key).geojson)
        min_px = cfg.min_pixeles_episodio if prod == cfg.producto_principal else 1
        return detect_episodes(
            grid,
            clim,
            cfg.ventana_episodio_dias,
            cfg.percentil_episodio,
            min_px,
            cfg.separacion_episodios_dias,
            aoi_mask=aoi_mask,
        )
    return lluvia.rain_episodes(cfg, aoi_key, product, start_year, end_year)


def rain_at_events(
    cfg: PrecipitationConfig,
    aoi_key: str,
    records: tuple,
    *,
    tolerance_days: int | None = None,
    include_control: bool = True,
) -> list[dict[str, Any]]:
    if rain_grid is not _UNPATCHED_RAIN_GRID:
        if not records:
            return []
        tol = cfg.tolerancia_evento_dias if tolerance_days is None else int(tolerance_days)
        years = [r.date.year for r in records]
        y0 = max(cfg.base_inicio, min(years) - 1)
        y1 = max(years)
        pts = [(r.id, r.lat, r.lon, r.date) for r in records]
        products = [cfg.producto_principal]
        if include_control and cfg.producto_control:
            products.append(cfg.producto_control)
        rows = [
            {
                "sngr_id": r.id,
                "fecha": r.date.isoformat(),
                "tipo": r.type,
                "parroquia": r.parish,
                "lat": r.lat,
                "lon": r.lon,
            }
            for r in records
        ]
        for idx_p, prod in enumerate(products):
            grid = rain_grid(cfg, aoi_key, prod, y0, y1)
            clim = rain_climatology(cfg, aoi_key, prod)
            res = rain_at_many(grid, clim, pts, cfg.ventanas_dias, tolerance_days=tol)
            for row, pr in zip(rows, res, strict=True):
                if idx_p == 0:
                    row["used_date"] = pr.used_date.isoformat()
                else:
                    row[f"{prod}_used_date"] = pr.used_date.isoformat()
                for w in cfg.ventanas_dias:
                    v = pr.acc_mm[w]
                    pct = pr.percentile[w]
                    row[f"{prod}_{w}d_mm"] = None if v != v else round(v, 2)
                    row[f"{prod}_{w}d_pct"] = None if pct != pct else round(pct, 1)
        return rows
    return lluvia.rain_at_events(
        cfg, aoi_key, records, tolerance_days=tolerance_days, include_control=include_control
    )


def rain_annual(
    cfg: PrecipitationConfig,
    aoi_key: str,
    years: tuple[int, ...],
    product: str | None = None,
):
    if rain_grid is not _UNPATCHED_RAIN_GRID:
        prod = product or cfg.producto_principal
        grid = rain_grid(cfg, aoi_key, prod, min(years), max(years))
        clim = rain_climatology(cfg, aoi_key, prod)
        aoi_mask = pixel_mask_for_aoi(grid, get_aoi(aoi_key).geojson)
        return annual_summary(grid, clim, aoi_mask, years, window=cfg.ventana_episodio_dias)
    return lluvia.rain_annual(cfg, aoi_key, years, product)


def rain_cache_ready(cfg: PrecipitationConfig, aoi_key: str, years: tuple[int, ...]) -> bool:
    return lluvia.rain_cache_ready(cfg, aoi_key, years)


def zone_geojson(cfg: ZoningConfig) -> dict[str, Any] | None:
    return zonas.zone_geojson(cfg)


def zone_summary(cfg: ZoningConfig) -> list[dict[str, Any]]:
    return zonas.zone_summary(cfg)


zone_summary_rows = zone_summary


def zone_ranking_rows(folder: Path | None = None) -> pd.DataFrame | None:
    return zonas.zone_ranking_rows(folder)


def coherence_rows(folder: Path | None = None) -> pd.DataFrame | None:
    return zonas.coherence_rows(folder)


def pair_zone_sigmas_table(settings: Settings, aoi_key: str, pair: YearPair) -> list[dict[str, Any]]:
    return zonas.pair_zone_sigmas_table(settings, aoi_key, pair)
