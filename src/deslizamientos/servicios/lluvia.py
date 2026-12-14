"""Servicios de precipitación satelital (CHIRPS / IMERG / ERA5) sin Streamlit."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

from deslizamientos import store
from deslizamientos.config import PrecipitationConfig
from deslizamientos.domain.precipitation import (
    RainClimatology,
    RainEpisode,
    RainGrid,
    annual_summary,
    detect_episodes,
    monthly_climatology_table,
    pixel_mask_for_aoi,
    product_agreement,
    rain_at_many,
)
from deslizamientos.domain.precipitation import climatology as compute_rain_climatology

from . import CACHE_TTL_S, gee_slot, memo
from .contexto import get_aoi


def _rain_product_collection(product: str) -> str:
    from deslizamientos.gee.precipitation import PRODUCTS

    return PRODUCTS[product].collection


@store.disk_cached("lluvia_grilla")
def _rain_grid_year_disk(
    product: str, collection_id: str, aoi_key: str, margin_km: float, year: int
) -> RainGrid:
    del collection_id
    from deslizamientos.gee import precipitation as gee_precip

    region = gee_precip.grid_region(get_aoi(aoi_key).geojson, margin_km)
    with gee_slot():
        return gee_precip.fetch_year(product, region, year)


@memo(ttl=CACHE_TTL_S, maxsize=16)
def _rain_grid_current_year(
    product: str, collection_id: str, aoi_key: str, margin_km: float, year: int, today_iso: str
) -> RainGrid:
    del collection_id, today_iso
    from deslizamientos.gee import precipitation as gee_precip

    region = gee_precip.grid_region(get_aoi(aoi_key).geojson, margin_km)
    with gee_slot():
        return gee_precip.fetch_year(product, region, year)


def _fetch_rain_year(
    product: str, collection_id: str, aoi_key: str, margin_km: float, year: int
) -> RainGrid | None:
    if year < date.today().year:
        return _rain_grid_year_disk(product, collection_id, aoi_key, margin_km, year)
    try:
        return _rain_grid_current_year(
            product, collection_id, aoi_key, margin_km, year, date.today().isoformat()
        )
    except RuntimeError:
        return None


@memo(ttl=CACHE_TTL_S, maxsize=32)
def _rain_grid_range(
    product: str,
    collection_id: str,
    aoi_key: str,
    margin_km: float,
    start_year: int,
    end_year: int,
    today_iso: str,
) -> RainGrid:
    del today_iso
    years = list(range(start_year, end_year + 1))
    missing_closed = [
        y
        for y in years
        if y < date.today().year
        and not store.path_for(
            "lluvia_grilla", ((product, collection_id, aoi_key, margin_km, y), [])
        ).exists()
    ]
    if len(missing_closed) > 1:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(
                pool.map(
                    lambda yr: _rain_grid_year_disk(product, collection_id, aoi_key, margin_km, yr),
                    missing_closed,
                )
            )

    grids: list[RainGrid] = []
    for y in years:
        g = _fetch_rain_year(product, collection_id, aoi_key, margin_km, y)
        if g is not None:
            grids.append(g)
    if not grids:
        raise RuntimeError(f"Sin datos de {product} en {start_year}..{end_year}.")
    merged = grids[0]
    for g in grids[1:]:
        merged = merged.concat(g)
    return merged


def rain_grid(
    cfg: PrecipitationConfig,
    aoi_key: str,
    product: str | None = None,
    start_year: int | None = None,
    end_year: int | None = None,
) -> RainGrid:
    """Grilla diaria de lluvia ``[start_year..end_year]`` en resolución nativa (con caché por año)."""
    prod = product or cfg.producto_principal
    cid = _rain_product_collection(prod)
    y0 = cfg.base_inicio if start_year is None else int(start_year)
    y1 = date.today().year if end_year is None else int(end_year)
    today_tag = date.today().isoformat() if y1 >= date.today().year else "closed"
    return _rain_grid_range(prod, cid, aoi_key, cfg.margen_grilla_km, y0, y1, today_tag)


@memo(ttl=CACHE_TTL_S, maxsize=16)
@store.disk_cached("lluvia_climatologia")
def _rain_climatology(
    product: str,
    collection_id: str,
    aoi_key: str,
    margin_km: float,
    base: tuple[int, int],
    windows: tuple[int, ...],
) -> RainClimatology:
    grid = _rain_grid_range(product, collection_id, aoi_key, margin_km, base[0], base[1], "closed")
    return compute_rain_climatology(grid, base, windows)


def rain_climatology(
    cfg: PrecipitationConfig, aoi_key: str, product: str | None = None
) -> RainClimatology:
    """Climatología base (cuantiles 0..100 por píxel, media anual y mensual)."""
    prod = product or cfg.producto_principal
    cid = _rain_product_collection(prod)
    if rain_grid is not _UNPATCHED_RAIN_GRID:
        grid = rain_grid(cfg, aoi_key, prod, cfg.base_inicio, cfg.base_fin)
        return compute_rain_climatology(grid, (cfg.base_inicio, cfg.base_fin), cfg.ventanas_dias)
    return _rain_climatology(
        prod, cid, aoi_key, cfg.margen_grilla_km, (cfg.base_inicio, cfg.base_fin), cfg.ventanas_dias
    )


_UNPATCHED_RAIN_GRID = rain_grid


def rain_episodes(
    cfg: PrecipitationConfig,
    aoi_key: str,
    product: str | None = None,
    start_year: int = 2017,
    end_year: int | None = None,
) -> list[RainEpisode]:
    """Episodios de lluvia extrema dentro del AOI."""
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


def rain_at_events(
    cfg: PrecipitationConfig,
    aoi_key: str,
    records: tuple,
    *,
    tolerance_days: int | None = None,
    include_control: bool = True,
) -> list[dict[str, Any]]:
    """Acumulados (3/5/10 d) y percentiles en la ubicación y fecha de cada evento SNGR."""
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


def rain_annual(
    cfg: PrecipitationConfig,
    aoi_key: str,
    years: tuple[int, ...],
    product: str | None = None,
):
    """Resumen anual cantonal de lluvia (total mm, anomalía %, días > P95)."""
    prod = product or cfg.producto_principal
    grid = rain_grid(cfg, aoi_key, prod, min(years), max(years))
    clim = rain_climatology(cfg, aoi_key, prod)
    aoi_mask = pixel_mask_for_aoi(grid, get_aoi(aoi_key).geojson)
    return annual_summary(grid, clim, aoi_mask, years, window=cfg.ventana_episodio_dias)


def rain_climatology_summary(
    cfg: PrecipitationConfig, aoi_key: str, years: tuple[int, ...]
) -> dict[str, Any]:
    """Climatología mensual de principal + control y tabla de acuerdo entre productos."""
    prod = cfg.producto_principal
    grid_p = rain_grid(cfg, aoi_key, prod, min(cfg.base_inicio, min(years)), max(years))
    clim_p = rain_climatology(cfg, aoi_key, prod)
    mask_p = pixel_mask_for_aoi(grid_p, get_aoi(aoi_key).geojson)
    monthly = monthly_climatology_table(clim_p, mask_p).to_dict(orient="records")

    agreement: dict[str, Any] | None = None
    if cfg.producto_control:
        try:
            grid_c = rain_grid(
                cfg, aoi_key, cfg.producto_control, min(cfg.base_inicio, min(years)), max(years)
            )
            clim_c = rain_climatology(cfg, aoi_key, cfg.producto_control)
            mask_c = pixel_mask_for_aoi(grid_c, get_aoi(aoi_key).geojson)
            monthly.extend(monthly_climatology_table(clim_c, mask_c).to_dict(orient="records"))
            agreement = product_agreement(
                grid_p,
                grid_c,
                mask_p,
                mask_c,
                cfg.ventana_episodio_dias,
                clim_a=clim_p,
                clim_b=clim_c,
                percentile=cfg.percentil_episodio,
                min_pixels_a=cfg.min_pixeles_episodio,
                min_pixels_b=1,
                merge_gap_days=cfg.separacion_episodios_dias,
            )
        except Exception:
            agreement = None

    return {
        "producto_principal": prod,
        "producto_control": cfg.producto_control or None,
        "base": [cfg.base_inicio, cfg.base_fin],
        "mensual": monthly,
        "acuerdo": agreement,
    }


def rain_cache_ready(cfg: PrecipitationConfig, aoi_key: str, years: tuple[int, ...]) -> bool:
    """True si los años cerrados y climatología del producto principal ya están en disco."""
    if store.DISABLED:
        return False
    prod = cfg.producto_principal
    cid = _rain_product_collection(prod)
    closed = [y for y in years if y < date.today().year]
    clim_ok = store.path_for(
        "lluvia_climatologia",
        (
            (prod, cid, aoi_key, cfg.margen_grilla_km, (cfg.base_inicio, cfg.base_fin), cfg.ventanas_dias),
            [],
        ),
    ).exists()
    return clim_ok and all(
        store.path_for("lluvia_grilla", ((prod, cid, aoi_key, cfg.margen_grilla_km, y), [])).exists()
        for y in closed
    )
