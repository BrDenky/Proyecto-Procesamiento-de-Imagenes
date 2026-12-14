"""Métodos candidatos de zonificación (R0, R1 y M1–M7) con interfaz unificada.

Firmas verificadas de ``pygeoda 0.1.3`` (``help()`` en ``.venv``)::

    pygeoda.open(data_source) -> geoda
    pygeoda.read_gal(file_path: str, id_vec: Sequence[str]) -> Weight
    pygeoda.rook_weights(geoda_obj, **kwargs) -> Weight
    pygeoda.queen_weights(geoda_obj, **kwargs) -> Weight
    pygeoda.skater(
        k: int, w: Weight, data: list | DataFrame,
        bound_variable=..., min_bound: float=...,
        scale_method: str='raw', distance_method: str='euclidean',
        random_seed: int=..., cpu_threads: int=...,
    ) -> dict
    pygeoda.redcap(
        k: int, w: Weight, data: list | DataFrame, method: str,
        bound_variable=..., min_bound: float=...,
        scale_method: str='raw', distance_method: str='euclidean',
        random_seed: int=..., cpu_threads: int=...,
    ) -> dict
    # method en redcap: 'fullorder-wardlinkage', 'fullorder-completelinkage', etc.
    pygeoda.maxp_tabu(
        w: Weight, data: list | DataFrame,
        bound_variable: tuple, min_bound: float, tabu_length: int=10,
        conv_tabu: int=10, iterations: int=99, init_regions=...,
        scale_method: str='raw', distance_method: str='euclidean',
        random_seed: int=..., cpu_threads: int=...,
    ) -> dict

Las dependencias pesadas (``pygeoda``, ``spopt``, ``libpysal``) se importan dentro de las
funciones que las necesitan para no requerirlas al abrir la app ni en pruebas básicas.
"""

from __future__ import annotations

import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import sparse

from deslizamientos.domain.zoning import (
    DEFAULT_SEED,
    FeatureMatrix,
    Grid,
    check_no_forbidden_columns,
    postprocess,
)


@dataclass(frozen=True)
class MethodRun:
    """Resultado completo de una corrida individual de zonificación."""

    method: str
    params: Mapping[str, Any]
    seed: int | None
    labels: np.ndarray
    raw_labels: np.ndarray
    extra: Mapping[str, Any]


def _build_gal_file(W: sparse.csr_matrix, path: Path) -> list[str]:
    """Escribe una matriz dispersa simétrica como archivo GAL para ``pygeoda.read_gal``."""
    n = W.shape[0]
    ids = [str(i) for i in range(n)]
    lines = [f"0 {n} cell idx"]
    for i in range(n):
        nbrs = [int(j) for j in W[i].indices if int(j) != i]
        lines.append(f"{i} {len(nbrs)}")
        lines.append(" ".join(str(j) for j in nbrs))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ids


def _run_pygeoda_region(
    kind: str,
    X_sub: np.ndarray,
    W_sub: sparse.csr_matrix,
    areas_sub: np.ndarray,
    params: Mapping[str, Any],
    seed: int,
) -> np.ndarray:
    import pygeoda

    data_cols = [X_sub[:, j].astype(float).tolist() for j in range(X_sub.shape[1])]
    bounds_vec = [float(a) for a in areas_sub.tolist()]
    min_bound = float(params.get("min_area_km2", 100.0))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        gal_path = Path(td) / "weights.gal"
        ids = _build_gal_file(W_sub, gal_path)
        w = pygeoda.read_gal(str(gal_path), ids)
        if kind == "M4":
            res = pygeoda.skater(
                int(params["k"]),
                w,
                data_cols,
                bound_variable=bounds_vec,
                min_bound=min_bound,
                scale_method="raw",
                random_seed=seed,
                cpu_threads=1,
            )
        elif kind == "M5":
            linkage = str(params.get("linkage", "fullorder-wardlinkage"))
            res = pygeoda.redcap(
                int(params["k"]),
                w,
                data_cols,
                linkage,
                bound_variable=bounds_vec,
                min_bound=min_bound,
                scale_method="raw",
                random_seed=seed,
                cpu_threads=1,
            )
        elif kind == "M6":
            solver = str(params.get("solver", "tabu")).lower()
            iters = int(params.get("iterations", 99))
            if solver == "greedy":
                res = pygeoda.maxp_greedy(
                    w,
                    data_cols,
                    bounds_vec,
                    min_bound,
                    iterations=iters,
                    scale_method="raw",
                    random_seed=seed,
                    cpu_threads=1,
                )
            else:
                res = pygeoda.maxp_tabu(
                    w,
                    data_cols,
                    bounds_vec,
                    min_bound,
                    tabu_length=int(params.get("tabu_length", 10)),
                    conv_tabu=int(params.get("conv_tabu", 10)),
                    iterations=iters,
                    scale_method="raw",
                    random_seed=seed,
                    cpu_threads=1,
                )
        else:
            raise ValueError(f"Método pygeoda desconocido: {kind!r}")
        clusters = np.asarray(res["Clusters"], dtype=int)
        del w
    # En pygeoda algunas celdas desconectadas raramente reciben <= 0: asignar al vecino más cercano
    if np.any(clusters <= 0):
        pos = np.flatnonzero(clusters > 0)
        neg = np.flatnonzero(clusters <= 0)
        if len(pos) > 0:
            for ni in neg:
                d = np.linalg.norm(X_sub[pos] - X_sub[ni], axis=1)
                clusters[ni] = clusters[pos[int(np.argmin(d))]]
        else:
            clusters = np.ones_like(clusters)
    return clusters


