"""Motor paralelo de comparación de métodos de zonificación (Fases Z4–Z6).

Invocado tanto desde ``deslizamientos zonas comparar`` como desde
``resultados/zonificacion/comparar_metodos.py`` para que el ``spawn`` de procesos
en Windows importe siempre funciones serializables del paquete ``deslizamientos``.
"""

from __future__ import annotations

import gc
import hashlib
import json
import pickle
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np
import pandas as pd
from scipy import sparse
from scipy.cluster.hierarchy import dendrogram
from sklearn.metrics import adjusted_rand_score

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from deslizamientos.config import load_settings
from deslizamientos.domain.runlog import run_metadata
from deslizamientos.domain.zoning import (
    DEFAULT_SEED,
    FeatureMatrix,
    Grid,
    _connect_components,
    apply_features,
    bootstrap_cell_stability,
    check_no_forbidden_columns,
    default_feature_specs,
    grid_from_geojson,
    homogeneity,
    load_noise_histograms,
    load_protocol,
    medoid_run_index,
    noise_utility,
    prepare_features,
    shape_metrics,
    stability,
)
from deslizamientos.domain.zoning_methods import method_grid, run_method

_WORKER_STATE: dict[str, Any] = {}
_EVAL_STATE: dict[str, Any] = {}


def _combo_id(method: str, params: Mapping[str, Any]) -> str:
    payload = json.dumps(params, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(f"{method}:{payload}".encode()).hexdigest()[:8]
    return f"{method}_{digest}"


def _combo_key(method: str, params: Mapping[str, Any]) -> tuple[str, str]:
    return method, json.dumps(params, sort_keys=True, ensure_ascii=False)


def _init_worker(state: dict[str, Any]) -> None:
    global _WORKER_STATE
    _WORKER_STATE = state


def _run_single_task(task: tuple[str, dict[str, Any], int | None]) -> dict[str, Any]:
    method, params, seed = task
    st_dict = _WORKER_STATE
    feat = str(params.get("features", "F1"))
    fm: FeatureMatrix = st_dict["fm"][feat]
    conn = str(params.get("connectivity", "rook"))
    W = st_dict["W"][conn]
    snic_data = None
    if method == "M7":
        sz = int(params["snic_size"])
        raw_snic = st_dict["snic"][sz]
        cell_to_sp = raw_snic["cell_to_sp"]
        n_sp = int(raw_snic["n_sp"])
        X_sp = np.zeros((n_sp, fm.X.shape[1]), dtype=np.float64)
        mu_global = np.mean(fm.X, axis=0)
        for sp_i in range(n_sp):
            m = cell_to_sp == sp_i
            X_sp[sp_i] = np.mean(fm.X[m], axis=0) if np.any(m) else mu_global
        snic_data = {"X_sp": X_sp, "W_sp": raw_snic["W_sp"], "cell_to_sp": cell_to_sp}

    run = run_method(
        method,
        fm,
        st_dict["grid"],
        W,
        params,
        seed=seed,
        df_raw=st_dict["df_raw"],
        snic_data=snic_data,
    )
    post = run.extra.get("posteriors") if method == "M2" else None
    return {
        "method": method,
        "params": dict(params),
        "seed": seed,
        "labels": run.labels,
        "raw_labels": run.raw_labels,
        "extra": {k: v for k, v in run.extra.items() if k not in ("posteriors", "children")},
        "posteriors": post,
    }


def _init_eval_worker(state: dict[str, Any]) -> None:
    global _EVAL_STATE
    _EVAL_STATE = state


def _eval_combo_task(task: dict[str, Any]) -> dict[str, Any]:
    st = _EVAL_STATE
    method = str(task["method"])
    params = dict(task["params"])
    run_id = str(task["run_id"])
    labels = np.asarray(task["labels"], dtype=int)
    extra = dict(task["extra"])
    feat = str(params.get("features", "F1"))
    conn = str(params.get("connectivity", "rook"))
    fm: FeatureMatrix = st["fm"][feat]
    grid: Grid = st["grid"]
    W_map = st["W"]
    df_raw: pd.DataFrame = st["df_raw"]
    corr_dir = Path(st["corr_dir"])
    medoids: dict[tuple[str, str], np.ndarray] = st["medoids"]
    sens_500 = st["sens_500"]
    sens_temp = st["sens_temp"]
    water_mask: np.ndarray = st["water_mask"]
    r0_labels = st["r0_labels"]
    hist = st["hist"]
    hist_perm = st["hist_perm"]
    bootstrap_reps = int(st["bootstrap_reps"])
    master_seed = int(st["master_seed"])
    snic_bundle = st["snic"]

    pd.DataFrame({"cell_id": grid.cells["cell_id"].astype(str), "zona": labels}).to_csv(
        corr_dir / f"{run_id}.csv", index=False
    )
    (corr_dir / f"{run_id}.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "method": method,
                "params": params,
                "seed_medoid": task["seed_medoid"],
                "n_seeds": int(task["n_seeds"]),
                "extra": {k: v for k, v in extra.items() if k != "children"},
            },
            ensure_ascii=False,
            indent=2,
            default=lambda obj: obj.tolist() if hasattr(obj, "tolist") else str(obj),
        ),
        encoding="utf-8",
    )
    if task.get("posteriors") is not None:
        np.save(corr_dir / f"{run_id}_posteriors.npy", task["posteriors"])

    hom = homogeneity(fm.X, labels)
    shp = shape_metrics(grid, labels)
    seed_ari = float(task["seed_ari"])
    n_seeds = int(task["n_seeds"])

    if method in ("R1", "R0") or bootstrap_reps <= 0:
        boot_ari = 1.0
    elif method == "M6" and float(extra.get("elapsed_s", 0.0)) > 8.0:
        boot_ari = seed_ari
    elif method == "M7":
        sz = int(params["snic_size"])
        raw_snic = snic_bundle[sz]
        c2sp = raw_snic["cell_to_sp"]
        n_sp = int(raw_snic["n_sp"])
        W_sp = raw_snic["W_sp"]

        def _fit_boot_m7(
            keep_idx: np.ndarray, *, _k: int = int(params["k"])
        ) -> np.ndarray:
            from sklearn.cluster import AgglomerativeClustering

            X_sp_sub = np.zeros((n_sp, fm.X.shape[1]), dtype=np.float64)
            mu_k = np.mean(fm.X[keep_idx], axis=0)
            keep_sp = c2sp[keep_idx]
            for sp_i in range(n_sp):
                m_i = keep_sp == sp_i
                X_sp_sub[sp_i] = np.mean(fm.X[keep_idx[m_i]], axis=0) if np.any(m_i) else mu_k
            ward = AgglomerativeClustering(n_clusters=min(_k, n_sp), linkage="ward", connectivity=W_sp)
            sp_lbl = ward.fit_predict(X_sp_sub) + 1
            return sp_lbl[keep_sp]

        boot_ari = bootstrap_cell_stability(
            fm.X, labels, _fit_boot_m7, n_reps=bootstrap_reps, sample_frac=0.8, seed=master_seed
        )
    else:
        W_full_conn = W_map[conn]
        cent_all = grid.cells.geometry.centroid
        xs_all = cent_all.x.to_numpy(dtype=float)
        ys_all = cent_all.y.to_numpy(dtype=float)

        def _fit_boot(
            keep_idx: np.ndarray,
            *,
            _m: str = method,
            _p: dict = params,
            _s: int | None = task["seed_medoid"],
            _f: str = feat,
        ) -> np.ndarray:
            g_sub = Grid(cells=grid.cells.iloc[keep_idx].reset_index(drop=True), size_m=grid.size_m)
            w_coo = W_full_conn[keep_idx][:, keep_idx].tocoo()
            w_sub, _ = _connect_components(
                w_coo.row.tolist(), w_coo.col.tolist(), xs_all[keep_idx], ys_all[keep_idx]
            )
            df_sub = df_raw.iloc[keep_idx].reset_index(drop=True)
            fm_sub = FeatureMatrix(
                X=st["fm"][_f].X[keep_idx],
                cell_ids=tuple(st["fm"][_f].cell_ids[int(ii)] for ii in keep_idx),
                columns=st["fm"][_f].columns,
                transform=st["fm"][_f].transform,
                spec=st["fm"][_f].spec,
            )
            return run_method(_m, fm_sub, g_sub, w_sub, _p, seed=_s, df_raw=df_sub).labels

        boot_ari = bootstrap_cell_stability(
            fm.X, labels, _fit_boot, n_reps=bootstrap_reps, sample_frac=0.8, seed=master_seed
        )

    feat_aris: list[float] = []
    for other_f in ("F1", "F2", "F3"):
        if other_f == feat:
            continue
        o_key = _combo_key(method, {**params, "features": other_f})
        if o_key in medoids:
            feat_aris.append(float(adjusted_rand_score(labels, medoids[o_key])))
    ari_feat = round(float(np.mean(feat_aris)), 6) if feat_aris else 1.0

    ari_500m = float("nan")
    if sens_500 is not None and method not in ("R1", "M6", "M7"):
        try:
            r5 = run_method(
                method,
                sens_500["fm"][feat],
                sens_500["grid"],
                sens_500["W"][conn],
                params,
                seed=task["seed_medoid"],
                df_raw=sens_500["df"],
            )
            l5_1km = _majority_1km_labels(r5.labels, sens_500["map_to_1km"], len(grid.cells))
            ari_500m = round(float(adjusted_rand_score(labels[~water_mask], l5_1km[~water_mask])), 6)
        except Exception:
            ari_500m = float("nan")

    ari_temporal = float("nan")
    if sens_temp is not None and method not in ("R1", "R0", "M7"):
        try:
            rt1 = run_method(
                method,
                sens_temp["fm1"][feat],
                grid,
                W_map[conn],
                params,
                seed=task["seed_medoid"],
                df_raw=sens_temp["df1"],
            )
            rt2 = run_method(
                method,
                sens_temp["fm2"][feat],
                grid,
                W_map[conn],
                params,
                seed=task["seed_medoid"],
                df_raw=sens_temp["df2"],
            )
            ari_temporal = round(float(adjusted_rand_score(rt1.labels, rt2.labels)), 6)
        except Exception:
            ari_temporal = float("nan")

    ari_parts = [
        v
        for v in (seed_ari if n_seeds > 1 else None, boot_ari, ari_feat, ari_500m, ari_temporal)
        if v is not None and np.isfinite(v)
    ]
    estab_media = round(float(np.mean(ari_parts)), 6) if ari_parts else 1.0
    stab_core = round(float(min(seed_ari, boot_ari) if n_seeds > 1 else boot_ari), 6)

    lbl_for_hist = labels[hist_perm] if hist_perm is not None else labels
    nu = noise_utility(
        hist,
        lbl_for_hist,
        st["train_pairs"],
        st["val_pairs"],
        k=float(st["k_ad"]),
        min_drop=float(st["min_drop"]),
        min_pixels=int(st["min_px"]),
        min_pixels_cell=int(st["min_px_cell"]),
    )

    ari_r0 = round(float(adjusted_rand_score(labels, r0_labels)), 6) if r0_labels is not None else float("nan")
    gc.collect()
    return {
        "run_id": run_id,
        "method": method,
        "features": feat,
        "k_param": params.get("k"),
        "min_area_param_km2": params.get("min_area_km2", 100.0),
        "connectivity": conn,
        "vertiente_hard": bool(params.get("vertiente_hard", False)),
        "params_json": json.dumps(params, sort_keys=True, ensure_ascii=False),
        "k_raw": extra.get("k_raw", shp["k_eff"]),
        "k_eff": shp["k_eff"],
        "min_zone_km2": shp["min_zone_km2"],
        "polsby_popper": shp["polsby_popper"],
        "size_ratio": shp["size_ratio"],
        "r2": hom["r2"],
        "silhouette": hom["silhouette"],
        "ch": hom["ch"],
        "db": hom["db"],
        "frac_reassigned": float(task["mean_reass"]),
        "seed_ari": seed_ari,
        "boot_ari": boot_ari,
        "ari_feat": ari_feat,
        "ari_500m": ari_500m,
        "ari_temporal": ari_temporal,
        "stability_ari": stab_core,
        "estabilidad_media": estab_media,
        "ari_vs_r0": ari_r0,
        **nu,
        "n_seeds": n_seeds,
        "elapsed_s": float(task["mean_elapsed"]),
    }


