"""Evaluación de coherencia del umbral (B2 vs B2Z) sin etiquetas (§12).

Calcula a partir de los histogramas de ΔNDVI estable en pares de reserva:
- el umbral aplicado en el mismo par (por celda × clase de pendiente);
- el ``k`` efectivo por celda (``|umbral| / σ_celda``);
- las tasas de excedencia (falsas alarmas en píxeles estables) por celda y zona;
- el bootstrap pareado por bloques espaciales de 5 km y la prueba de Levene;
- métricas de salto y densidad de candidatos en fronteras entre zonas;
- la decisión pre-registrada (``coherente`` / ``no_coherente`` / ``no_concluyente``).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd

from deslizamientos.domain.validation import spatial_block
from deslizamientos.domain.zoning import DEFAULT_SEED, NoiseHistograms, _hist_quantile


@dataclass(frozen=True)
class AppliedThreshold:
    """Umbral aplicado ``[n_cells, n_slope]`` en un par para ``B2`` o ``B2Z``."""

    pair: str
    variant: str
    by_cell_slope: np.ndarray
    sigma_table: tuple[dict[str, Any], ...] = ()


def _weighted_quantile(values: np.ndarray, weights: np.ndarray, q: float) -> float:
    order = np.argsort(values)
    v = values[order]
    w = weights[order]
    cum = np.cumsum(w)
    target = float(q) * float(cum[-1])
    return float(np.interp(target, cum, v))


def applied_threshold(
    hist: NoiseHistograms,
    pair: str,
    labels: np.ndarray | None,
    k: float = 5.5,
    min_drop: float = -0.15,
    min_pixels: int = 2000,
    cell_zone_weights: np.ndarray | None = None,
) -> AppliedThreshold:
    """Calcula el umbral operativo del par ``pair`` (B2 con ``labels=None``, B2Z con ``labels``)."""
    pi = hist.pairs.index(pair)
    n_cells = len(hist.cell_ids)
    n_slopes = len(hist.slope_classes)

    def _sigma_for(cell_mask: np.ndarray, s_idx: int | None) -> tuple[float, int]:
        idxs = np.flatnonzero(cell_mask)
        if len(idxs) == 0:
            return float("nan"), 0
        if s_idx is None:
            comb = np.sum(hist.counts[pi, idxs, :, :], axis=(0, 1))
        else:
            comb = np.sum(hist.counts[pi, idxs, s_idx, :], axis=0)
        tot = int(np.sum(comb))
        if tot < 4:
            return float("nan"), tot
        sig = (_hist_quantile(comb, hist.edges, 0.75) - _hist_quantile(comb, hist.edges, 0.25)) / 1.349
        return float(sig), tot

    all_mask = np.ones(n_cells, dtype=bool)
    global_sig, _ = _sigma_for(all_mask, None)
    if not np.isfinite(global_sig) or global_sig <= 1e-6:
        global_sig = 0.03

    slope_sig = np.empty(n_slopes, dtype=np.float64)
    for si in range(n_slopes):
        sig, cnt = _sigma_for(all_mask, si)
        slope_sig[si] = sig if (cnt >= min_pixels and np.isfinite(sig) and sig > 1e-6) else global_sig

    diag_rows: list[dict[str, Any]] = []
    if labels is None:
        thr_mat = np.broadcast_to(
            np.minimum(min_drop, -k * slope_sig)[None, :], (n_cells, n_slopes)
        ).copy()
        for si, sc in enumerate(hist.slope_classes):
            tot = int(np.sum(hist.counts[pi, :, si, :]))
            diag_rows.append(
                {"zona": 0, "clase_pendiente": int(sc), "sigma": round(float(slope_sig[si]), 6), "n_estables": tot, "respaldo": False}
            )
        return AppliedThreshold(pair=pair, variant="B2", by_cell_slope=thr_mat, sigma_table=tuple(diag_rows))

    lbl = np.asarray(labels, dtype=int)
    zones = sorted(set(lbl.tolist()))
    z_idx_map = {z: i for i, z in enumerate(zones)}
    zone_sig = np.empty((len(zones), n_slopes), dtype=np.float64)
    for zi, z in enumerate(zones):
        z_mask = lbl == z
        for si, sc in enumerate(hist.slope_classes):
            sig, cnt = _sigma_for(z_mask, si)
            used_fb = False
            if cnt >= min_pixels and np.isfinite(sig) and sig > 1e-6:
                zone_sig[zi, si] = sig
            else:
                zone_sig[zi, si] = slope_sig[si]
                used_fb = True
            diag_rows.append(
                {
                    "zona": int(z),
                    "clase_pendiente": int(sc),
                    "sigma": round(float(zone_sig[zi, si]), 6),
                    "n_estables": cnt,
                    "respaldo": used_fb,
                }
            )

    if cell_zone_weights is not None:
        W_z = np.asarray(cell_zone_weights, dtype=np.float64)
        w_sum = np.maximum(np.sum(W_z, axis=1, keepdims=True), 1e-9)
        sig_cell = (W_z / w_sum) @ zone_sig
    else:
        sig_cell = np.array([zone_sig[z_idx_map[int(lbl[ci])]] for ci in range(n_cells)])

    thr_mat = np.minimum(min_drop, -k * sig_cell)
    return AppliedThreshold(pair=pair, variant="B2Z", by_cell_slope=thr_mat, sigma_table=tuple(diag_rows))


def effective_k(
    hist: NoiseHistograms,
    thr: AppliedThreshold,
    min_pixels_cell: int = 500,
    labels: np.ndarray | None = None,
    cell_coords: Mapping[str, tuple[float, float]] | None = None,
    block_km: float = 5.0,
) -> pd.DataFrame:
    """Tabla por celda × clase de pendiente con ``k_ef = |umbral| / σ_celda`` (§12.3)."""
    pi = hist.pairs.index(thr.pair)
    rows: list[dict[str, Any]] = []
    for ci, cid in enumerate(hist.cell_ids):
        zona = 1 if labels is None else int(labels[ci])
        if cell_coords is not None and cid in cell_coords:
            lat, lon = cell_coords[cid]
            blk = spatial_block(lat, lon, block_km)
        else:
            lat, lon = float("nan"), float("nan")
            blk = str(cid)
        for si, sc in enumerate(hist.slope_classes):
            c1d = hist.counts[pi, ci, si, :]
            cnt = int(np.sum(c1d))
            if cnt < min_pixels_cell:
                continue
            sig = (_hist_quantile(c1d, hist.edges, 0.75) - _hist_quantile(c1d, hist.edges, 0.25)) / 1.349
            if not np.isfinite(sig) or sig <= 1e-6:
                continue
            umbral = float(thr.by_cell_slope[ci, si])
            rows.append(
                {
                    "celda": cid,
                    "clase": int(sc),
                    "zona": zona,
                    "bloque": blk,
                    "lat": lat,
                    "lon": lon,
                    "sigma_celda": float(sig),
                    "umbral": umbral,
                    "k_ef": float(abs(umbral) / sig),
                    "n_estables": cnt,
                }
            )
    return pd.DataFrame(rows)


def exceedance_by_cell(
    hist: NoiseHistograms,
    thr: AppliedThreshold,
    labels: np.ndarray | None = None,
    cell_coords: Mapping[str, tuple[float, float]] | None = None,
    block_km: float = 5.0,
) -> pd.DataFrame:
    """Tasa de excedencia ponderada por celda sobre los píxeles estables del par."""
    pi = hist.pairs.index(thr.pair)
    rows: list[dict[str, Any]] = []
    for ci, cid in enumerate(hist.cell_ids):
        zona = 1 if labels is None else int(labels[ci])
        if cell_coords is not None and cid in cell_coords:
            lat, lon = cell_coords[cid]
            blk = spatial_block(lat, lon, block_km)
        else:
            lat, lon = float("nan"), float("nan")
            blk = str(cid)
        num, den = 0.0, 0
        for si, sc in enumerate(hist.slope_classes):
            cnt = int(np.sum(hist.counts[pi, ci, si, :]))
            if cnt <= 0:
                continue
            rate = hist.exceed_rate(ci, pi, sc, float(thr.by_cell_slope[ci, si]))
            if np.isfinite(rate):
                num += rate * cnt
                den += cnt
        if den > 0:
            rows.append(
                {
                    "celda": cid,
                    "zona": zona,
                    "bloque": blk,
                    "lat": lat,
                    "lon": lon,
                    "tasa_excedencia": float(num / den),
                    "n_estables": den,
                }
            )
    return pd.DataFrame(rows)


def coherence_summary(k_ef: pd.DataFrame, exc: pd.DataFrame) -> dict[str, Any]:
    """Métricas de coherencia (§12.3 #1–3) para un par y variante."""
    if k_ef.empty:
        iqr_k, frac_lt4, frac_gt8 = float("nan"), float("nan"), float("nan")
        med_by_zone: dict[int, float] = {}
        iqr_by_zone: dict[int, float] = {}
    else:
        kv = k_ef["k_ef"].to_numpy(dtype=np.float64)
        kw = k_ef["n_estables"].to_numpy(dtype=np.float64)
        iqr_k = _weighted_quantile(kv, kw, 0.75) - _weighted_quantile(kv, kw, 0.25)
        frac_lt4 = float(np.average(kv < 4.0, weights=kw))
        frac_gt8 = float(np.average(kv > 8.0, weights=kw))
        med_by_zone = {}
        iqr_by_zone = {}
        for z, grp in k_ef.groupby("zona"):
            gv = grp["k_ef"].to_numpy(dtype=np.float64)
            gw = grp["n_estables"].to_numpy(dtype=np.float64)
            med_by_zone[int(z)] = round(_weighted_quantile(gv, gw, 0.50), 4)
            iqr_by_zone[int(z)] = round(
                _weighted_quantile(gv, gw, 0.75) - _weighted_quantile(gv, gw, 0.25), 4
            )

    if exc.empty:
        cv_cell, frac_3x, cv_zone = float("nan"), float("nan"), float("nan")
    else:
        rv = exc["tasa_excedencia"].to_numpy(dtype=np.float64)
        rw = exc["n_estables"].to_numpy(dtype=np.float64)
        mean_r = float(np.average(rv, weights=rw))
        var_r = float(np.average((rv - mean_r) ** 2, weights=rw))
        cv_cell = math.sqrt(var_r) / mean_r if mean_r > 1e-12 else 0.0
        med_r = float(np.median(rv))
        frac_3x = float(np.mean(rv > 3.0 * med_r)) if med_r > 0 else float(np.mean(rv > 0))
        z_rates = [
            float(np.average(grp["tasa_excedencia"], weights=grp["n_estables"]))
            for _, grp in exc.groupby("zona")
        ]
        if len(z_rates) > 1 and float(np.mean(z_rates)) > 1e-12:
            cv_zone = float(np.std(z_rates) / np.mean(z_rates))
        else:
            cv_zone = 0.0

    return {
        "iqr_k_ef": round(float(iqr_k), 6) if np.isfinite(iqr_k) else float("nan"),
        "frac_k_ef_lt4": round(float(frac_lt4), 6) if np.isfinite(frac_lt4) else float("nan"),
        "frac_k_ef_gt8": round(float(frac_gt8), 6) if np.isfinite(frac_gt8) else float("nan"),
        "cv_excedencia": round(float(cv_cell), 6) if np.isfinite(cv_cell) else float("nan"),
        "frac_celdas_3x": round(float(frac_3x), 6) if np.isfinite(frac_3x) else float("nan"),
        "cv_entre_zonas": round(float(cv_zone), 6) if np.isfinite(cv_zone) else float("nan"),
        "med_k_ef_por_zona": med_by_zone,
        "iqr_k_ef_por_zona": iqr_by_zone,
    }


def paired_block_bootstrap(
    df_b2: pd.DataFrame,
    df_b2z: pd.DataFrame,
    stat: Callable[[pd.DataFrame], float],
    block_km: float = 5.0,
    n: int = 1000,
    seed: int = DEFAULT_SEED,
) -> tuple[float, float, float]:
    """Bootstrap pareado por bloques espaciales para ``stat(B2Z) - stat(B2)``."""
    del block_km
    diff_obs = float(stat(df_b2z) - stat(df_b2))
    col_blk = "bloque" if "bloque" in df_b2.columns and "bloque" in df_b2z.columns else "celda"
    blocks = sorted(set(df_b2[col_blk].tolist()) | set(df_b2z[col_blk].tolist()))
    if not blocks or n <= 0:
        return diff_obs, diff_obs, diff_obs

    g2 = {b: grp for b, grp in df_b2.groupby(col_blk)}
    gz = {b: grp for b, grp in df_b2z.groupby(col_blk)}
    rng = np.random.default_rng(seed)
    n_b = len(blocks)
    diffs: list[float] = []
    for _ in range(n):
        picked = rng.integers(0, n_b, size=n_b)
        b_names = [blocks[int(i)] for i in picked]
        s2 = pd.concat([g2[b] for b in b_names if b in g2], ignore_index=True)
        sz = pd.concat([gz[b] for b in b_names if b in gz], ignore_index=True)
        if s2.empty or sz.empty:
            continue
        diffs.append(float(stat(sz) - stat(s2)))

    if not diffs:
        return diff_obs, diff_obs, diff_obs
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return round(diff_obs, 6), round(float(lo), 6), round(float(hi), 6)


def levene_log_k_ef(k_ef: pd.DataFrame) -> dict[str, float | None]:
    """Prueba de Brown-Forsythe (Levene con mediana) de ``log(k_ef)`` entre zonas."""
    from scipy.stats import levene

    groups = [
        np.log(grp["k_ef"].to_numpy(dtype=np.float64))
        for _, grp in k_ef.groupby("zona")
        if len(grp) >= 2
    ]
    if len(groups) < 2:
        return {"stat": None, "p_value": None}
    stat_v, p_val = levene(*groups, center="median")
    return {"stat": round(float(stat_v), 4), "p_value": float(p_val)}


def border_metrics(
    threshold_img_profiles: pd.DataFrame,
    candidates: gpd.GeoDataFrame | None,
    zones: gpd.GeoDataFrame,
    band_m: float = 1000.0,
) -> dict[str, float | None]:
    """Salto medio de umbral en fronteras y densidad de candidatos en banda de 1 km."""
    salto = None
    if not threshold_img_profiles.empty:
        salto = round(
            float(
                np.nanmean(
                    np.abs(
                        threshold_img_profiles["umbral_a"].to_numpy(dtype=float)
                        - threshold_img_profiles["umbral_b"].to_numpy(dtype=float)
                    )
                )
            ),
            6,
        )

    dens_ratio = None
    if candidates is not None and not zones.empty:
        z_utm = zones.to_crs("EPSG:32617")
        aoi_union = z_utm.geometry.union_all()
        geoms = z_utm.geometry.tolist()
        shared_lines = []
        for i in range(len(geoms)):
            for j in range(i + 1, len(geoms)):
                inter = geoms[i].boundary.intersection(geoms[j].boundary)
                if not inter.is_empty and inter.length > 1.0:
                    shared_lines.append(inter)
        if shared_lines:
            from shapely.ops import unary_union

            border_zone = unary_union(shared_lines).buffer(band_m).intersection(aoi_union)
            interior_zone = aoi_union.difference(border_zone)
            b_area = float(border_zone.area) / 1e6
            i_area = float(interior_zone.area) / 1e6
            if b_area > 0 and i_area > 0 and not candidates.empty:
                c_utm = candidates.to_crs("EPSG:32617")
                c_union = c_utm.geometry.union_all()
                cand_b = float(c_union.intersection(border_zone).area) / 1e6
                cand_i = float(c_union.intersection(interior_zone).area) / 1e6
                d_b = cand_b / b_area
                d_i = cand_i / i_area
                dens_ratio = round(d_b / d_i, 4) if d_i > 1e-9 else (1.0 if d_b == 0 else float("inf"))
            elif b_area > 0 and i_area > 0:
                dens_ratio = 1.0

    return {"salto_borde_medio": salto, "densidad_borde_vs_interior": dens_ratio}


def decide(summary_by_pair: Mapping[str, Mapping[str, Any]], protocol: Mapping[str, Any]) -> str:
    """Decisión pre-registrada §12.6: ``coherente``, ``no_coherente`` o ``no_concluyente``."""
    rules = protocol["ruido_y_coherencia"]["regla_decision"]
    iqr_sup_max = float(rules["ic_iqr_max_sup"])
    cv_sup_max = float(rules["ic_cv_max_sup"])
    edge_max = float(rules["max_densidad_borde_ratio"])
    sngr_drop_min = -float(rules["max_caida_sngr_pp"])

    verdicts: list[bool] = []
    for info in summary_by_pair.values():
        iqr_ic = info["iqr_k_ef_ic95"]
        cv_ic = info["cv_excedencia_ic95"]
        c1 = float(iqr_ic[2]) < iqr_sup_max
        c2 = float(cv_ic[2]) <= cv_sup_max
        edge = info.get("densidad_borde_vs_interior")
        c3 = True if edge is None else float(edge) <= edge_max
        sngr_diff = info.get("recall_sngr_diff_min_zona")
        c4 = True if sngr_diff is None else float(sngr_diff) >= sngr_drop_min
        verdicts.append(c1 and c2 and c3 and c4)

    if not verdicts:
        return "no_concluyente"
    if all(verdicts):
        return "coherente"
    if not any(verdicts):
        return "no_coherente"
    return "no_concluyente"