def _r0_labels(df_raw: pd.DataFrame) -> np.ndarray:
    """R0: vertiente × franja altitudinal (< 1500 / 1500–3300 / > 3300) fusionada en 4 zonas."""
    elev = pd.to_numeric(df_raw["elev_med"], errors="coerce").to_numpy(dtype=float)
    vert = pd.to_numeric(df_raw["vertiente"], errors="coerce").round().to_numpy(dtype=int)
    raw = np.empty(len(df_raw), dtype=int)
    for i, (v, e) in enumerate(zip(vert, elev, strict=True)):
        if e > 3300.0:
            raw[i] = 4  # Páramo-volcán
        elif v >= 1:
            raw[i] = 3  # Valle interandino
        elif e >= 1500.0:
            raw[i] = 2  # Intag montano
        else:
            raw[i] = 1  # Subtropical occidental
    return raw


def _vertiente_restricted_graph(
    W: sparse.csr_matrix, df_raw: pd.DataFrame, active: np.ndarray, grid: Grid
) -> sparse.csr_matrix:
    """Restringe el grafo para no unir celdas de distinta vertiente, reconectando cada cuenca."""
    from deslizamientos.domain.zoning import _connect_components

    vert = pd.to_numeric(df_raw["vertiente"], errors="coerce").round().to_numpy(dtype=int)
    cent = grid.cells.geometry.centroid
    xs = cent.x.to_numpy(dtype=float)
    ys = cent.y.to_numpy(dtype=float)

    coo = W.tocoo()
    keep = active[coo.row] & active[coo.col] & (vert[coo.row] == vert[coo.col])
    edges_r = coo.row[keep].tolist()
    edges_c = coo.col[keep].tolist()
    # Reconectar cada subgrafo de vertiente por separado
    act_idx = np.flatnonzero(active)
    for v_val in sorted(set(vert[act_idx].tolist())):
        v_mask = active & (vert == v_val)
        W_v, _ = _connect_components(edges_r.copy(), edges_c.copy(), xs, ys, mask=v_mask)
        v_coo = W_v.tocoo()
        v_keep = v_mask[v_coo.row] & v_mask[v_coo.col]
        edges_r.extend(v_coo.row[v_keep].tolist())
        edges_c.extend(v_coo.col[v_keep].tolist())
    n = W.shape[0]
    out = sparse.csr_matrix((np.ones(len(edges_r), dtype=np.int8), (edges_r, edges_c)), shape=(n, n))
    return (out + out.T).astype(bool).astype(np.int8).tocsr()