def _load_snic_bundle(folder: Path, grid: Grid) -> dict[int, dict[str, Any]]:
    bundles: dict[int, dict[str, Any]] = {}
    for sz in (10, 20):
        npz_path = folder / f"snic_size{sz}.npz"
        if not npz_path.exists():
            continue
        arrs = np.load(npz_path, allow_pickle=False)
        W_sp = sparse.csr_matrix(
            (arrs["w_data"], arrs["w_indices"], arrs["w_indptr"]),
            shape=tuple(int(x) for x in arrs["w_shape"]),
        )
        c2sp = np.asarray(arrs["cell_to_sp"], dtype=int)
        if len(c2sp) == len(grid.cells):
            bundles[sz] = {"W_sp": W_sp, "cell_to_sp": c2sp, "n_sp": int(W_sp.shape[0])}
    return bundles


def _write_pca_loadings(fm_by_feat: Mapping[str, FeatureMatrix], out_csv: Path) -> None:
    rows: list[dict[str, Any]] = []
    for feat, fm in fm_by_feat.items():
        comps = fm.transform.get("pca_components")
        ratios = fm.transform.get("pca_explained_variance_ratio") or []
        if comps is None:
            continue
        for pc_i, vec in enumerate(comps, start=1):
            rec: dict[str, Any] = {
                "conjunto": feat,
                "componente": f"PC{pc_i}",
                "varianza_explicada": ratios[pc_i - 1] if pc_i - 1 < len(ratios) else None,
            }
            for col_name, loading in zip(fm.columns, vec, strict=True):
                rec[col_name] = round(float(loading), 6)
            rows.append(rec)
    if rows:
        pd.DataFrame(rows).to_csv(out_csv, index=False)


