"""Proxy de teselas con caché en disco, recorte por AOI (204 fuera) y precálculo por zoom."""

from __future__ import annotations

import logging
import math
import os
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from deslizamientos import store
from deslizamientos.config import Settings
from deslizamientos.domain.geometry import bounds as geo_bounds
from deslizamientos.servicios import capas, deteccion

log = logging.getLogger(__name__)

AOI_TILE_MARGIN_DEG = 0.05
TILE_CACHE_CONTROL = "public, max-age=604800, immutable"
TILE_USER_AGENT = "deslizamientos-cotacachi-proxy"


def tile_cache_root() -> Path:
    return Path(store.STORE_DIR) / "teselas"


def tile_bounds_wgs84(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """Devuelve ``(min_lon, min_lat, max_lon, max_lat)`` de la tesela XYZ Web Mercator."""
    n = 2**z
    min_lon = x / n * 360.0 - 180.0
    max_lon = (x + 1) / n * 360.0 - 180.0
    max_lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    min_lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / n))))
    return min_lon, min_lat, max_lon, max_lat


def tile_intersects_aoi(
    z: int, x: int, y: int, aoi_bounds: tuple[float, float, float, float], margin_deg: float = AOI_TILE_MARGIN_DEG
) -> bool:
    """True si la tesela XYZ interseca el rectángulo envolvente del AOI + margen."""
    w, s, e, n = aoi_bounds
    tw, ts, te, tn = tile_bounds_wgs84(z, x, y)
    return not (te < (w - margin_deg) or tw > (e + margin_deg) or tn < (s - margin_deg) or ts > (n + margin_deg))


def tiles_for_bounds(
    aoi_bounds: tuple[float, float, float, float], zoom: int, margin_deg: float = AOI_TILE_MARGIN_DEG
) -> list[tuple[int, int, int]]:
    """Lista de teselas ``(z, x, y)`` que cubren ``aoi_bounds + margin_deg`` en ``zoom``."""
    w, s, e, n = aoi_bounds
    w, s, e, n = w - margin_deg, s - margin_deg, e + margin_deg, n + margin_deg
    num = 2**zoom

    def _xy(lat: float, lon: float) -> tuple[int, int]:
        lat_r = math.radians(max(-85.0511, min(85.0511, lat)))
        tx = math.floor((lon + 180.0) / 360.0 * num)
        ty = math.floor((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * num)
        return max(0, min(num - 1, tx)), max(0, min(num - 1, ty))

    x0, y0 = _xy(n, w)
    x1, y1 = _xy(s, e)
    return [(zoom, tx, ty) for tx in range(x0, x1 + 1) for ty in range(y0, y1 + 1)]


def _download_tile(url_format: str, z: int, x: int, y: int, timeout: float = 20.0) -> bytes:
    url = url_format.format(z=z, x=x, y=y)
    req = urllib.request.Request(url, headers={"User-Agent": TILE_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_or_cached_tile(
    layer_id: str,
    z: int,
    x: int,
    y: int,
    aoi_bounds: tuple[float, float, float, float],
    *,
    cache_root: Path | None = None,
) -> bytes | None:
    """Devuelve bytes PNG de la tesela (desde caché o GEE), o ``None`` si cae fuera del AOI."""
    if not tile_intersects_aoi(z, x, y, aoi_bounds):
        return None

    root = cache_root or tile_cache_root()
    cache_path = root / layer_id / str(z) / str(x) / f"{y}.png"
    if not store.DISABLED and cache_path.exists():
        return cache_path.read_bytes()

    url_fmt = capas.REGISTRY.resolve_url(layer_id, force_refresh=False)
    if not url_fmt:
        raise KeyError(f"Capa {layer_id} no registrada en el catálogo.")

    try:
        data = _download_tile(url_fmt, z, x, y)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 404):
            # Token/mapId de Earth Engine caducado: renovar una vez
            refreshed = capas.REGISTRY.resolve_url(layer_id, force_refresh=True)
            if not refreshed:
                raise
            data = _download_tile(refreshed, z, x, y)
        else:
            raise

    if not store.DISABLED:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_path.with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, cache_path)
        except OSError as exc:
            log.warning("No se pudo guardar tesela en caché %s: %s", cache_path, exc)
    return data


def precompute_tiles(
    settings: Settings,
    aoi_geojson: dict,
    aoi_key: str,
    *,
    zoom_min: int = 9,
    zoom_max: int = 14,
    layer_keys: tuple[str, ...] = ("b2_raster", "sin_evidencia", "dndvi", "pendiente"),
    workers: int = 6,
) -> dict[str, int]:
    """Llena la caché de teselas de las capas principales de los pares para apertura instantánea."""
    aoi_bounds = geo_bounds(aoi_geojson)
    covs = deteccion.coverages(settings, aoi_key)
    _, series = deteccion.pairs_series(settings, covs)
    stats_out = {"descargadas": 0, "errores": 0, "pares": len(series)}

    for pair in series:
        catalog = capas.build_pair_catalog(settings, aoi_key, pair, series)
        target_layers = [c for c in catalog if c["clave"] in layer_keys and c["tipo"] == "raster"]
        for layer in target_layers:
            lid = layer["id"]
            todo = [
                (z, x, y)
                for z in range(zoom_min, zoom_max + 1)
                for (z, x, y) in tiles_for_bounds(aoi_bounds, z)
            ]

            def _fetch(coord: tuple[int, int, int], layer_id: str = lid) -> bool:
                try:
                    fetch_or_cached_tile(layer_id, coord[0], coord[1], coord[2], aoi_bounds)
                    return True
                except Exception:
                    return False

            with ThreadPoolExecutor(max_workers=workers) as pool:
                results = list(pool.map(_fetch, todo))
            ok = sum(1 for r in results if r)
            stats_out["descargadas"] += ok
            stats_out["errores"] += len(results) - ok
    return stats_out