def run_method(
    method: str,
    fm: FeatureMatrix,
    grid: Grid,
    W: sparse.csr_matrix,
    params: Mapping[str, Any],
    seed: int | None = None,
    *,
    df_raw: pd.DataFrame | None = None,
    snic_data: Mapping[str, Any] | None = None,
) -> MethodRun:
    """Ejecuta cualquier método R0, R1 o M1–M7 sobre la malla y aplica posproceso Z5."""
    t0 = time.perf_counter()
    check_no_forbidden_columns(fm.columns, context=f"run_method({method})")
    if df_raw is not None:
        check_no_forbidden_columns(list(df_raw.columns), context=f"run_method({method}, df_raw)")

    n = len(grid.cells)
    water = (
        grid.cells["es_agua"].to_numpy(dtype=bool)
        if "es_agua" in grid.cells.columns
        else np.zeros(n, dtype=bool)
    )
    active = ~water
    act_idx = np.flatnonzero(active)
    X_act = fm.X[act_idx]
    areas_act = grid.cells["area_km2_aoi"].to_numpy(dtype=np.float64)[act_idx]

    # Asegurar matriz activa conexa
    from deslizamientos.domain.zoning import _connect_components

    cent = grid.cells.geometry.centroid
    coo = W.tocoo()
    mask_e = active[coo.row] & active[coo.col]
    W_full_act, _ = _connect_components(
        coo.row[mask_e].tolist(),
        coo.col[mask_e].tolist(),
        cent.x.to_numpy(dtype=float),
        cent.y.to_numpy(dtype=float),
        mask=active,
    )
    W_act = W_full_act[act_idx][:, act_idx]

    eff_seed = int(DEFAULT_SEED if seed is None else seed)
    raw_act = np.ones(len(act_idx), dtype=int)
    extra: dict[str, Any] = {}
    min_area = float(params.get("min_area_km2", 100.0))

    if method == "R1":
        raw_act = np.ones(len(act_idx), dtype=int)
    elif method == "R0":
        src = df_raw if df_raw is not None else grid.cells
        raw_all = _r0_labels(src)
        raw_act = raw_all[act_idx]
    elif method == "M1":
        from sklearn.cluster import KMeans

        km = KMeans(n_clusters=int(params["k"]), n_init=50, random_state=eff_seed)
        raw_act = km.fit_predict(X_act) + 1
    elif method == "M2":
        from sklearn.mixture import GaussianMixture

        gmm = GaussianMixture(
            n_components=int(params["k"]),
            covariance_type=str(params.get("covariance_type", "full")),
            n_init=5,
            reg_covar=1e-5,
            random_state=eff_seed,
        )
        raw_act = gmm.fit_predict(X_act) + 1
        post_act = gmm.predict_proba(X_act)
        post_full = np.zeros((n, post_act.shape[1]), dtype=np.float32)
        post_full[act_idx] = post_act.astype(np.float32)
        extra["posteriors"] = post_full
        extra["bic"] = float(gmm.bic(X_act))
    elif method == "M3":
        from sklearn.cluster import AgglomerativeClustering

        W_ward = W_act
        if params.get("vertiente_hard") and df_raw is not None:
            W_vr = _vertiente_restricted_graph(W, df_raw, active, grid)
            W_ward = W_vr[act_idx][:, act_idx]
        # Si vertiente_hard genera dos componentes desconectados para k deseado, Ward los maneja bien
        ward = AgglomerativeClustering(
            n_clusters=int(params["k"]), linkage="ward", connectivity=W_ward
        )
        raw_act = ward.fit_predict(X_act) + 1
        extra["children"] = ward.children_
    elif method in ("M4", "M5", "M6"):
        raw_act = _run_pygeoda_region(method, X_act, W_act, areas_act, params, eff_seed)
        if method == "M6":
            extra["k_raw"] = len(set(raw_act.tolist()))
    elif method == "M7":
        from sklearn.cluster import AgglomerativeClustering

        if snic_data is None:
            raise ValueError("M7 requiere snic_data con X_sp, W_sp y cell_to_sp.")
        X_sp = np.asarray(snic_data["X_sp"], dtype=np.float64)
        W_sp = snic_data["W_sp"]
        cell_to_sp = np.asarray(snic_data["cell_to_sp"], dtype=int)
        k_req = min(int(params["k"]), len(X_sp))
        ward = AgglomerativeClustering(n_clusters=k_req, linkage="ward", connectivity=W_sp)
        sp_labels = ward.fit_predict(X_sp) + 1
        raw_act = sp_labels[cell_to_sp[act_idx]]
        extra["n_superpixels"] = len(X_sp)
    else:
        raise ValueError(f"Método de zonificación desconocido: {method!r}")

    raw_full = np.zeros(n, dtype=int)
    raw_full[act_idx] = raw_act
    if method == "R1":
        final_labels = np.ones(n, dtype=int)
        post_info = {
            "n_zones_before": 1,
            "n_zones_after": 1,
            "n_merges": 0,
            "frac_reassigned": 0.0,
            "n_water_cells": int(np.sum(water)),
        }
    else:
        final_labels, post_info = postprocess(raw_full, grid, W, min_area_km2=min_area, X=fm.X)

    extra.update(post_info)
    extra["elapsed_s"] = round(time.perf_counter() - t0, 4)
    return MethodRun(
        method=method,
        params=dict(params),
        seed=seed,
        labels=final_labels,
        raw_labels=raw_full,
        extra=extra,
    )