def _save_dendrograms(
    fm_by_feat: Mapping[str, FeatureMatrix],
    W_map: Mapping[str, sparse.csr_matrix],
    grid: Grid,
    fig_dir: Path,
) -> None:
    from sklearn.cluster import AgglomerativeClustering

    fig_dir.mkdir(parents=True, exist_ok=True)
    water = (
        grid.cells["es_agua"].to_numpy(dtype=bool)
        if "es_agua" in grid.cells.columns
        else np.zeros(len(grid.cells), dtype=bool)
    )
    act_idx = np.flatnonzero(~water)
    for feat, fm in fm_by_feat.items():
        W_act = W_map["rook"][act_idx][:, act_idx]
        ward = AgglomerativeClustering(n_clusters=4, linkage="ward", connectivity=W_act, compute_distances=True)
        ward.fit(fm.X[act_idx])
        counts = np.zeros(ward.children_.shape[0])
        n_samples = len(act_idx)
        for i, merge in enumerate(ward.children_):
            cur = 0
            for ch in merge:
                cur += 1 if ch < n_samples else counts[ch - n_samples]
            counts[i] = cur
        z_mat = np.column_stack([ward.children_, ward.distances_, counts]).astype(float)
        fig, ax = plt.subplots(figsize=(8.5, 4.0), dpi=150)
        dendrogram(z_mat, truncate_mode="lastp", p=20, ax=ax, color_threshold=None)
        ax.set_title(f"Dendrograma Ward contiguo ({feat}, rook) — últimos 20 nodos")
        ax.set_xlabel("Subárbol / tamaño de clúster")
        ax.set_ylabel("Distancia Ward")
        fig.tight_layout()
        fig.savefig(fig_dir / f"dendrograma_{feat}_rook.png")
        plt.close(fig)


