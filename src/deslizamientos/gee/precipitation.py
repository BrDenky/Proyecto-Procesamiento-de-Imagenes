"""Descarga de lluvia diaria satelital en Google Earth Engine en la grilla nativa.

Solo descarga grillas diarias hacia :class:`~deslizamientos.domain.precipitation.RainGrid`: los
acumulados, percentiles y episodios se calculan fuera de línea en ``domain/precipitation.py``.

Comprobaciones de catálogo verificadas el 2026-12-09 (``EE_PROJECT=galapagossafe``):

- ``chirps`` (``UCSB-CHG/CHIRPS/DAILY``): banda ``precipitation`` (mm/día, factor ×1),
  ``EPSG:4326``, ``transform=[0.05, 0, -180, 0, -0.05, 50]``, ``nominalScale=5565.97 m``.
  Día pentadal/diario CHIRPS (~06:00–06:00 UTC, fechado 00:00 UTC en EE). Última fecha
  observada: ``2026-10-31``.
- ``imerg`` (``NASA/GPM_L3/IMERG_V07``): banda ``precipitation`` (mm/h cada 30 min, suma ×0.5),
  ``EPSG:4326``, ``transform=[0.1, 0, -180, 0, -0.1, 90]``, ``nominalScale=11131.95 m``.
  Reagregado en Earth Engine a día local de Ecuador (UTC−5): ``[D 05:00 UTC, D+1 05:00 UTC)``.
  Propiedad ``status``: ``"permanent"`` (Final Run hasta ``2025-09-30 23:30 UTC``) y
  ``"provisional"`` desde ``2025-10-01 00:00 UTC`` (última imagen observada ``2026-12-09``).
- ``era5`` (``ECMWF/ERA5_LAND/DAILY_AGGR``): banda ``total_precipitation_sum`` (m/día, ×1000 a mm),
  ``EPSG:4326``, ``transform=[0.1, 0, -180.05, 0, -0.1, 90.05]``, ``nominalScale=11131.95 m``.
  Día UTC (desfase de +5 h respecto a UTC−5) y sesgo húmedo ~×2,4 en Cotacachi: usar solo en
  términos relativos (percentiles y anomalías). Última fecha observada: ``2026-12-01``.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Any

import ee
import numpy as np

from deslizamientos.domain.precipitation import RainGrid

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProductSpec:
    key: str  # "chirps" | "imerg" | "era5"
    collection: str
    band: str
    factor: float
    step: str  # "daily" | "halfhourly"
    first_year: int
    day_convention: str


PRODUCTS: dict[str, ProductSpec] = {
    "chirps": ProductSpec(
        key="chirps",
        collection="UCSB-CHG/CHIRPS/DAILY",
        band="precipitation",
        factor=1.0,
        step="daily",
        first_year=1981,
        day_convention="Día nativo CHIRPS (~06:00–06:00 UTC, timestamp 00:00 UTC)",
    ),
    "imerg": ProductSpec(
        key="imerg",
        collection="NASA/GPM_L3/IMERG_V07",
        band="precipitation",
        factor=0.5,
        step="halfhourly",
        first_year=2000,
        day_convention="Día local Ecuador UTC−5 ([D 05:00 UTC, D+1 05:00 UTC))",
    ),
    "era5": ProductSpec(
        key="era5",
        collection="ECMWF/ERA5_LAND/DAILY_AGGR",
        band="total_precipitation_sum",
        factor=1000.0,
        step="daily",
        first_year=1950,
        day_convention="Día UTC (00:00–24:00 UTC, +5 h respecto a UTC−5; uso relativo)",
    ),
}


def _spec(product: str) -> ProductSpec:
    if product not in PRODUCTS:
        raise ValueError(f"Producto de lluvia desconocido: {product!r}. Use {tuple(PRODUCTS)}.")
    return PRODUCTS[product]


def _with_retry(fn: Callable[[], Any], attempts: int = 3) -> Any:
    delays = (2.0, 4.0, 8.0)
    last_exc: Exception | None = None
    for idx in range(attempts):
        try:
            return fn()
        except ee.EEException as exc:
            last_exc = exc
            msg = str(exc).lower()
            if "too many" in msg or "memory" in msg or "limit" in msg:
                raise
            if idx < attempts - 1:
                time.sleep(delays[idx])
    assert last_exc is not None
    raise last_exc


def grid_region(aoi_geojson: dict[str, Any], margin_km: float = 10.0) -> ee.Geometry:
    """Rectángulo envolvente del AOI ampliado ``margin_km`` kilómetros."""
    geom = ee.Geometry(aoi_geojson, "EPSG:4326", False).bounds()
    if margin_km > 0:
        geom = geom.buffer(margin_km * 1000.0).bounds()
    return geom


@lru_cache(maxsize=8)
def _native_projection(collection: str, band: str) -> tuple[str, list[float], float]:
    """CRS, transform y tamaño de píxel en grados sin remuestrear."""
    ref = ee.Image(
        ee.ImageCollection(collection).filterDate("2020-01-01", "2020-01-05").first()
    ).select(band)
    info = _with_retry(lambda: ref.projection().getInfo())
    transform = [float(v) for v in info["transform"]]
    return str(info["crs"]), transform, abs(transform[0])


def latest_date(product: str) -> date:
    """Fecha más reciente disponible del producto (consulta últimos 120 días, ≤ 240 si hay rezago)."""
    spec = _spec(product)
    today = date.today()
    col = ee.ImageCollection(spec.collection)
    for lookback in (120, 240):
        start = (today - timedelta(days=lookback)).isoformat()
        end = (today + timedelta(days=1)).isoformat()
        recent = col.filterDate(start, end)
        last = ee.Image(recent.sort("system:time_start", False).first())
        iso = _with_retry(
            lambda limg=last, rcol=recent: ee.Algorithms.If(
                rcol.size().gt(0), limg.date().format("YYYY-MM-dd"), None
            ).getInfo()
        )
        if iso:
            return date.fromisoformat(str(iso))
    raise RuntimeError(f"No se encontraron imágenes recientes para {spec.collection}.")


def daily_collection(product: str, start: str, end: str) -> ee.ImageCollection:
    """Colección diaria en mm/día para ``[start, end)`` (``end`` exclusivo)."""
    spec = _spec(product)
    d0 = date.fromisoformat(start)
    d1 = date.fromisoformat(end)
    if d1 <= d0:
        raise ValueError(f"Intervalo vacío: {start} >= {end}.")

    base = ee.ImageCollection(spec.collection).select([spec.band], ["precip"])
    if spec.step == "daily":
        filtered = base.filterDate(start, end)
        if spec.factor == 1.0:
            return filtered
        return filtered.map(
            lambda img: (
                ee.Image(img)
                .multiply(spec.factor)
                .toFloat()
                .copyProperties(img, ["system:time_start", "system:index"])
            )
        )

    # IMERG V07: pasos de 30 min → día local Ecuador UTC−5 [D 05:00 UTC, D+1 05:00 UTC)
    n_days = (d1 - d0).days
    full_start = f"{start}T05:00:00"
    full_end = f"{end}T05:00:00"
    im_col = base.filterDate(full_start, full_end)
    anchor_local = ee.Date(f"{start}T00:00:00")
    anchor_utc = ee.Date(f"{start}T05:00:00")

    def build_day(offset: Any) -> ee.Image:
        t0 = anchor_utc.advance(offset, "day")
        t1 = t0.advance(1, "day")
        sub = im_col.filterDate(t0, t1)
        n = sub.size()
        summed = ee.Image(
            ee.Algorithms.If(
                n.gte(48),
                sub.sum().multiply(spec.factor),
                ee.Image.constant(0).toFloat().rename("precip").updateMask(ee.Image(0)),
            )
        )
        return summed.toFloat().set(
            "system:time_start",
            anchor_local.advance(offset, "day").millis(),
            "n_pasos",
            n,
        )

    return ee.ImageCollection(ee.List.sequence(0, n_days - 1).map(build_day))


def _imerg_provisional_from(start: str, end: str) -> str | None:
    col = (
        ee.ImageCollection(PRODUCTS["imerg"].collection)
        .filterDate(f"{start}T05:00:00", f"{end}T05:00:00")
        .filter(ee.Filter.eq("status", "provisional"))
        .sort("system:time_start", True)
    )
    first_iso = _with_retry(
        lambda: ee.Algorithms.If(
            col.size().gt(0),
            ee.Image(col.first()).date().advance(-5, "hour").format("YYYY-MM-dd"),
            None,
        ).getInfo()
    )
    return str(first_iso) if first_iso else None


def _fetch_chunk_rows(
    product: str, region: ee.Geometry, start: str, end: str, crs: str, transform: list[float]
) -> list[list[Any]]:
    col = daily_collection(product, start, end)
    raw = _with_retry(lambda: col.getRegion(region, crs=crs, crsTransform=transform).getInfo())
    return raw[1:] if len(raw) > 1 else []


def _rows_to_grid(
    spec: ProductSpec,
    rows: list[list[Any]],
    d_start: date,
    d_end_excl: date,
    pixel_deg: float,
    provisional_from: str | None = None,
) -> RainGrid:
    n_days = (d_end_excl - d_start).days
    dates = np.array(
        [np.datetime64((d_start + timedelta(days=i)).isoformat(), "D") for i in range(n_days)]
    )

    lat_set: set[float] = set()
    lon_set: set[float] = set()
    parsed: list[tuple[int, float, float, float]] = []
    for row in rows:
        _, lon_r, lat_r, time_ms, val = row
        lat_k = round(float(lat_r), 6)
        lon_k = round(float(lon_r), 6)
        lat_set.add(lat_k)
        lon_set.add(lon_k)
        if val is None or time_ms is None:
            continue
        fval = float(val)
        if fval < 0:
            continue
        dt_day = datetime.fromtimestamp(float(time_ms) / 1000.0, tz=UTC).date()
        t_idx = (dt_day - d_start).days
        if 0 <= t_idx < n_days:
            parsed.append((t_idx, lat_k, lon_k, fval))

    if not lat_set or not lon_set:
        raise RuntimeError(
            f"getRegion devolvió 0 píxeles para {spec.key} ({d_start}..{d_end_excl})."
        )

    lats = np.array(sorted(lat_set, reverse=True), dtype=np.float64)
    lons = np.array(sorted(lon_set), dtype=np.float64)
    lat_map = {v: i for i, v in enumerate(lats)}
    lon_map = {v: i for i, v in enumerate(lons)}

    values = np.full((n_days, len(lats), len(lons)), np.nan, dtype=np.float32)
    for t_idx, lat_k, lon_k, fval in parsed:
        values[t_idx, lat_map[lat_k], lon_map[lon_k]] = fval

    all_nan = np.all(np.isnan(values), axis=(1, 2))
    missing = tuple(str(dates[i]) for i in np.flatnonzero(all_nan))
    return RainGrid(
        product=spec.key,
        dates=dates,
        lats=lats,
        lons=lons,
        values=values,
        pixel_deg=pixel_deg,
        day_convention=spec.day_convention,
        collection_id=spec.collection,
        missing_days=missing,
        provisional_from=provisional_from,
    )


def fetch_year(
    product: str,
    region: ee.Geometry,
    year: int,
    *,
    last_available: date | None = None,
) -> RainGrid:
    """Descarga un año completo (o hasta ``last_available`` si el año aún no cierra)."""
    spec = _spec(product)
    if year < spec.first_year:
        raise ValueError(f"{product} solo tiene datos desde {spec.first_year}.")

    d_start = date(year, 1, 1)
    d_end_excl = date(year + 1, 1, 1)
    if year >= date.today().year:
        last_d = last_available or latest_date(product)
        d_end_excl = min(d_end_excl, last_d + timedelta(days=1))
        if d_end_excl <= d_start:
            raise RuntimeError(f"{product} aún no tiene datos en {year} (última fecha: {last_d}).")

    crs, transform, pixel_deg = _native_projection(spec.collection, spec.band)
    mid = date(year, 7, 1)
    splits: list[tuple[date, date]] = (
        [(d_start, mid), (mid, d_end_excl)]
        if spec.step == "halfhourly" and d_end_excl > mid > d_start
        else [(d_start, d_end_excl)]
    )

    rows: list[list[Any]] = []
    for s0, s1 in splits:
        try:
            rows.extend(
                _fetch_chunk_rows(product, region, s0.isoformat(), s1.isoformat(), crs, transform)
            )
        except ee.EEException as exc:
            if (
                len(splits) == 1
                and d_end_excl > mid > d_start
                and any(k in str(exc).lower() for k in ("too many", "memory", "limit"))
            ):
                log.info(
                    "%s %d excedió límite en 1 bloque; dividiendo en semestres.", product, year
                )
                rows.extend(
                    _fetch_chunk_rows(
                        product, region, d_start.isoformat(), mid.isoformat(), crs, transform
                    )
                )
                rows.extend(
                    _fetch_chunk_rows(
                        product, region, mid.isoformat(), d_end_excl.isoformat(), crs, transform
                    )
                )
            else:
                raise

    prov_from: str | None = None
    if product == "imerg" and year >= 2025:
        prov_from = _imerg_provisional_from(d_start.isoformat(), d_end_excl.isoformat())

    return _rows_to_grid(spec, rows, d_start, d_end_excl, pixel_deg, provisional_from=prov_from)


def fetch_range(
    product: str,
    region: ee.Geometry,
    start_year: int,
    end_year: int,
    on_progress: Callable[[int], None] | None = None,
) -> RainGrid:
    """Descarga varios años en paralelo (4 hilos) y los concatena en orden."""
    if start_year > end_year:
        raise ValueError(f"Rango de años inválido: {start_year}..{end_year}.")
    years = list(range(start_year, end_year + 1))
    last_d = latest_date(product) if end_year >= date.today().year else None

    def _job(yr: int) -> RainGrid:
        g = fetch_year(product, region, yr, last_available=last_d)
        if on_progress is not None:
            on_progress(yr)
        return g

    with ThreadPoolExecutor(max_workers=4) as pool:
        grids = list(pool.map(_job, years))

    acc = grids[0]
    for g in grids[1:]:
        acc = acc.concat(g)
    return acc
