"""Imágenes de alta resolución (Esri Wayback) y miniaturas Sentinel-2."""

from __future__ import annotations

import io
from typing import Any

from PIL import Image

from deslizamientos import store
from deslizamientos.config import Settings
from deslizamientos.domain.quality import YearPair
from deslizamientos.gee import validation as gee_validation

from . import TILE_TTL_S, gee_slot, memo
from .contexto import get_analysis, only_sections


@memo(ttl=24 * 3600, maxsize=4)
def wayback_releases() -> list[Any]:
    from deslizamientos.imagery import wayback

    return wayback.fetch_releases()


@memo(ttl=7 * 24 * 3600, maxsize=512)
@store.disk_cached("wayback")
def wayback_captures(lat: float, lon: float, year_from: int, year_to: int) -> list[Any]:
    """Capturas distintas en el punto (fecha real de la imagen, resolución, proveedor)."""
    from deslizamientos.imagery import wayback

    return wayback.captures_at(lat, lon, year_from, year_to, wayback_releases())


@memo(ttl=7 * 24 * 3600, maxsize=512)
@store.disk_cached("wayback_imagen")
def wayback_snapshot(tile_url: str, lat: float, lon: float) -> bytes:
    """Imagen fija (PNG) de 600 m alrededor del punto con una versión de Wayback."""
    from deslizamientos.imagery import wayback

    return wayback.snapshot(tile_url, lat, lon)


def wayback_snapshot_jpeg(tile_url: str, lat: float, lon: float, quality: int = 86) -> bytes:
    """Convierte el recorte PNG cacheado en JPEG compacto para entrega HTTP rápida."""
    png_bytes = wayback_snapshot(tile_url, round(lat, 6), round(lon, 6))
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


@memo(ttl=TILE_TTL_S, maxsize=512)
def _thumbnails(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> tuple[str, str]:
    analysis = get_analysis(settings, aoi_key)
    with gee_slot():
        return (
            gee_validation.rgb_thumbnail_url(analysis.annual(pair.year_from), lat, lon),
            gee_validation.rgb_thumbnail_url(analysis.annual(pair.year_to), lat, lon),
        )


def thumbnails(
    settings: Settings, aoi_key: str, pair: YearPair, lat: float, lon: float
) -> tuple[str, str]:
    return _thumbnails(only_sections(settings, "sentinel2"), aoi_key, pair, round(lat, 6), round(lon, 6))


@memo(ttl=7 * 24 * 3600, maxsize=512)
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
    """Miniaturas Sentinel-2 antes/después como PNG (guardadas en disco)."""
    return _thumbnail_images(
        only_sections(settings, "sentinel2"), aoi_key, pair, round(lat, 6), round(lon, 6)
    )