def method_grid(protocol: Mapping[str, Any]) -> list[tuple[str, dict[str, Any], int | None]]:
    """Despliega la rejilla completa de combinaciones ``(method, params, seed)`` de §7.2."""
    m_cfg = protocol["metodos"]
    master_seed = int(protocol.get("semilla_maestra", DEFAULT_SEED))
    items: list[tuple[str, dict[str, Any], int | None]] = []

    if "R1" in m_cfg:
        items.append(("R1", {"features": "F1"}, None))
    if "R0" in m_cfg:
        items.append(("R0", {"features": "F1"}, None))

    if "M1" in m_cfg:
        cfg = m_cfg["M1"]
        for feat in cfg["features"]:
            for k in cfg["k"]:
                for s_i in range(int(cfg["n_seeds"])):
                    items.append(("M1", {"features": feat, "k": int(k)}, master_seed + s_i))

    if "M2" in m_cfg:
        cfg = m_cfg["M2"]
        for feat in cfg["features"]:
            for cov in cfg["covariance_type"]:
                for k in cfg["k"]:
                    for s_i in range(int(cfg["n_seeds"])):
                        items.append(
                            (
                                "M2",
                                {"features": feat, "k": int(k), "covariance_type": str(cov)},
                                master_seed + 100 + s_i,
                            )
                        )

    if "M3" in m_cfg:
        cfg = m_cfg["M3"]
        for feat in cfg["features"]:
            for conn in cfg["connectivity"]:
                for vh in cfg["vertiente_hard"]:
                    for k in cfg["k"]:
                        items.append(
                            (
                                "M3",
                                {
                                    "features": feat,
                                    "k": int(k),
                                    "connectivity": str(conn),
                                    "vertiente_hard": bool(vh),
                                },
                                master_seed,
                            )
                        )

    if "M4" in m_cfg:
        cfg = m_cfg["M4"]
        for feat in cfg["features"]:
            for ma in cfg["min_area_km2"]:
                for k in cfg["k"]:
                    items.append(
                        ("M4", {"features": feat, "k": int(k), "min_area_km2": float(ma)}, master_seed)
                    )

    if "M5" in m_cfg:
        cfg = m_cfg["M5"]
        for feat in cfg["features"]:
            for lnk in cfg["linkage"]:
                for ma in cfg["min_area_km2"]:
                    for k in cfg["k"]:
                        items.append(
                            (
                                "M5",
                                {
                                    "features": feat,
                                    "k": int(k),
                                    "linkage": str(lnk),
                                    "min_area_km2": float(ma),
                                },
                                master_seed,
                            )
                        )

    if "M6" in m_cfg:
        cfg = m_cfg["M6"]
        extra_m6: dict[str, Any] = {}
        if "solver" in cfg:
            extra_m6["solver"] = str(cfg["solver"])
        if "iterations" in cfg:
            extra_m6["iterations"] = int(cfg["iterations"])
        for feat in cfg["features"]:
            for ma in cfg["min_area_km2"]:
                for s_i in range(int(cfg["n_seeds"])):
                    items.append(
                        (
                            "M6",
                            {"features": feat, "min_area_km2": float(ma), **extra_m6},
                            master_seed + 200 + s_i,
                        )
                    )

    if "M7" in m_cfg:
        cfg = m_cfg["M7"]
        for feat in cfg["features"]:
            for sz in cfg["snic_size"]:
                for k in cfg["k"]:
                    items.append(
                        ("M7", {"features": feat, "snic_size": int(sz), "k": int(k)}, master_seed)
                    )

    return items
