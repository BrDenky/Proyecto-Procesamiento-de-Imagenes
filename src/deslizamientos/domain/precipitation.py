"""Lógica pura (fuera de línea) de precipitación satelital diaria en grilla nativa.

Implementa ``plan_precipitacion.md`` (§6, §8, §10, §11 y §13) sin dependencias de Earth Engine:
estructuras de grilla, agregación horaria a día local, acumulados móviles, climatología y
percentiles por píxel, episodios extremos, cruces con eventos SNGR / muestras y acuerdo entre
productos.
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from shapely.geometry import Point, shape
from shapely.prepared import prep
from sklearn.metrics import roc_auc_score

from deslizamientos import __version__
from deslizamientos.config import PrecipitationConfig
from deslizamientos.domain import sngr
from deslizamientos.domain.events import KnownEvent

_MONTH_NAMES_ES = (
    "Ene",
    "Feb",
    "Mar",
    "Abr",
    "May",
    "Jun",
    "Jul",
    "Ago",
    "Sep",
    "Oct",
    "Nov",
    "Dic",
)


def _to_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, np.datetime64):
        return date.fromisoformat(str(np.datetime_as_string(value, unit="D")))
    return date.fromisoformat(str(value)[:10])


def _pixel_area_km2(lat_deg: float, pixel_deg: float) -> float:
    dy_km = pixel_deg * 111.32
    dx_km = pixel_deg * 111.32 * max(0.1, math.cos(math.radians(lat_deg)))
    return dx_km * dy_km


@dataclass(frozen=True)
class RainGrid:
    """Grilla espacio-temporal de lluvia diaria (mm/día) en resolución nativa."""

    product: str
    dates: np.ndarray  # datetime64[D], continuo sin huecos
    lats: np.ndarray  # centros de píxel, norte → sur
    lons: np.ndarray  # centros de píxel, oeste → este
    values: np.ndarray  # float32 [t, y, x], mm/día, nan = sin dato
    pixel_deg: float
    day_convention: str
    collection_id: str
    missing_days: tuple[str, ...] = ()
    provisional_from: str | None = None

    def __post_init__(self) -> None:
        dates = np.asarray(self.dates, dtype="datetime64[D]")
        lats = np.asarray(self.lats, dtype=np.float64)
        lons = np.asarray(self.lons, dtype=np.float64)
        values = np.asarray(self.values, dtype=np.float32)

        if values.ndim != 3:
            raise ValueError(f"values debe tener 3 dimensiones [t, y, x], recibido {values.ndim}.")
        if len(dates) == 0 or len(lats) == 0 or len(lons) == 0:
            raise ValueError("RainGrid no admite ejes vacíos.")
        if values.shape != (len(dates), len(lats), len(lons)):
            raise ValueError(
                f"Forma incoherente: values={values.shape} vs {(len(dates), len(lats), len(lons))}."
            )
        if len(dates) > 1 and not np.all(np.diff(dates) == np.timedelta64(1, "D")):
            raise ValueError("Las fechas de RainGrid deben ser diarias y continuas sin huecos.")
        if len(lats) > 1 and not np.all(np.diff(lats) < 0):
            raise ValueError("Las latitudes deben estar ordenadas de norte a sur (decrecientes).")
        if len(lons) > 1 and not np.all(np.diff(lons) > 0):
            raise ValueError("Las longitudes deben estar ordenadas de oeste a este (crecientes).")
        if self.pixel_deg <= 0:
            raise ValueError("pixel_deg debe ser positivo.")

        object.__setattr__(self, "dates", dates)
        object.__setattr__(self, "lats", lats)
        object.__setattr__(self, "lons", lons)
        object.__setattr__(self, "values", values)
        object.__setattr__(self, "missing_days", tuple(str(d) for d in self.missing_days))

    def slice_dates(self, start: date, end: date) -> RainGrid:
        """Subconjunto por fechas inclusivas ``[start, end]``."""
        d0 = np.datetime64(start.isoformat(), "D")
        d1 = np.datetime64(end.isoformat(), "D")
        mask = (self.dates >= d0) & (self.dates <= d1)
        if not np.any(mask):
            raise ValueError(f"No hay fechas entre {start} y {end} en RainGrid ({self.product}).")
        sub_dates = self.dates[mask]
        first_s = str(sub_dates[0])
        last_s = str(sub_dates[-1])
        missing = tuple(d for d in self.missing_days if first_s <= d <= last_s)
        prov = (
            self.provisional_from
            if self.provisional_from and self.provisional_from <= last_s
            else None
        )
        return RainGrid(
            product=self.product,
            dates=sub_dates,
            lats=self.lats,
            lons=self.lons,
            values=self.values[mask],
            pixel_deg=self.pixel_deg,
            day_convention=self.day_convention,
            collection_id=self.collection_id,
            missing_days=missing,
            provisional_from=prov,
        )

    def concat(self, other: RainGrid) -> RainGrid:
        """Une otra grilla del mismo producto y geometría en orden cronológico."""
        if self.product != other.product or self.collection_id != other.collection_id:
            raise ValueError(
                f"No se pueden concatenar productos distintos: {self.product} vs {other.product}."
            )
        if self.lats.shape != other.lats.shape or self.lons.shape != other.lons.shape:
            raise ValueError("Las grillas tienen dimensiones espaciales distintas.")
        if not (
            np.allclose(self.lats, other.lats, atol=1e-4)
            and np.allclose(self.lons, other.lons, atol=1e-4)
        ):
            raise ValueError("Las coordenadas espaciales no coinciden.")

        first, second = (self, other) if self.dates[0] <= other.dates[0] else (other, self)
        d_start = _to_date(first.dates[0])
        d_end = max(_to_date(first.dates[-1]), _to_date(second.dates[-1]))
        n_days = (d_end - d_start).days + 1
        full_dates = np.array(
            [np.datetime64((d_start + timedelta(days=i)).isoformat(), "D") for i in range(n_days)]
        )
        merged = np.full((n_days, len(self.lats), len(self.lons)), np.nan, dtype=np.float32)

        off1 = (_to_date(first.dates[0]) - d_start).days
        merged[off1 : off1 + len(first.dates)] = first.values
        off2 = (_to_date(second.dates[0]) - d_start).days
        merged[off2 : off2 + len(second.dates)] = second.values

        all_nan_mask = np.all(np.isnan(merged), axis=(1, 2))
        missing_set = set(first.missing_days) | set(second.missing_days)
        for idx in np.flatnonzero(all_nan_mask):
            missing_set.add(str(full_dates[idx]))
        # Si segundo bloque cubrió huecos previos, retirar días ahora con datos válidos
        missing = tuple(
            sorted(
                d
                for d in missing_set
                if all_nan_mask[(_to_date(d) - d_start).days]
                if d_start <= _to_date(d) <= d_end
            )
        )

        provs = [p for p in (first.provisional_from, second.provisional_from) if p]
        return RainGrid(
            product=self.product,
            dates=full_dates,
            lats=self.lats,
            lons=self.lons,
            values=merged,
            pixel_deg=self.pixel_deg,
            day_convention=self.day_convention,
            collection_id=self.collection_id,
            missing_days=missing,
            provisional_from=min(provs) if provs else None,
        )

    def pixel_index(self, lat: float, lon: float) -> tuple[int, int] | None:
        """Índice ``(iy, ix)`` del píxel cuyo rectángulo contiene ``(lat, lon)`` o ``None``."""
        half = self.pixel_deg / 2.0 + 1e-9
        iy = int(np.argmin(np.abs(self.lats - lat)))
        ix = int(np.argmin(np.abs(self.lons - lon)))
        if abs(float(self.lats[iy]) - lat) > half or abs(float(self.lons[ix]) - lon) > half:
            return None
        return iy, ix


def aggregate_halfhourly(
    times_utc: Sequence[datetime | np.datetime64 | str],
    values_mm_h: Sequence[float],
    utc_offset: int = -5,
) -> dict[date, float]:
    """Agrega pasos semihorarios (mm/h) en días locales completos (≥ 48 pasos válidos → suma × 0,5).

    Días con menos de 48 pasos válidos o algún ``nan`` devuelven ``nan`` para no crear sumas parciales.
    """
    if len(times_utc) != len(values_mm_h):
        raise ValueError("times_utc y values_mm_h deben tener la misma longitud.")

    delta = timedelta(hours=utc_offset)
    by_day: dict[date, list[float]] = {}
    for ts, val in zip(times_utc, values_mm_h, strict=True):
        if isinstance(ts, datetime):
            dt = ts.astimezone(UTC).replace(tzinfo=None) if ts.tzinfo else ts
        elif isinstance(ts, np.datetime64):
            dt = datetime.fromisoformat(str(np.datetime_as_string(ts, unit="s")))
        else:
            dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00")).replace(tzinfo=None)
        local_day = (dt + delta).date()
        by_day.setdefault(local_day, []).append(float(val))

    out: dict[date, float] = {}
    for day, vals in sorted(by_day.items()):
        arr = np.asarray(vals, dtype=np.float64)
        if len(arr) < 48 or np.any(np.isnan(arr)):
            out[day] = float("nan")
        else:
            valid = arr[arr >= 0]
            out[day] = float("nan") if len(valid) < 48 else float(np.sum(valid) * 0.5)
    return out


def rolling_sum(values: np.ndarray, window: int) -> np.ndarray:
    """Acumulado móvil de ``window`` días que TERMINA en cada día (incluido).

    Los primeros ``window - 1`` días y cualquier ventana que toque algún ``nan`` quedan en ``nan``.
    """
    if window < 1:
        raise ValueError("window debe ser >= 1.")
    arr = np.asarray(values)
    out_dtype = np.float64 if arr.dtype == np.float64 else np.float32
    if arr.ndim not in (1, 3):
        raise ValueError(f"Se esperaba arreglo 1D o 3D, recibido ndim={arr.ndim}.")

    t_len = arr.shape[0]
    out = np.full(arr.shape, np.nan, dtype=out_dtype)
    if window > t_len:
        return out

    is_nan = np.isnan(arr)
    clean = np.where(is_nan, 0.0, arr.astype(np.float64))

    pad_shape = (1, *arr.shape[1:])
    csum = np.concatenate([np.zeros(pad_shape, dtype=np.float64), np.cumsum(clean, axis=0)], axis=0)
    ncum = np.concatenate(
        [np.zeros(pad_shape, dtype=np.int64), np.cumsum(is_nan.astype(np.int64), axis=0)], axis=0
    )

    win_sum = csum[window:] - csum[:-window]
    win_nans = ncum[window:] - ncum[:-window]
    valid = win_nans == 0
    res = np.where(valid, win_sum, np.nan)
    out[window - 1 :] = res.astype(out_dtype)
    return out


@dataclass(frozen=True)
class RainClimatology:
    """Climatología diaria y cuantiles (0..100) por píxel para un periodo base fijo."""

    product: str
    base: tuple[int, int]
    windows: tuple[int, ...]
    quantiles: np.ndarray  # float32 [n_ventanas, 101, y, x]
    annual_mean: np.ndarray  # float32 [y, x] mm/año
    monthly_mean: np.ndarray  # float32 [12, y, x] mm/mes

    def quantile_for(self, window: int, percentile: float) -> np.ndarray:
        """Mapa [y, x] de umbral interpolado para un percentil (0..100)."""
        if window not in self.windows:
            raise KeyError(f"Ventana {window} no calculada; disponibles: {self.windows}.")
        if not 0.0 <= percentile <= 100.0:
            raise ValueError("percentile debe estar en [0, 100].")
        w_idx = self.windows.index(window)
        lo = math.floor(percentile)
        hi = min(100, lo + 1)
        frac = percentile - lo
        q_lo = self.quantiles[w_idx, lo]
        if frac <= 1e-9 or lo == hi:
            return q_lo
        q_hi = self.quantiles[w_idx, hi]
        return (1.0 - frac) * q_lo + frac * q_hi


def climatology(grid: RainGrid, base: tuple[int, int], windows: Sequence[int]) -> RainClimatology:
    """Calcula percentiles 0..100 por píxel, media anual y media mensual sobre ``base``."""
    y0, y1 = int(base[0]), int(base[1])
    if y0 > y1:
        raise ValueError(f"Periodo base inválido: {base}.")
    windows_tup = tuple(int(w) for w in windows)
    end_limit = date(y1, 12, 31)
    if grid.provisional_from:
        prov_cutoff = _to_date(grid.provisional_from) - timedelta(days=1)
        if prov_cutoff >= date(y0, 1, 1):
            end_limit = min(end_limit, prov_cutoff)

    sub = grid.slice_dates(date(y0, 1, 1), end_limit)
    ny, nx = len(sub.lats), len(sub.lons)
    pct_grid = np.arange(101, dtype=np.float64)
    quantiles = np.full((len(windows_tup), 101, ny, nx), np.nan, dtype=np.float32)

    for wi, w in enumerate(windows_tup):
        acc = rolling_sum(sub.values, w).astype(np.float64)
        for iy in range(ny):
            for ix in range(nx):
                col = acc[:, iy, ix]
                valid = col[np.isfinite(col)]
                if len(valid) > 0:
                    quantiles[wi, :, iy, ix] = np.percentile(valid, pct_grid).astype(np.float32)

    # Media anual y mensual sobre años del periodo base (escalado solo si faltan pocos días)
    sub_years = np.array([_to_date(d).year for d in sub.dates], dtype=np.int32)
    sub_months = np.array([_to_date(d).month for d in sub.dates], dtype=np.int32)

    annual_totals = np.full((y1 - y0 + 1, ny, nx), np.nan, dtype=np.float64)
    for yi, yr in enumerate(range(y0, y1 + 1)):
        ymask = sub_years == yr
        n_total = int(ymask.sum())
        if n_total == 0:
            continue
        vals = sub.values[ymask].astype(np.float64)
        valid_cnt = np.sum(np.isfinite(vals), axis=0)
        # Requerir cobertura casi completa (>= 300 días) salvo si toda la grilla dura menos de 1 año completo
        min_req = min(300, max(1, int(0.8 * n_total)))
        yr_sum = np.nansum(vals, axis=0) * (n_total / np.maximum(1, valid_cnt))
        annual_totals[yi] = np.where(valid_cnt >= min_req, yr_sum, np.nan)

    valid_yr_cnt = np.sum(np.isfinite(annual_totals), axis=0)
    annual_mean = np.where(
        valid_yr_cnt > 0, np.nansum(annual_totals, axis=0) / np.maximum(1, valid_yr_cnt), np.nan
    ).astype(np.float32)

    monthly_mean = np.full((12, ny, nx), np.nan, dtype=np.float32)
    for m_idx in range(1, 13):
        m_totals = []
        for yr in range(y0, y1 + 1):
            mask_ym = (sub_years == yr) & (sub_months == m_idx)
            n_m = int(mask_ym.sum())
            if n_m < 20:
                continue
            vals = sub.values[mask_ym].astype(np.float64)
            valid_cnt = np.sum(np.isfinite(vals), axis=0)
            m_sum = np.nansum(vals, axis=0) * (n_m / np.maximum(1, valid_cnt))
            m_totals.append(np.where(valid_cnt >= 20, m_sum, np.nan))
        if m_totals:
            stacked = np.stack(m_totals, axis=0)
            vcnt = np.sum(np.isfinite(stacked), axis=0)
            monthly_mean[m_idx - 1] = np.where(
                vcnt > 0, np.nansum(stacked, axis=0) / np.maximum(1, vcnt), np.nan
            ).astype(np.float32)

    return RainClimatology(
        product=sub.product,
        base=(y0, y1),
        windows=windows_tup,
        quantiles=quantiles,
        annual_mean=annual_mean,
        monthly_mean=monthly_mean,
    )


def percentile_of(clim: RainClimatology, window: int, iy: int, ix: int, value: float) -> float:
    """Percentil (0..100) de ``value`` en ``(iy, ix)`` usando punto medio para empates."""
    if value is None or math.isnan(float(value)):
        return float("nan")
    w_idx = clim.windows.index(int(window))
    q = clim.quantiles[w_idx, :, iy, ix].astype(np.float64)
    if np.any(np.isnan(q)):
        return float("nan")

    v = float(value)
    eq = np.flatnonzero(np.abs(q - v) <= 1e-9)
    if len(eq) >= 2:
        return float(0.5 * (eq[0] + eq[-1]))
    return float(np.interp(v, q, np.arange(101, dtype=np.float64)))


def pixel_mask_for_aoi(grid: RainGrid, aoi_geojson: Mapping[str, Any]) -> np.ndarray:
    """Máscara booleana ``[y, x]`` de píxeles dentro del AOI o a ≤ medio píxel."""
    geom_obj = aoi_geojson["geometry"] if aoi_geojson.get("type") == "Feature" else aoi_geojson
    if geom_obj.get("type") == "FeatureCollection":
        from shapely.ops import unary_union

        geom = unary_union([shape(f["geometry"]) for f in geom_obj.get("features", [])])
    else:
        geom = shape(geom_obj)

    buffered = prep(geom.buffer(grid.pixel_deg / 2.0))
    mask = np.zeros((len(grid.lats), len(grid.lons)), dtype=bool)
    for iy, lat in enumerate(grid.lats):
        for ix, lon in enumerate(grid.lons):
            if buffered.contains(Point(float(lon), float(lat))):
                mask[iy, ix] = True
    return mask


@dataclass(frozen=True)
class RainEpisode:
    """Episodio espacial y temporal de lluvia extrema sobre un umbral de percentil."""

    id: str
    start: date
    end: date
    peak_date: date
    peak_mm: float
    peak_percentile: float
    n_pixels_max: int
    area_km2: float
    centroid_lat: float
    centroid_lon: float
    bbox: tuple[float, float, float, float]
    product: str
    window: int
    percentile: float


def detect_episodes(
    grid: RainGrid,
    clim: RainClimatology,
    window: int,
    percentile: float,
    min_pixels: int,
    merge_gap_days: int,
    aoi_mask: np.ndarray | None = None,
) -> list[RainEpisode]:
    """Detecta episodios donde ≥ ``min_pixels`` superan el percentil ``percentile``."""
    acc = rolling_sum(grid.values, window).astype(np.float64)
    thr = clim.quantile_for(window, percentile).astype(np.float64)
    exceed = np.isfinite(acc) & np.isfinite(thr[None, :, :]) & (acc > thr[None, :, :])
    if aoi_mask is not None:
        exceed &= np.asarray(aoi_mask, dtype=bool)[None, :, :]

    px_counts = exceed.sum(axis=(1, 2))
    active_days = np.flatnonzero(px_counts >= min_pixels)
    if len(active_days) == 0:
        return []

    groups: list[list[int]] = [[int(active_days[0])]]
    for idx in active_days[1:]:
        ti = int(idx)
        if ti - groups[-1][-1] - 1 <= merge_gap_days:
            groups[-1].append(ti)
        else:
            groups.append([ti])

    half = grid.pixel_deg / 2.0
    episodes: list[RainEpisode] = []
    for grp in groups:
        # Día pico: máximo acumulado observado entre los píxeles sobre el umbral en los días del grupo
        best_t = grp[0]
        best_val = -1.0
        n_px_max = 0
        for ti in grp:
            n_px_max = max(n_px_max, int(px_counts[ti]))
            vals_t = acc[ti][exceed[ti]]
            if len(vals_t) > 0:
                vmax = float(np.max(vals_t))
                if vmax > best_val:
                    best_val = vmax
                    best_t = ti

        ey, ex = np.where(exceed[best_t])
        peak_vals = acc[best_t, ey, ex]
        excess = np.maximum(1e-6, peak_vals - thr[ey, ex])
        weights = excess / np.sum(excess)
        p_idx = int(np.argmax(peak_vals))
        py, px = int(ey[p_idx]), int(ex[p_idx])

        centroid_lat = float(np.sum(weights * grid.lats[ey]))
        centroid_lon = float(np.sum(weights * grid.lons[ex]))
        area_km2 = float(
            sum(_pixel_area_km2(float(grid.lats[int(iy)]), grid.pixel_deg) for iy in ey)
        )

        bbox = (
            round(float(np.min(grid.lons[ex]) - half), 5),
            round(float(np.min(grid.lats[ey]) - half), 5),
            round(float(np.max(grid.lons[ex]) + half), 5),
            round(float(np.max(grid.lats[ey]) + half), 5),
        )
        start_d = _to_date(grid.dates[grp[0]])
        end_d = _to_date(grid.dates[grp[-1]])
        peak_d = _to_date(grid.dates[best_t])
        peak_pct = percentile_of(clim, window, py, px, best_val)
        episodes.append(
            RainEpisode(
                id=f"EP-{peak_d:%Y%m%d}-{grid.product}",
                start=start_d,
                end=end_d,
                peak_date=peak_d,
                peak_mm=round(best_val, 2),
                peak_percentile=round(peak_pct, 2),
                n_pixels_max=n_px_max,
                area_km2=round(area_km2, 2),
                centroid_lat=round(centroid_lat, 5),
                centroid_lon=round(centroid_lon, 5),
                bbox=bbox,
                product=grid.product,
                window=int(window),
                percentile=float(percentile),
            )
        )

    episodes.sort(key=lambda ep: ep.peak_date)
    return episodes


@dataclass(frozen=True)
class PointRain:
    """Consulta puntual de lluvia acumulada y su percentil local."""

    lat: float
    lon: float
    date: date
    used_date: date
    product: str
    acc_mm: dict[int, float]
    percentile: dict[int, float]
    pixel: tuple[int, int] | None


def _rolling_at_index(series: np.ndarray, t_idx: int, window: int) -> float:
    i0 = t_idx - window + 1
    if i0 < 0 or t_idx >= len(series):
        return float("nan")
    seg = series[i0 : t_idx + 1]
    if np.any(np.isnan(seg)):
        return float("nan")
    return float(np.sum(seg, dtype=np.float64))


def rain_at(
    grid: RainGrid,
    clim: RainClimatology,
    lat: float,
    lon: float,
    when: date,
    windows: Sequence[int],
    tolerance_days: int = 0,
) -> PointRain:
    """Acumulados y percentiles en ``(lat, lon)`` para ``when`` (con tolerancia opcional ± días)."""
    win_sorted = sorted(int(w) for w in windows)
    px = grid.pixel_index(lat, lon)
    if px is None:
        return PointRain(
            lat=float(lat),
            lon=float(lon),
            date=when,
            used_date=when,
            product=grid.product,
            acc_mm={w: float("nan") for w in win_sorted},
            percentile={w: float("nan") for w in win_sorted},
            pixel=None,
        )

    iy, ix = px
    series = grid.values[:, iy, ix].astype(np.float64)
    d0 = _to_date(grid.dates[0])
    w0 = win_sorted[0]

    best_date = when
    best_idx = (when - d0).days
    best_score = -1.0
    for offset in sorted(range(-tolerance_days, tolerance_days + 1), key=abs):
        cand_d = when + timedelta(days=offset)
        idx = (cand_d - d0).days
        if not 0 <= idx < len(series):
            continue
        val = _rolling_at_index(series, idx, w0)
        if math.isnan(val):
            continue
        if val > best_score:
            best_score = val
            best_date = cand_d
            best_idx = idx

    acc_mm: dict[int, float] = {}
    pcts: dict[int, float] = {}
    if not 0 <= best_idx < len(series):
        for w in win_sorted:
            acc_mm[w] = float("nan")
            pcts[w] = float("nan")
    else:
        for w in win_sorted:
            val = _rolling_at_index(series, best_idx, w)
            acc_mm[w] = val
            pcts[w] = percentile_of(clim, w, iy, ix, val)

    return PointRain(
        lat=float(lat),
        lon=float(lon),
        date=when,
        used_date=best_date,
        product=grid.product,
        acc_mm=acc_mm,
        percentile=pcts,
        pixel=px,
    )


def rain_at_many(
    grid: RainGrid,
    clim: RainClimatology,
    points: Sequence[tuple[str, float, float, date]],
    windows: Sequence[int],
    tolerance_days: int = 0,
) -> list[PointRain]:
    """Evalúa múltiples ``(id, lat, lon, fecha)`` compartiendo la grilla pre-acumulada."""
    win_sorted = sorted(int(w) for w in windows)
    acc_by_w = {w: rolling_sum(grid.values, w).astype(np.float64) for w in win_sorted}
    d0 = _to_date(grid.dates[0])
    n_t = len(grid.dates)
    w0 = win_sorted[0]
    offsets = sorted(range(-tolerance_days, tolerance_days + 1), key=abs)

    results: list[PointRain] = []
    for _, lat, lon, when in points:
        px = grid.pixel_index(lat, lon)
        if px is None:
            results.append(
                PointRain(
                    lat=float(lat),
                    lon=float(lon),
                    date=when,
                    used_date=when,
                    product=grid.product,
                    acc_mm={w: float("nan") for w in win_sorted},
                    percentile={w: float("nan") for w in win_sorted},
                    pixel=None,
                )
            )
            continue

        iy, ix = px
        best_date = when
        best_idx = (when - d0).days
        best_score = -1.0
        for offset in offsets:
            cand_d = when + timedelta(days=offset)
            idx = (cand_d - d0).days
            if not 0 <= idx < n_t:
                continue
            val = float(acc_by_w[w0][idx, iy, ix])
            if math.isnan(val):
                continue
            if val > best_score:
                best_score = val
                best_date = cand_d
                best_idx = idx

        acc_mm: dict[int, float] = {}
        pcts: dict[int, float] = {}
        if not 0 <= best_idx < n_t:
            for w in win_sorted:
                acc_mm[w] = float("nan")
                pcts[w] = float("nan")
        else:
            for w in win_sorted:
                val = float(acc_by_w[w][best_idx, iy, ix])
                acc_mm[w] = val
                pcts[w] = percentile_of(clim, w, iy, ix, val)

        results.append(
            PointRain(
                lat=float(lat),
                lon=float(lon),
                date=when,
                used_date=best_date,
                product=grid.product,
                acc_mm=acc_mm,
                percentile=pcts,
                pixel=px,
            )
        )
    return results


def pair_rain_summary(
    grid: RainGrid,
    clim: RainClimatology,
    lat: float,
    lon: float,
    year_from: int,
    year_to: int,
    window: int = 5,
    *,
    _acc_cache: np.ndarray | None = None,
) -> dict[str, float | int | None]:
    """Resumen de lluvia del periodo ``[year_from-01-01, year_to+1-01-01)`` en ``(lat, lon)``."""
    empty: dict[str, float | int | None] = {
        "max_acc_mm": None,
        "max_percentile": None,
        "days_over_p95": None,
        "total_mm": None,
        "anomaly_pct": None,
    }
    px = grid.pixel_index(lat, lon)
    if px is None:
        return empty
    iy, ix = px

    acc_full = (
        _acc_cache[:, iy, ix]
        if _acc_cache is not None
        else rolling_sum(grid.values[:, iy, ix], window)
    ).astype(np.float64)

    d_start = np.datetime64(f"{year_from}-01-01", "D")
    d_end = np.datetime64(f"{year_to + 1}-01-01", "D")
    mask_pair = (grid.dates >= d_start) & (grid.dates < d_end)
    if not np.any(mask_pair):
        return empty

    acc_pair = acc_full[mask_pair]
    valid_acc = acc_pair[np.isfinite(acc_pair)]
    if len(valid_acc) == 0:
        max_acc = None
        max_pct = None
        days_p95 = None
    else:
        max_acc = float(np.max(valid_acc))
        max_pct = percentile_of(clim, window, iy, ix, max_acc)
        p95_thr = float(clim.quantile_for(window, 95.0)[iy, ix])
        days_p95 = int(np.sum(valid_acc > p95_thr)) if not math.isnan(p95_thr) else None

    daily_pair = grid.values[mask_pair, iy, ix].astype(np.float64)
    total_mm = float(np.nansum(daily_pair)) if np.any(np.isfinite(daily_pair)) else None

    # Anomalía del año final respecto a la media anual base del píxel
    d_final_0 = np.datetime64(f"{year_to}-01-01", "D")
    mask_final = (grid.dates >= d_final_0) & (grid.dates < d_end)
    base_mean = float(clim.annual_mean[iy, ix])
    anom_pct: float | None = None
    if np.any(mask_final) and not math.isnan(base_mean) and base_mean > 0:
        daily_final = grid.values[mask_final, iy, ix].astype(np.float64)
        if np.any(np.isfinite(daily_final)):
            final_total = float(np.nansum(daily_final))
            anom_pct = round(100.0 * (final_total - base_mean) / base_mean, 2)

    return {
        "max_acc_mm": None if max_acc is None else round(max_acc, 2),
        "max_percentile": None if max_pct is None else round(max_pct, 2),
        "days_over_p95": days_p95,
        "total_mm": None if total_mm is None else round(total_mm, 2),
        "anomaly_pct": anom_pct,
    }


def aoi_daily_mean(grid: RainGrid, aoi_mask: np.ndarray | None = None) -> pd.Series:
    """Serie diaria de media espacial dentro del AOI (mm/día)."""
    vals = grid.values.astype(np.float64)
    if aoi_mask is not None:
        m = np.asarray(aoi_mask, dtype=bool)
        if not np.any(m):
            raise ValueError("aoi_mask no cubre ningún píxel.")
        vals = vals[:, m]
    else:
        vals = vals.reshape(len(grid.dates), -1)

    n_valid = np.sum(np.isfinite(vals), axis=1)
    means = np.where(n_valid > 0, np.nansum(vals, axis=1) / np.maximum(1, n_valid), np.nan)
    return pd.Series(means, index=pd.to_datetime(grid.dates), name=grid.product)


def annual_summary(
    grid: RainGrid,
    clim: RainClimatology,
    aoi_mask: np.ndarray | None,
    years: Sequence[int],
    window: int = 5,
) -> pd.DataFrame:
    """Resumen anual cantonal (mm, anomalía vs periodo base, días > P95 y máximo acumulado)."""
    mask = aoi_mask if aoi_mask is not None else np.ones(grid.values.shape[1:], dtype=bool)
    daily = aoi_daily_mean(grid, mask)
    acc = rolling_sum(grid.values, window).astype(np.float64)
    thr95 = clim.quantile_for(window, 95.0).astype(np.float64)
    exceed = np.isfinite(acc) & np.isfinite(thr95[None, :, :]) & (acc > thr95[None, :, :])
    exceed &= mask[None, :, :]
    base_mean = (
        float(np.nanmean(clim.annual_mean[mask]))
        if np.any(np.isfinite(clim.annual_mean[mask]))
        else float("nan")
    )
    prov_date = _to_date(grid.provisional_from) if grid.provisional_from else None

    rows = []
    grid_years = daily.index.year
    for yr in sorted(int(y) for y in years):
        ymask = grid_years == yr
        if not np.any(ymask):
            continue
        yr_series = daily[ymask]
        valid = yr_series.dropna()
        total = float(valid.sum()) if len(valid) > 0 else float("nan")
        anom = (
            None
            if math.isnan(total) or math.isnan(base_mean) or base_mean <= 0
            else round(100.0 * (total - base_mean) / base_mean, 1)
        )
        # Días en que el promedio espacial de excedencias supera 0 (>= 1 píxel o mediana cantonal)
        any_p95_days = int(np.sum(np.sum(exceed[ymask], axis=(1, 2)) >= 1))
        acc_yr = acc[ymask][:, mask]
        max_acc = float(np.nanmax(acc_yr)) if np.any(np.isfinite(acc_yr)) else float("nan")
        d_yr_end = date(yr, 12, 31)
        is_prov = (yr >= date.today().year) or (prov_date is not None and prov_date <= d_yr_end)
        miss_yr = sum(1 for d in grid.missing_days if d.startswith(f"{yr}-"))
        rows.append(
            {
                "anio": yr,
                "producto": grid.product,
                "total_mm": None if math.isnan(total) else round(total, 1),
                "media_base_mm": None if math.isnan(base_mean) else round(base_mean, 1),
                "anomalia_pct": anom,
                "dias_sobre_p95": any_p95_days,
                f"max_{window}d_mm": None if math.isnan(max_acc) else round(max_acc, 1),
                "dias_validos": len(valid),
                "dias_faltantes": miss_yr,
                "provisional": is_prov,
            }
        )
    return pd.DataFrame(rows)


def monthly_climatology_table(
    clim: RainClimatology, aoi_mask: np.ndarray | None = None
) -> pd.DataFrame:
    """Climatología mensual promedio sobre el AOI (mm/mes) para los 12 meses."""
    mask = aoi_mask if aoi_mask is not None else np.ones(clim.annual_mean.shape, dtype=bool)
    rows = []
    for m_idx in range(12):
        sub = clim.monthly_mean[m_idx][mask]
        val = float(np.nanmean(sub)) if np.any(np.isfinite(sub)) else float("nan")
        rows.append(
            {
                "mes": m_idx + 1,
                "nombre_mes": _MONTH_NAMES_ES[m_idx],
                "media_mm": None if math.isnan(val) else round(val, 1),
                "producto": clim.product,
            }
        )
    return pd.DataFrame(rows)


_EPISODE_FIELDS = (
    "id",
    "inicio",
    "fin",
    "pico_fecha",
    "pico_mm",
    "pico_percentil",
    "n_pixeles_max",
    "area_km2",
    "centroide_lat",
    "centroide_lon",
    "bbox",
    "producto",
    "ventana_dias",
    "percentil_umbral",
)


def episodes_to_csv(episodes: Sequence[RainEpisode]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=_EPISODE_FIELDS, lineterminator="\n")
    writer.writeheader()
    for ep in episodes:
        writer.writerow(
            {
                "id": ep.id,
                "inicio": ep.start.isoformat(),
                "fin": ep.end.isoformat(),
                "pico_fecha": ep.peak_date.isoformat(),
                "pico_mm": ep.peak_mm,
                "pico_percentil": ep.peak_percentile,
                "n_pixeles_max": ep.n_pixels_max,
                "area_km2": ep.area_km2,
                "centroide_lat": ep.centroid_lat,
                "centroide_lon": ep.centroid_lon,
                "bbox": ",".join(str(x) for x in ep.bbox),
                "producto": ep.product,
                "ventana_dias": ep.window,
                "percentil_umbral": ep.percentile,
            }
        )
    return buf.getvalue()


def episodes_from_csv(text: str) -> list[RainEpisode]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    episodes: list[RainEpisode] = []
    for row in reader:
        b = tuple(float(x) for x in row["bbox"].split(","))
        episodes.append(
            RainEpisode(
                id=row["id"],
                start=date.fromisoformat(row["inicio"]),
                end=date.fromisoformat(row["fin"]),
                peak_date=date.fromisoformat(row["pico_fecha"]),
                peak_mm=float(row["pico_mm"]),
                peak_percentile=float(row["pico_percentil"]),
                n_pixels_max=int(row["n_pixeles_max"]),
                area_km2=float(row["area_km2"]),
                centroid_lat=float(row["centroide_lat"]),
                centroid_lon=float(row["centroide_lon"]),
                bbox=(b[0], b[1], b[2], b[3]),
                product=row["producto"],
                window=int(row["ventana_dias"]),
                percentile=float(row["percentil_umbral"]),
            )
        )
    return episodes


def point_rain_to_rows(rows: Sequence[PointRain]) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        item: dict[str, Any] = {
            "lat": round(r.lat, 5),
            "lon": round(r.lon, 5),
            "fecha": r.date.isoformat(),
            "fecha_usada": r.used_date.isoformat(),
            "producto": r.product,
            "pixel": "" if r.pixel is None else f"{r.pixel[0]},{r.pixel[1]}",
        }
        for w, val in sorted(r.acc_mm.items()):
            item[f"{r.product}_{w}d_mm"] = None if math.isnan(val) else round(val, 2)
        for w, pct in sorted(r.percentile.items()):
            item[f"{r.product}_{w}d_pct"] = None if math.isnan(pct) else round(pct, 2)
        out.append(item)
    return out


def provenance(
    grid: RainGrid,
    clim: RainClimatology | None,
    cfg: PrecipitationConfig,
    **extra: Any,
) -> dict[str, Any]:
    """Metadatos de trazabilidad exigidos en cada salida de lluvia (D9, §8)."""
    return {
        "generado_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "version_paquete": __version__,
        "producto": grid.product,
        "coleccion": grid.collection_id,
        "resolucion_grados": grid.pixel_deg,
        "convencion_dia": grid.day_convention,
        "periodo_base": list(clim.base) if clim is not None else [cfg.base_inicio, cfg.base_fin],
        "ventanas_dias": list(cfg.ventanas_dias),
        "ventana_episodio_dias": cfg.ventana_episodio_dias,
        "percentil_episodio": cfg.percentil_episodio,
        "provisional_from": grid.provisional_from,
        "rango_fechas": [str(grid.dates[0]), str(grid.dates[-1])],
        "dias_faltantes_n": len(grid.missing_days),
        **extra,
    }


def product_agreement(
    a: RainGrid,
    b: RainGrid,
    aoi_mask_a: np.ndarray | None,
    aoi_mask_b: np.ndarray | None,
    window: int,
    clim_a: RainClimatology | None = None,
    clim_b: RainClimatology | None = None,
    percentile: float = 95.0,
    min_pixels_a: int = 2,
    min_pixels_b: int = 1,
    merge_gap_days: int = 3,
) -> dict[str, Any]:
    """Acuerdo entre dos productos (correlaciones de ``window`` días, cociente y episodios)."""
    s_a = aoi_daily_mean(a, aoi_mask_a).rolling(window).sum()
    s_b = aoi_daily_mean(b, aoi_mask_b).rolling(window).sum()
    joined = pd.concat([s_a.rename("a"), s_b.rename("b")], axis=1).dropna()

    pearson = float(joined["a"].corr(joined["b"], method="pearson")) if len(joined) > 2 else None
    spearman = float(joined["a"].corr(joined["b"], method="spearman")) if len(joined) > 2 else None

    daily_a = aoi_daily_mean(a, aoi_mask_a)
    daily_b = aoi_daily_mean(b, aoi_mask_b)
    common_d = daily_a.dropna().index.intersection(daily_b.dropna().index)
    sum_a = float(daily_a.loc[common_d].sum())
    sum_b = float(daily_b.loc[common_d].sum())
    ratio = None if sum_a <= 0 else sum_b / sum_a

    match_frac: float | None = None
    n_ep_a = 0
    n_ep_b = 0
    if clim_a is not None and clim_b is not None and len(common_d) > 0:
        d0, d1 = common_d.min().date(), common_d.max().date()
        sub_a = a.slice_dates(d0, d1)
        sub_b = b.slice_dates(d0, d1)
        eps_a = detect_episodes(
            sub_a, clim_a, window, percentile, min_pixels_a, merge_gap_days, aoi_mask_a
        )
        eps_b = detect_episodes(
            sub_b, clim_b, window, percentile, min_pixels_b, merge_gap_days, aoi_mask_b
        )
        n_ep_a, n_ep_b = len(eps_a), len(eps_b)
        if eps_a:
            hits = sum(
                1
                for ea in eps_a
                if any(abs((eb.peak_date - ea.peak_date).days) <= 2 for eb in eps_b)
            )
            match_frac = hits / len(eps_a)

    return {
        "producto_a": a.product,
        "producto_b": b.product,
        "ventana_dias": int(window),
        "n_dias_comunes": len(common_d),
        "pearson": None if pearson is None or math.isnan(pearson) else round(pearson, 4),
        "spearman": None if spearman is None or math.isnan(spearman) else round(spearman, 4),
        "cociente_b_sobre_a": None if ratio is None else round(ratio, 3),
        "episodios_a": n_ep_a,
        "episodios_b": n_ep_b,
        "fraccion_episodios_coincidentes": None if match_frac is None else round(match_frac, 3),
    }


def episode_to_event(ep: RainEpisode, radius_km: float | None = None) -> KnownEvent:
    """Convierte un episodio de lluvia en ``KnownEvent`` para análisis óptico/radar (T27)."""
    if radius_km is None:
        min_lon, min_lat, max_lon, max_lat = ep.bbox
        diag_km = sngr.haversine_m(min_lat, min_lon, max_lat, max_lon) / 1000.0
        radius = min(15.0, max(5.0, round(diag_km / 2.0, 2)))
    else:
        radius = min(50.0, max(0.5, float(radius_km)))

    return KnownEvent(
        name=f"Lluvia {ep.peak_date:%Y-%m-%d} ({ep.peak_mm:.0f} mm/{ep.window} d, P{ep.peak_percentile:.0f})",
        date=ep.end,
        lat=ep.centroid_lat,
        lon=ep.centroid_lon,
        radius_km=radius,
        source=f"Episodio {ep.id}, {ep.product}",
    )


def match_episodes_events(
    episodes: Sequence[RainEpisode],
    records: Sequence[sngr.SngrRecord],
    max_days: int = 3,
    max_km: float = 10.0,
) -> list[dict[str, Any]]:
    """Cruza episodios con eventos SNGR dentro de ±``max_days`` y ≤ ``max_km`` (o dentro del bbox)."""
    rows: list[dict[str, Any]] = []
    for ep in episodes:
        min_lon, min_lat, max_lon, max_lat = ep.bbox
        w_start = ep.start - timedelta(days=max_days)
        w_end = ep.end + timedelta(days=max_days)
        matched: list[sngr.SngrRecord] = []
        min_dist_km: float | None = None

        for r in records:
            if not (w_start <= r.date <= w_end):
                continue
            dist_km = sngr.haversine_m(ep.centroid_lat, ep.centroid_lon, r.lat, r.lon) / 1000.0
            in_bbox = (min_lon <= r.lon <= max_lon) and (min_lat <= r.lat <= max_lat)
            if in_bbox or dist_km <= max_km:
                matched.append(r)
                if min_dist_km is None or dist_km < min_dist_km:
                    min_dist_km = dist_km

        rows.append(
            {
                "episodio_id": ep.id,
                "inicio": ep.start.isoformat(),
                "fin": ep.end.isoformat(),
                "pico_fecha": ep.peak_date.isoformat(),
                "pico_mm": ep.peak_mm,
                "pico_percentil": ep.peak_percentile,
                "n_pixeles_max": ep.n_pixels_max,
                "area_km2": ep.area_km2,
                "centroide_lat": ep.centroid_lat,
                "centroide_lon": ep.centroid_lon,
                "n_eventos_sngr": len(matched),
                "sngr_ids": ";".join(r.id for r in matched),
                "dist_min_km": None if min_dist_km is None else round(min_dist_km, 2),
            }
        )
    return rows


def event_vs_control_auc(
    grid: RainGrid,
    clim: RainClimatology,
    records: Sequence[sngr.SngrRecord],
    window: int = 5,
    n_controls: int = 10,
    seed: int = 42,
) -> dict[str, Any]:
    """Evalúa capacidad discriminante (ROC-AUC) entre eventos SNGR y fechas de control por ubicación.

    Reproduce el análisis de ``viabilidad_precipitacion.md`` (§10.1): para cada evento, compara
    el acumulado de ``window`` días hasta su fecha (``tolerancia=0``) contra ``n_controls`` fechas
    al azar del mismo píxel en 2011–2023 separadas > 15 días de cualquier evento.
    """
    d_min = max(_to_date(grid.dates[0]) + timedelta(days=window), date(2011, 1, 1))
    d_max = min(_to_date(grid.dates[-1]), date(2023, 12, 31))
    span = (d_max - d_min).days
    if span <= 30:
        raise ValueError("Rango temporal insuficiente en RainGrid para event_vs_control_auc.")

    event_dates = [r.date for r in records]
    rng = np.random.default_rng(seed)
    query_pts: list[tuple[str, float, float, date]] = []
    meta: list[tuple[int, int]] = []  # (is_event, month)

    for r in records:
        if not (d_min <= r.date <= d_max):
            continue
        query_pts.append((r.id, r.lat, r.lon, r.date))
        meta.append((1, r.date.month))
        added = 0
        attempts = 0
        while added < n_controls and attempts < n_controls * 40:
            attempts += 1
            cand = d_min + timedelta(days=int(rng.integers(0, span)))
            if any(abs((ev_d - cand).days) <= 15 for ev_d in event_dates):
                continue
            query_pts.append((f"{r.id}_c{added}", r.lat, r.lon, cand))
            meta.append((0, cand.month))
            added += 1

    queried = rain_at_many(grid, clim, query_pts, [window], tolerance_days=0)
    ev_vals: list[float] = []
    ev_pcts: list[float] = []
    ctrl_vals: list[float] = []
    ctrl_months: list[int] = []
    for pr, (is_ev, month) in zip(queried, meta, strict=True):
        v = pr.acc_mm[window]
        p = pr.percentile[window]
        if math.isnan(v):
            continue
        if is_ev == 1:
            ev_vals.append(v)
            if not math.isnan(p):
                ev_pcts.append(p)
        else:
            ctrl_vals.append(v)
            ctrl_months.append(month)

    auc_global: float | None = None
    auc_wet: float | None = None
    if ev_vals and ctrl_vals:
        y = [1] * len(ev_vals) + [0] * len(ctrl_vals)
        auc_global = float(roc_auc_score(y, [*ev_vals, *ctrl_vals]))
        wet_ctrls = [
            v for v, m in zip(ctrl_vals, ctrl_months, strict=True) if m in (12, 1, 2, 3, 4, 5)
        ]
        if wet_ctrls:
            auc_wet = float(
                roc_auc_score([1] * len(ev_vals) + [0] * len(wet_ctrls), [*ev_vals, *wet_ctrls])
            )

    pct_p80 = 100.0 * sum(1 for p in ev_pcts if p > 80.0) / len(ev_pcts) if ev_pcts else None
    return {
        "n_events": len(ev_vals),
        "n_controls": len(ctrl_vals),
        "window_days": int(window),
        "median_event_mm": None if not ev_vals else round(float(np.median(ev_vals)), 2),
        "median_control_mm": None if not ctrl_vals else round(float(np.median(ctrl_vals)), 2),
        "auc_global": None if auc_global is None else round(auc_global, 4),
        "auc_dic_may": None if auc_wet is None else round(auc_wet, 4),
        "pct_events_over_p80": None if pct_p80 is None else round(pct_p80, 1),
    }


def station_comparison(
    grid: RainGrid,
    clim: RainClimatology,
    stations_df: pd.DataFrame,
    window: int = 5,
    percentile: float = 95.0,
) -> pd.DataFrame:
    """Compara series diarias de estaciones (p. ej. INAMHI) frente al píxel satélite (§13).

    Espera columnas ``estacion, fecha, lat, lon, mm``.
    """
    required = {"estacion", "fecha", "lat", "lon", "mm"}
    if not required <= set(stations_df.columns):
        raise ValueError(f"stations_df requiere columnas {sorted(required)}.")

    thr = clim.quantile_for(window, percentile)
    acc_grid = rolling_sum(grid.values, window).astype(np.float64)
    d0 = _to_date(grid.dates[0])
    n_t = len(grid.dates)

    rows = []
    for station_name, grp in stations_df.groupby("estacion"):
        lat = float(grp["lat"].iloc[0])
        lon = float(grp["lon"].iloc[0])
        px = grid.pixel_index(lat, lon)
        if px is None:
            continue
        iy, ix = px
        obs_series = pd.Series(
            grp["mm"].astype(float).to_numpy(),
            index=pd.to_datetime(grp["fecha"]),
        ).sort_index()
        sat_series = pd.Series(
            grid.values[:, iy, ix].astype(float),
            index=pd.to_datetime(grid.dates),
        )
        df = pd.DataFrame({"obs": obs_series, "sat": sat_series}).dropna()
        if df.empty:
            continue
        obs_sum = float(df["obs"].sum())
        sat_sum = float(df["sat"].sum())
        bias = None if obs_sum <= 0 else (sat_sum - obs_sum) / obs_sum
        corr_1d = float(df["obs"].corr(df["sat"])) if len(df) > 2 else float("nan")
        r5 = df.rolling(window).sum().dropna()
        corr_5d = float(r5["obs"].corr(r5["sat"])) if len(r5) > 2 else float("nan")

        p_thr = float(thr[iy, ix])
        pod: float | None = None
        far: float | None = None
        if not math.isnan(p_thr):
            obs_ex = r5["obs"] > p_thr
            sat_ex = pd.Series(
                [
                    acc_grid[(dt.date() - d0).days, iy, ix] > p_thr
                    if 0 <= (dt.date() - d0).days < n_t
                    else False
                    for dt in r5.index
                ],
                index=r5.index,
            )
            hits = int((obs_ex & sat_ex).sum())
            misses = int((obs_ex & ~sat_ex).sum())
            fa = int((~obs_ex & sat_ex).sum())
            pod = None if (hits + misses) == 0 else hits / (hits + misses)
            far = None if (hits + fa) == 0 else fa / (hits + fa)

        rows.append(
            {
                "estacion": str(station_name),
                "producto": grid.product,
                "n_dias": len(df),
                "sesgo_relativo": None if bias is None else round(bias, 3),
                "corr_diaria": None if math.isnan(corr_1d) else round(corr_1d, 3),
                f"corr_{window}d": None if math.isnan(corr_5d) else round(corr_5d, 3),
                "pod_p95": None if pod is None else round(pod, 3),
                "far_p95": None if far is None else round(far, 3),
            }
        )
    return pd.DataFrame(rows)