def _map_500m_to_1km(grid_500: Grid, grid_1km: Grid) -> np.ndarray:
    size_500 = grid_500.cells
    c_1km = grid_1km.cells[["cell_id", "geometry"]].copy()
    c_1km["idx_1km"] = np.arange(len(c_1km))
    cent_500 = size_500[["cell_id"]].copy()
    cent_500["geometry"] = size_500.geometry.centroid
    cent_500["idx_500"] = np.arange(len(size_500))
    cent_500 = cent_500.set_geometry("geometry").set_crs(grid_500.cells.crs)
    joined = (
        cent_500.sjoin(c_1km[["idx_1km", "geometry"]], how="left", predicate="within")
        .drop_duplicates(subset=["idx_500"])
        .sort_values("idx_500")
    )
    out = np.full(len(size_500), -1, dtype=int)
    vals = joined["idx_1km"].to_numpy()
    xs1 = c_1km.geometry.centroid.x.to_numpy(dtype=float)
    ys1 = c_1km.geometry.centroid.y.to_numpy(dtype=float)
    xs5 = cent_500.geometry.x.to_numpy(dtype=float)
    ys5 = cent_500.geometry.y.to_numpy(dtype=float)
    for i, v in enumerate(vals):
        if pd.notna(v):
            out[i] = int(v)
        else:
            d2 = (xs1 - xs5[i]) ** 2 + (ys1 - ys5[i]) ** 2
            out[i] = int(np.argmin(d2))
    return out


def _majority_1km_labels(labels_500: np.ndarray, map_500_to_1km: np.ndarray, n_1km: int) -> np.ndarray:
    out = np.ones(n_1km, dtype=int)
    by_1km: dict[int, list[int]] = defaultdict(list)
    for l5, i1 in zip(labels_500.tolist(), map_500_to_1km.tolist(), strict=True):
        if i1 >= 0:
            by_1km[i1].append(int(l5))
    for i1, lst in by_1km.items():
        vals, cnts = np.unique(lst, return_counts=True)
        out[i1] = int(vals[int(np.argmax(cnts))])
    return out


def _align_table_to_grid(df: pd.DataFrame, grid: Grid) -> pd.DataFrame:
    df_c = df.copy()
    df_c["cell_id"] = df_c["cell_id"].astype(str)
    order = pd.DataFrame({"cell_id": grid.cells["cell_id"].astype(str)})
    merged = order.merge(df_c, on="cell_id", how="left")
    if merged["elev_med"].isna().any():
        raise ValueError("La tabla de variables tiene celdas de la malla sin filas.")
    return merged


def run_comparison(
    folder: Path,
    protocol: Mapping[str, Any],
    methods: Sequence[str] | None = None,
    workers: int = 4,
    bootstrap_reps: int = 30,
) -> Path:
    """Ejecuta la comparación completa R0, R1, M1–M7 y guarda corridas y métricas."""
    folder = Path(folder)
    grid = grid_from_geojson(json.loads((folder / "malla_1km.geojson").read_text(encoding="utf-8")), 1000)
    df_raw = _align_table_to_grid(pd.read_csv(folder / "variables_celdas_1km.csv"), grid)
    check_no_forbidden_columns(list(df_raw.columns), context="comparar_metodos(variables_celdas_1km)")
    grid_cells = grid.cells.copy()
    grid_cells["elev_med"] = pd.to_numeric(df_raw["elev_med"], errors="coerce").to_numpy()
    grid = Grid(cells=grid_cells, size_m=grid.size_m, island_links=grid.island_links)

    specs = default_feature_specs(protocol)
    fm_by_feat = {name: prepare_features(df_raw, spec) for name, spec in specs.items()}
    _write_pca_loadings(fm_by_feat, folder / "pca_cargas.csv")

    W_map = {
        "rook": grid.adjacency("rook"),
        "queen": grid.adjacency("queen"),
    }
    snic_bundle = _load_snic_bundle(folder, grid)
    hist = load_noise_histograms(folder / "ruido", include_reserve=False)

    if list(hist.cell_ids) != list(grid.cells["cell_id"].astype(str)):
        cid_pos = {cid: i for i, cid in enumerate(grid.cells["cell_id"].astype(str))}
        hist_perm = [cid_pos[cid] for cid in hist.cell_ids]
    else:
        hist_perm = None

    items = method_grid(protocol)
    wanted_key: tuple[str, ...] | None = None
    if methods:
        wanted = {m.strip().upper() for m in methods if m.strip()}
        wanted_key = tuple(sorted(wanted))
        items = [t for t in items if t[0].upper() in wanted]
    items = [t for t in items if t[0] != "M7" or int(t[1]["snic_size"]) in snic_bundle]

    base_proto_path = folder / "protocolo.json"
    v2_proto_path = folder / "protocolo_v2.json"
    base_sha = load_protocol(base_proto_path)[1] if base_proto_path.exists() else None
    active_sha = load_protocol(v2_proto_path)[1] if v2_proto_path.exists() else base_sha
    proto_sig = (active_sha, wanted_key)

    ckpt_path = folder / ".z45_checkpoint.pkl"
    partial_path = folder / ".z6_partial.jsonl"
    corr_dir = folder / "corridas"
    corr_dir.mkdir(parents=True, exist_ok=True)

    loaded_ckpt = None
    if ckpt_path.exists():
        try:
            cand_ckpt = pickle.loads(ckpt_path.read_bytes())
            if cand_ckpt.get("proto_sig") == proto_sig:
                loaded_ckpt = cand_ckpt
        except Exception:
            loaded_ckpt = None

    if loaded_ckpt is not None:
        eval_tasks = loaded_ckpt["eval_tasks"]
        medoids_labels = loaded_ckpt["medoids_labels"]
        r0_labels = loaded_ckpt["r0_labels"]
        has_m3 = bool(loaded_ckpt["has_m3"])
        total_runs = int(loaded_ckpt["total_runs"])
        print(
            f"[Z4-Z5] Recuperado checkpoint con {len(eval_tasks)} combinaciones ({total_runs} corridas).",
            flush=True,
        )
    else:
        t_grid = time.perf_counter()
        print(f"[Z4-Z5] Ejecutando {len(items)} corridas en {workers} procesos…", flush=True)
        state = {"fm": fm_by_feat, "W": W_map, "grid": grid, "df_raw": df_raw, "snic": snic_bundle}
        if workers > 1 and len(items) > 1:
            results = []
            with ProcessPoolExecutor(
                max_workers=int(workers),
                initializer=_init_worker,
                initargs=(state,),
            ) as pool:
                futs = [pool.submit(_run_single_task, it) for it in items]
                for done_i, fut in enumerate(as_completed(futs), 1):
                    results.append(fut.result())
                    if done_i % 250 == 0 or done_i == len(items):
                        print(
                            f"[Z4-Z5] Corridas completadas: {done_i}/{len(items)} ({time.perf_counter() - t_grid:.1f} s)",
                            flush=True,
                        )
        else:
            _init_worker(state)
            results = [_run_single_task(it) for it in items]

        grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for res in results:
            grouped[_combo_key(res["method"], res["params"])].append(res)

        r0_key = _combo_key("R0", {"features": "F1"})
        r0_labels = grouped[r0_key][0]["labels"] if r0_key in grouped else None
        has_m3 = any(r["method"] == "M3" for r in results)
        total_runs = len(results)

        medoids_labels = {}
        eval_tasks = []
        for key, runs in sorted(grouped.items(), key=lambda kv: (kv[0][0], kv[0][1])):
            method, _ = key
            m_idx = medoid_run_index([r["labels"] for r in runs])
            rep = runs[m_idx]
            medoids_labels[key] = np.asarray(rep["labels"], dtype=np.int16)
            seed_ari = stability([r["labels"] for r in runs]) if len(runs) > 1 else 1.0
            mean_elapsed = round(float(np.mean([r["extra"].get("elapsed_s", 0.0) for r in runs])), 4)
            mean_reass = round(float(np.mean([r["extra"].get("frac_reassigned", 0.0) for r in runs])), 6)
            eval_tasks.append(
                {
                    "method": method,
                    "params": rep["params"],
                    "run_id": _combo_id(method, rep["params"]),
                    "labels": rep["labels"],
                    "extra": rep["extra"],
                    "posteriors": rep.get("posteriors"),
                    "seed_medoid": rep["seed"],
                    "seed_ari": seed_ari,
                    "mean_elapsed": mean_elapsed,
                    "mean_reass": mean_reass,
                    "n_seeds": len(runs),
                }
            )
        ckpt_path.write_bytes(
            pickle.dumps(
                {
                    "proto_sig": proto_sig,
                    "eval_tasks": eval_tasks,
                    "medoids_labels": medoids_labels,
                    "r0_labels": r0_labels,
                    "has_m3": has_m3,
                    "total_runs": total_runs,
                }
            )
        )

    sens_500: dict[str, Any] | None = None
    m500_path = folder / "malla_500m.geojson"
    v500_path = folder / "variables_celdas_500m.csv"
    if m500_path.exists() and v500_path.exists():
        g500 = grid_from_geojson(json.loads(m500_path.read_text(encoding="utf-8")), 500)
        df500 = _align_table_to_grid(pd.read_csv(v500_path), g500)
        g5_cells = g500.cells.copy()
        g5_cells["elev_med"] = pd.to_numeric(df500["elev_med"], errors="coerce").to_numpy()
        g500 = Grid(cells=g5_cells, size_m=500)
        fm500 = {
            name: FeatureMatrix(
                X=apply_features(df500, fm_by_feat[name], specs[name]),
                cell_ids=tuple(df500["cell_id"].astype(str)),
                columns=fm_by_feat[name].columns,
                transform=fm_by_feat[name].transform,
                spec=specs[name],
            )
            for name in specs
        }
        sens_500 = {
            "grid": g500,
            "df": df500,
            "fm": fm500,
            "W": {"rook": g500.adjacency("rook"), "queen": g500.adjacency("queen")},
            "map_to_1km": _map_500m_to_1km(g500, grid),
        }

    sens_temp: dict[str, Any] | None = None
    t1_path = folder / "variables_celdas_1km_2018_2021.csv"
    t2_path = folder / "variables_celdas_1km_2022_2025.csv"
    if t1_path.exists() and t2_path.exists():
        df_t1 = _align_table_to_grid(pd.read_csv(t1_path), grid)
        df_t2 = _align_table_to_grid(pd.read_csv(t2_path), grid)
        sens_temp = {
            "df1": df_t1,
            "df2": df_t2,
            "fm1": {
                name: FeatureMatrix(
                    X=apply_features(df_t1, fm_by_feat[name], specs[name]),
                    cell_ids=fm_by_feat[name].cell_ids,
                    columns=fm_by_feat[name].columns,
                    transform=fm_by_feat[name].transform,
                    spec=specs[name],
                )
                for name in specs
            },
            "fm2": {
                name: FeatureMatrix(
                    X=apply_features(df_t2, fm_by_feat[name], specs[name]),
                    cell_ids=fm_by_feat[name].cell_ids,
                    columns=fm_by_feat[name].columns,
                    transform=fm_by_feat[name].transform,
                    spec=specs[name],
                )
                for name in specs
            },
        }

    train_pairs = protocol["pares"]["entrenamiento"]
    val_pairs = protocol["pares"]["validacion"]
    rc_cfg = protocol["ruido_y_coherencia"]
    k_ad = float(rc_cfg["k_adaptativo"])
    min_drop = float(rc_cfg["adaptive_min_drop"])
    min_px = int(rc_cfg["sigma_min_pixeles"])
    min_px_cell = int(rc_cfg.get("min_pixels_cell", 200))
    master_seed = int(protocol.get("semilla_maestra", DEFAULT_SEED))
    water_mask = (
        grid.cells["es_agua"].to_numpy(dtype=bool)
        if "es_agua" in grid.cells.columns
        else np.zeros(len(grid.cells), dtype=bool)
    )

    done_rows_by_id: dict[str, dict[str, Any]] = {}
    if partial_path.exists():
        for line in partial_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                done_rows_by_id[str(rec["run_id"])] = rec
            except Exception:
                pass
    pending_tasks = [t for t in eval_tasks if str(t["run_id"]) not in done_rows_by_id]

    t_eval = time.perf_counter()
    print(
        f"[Z6] Evaluando {len(pending_tasks)}/{len(eval_tasks)} combinaciones pendientes "
        f"(bootstrap + sensibilidad + C4)…",
        flush=True,
    )
    eval_state = {
        "fm": fm_by_feat,
        "W": W_map,
        "grid": grid,
        "df_raw": df_raw,
        "snic": snic_bundle,
        "water_mask": water_mask,
        "sens_500": sens_500,
        "sens_temp": sens_temp,
        "hist": hist,
        "hist_perm": hist_perm,
        "r0_labels": r0_labels,
        "medoids": medoids_labels,
        "train_pairs": train_pairs,
        "val_pairs": val_pairs,
        "k_ad": k_ad,
        "min_drop": min_drop,
        "min_px": min_px,
        "min_px_cell": min_px_cell,
        "master_seed": master_seed,
        "bootstrap_reps": bootstrap_reps,
        "corr_dir": str(corr_dir),
    }

    rows: list[dict[str, Any]] = list(done_rows_by_id.values())
    eval_workers = min(int(workers), 4)
    if pending_tasks:
        with partial_path.open("a", encoding="utf-8") as p_fh:
            if eval_workers > 1 and len(pending_tasks) > 1:
                done_i = 0
                for start in range(0, len(pending_tasks), 40):
                    chunk = pending_tasks[start : start + 40]
                    with ProcessPoolExecutor(
                        max_workers=eval_workers,
                        initializer=_init_eval_worker,
                        initargs=(eval_state,),
                    ) as pool:
                        futs = [pool.submit(_eval_combo_task, t) for t in chunk]
                        for fut in as_completed(futs):
                            done_i += 1
                            row = fut.result()
                            rows.append(row)
                            p_fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                            p_fh.flush()
                            if done_i % 40 == 0 or done_i == len(pending_tasks):
                                print(
                                    f"[Z6] Evaluaciones completadas: {len(rows)}/{len(eval_tasks)} "
                                    f"({time.perf_counter() - t_eval:.1f} s)",
                                    flush=True,
                                )
            else:
                _init_eval_worker(eval_state)
                for done_i, t in enumerate(pending_tasks, 1):
                    row = _eval_combo_task(t)
                    rows.append(row)
                    p_fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                    p_fh.flush()
                    if done_i % 50 == 0 or done_i == len(pending_tasks):
                        print(
                            f"[Z6] Evaluaciones completadas: {len(rows)}/{len(eval_tasks)} "
                            f"({time.perf_counter() - t_eval:.1f} s)",
                            flush=True,
                        )

    out_csv = folder / "metricas_metodos.csv"
    df_out = pd.DataFrame(rows).sort_values(["method", "run_id"]).reset_index(drop=True)
    df_out.to_csv(out_csv, index=False)

    settings = load_settings()
    (folder / "metricas_metodos.json").write_text(
        json.dumps(
            run_metadata(
                settings,
                protocolo_sha256=active_sha,
                protocolo_base_sha256=base_sha,
                version_protocolo=2 if v2_proto_path.exists() else 1,
                combinaciones=len(df_out),
                corridas_totales=total_runs,
            ),
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )

    if has_m3:
        _save_dendrograms(fm_by_feat, W_map, grid, folder / "figuras")

    ckpt_path.unlink(missing_ok=True)
    partial_path.unlink(missing_ok=True)
    return out_csv
