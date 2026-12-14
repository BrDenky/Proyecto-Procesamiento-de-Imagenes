"""Implementación de los subcomandos ``deslizamientos zonas ...`` y gráficos QC/Z7/Z9."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd
from shapely.geometry import Point, shape

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from deslizamientos import store
from deslizamientos.config import Settings, ZoningConfig, load_settings
from deslizamientos.domain import sngr
from deslizamientos.domain import zoning_select as zsel
from deslizamientos.domain.geometry import geometry_of
from deslizamientos.domain.quality import Quality, YearPair, classify_years, consecutive_pairs
from deslizamientos.domain.runlog import run_metadata
from deslizamientos.domain.validation import SLOPE_BINS
from deslizamientos.domain.zoning import (
    DEFAULT_SEED,
    METHOD_COMPLEXITY_ORDER,
    RESERVE_PAIRS,
    NoiseHistograms,
    _hist_quantile,
    _pair_slug,
    build_grid,
    check_no_forbidden_columns,
    default_feature_specs,
    default_protocol,
    flag_water,
    grid_from_geojson,
    grid_to_geojson,
    impute_missing_by_neighbors,
    interpolate_rain,
    load_noise_histograms,
    load_protocol,
    prepare_features,
    save_noise_histograms,
    score_and_rank,
    validate_physical_ranges,
    write_protocol,
)
from deslizamientos.domain.zoning_eval import (
    applied_threshold,
    border_metrics,
    coherence_summary,
    decide,
    effective_k,
    exceedance_by_cell,
    levene_log_k_ef,
    paired_block_bootstrap,
)

log = logging.getLogger("deslizamientos")
WORKING_CRS = "EPSG:32617"


def _load_settings_from_args(args: argparse.Namespace) -> Settings:
    settings = load_settings(getattr(args, "config", None))
    if getattr(args, "proyecto", None):
        settings = settings.with_project(args.proyecto)
    return settings


def _active_protocol(folder: Path) -> tuple[dict[str, Any], str, str | None]:
    """Carga ``protocolo_v2.json`` si existe; de lo contrario ``protocolo.json``."""
    v2 = folder / "protocolo_v2.json"
    base = folder / "protocolo.json"
    base_sha = load_protocol(base)[1] if base.exists() else None
    if v2.exists():
        proto, sha = load_protocol(v2)
        return proto, sha, proto.get("protocolo_base_sha256", base_sha)
    if base.exists():
        proto, sha = load_protocol(base)
        return proto, sha, sha
    return default_protocol(), "", None


def _grid_paths(folder: Path, size_m: int) -> tuple[Path, Path]:
    tag = "1km" if int(size_m) == 1000 else f"{int(size_m)}m"
    return folder / f"malla_{tag}.geojson", folder / f"variables_celdas_{tag}.csv"


def _usable_pairs_for_protocol(settings: Settings) -> list[str]:
    """Determina pares usables desde cobertura cacheada si existe, o usa 2019–2025."""
    try:
        from deslizamientos.app import services

        aoi_path = settings.aoi.shapefile_path()
        stamp = aoi_path.stat().st_mtime if aoi_path.exists() else None
        aoi_key_cache = store.path_for("aoi", ((settings.aoi, settings.gee.project, stamp), []))
        if aoi_key_cache.exists():
            aoi = store._read(aoi_key_cache)
            cov_s = services._only(settings, "periodo", "sentinel2", "calidad")
            cov_p = store.path_for("cobertura", ((cov_s, aoi.key), []))
            if cov_p.exists():
                covs = store._read(cov_p)
                quals = classify_years(covs, settings.calidad)
                pairs = consecutive_pairs(quals, include_caution=True)
                if pairs:
                    return [p.label for p in pairs]
    except Exception:
        pass
    return [
        "2019→2020",
        "2020→2021",
        "2021→2022",
        "2022→2023",
        "2023→2024",
        "2024→2025",
    ]


def cmd_zonas_protocolo(args: argparse.Namespace) -> int:
    settings = _load_settings_from_args(args)
    folder = Path(args.carpeta)
    pairs = _usable_pairs_for_protocol(settings)
    proto = default_protocol(usable_pairs=pairs, seed=DEFAULT_SEED)
    sha_path, digest = write_protocol(folder / "protocolo.json", proto)
    print(f"Protocolo pre-registrado: {folder / 'protocolo.json'}")
    print(f"SHA-256 ({sha_path.name}): {digest}")
    print(f"UTC: {proto['fecha_creacion_utc']} · pares: {proto['pares']}")
    return 0


def cmd_zonas_malla(args: argparse.Namespace) -> int:
    from deslizamientos.gee.aoi import resolve_aoi

    settings = _load_settings_from_args(args)
    folder = Path(args.carpeta)
    folder.mkdir(parents=True, exist_ok=True)
    aoi = resolve_aoi(settings.aoi)
    grid = build_grid(aoi.geojson, size_m=int(args.celda), min_frac=float(args.min_frac))
    malla_path, _ = _grid_paths(folder, grid.size_m)
    malla_path.write_text(json.dumps(grid_to_geojson(grid), ensure_ascii=False), encoding="utf-8")

    _, proto_sha, _ = _active_protocol(folder)
    if not (folder / "protocolo.json").exists() and not (folder / "protocolo_v2.json").exists():
        proto_sha = None
    meta = run_metadata(
        settings,
        protocolo_sha256=proto_sha,
        size_m=grid.size_m,
        n_celdas=len(grid.cells),
        area_km2_total=round(float(grid.cells["area_km2_aoi"].sum()), 2),
        islas_conectadas=[list(lk) for lk in grid.island_links],
        aoi_description=aoi.description,
    )
    malla_path.with_suffix(".json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(
        f"Malla {grid.size_m} m escrita en {malla_path} "
        f"({len(grid.cells)} celdas, {grid.cells['area_km2_aoi'].sum():.1f} km², "
        f"{len(grid.island_links)} puentes de isla)"
    )
    return 0


@store.disk_cached("zonas_variables")
def _cached_ee_cell_features(
    settings: Settings,
    aoi_key: str,
    size_m: int,
    years: tuple[int, ...],
    batch_size: int,
    cell_records: tuple[tuple[str, str], ...],
) -> pd.DataFrame:
    from deslizamientos.app import services
    from deslizamientos.gee import zoning as gee_zoning

    del size_m, cell_records
    # Reconstruir GeoDataFrame desde AOI o malla temporal llamante mediante atributo adjunto
    grid_obj = _CURRENT_GRID_REF["grid"]
    aoi_geom = services.get_aoi(aoi_key).to_ee()
    return gee_zoning.cell_features(grid_obj, settings, aoi_geom, years=years, batch_size=batch_size)


_CURRENT_GRID_REF: dict[str, Any] = {}


def _save_variable_plots(
    grid: Any, df: pd.DataFrame, out_dir: Path, corr_df: pd.DataFrame
) -> None:
    var_dir = out_dir / "figuras" / "variables"
    var_dir.mkdir(parents=True, exist_ok=True)
    merged = grid.cells[["cell_id", "geometry"]].merge(df, on="cell_id", how="left")
    skip_cols = {"cell_id", "row", "col", "area_km2_aoi", "frac_aoi", "es_agua", "centroid_lat", "centroid_lon", "geometry"}
    plot_cols = [c for c in df.columns if c not in skip_cols and pd.api.types.is_numeric_dtype(df[c])]
    for col in plot_cols:
        fig, ax = plt.subplots(figsize=(6.2, 5.2), dpi=140)
        cmap = "Set1" if col == "vertiente" else "viridis"
        merged.plot(column=col, ax=ax, legend=True, cmap=cmap, edgecolor="none")
        ax.set_title(col)
        ax.set_axis_off()
        fig.tight_layout()
        fig.savefig(var_dir / f"{col}.png")
        plt.close(fig)

    # Mapa de correlación Spearman
    fig, ax = plt.subplots(figsize=(9.5, 8.0), dpi=150)
    im = ax.imshow(corr_df.to_numpy(dtype=float), cmap="RdBu_r", vmin=-1, vmax=1)
    ax.set_xticks(range(len(corr_df.columns)))
    ax.set_xticklabels(corr_df.columns, rotation=60, ha="right", fontsize=8)
    ax.set_yticks(range(len(corr_df.index)))
    ax.set_yticklabels(corr_df.index, fontsize=8)
    ax.set_title("Matriz de correlación de Spearman — variables de celda")
    fig.colorbar(im, ax=ax, shrink=0.8)
    fig.tight_layout()
    fig.savefig(out_dir / "figuras" / "correlaciones.png")
    plt.close(fig)


def cmd_zonas_variables(args: argparse.Namespace) -> int:
    from deslizamientos.app import services
    from deslizamientos.gee import session
    from deslizamientos.gee import zoning as gee_zoning
    from deslizamientos.gee.aoi import resolve_aoi

    settings = _load_settings_from_args(args)
    folder = Path(args.carpeta)
    size_m = int(args.celda)
    malla_path, var_path = _grid_paths(folder, size_m)
    if not malla_path.exists():
        raise FileNotFoundError(f"Primero ejecute `deslizamientos zonas malla --celda {size_m}`.")

    grid = grid_from_geojson(json.loads(malla_path.read_text(encoding="utf-8")), size_m=size_m)
    y0, y1 = (int(x) for x in str(args.periodo).split("-", maxsplit=1))
    years = tuple(range(y0, y1 + 1))

    session.initialize(settings.gee.project, interactive_auth=True)
    aoi = resolve_aoi(settings.aoi)
    services.register_aoi(aoi)

    _CURRENT_GRID_REF["grid"] = grid
    cell_sig = tuple(
        zip(grid.cells["cell_id"].astype(str), grid.cells["frac_aoi"].astype(str), strict=True)
    )
    ee_s = services._only(settings, "sentinel2", "variante_b2")
    df_ee = _cached_ee_cell_features(ee_s, aoi.key, size_m, years, int(args.lote), cell_sig)

    pc = settings.precipitacion
    r_grid = services.rain_grid(pc, aoi.key, pc.producto_principal, pc.base_inicio, pc.base_fin)
    r_clim = services.rain_climatology(pc, aoi.key, pc.producto_principal)
    df_rain = interpolate_rain(grid, r_grid, r_clim)

    meta_cols = ["cell_id", "area_km2_aoi", "frac_aoi", "centroid_lat", "centroid_lon", "water_frac"]
    water_map = dict(zip(df_ee["cell_id"].astype(str), df_ee["water_frac"].astype(float), strict=True))
    grid = flag_water(grid, water_map, threshold=0.5)
    malla_path.write_text(json.dumps(grid_to_geojson(grid), ensure_ascii=False), encoding="utf-8")

    df = grid.cells[["cell_id", "area_km2_aoi", "frac_aoi", "centroid_lat", "centroid_lon", "es_agua"]].merge(
        df_ee, on="cell_id", how="left"
    ).merge(df_rain, on="cell_id", how="left")

    W_rook = grid.adjacency("rook")
    feat_cols = [c for c in df.columns if c not in meta_cols and c != "es_agua"]
    df = impute_missing_by_neighbors(df, W_rook, feat_cols, frac_limit=0.02)
    check_no_forbidden_columns(list(df.columns), context="zonas variables")

    issues = validate_physical_ranges(df)
    if issues:
        log.warning("Alertas de rango físico en %s: %s", var_path.name, "; ".join(issues))

    var_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(var_path, index=False)

    proto, proto_sha, _ = _active_protocol(folder)
    if not (folder / "protocolo.json").exists() and not (folder / "protocolo_v2.json").exists():
        proto_sha = None
    meta = run_metadata(
        settings,
        protocolo_sha256=proto_sha,
        size_m=size_m,
        periodo=f"{y0}-{y1}",
        n_celdas=len(df),
        n_agua=int(grid.cells["es_agua"].sum()),
        alertas_rango=issues,
        precipitacion_producto=pc.producto_principal,
    )
    var_path.with_suffix(".json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )

    if size_m == 1000:
        num_cols = [c for c in feat_cols if pd.api.types.is_numeric_dtype(df[c])]
        corr_df = df[num_cols].corr(method="spearman").round(4)
        corr_df.to_csv(folder / "correlaciones.csv")
        _save_variable_plots(grid, df, folder, corr_df)

        specs = default_feature_specs(proto)
        pca_rows: list[dict[str, Any]] = []
        for f_name, spec in specs.items():
            fm = prepare_features(df, spec)
            comps = fm.transform.get("pca_components")
            ratios = fm.transform.get("pca_explained_variance_ratio") or []
            if comps is None:
                continue
            for pi, vec in enumerate(comps, start=1):
                rec: dict[str, Any] = {
                    "conjunto": f_name,
                    "componente": f"PC{pi}",
                    "varianza_explicada": ratios[pi - 1] if pi - 1 < len(ratios) else None,
                }
                for cname, lval in zip(fm.columns, vec, strict=True):
                    rec[cname] = round(float(lval), 6)
                pca_rows.append(rec)
        if pca_rows:
            pd.DataFrame(pca_rows).to_csv(folder / "pca_cargas.csv", index=False)

    if getattr(args, "con_temporales", False) and size_m == 1000:
        for t_y0, t_y1, tag in ((2018, 2021, "2018_2021"), (2022, 2025, "2022_2025")):
            sub_df = gee_zoning.cell_features(
                grid, settings, aoi.to_ee(), years=tuple(range(t_y0, t_y1 + 1)), batch_size=int(args.lote)
            )
            dyn_cols = [
                "frac_limpia",
                "nobs_med",
                "ndvi_med",
                "ndvi_amp",
                "dw_trees",
                "dw_crops",
                "dw_grass",
                "dw_bare",
                "dw_built",
            ]
            df_t = df.drop(columns=[c for c in dyn_cols if c in df.columns]).merge(
                sub_df[["cell_id", *dyn_cols]], on="cell_id", how="left"
            )
            df_t = impute_missing_by_neighbors(df_t, W_rook, dyn_cols, frac_limit=0.05)
            df_t.to_csv(folder / f"variables_celdas_1km_{tag}.csv", index=False)
            print(f"Tabla temporal {tag} escrita en {folder / f'variables_celdas_1km_{tag}.csv'}")

    if getattr(args, "con_snic", False) and size_m == 1000:
        for sz in (10, 20):
            sp_gdf, W_sp, cell_to_sp = gee_zoning.snic_superpixels(
                aoi.to_ee(), settings, df, grid, size=sz, compactness=1.0
            )
            np.savez_compressed(
                folder / f"snic_size{sz}.npz",
                w_data=W_sp.data,
                w_indices=W_sp.indices,
                w_indptr=W_sp.indptr,
                w_shape=np.array(W_sp.shape, dtype=int),
                cell_to_sp=cell_to_sp,
            )
            sp_gdf.to_crs("EPSG:4326").to_file(folder / f"snic_size{sz}.geojson", driver="GeoJSON")
            print(f"SNIC size={sz}: {len(sp_gdf)} superpíxeles guardados.")

    print(
        f"Variables escritas en {var_path} ({len(df)} celdas, agua={int(grid.cells['es_agua'].sum())}, "
        f"alertas={len(issues)})"
    )
    return 0


def _parse_year_pair(label: str) -> YearPair:
    clean = label.replace("->", "→").strip()
    y0_s, y1_s = clean.split("→", maxsplit=1)
    y0, y1 = int(y0_s), int(y1_s)
    return YearPair(year_from=y0, year_to=y1, quality=Quality.RELIABLE, persistence_year=None)


def cmd_zonas_ruido(args: argparse.Namespace) -> int:
    from deslizamientos.gee import session
    from deslizamientos.gee import zoning as gee_zoning
    from deslizamientos.gee.analysis import Analysis
    from deslizamientos.gee.aoi import resolve_aoi

    settings = _load_settings_from_args(args)
    folder = Path(args.carpeta)
    malla_path, _ = _grid_paths(folder, 1000)
    if not malla_path.exists():
        raise FileNotFoundError("Primero ejecute `deslizamientos zonas malla --celda 1000`.")
    grid = grid_from_geojson(json.loads(malla_path.read_text(encoding="utf-8")), size_m=1000)

    proto, proto_sha, _ = _active_protocol(folder)
    if not (folder / "protocolo.json").exists() and not (folder / "protocolo_v2.json").exists():
        proto_sha = None
    all_proto_pairs = (
        list(proto["pares"]["entrenamiento"])
        + list(proto["pares"]["validacion"])
        + list(proto["pares"]["reserva"])
    )
    reserve_set = set(proto["pares"]["reserva"]) | set(RESERVE_PAIRS)

    if str(args.pares).strip().lower() == "todos":
        pairs = all_proto_pairs
    else:
        pairs = [p.strip().replace("->", "→") for p in str(args.pares).split(",") if p.strip()]

    ruido_dir = folder / "ruido"
    ruido_dir.mkdir(parents=True, exist_ok=True)
    cell_ids = grid.cells["cell_id"].astype(str).tolist()

    session.initialize(settings.gee.project, interactive_auth=True)
    aoi = resolve_aoi(settings.aoi)
    analysis = Analysis(settings, aoi)

    for pair_lbl in pairs:
        is_res = pair_lbl in reserve_set
        target_dir = ruido_dir / "reserva" if is_res else ruido_dir
        expected = target_dir / f"hist_{_pair_slug(pair_lbl)}.parquet"
        if expected.exists() and not args.forzar:
            print(f"Histograma {pair_lbl} ya existe en {expected}; omitiendo.")
            continue
        yp = _parse_year_pair(pair_lbl)
        counts = gee_zoning.export_noise_histograms(analysis, grid, yp, batch_size=int(args.lote))
        out_pq = save_noise_histograms(ruido_dir, pair_lbl, cell_ids, counts, is_reserve=is_res)
        out_pq.with_suffix(".json").write_text(
            json.dumps(
                run_metadata(
                    settings,
                    par=pair_lbl,
                    reserva=is_res,
                    n_celdas=len(cell_ids),
                    total_pixeles_estables=int(counts.sum()),
                    protocolo_sha256=proto_sha,
                ),
                ensure_ascii=False,
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
        print(f"Histograma {pair_lbl} -> {out_pq} ({int(counts.sum()):,} píxeles estables)")
    return 0


def cmd_zonas_comparar(args: argparse.Namespace) -> int:
    from deslizamientos.zoning_compare import run_comparison

    folder = Path(args.carpeta)
    if not (folder / "protocolo_v2.json").exists() and not (folder / "protocolo.json").exists():
        raise FileNotFoundError(f"No existe protocolo.json en {folder}.")
    proto, _, _ = _active_protocol(folder)
    methods = [m.strip() for m in str(args.metodos).split(",") if m.strip()] if args.metodos else None
    out_csv = run_comparison(
        folder, proto, methods=methods, workers=int(args.procesos), bootstrap_reps=int(args.bootstrap)
    )
    print(f"Comparación finalizada -> {out_csv}")
    return 0


def _weighted_iqr_kef(df: pd.DataFrame) -> float:
    if df.empty:
        return float("nan")
    v = df["k_ef"].to_numpy(dtype=np.float64)
    w = df["n_estables"].to_numpy(dtype=np.float64)
    order = np.argsort(v)
    vo, wo = v[order], w[order]
    cum = np.cumsum(wo)
    q75 = float(np.interp(0.75 * cum[-1], cum, vo))
    q25 = float(np.interp(0.25 * cum[-1], cum, vo))
    return q75 - q25


def _weighted_cv_exc(df: pd.DataFrame) -> float:
    if df.empty:
        return float("nan")
    v = df["tasa_excedencia"].to_numpy(dtype=np.float64)
    w = df["n_estables"].to_numpy(dtype=np.float64)
    m = float(np.average(v, weights=w))
    if m <= 1e-12:
        return 0.0
    var = float(np.average((v - m) ** 2, weights=w))
    return float(np.sqrt(var) / m)


def _save_selection_figures(
    folder: Path,
    grid: Any,
    corr_dir: Path,
    ranked: pd.DataFrame,
    hist: NoiseHistograms,
    proto: Mapping[str, Any],
) -> None:
    fig_dir = folder / "figuras"
    fig_dir.mkdir(parents=True, exist_ok=True)
    # 1. Comparación lado a lado de R0 y el mejor de cada método que pasa o mejor global
    best_per_method: list[pd.Series] = []
    seen_m: set[str] = set()
    for _, row in ranked.iterrows():
        m = str(row["method"])
        if m == "R1" or m in seen_m:
            continue
        if (corr_dir / f"{row['run_id']}.csv").exists():
            best_per_method.append(row)
            seen_m.add(m)
        if len(best_per_method) >= 8:
            break

    if best_per_method:
        ncols = min(4, len(best_per_method))
        nrows = int(np.ceil(len(best_per_method) / ncols))
        fig, axes = plt.subplots(nrows, ncols, figsize=(4.2 * ncols, 4.0 * nrows), dpi=150)
        axes_arr = np.atleast_1d(axes).ravel()
        for ax, row in zip(axes_arr, best_per_method, strict=False):
            c_df = pd.read_csv(corr_dir / f"{row['run_id']}.csv")
            mg = grid.cells[["cell_id", "geometry"]].merge(c_df, on="cell_id", how="left")
            mg.plot(column="zona", categorical=True, cmap="tab10", ax=ax, legend=False, edgecolor="none")
            ax.set_title(
                f"{row['method']} ({row['run_id']}) · K={int(row['k_eff'])}\n"
                f"RMSE={row['rmse_log_sigma_val']:.3f} · ok={bool(row['pasa_filtros'])}",
                fontsize=9,
            )
            ax.set_axis_off()
        for ax in axes_arr[len(best_per_method) :]:
            ax.set_axis_off()
        fig.tight_layout()
        fig.savefig(fig_dir / "comparacion_metodos.png")
        plt.close(fig)

    # 2. Figura de σ por zona × pendiente para la corrida #1 vs R1
    sel_rows = ranked[ranked["seleccionada"].astype(bool)] if "seleccionada" in ranked.columns else ranked.iloc[0:0]
    elig = ranked[ranked["pasa_filtros"].astype(bool)]
    top_row = sel_rows.iloc[0] if not sel_rows.empty else (elig.iloc[0] if not elig.empty else ranked.iloc[0])
    run_csv = corr_dir / f"{top_row['run_id']}.csv"
    if run_csv.exists():
        c_df = pd.read_csv(run_csv)
        c_df["cell_id"] = c_df["cell_id"].astype(str)
        z_map = dict(zip(c_df["cell_id"], c_df["zona"].astype(int), strict=True))
        lbl = np.array([z_map[cid] for cid in hist.cell_ids], dtype=int)
        val_pairs = proto["pares"]["validacion"]
        p_idxs = [hist.pairs.index(p) for p in val_pairs if p in hist.pairs]
        if p_idxs:
            fig, ax = plt.subplots(figsize=(8.0, 4.5), dpi=150)
            zones = sorted(set(lbl.tolist()))
            s_names = [f"{SLOPE_BINS[i]}–{SLOPE_BINS[i + 1]}°" for i in range(len(hist.slope_classes))]
            for z in zones:
                mask = lbl == z
                sigs = []
                for si, _sc in enumerate(hist.slope_classes):
                    comb = np.sum(hist.counts[np.ix_(p_idxs, np.flatnonzero(mask))][:, :, si, :], axis=(0, 1))
                    if comb.sum() > 0:
                        q25 = _hist_quantile(comb, hist.edges, 0.25)
                        q75 = _hist_quantile(comb, hist.edges, 0.75)
                        sigs.append((q75 - q25) / 1.349)
                    else:
                        sigs.append(np.nan)
                ax.plot(s_names, sigs, marker="o", label=f"Zona {z}")
            # R1 global por pendiente
            all_mask = np.ones(len(lbl), dtype=bool)
            r1_sigs = []
            for si, _sc in enumerate(hist.slope_classes):
                comb = np.sum(hist.counts[np.ix_(p_idxs, np.flatnonzero(all_mask))][:, :, si, :], axis=(0, 1))
                if comb.sum() > 0:
                    q25 = _hist_quantile(comb, hist.edges, 0.25)
                    q75 = _hist_quantile(comb, hist.edges, 0.75)
                    r1_sigs.append((q75 - q25) / 1.349)
                else:
                    r1_sigs.append(np.nan)
            ax.plot(s_names, r1_sigs, "k--", linewidth=2.0, label="R1 (todo el cantón)")
            ax.set_ylabel("σ de ΔNDVI estable")
            ax.set_xlabel("Clase de pendiente")
            ax.set_title(f"Ruido σ por zona × pendiente en validación ({top_row['run_id']})")
            ax.legend(ncol=2, fontsize=8)
            fig.tight_layout()
            fig.savefig(fig_dir / "sigma_por_zona.png")
            plt.close(fig)


REPORT_START = "<!-- comparacion:inicio -->"
REPORT_END = "<!-- comparacion:fin -->"


def _md_table(df: pd.DataFrame, floatfmt: str = "{:.3f}") -> str:
    def fmt(v: Any) -> str:
        if isinstance(v, float | np.floating):
            return "—" if not np.isfinite(v) else floatfmt.format(v)
        if isinstance(v, bool | np.bool_):
            return "sí" if v else "no"
        return "—" if v is None or (isinstance(v, str) and not v) else str(v)

    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for _, row in df.iterrows():
        lines.append("| " + " | ".join(fmt(row[c]) for c in cols) + " |")
    return "\n".join(lines)


def write_comparison_report(folder: Path) -> Path:
    """Escribe (o actualiza) la sección de comparación de métodos de ``informe_zonificacion.md``.

    Solo reemplaza el bloque entre ``REPORT_START`` y ``REPORT_END``; el resto del informe (por
    ejemplo, la evaluación de coherencia de Z9) se conserva.
    """
    folder = Path(folder)
    ranked = pd.read_csv(folder / "ranking.csv")
    summary = pd.read_csv(folder / "resumen_por_metodo.csv")
    rank_meta = json.loads((folder / "ranking.json").read_text(encoding="utf-8"))
    metr_meta_path = folder / "metricas_metodos.json"
    metr_meta = json.loads(metr_meta_path.read_text(encoding="utf-8")) if metr_meta_path.exists() else {}
    proto, proto_sha, base_sha = _active_protocol(folder)
    winner = rank_meta.get("ganadora")
    provisional = rank_meta.get("estado") != "definitiva"
    r1 = ranked[ranked["method"].astype(str) == "R1"]
    r1_rmse = float(r1.iloc[0]["rmse_log_sigma_val"]) if not r1.empty else float("nan")
    r1_cv = float(r1.iloc[0]["cv_excedencia_val"]) if not r1.empty else float("nan")

    reasons: Counter[str] = Counter()
    for motivo in ranked["motivo_descarte"].astype(str):
        if motivo not in ("ok", "linea_base_R1"):
            reasons.update(motivo.split(";"))
    reason_names = {
        "tamano_o_k": "zona < 100 km² o K fuera de 3–6",
        "reasignacion>25%": "más del 25 % de celdas reasignadas en el posprocesamiento",
        "estabilidad<0.70": "estabilidad (ARI) < 0,70",
        "no_mejora_R1": "no mejora a R1 en la transferencia de σ",
    }

    out: list[str] = [REPORT_START, "", "## 1. Comparación de métodos de zonificación (Z4–Z7)", ""]
    out += [
        f"*Generado el {pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M} UTC con `deslizamientos zonas seleccionar`.*",
        "",
        "### 1.1 Protocolo y datos",
        "",
        f"- Protocolo activo: versión {proto.get('version_protocolo', 1)}, SHA-256 `{proto_sha[:16]}…`"
        + (f" (base `{str(base_sha)[:16]}…`)." if base_sha and base_sha != proto_sha else "."),
    ]
    if proto.get("motivo_cambio"):
        out.append(f"- Motivo del cambio de protocolo: {proto['motivo_cambio']}")
    pares = proto["pares"]
    out += [
        f"- Pares de entrenamiento: {', '.join(pares['entrenamiento'])}; validación: "
        f"{', '.join(pares['validacion'])}; reserva (no usados aquí): {', '.join(pares['reserva'])}.",
    ]
    if pares.get("nota_2018"):
        out.append(f"- {pares['nota_2018']}")
    out += [
        f"- Combinaciones evaluadas: {len(ranked)} ({metr_meta.get('corridas_totales', '—')} corridas con semillas).",
        "- No se usó ninguna etiqueta ni la muestra de 160 puntos (regla de independencia).",
        "",
        "### 1.2 Filtros eliminatorios (§10.1)",
        "",
        f"Pasan los filtros **{int(ranked['pasa_filtros'].astype(bool).sum())}** de "
        f"{len(ranked) - len(r1)} combinaciones (sin contar R1, la línea base). Motivos de descarte "
        "(una combinación puede tener varios):",
        "",
    ]
    for key, n in reasons.most_common():
        out.append(f"- {reason_names.get(key, key)}: {n}")
    out += ["", "### 1.3 Resumen por método", ""]
    out.append(
        f"R1 (sin zonas, umbral solo por pendiente): error de log σ en validación = {r1_rmse:.4f}; "
        f"CV de la tasa de excedencia por celda = {r1_cv:.3f}. Para cada método se muestra su mejor "
        "combinación (la de mejor puntaje si alguna pasa; si no, la de menor error)."
    )
    out.append("")
    cols = {
        "metodo": "Método",
        "combinaciones": "Comb.",
        "pasan_filtros": "Pasan",
        "mejor_run_id": "Mejor corrida",
        "K": "K",
        "conjunto": "Variables",
        "mejora_vs_r1_pct": "Mejora vs R1 (%)",
        "cv_excedencia_val": "CV excedencia",
        "estabilidad": "Estabilidad",
        "r2": "R²",
        "polsby_popper": "Compacidad",
        "min_zona_km2": "Zona mín. (km²)",
    }
    out.append(_md_table(summary[list(cols)].rename(columns=cols)))
    out += ["", "Motivos de descarte por método:", ""]
    for _, row in summary.iterrows():
        out.append(f"- **{row['metodo']}**: {row['descartes']}")

    out += ["", "### 1.4 Ranking de candidatas (§10.2) y bootstrap", ""]
    top = ranked[ranked["pasa_filtros"].astype(bool)].sort_values("rank").head(10).copy()
    if top.empty:
        out.append(
            "**Ninguna combinación pasa los filtros.** Conclusión (§10.1): zonificar no mejora el "
            "umbral frente a la pendiente sola; no se implementa B2Z y se conserva B2."
        )
    else:
        top["rank"] = top["rank"].astype(int)
        top["mejora_vs_r1_pct"] = 100 * (top["rmse_log_sigma_r1_val"] - top["rmse_log_sigma_val"]) / top["rmse_log_sigma_r1_val"]
        tcols = {
            "rank": "Rango",
            "run_id": "Corrida",
            "method": "Método",
            "features": "Variables",
            "k_eff": "K",
            "mejora_vs_r1_pct": "Mejora vs R1 (%)",
            "cv_excedencia_val": "CV exc.",
            "estabilidad_media": "Estab.",
            "puntaje_candidatas": "Puntaje",
            "bootstrap_win_pct": "Gana en bootstrap (%)",
            "bootstrap_score_sd": "DE bootstrap",
        }
        tcols = {k: v for k, v in tcols.items() if k in top.columns}
        out.append(_md_table(top[list(tcols)].rename(columns=tcols)))
        out += [
            "",
            f"Puntaje: media ponderada de rangos dentro de las {rank_meta.get('candidatas_bootstrap', '—')} "
            "candidatas (1 = mejor; menor es mejor). El bootstrap remuestrea celdas 200 veces para C4.",
        ]

    out += ["", "### 1.5 Selección", ""]
    if winner:
        wrow = ranked[ranked["run_id"].astype(str) == str(winner)].iloc[0]
        out.append(
            f"- Zonificación {'**provisional**' if provisional else 'elegida'}: **`{winner}`** "
            f"({wrow['method']}, variables {wrow.get('features', '—')}, K = {int(wrow['k_eff'])})."
        )
        if rank_meta.get("desempate_aplicado"):
            out.append(
                "- Se aplicó el desempate por simplicidad (§10.3): empatadas con la mejor "
                f"(diferencia < 1 DE bootstrap): {', '.join(rank_meta.get('empatadas_con_mejor', []))}."
            )
        prof = pd.DataFrame(rank_meta.get("perfiles_ganadora", []))
        if not prof.empty:
            for c in ("zona", "n_celdas"):
                if c in prof.columns:
                    prof[c] = prof[c].astype(int)
            out += ["", "Perfil físico de sus zonas (medias de las variables originales):", "", _md_table(prof, "{:.2f}")]
    if provisional:
        out += [
            "",
            "> **Pendiente: interpretabilidad (C5, 15 % del puntaje).** La rúbrica de §9.5 la "
            "aplican dos personas sin ver las métricas de ruido. Las fichas están en "
            "`fichas_interpretabilidad.csv` y `figuras/fichas_interpretabilidad.png` (códigos "
            "anónimos) y la plantilla en `interpretabilidad_plantilla.json`. Tras puntuar, ejecutar "
            "`deslizamientos zonas seleccionar --interpretabilidad <json con run_id>` y solo "
            "entonces `zonas congelar`.",
        ]

    figs = [
        ("metricas_por_metodo.png", "Mejora frente a R1 y uniformidad por método y K"),
        ("comparacion_metodos.png", "Mapas de la mejor combinación de cada método"),
        ("sigma_por_zona.png", "σ por zona × pendiente de la seleccionada frente a R1"),
        ("fichas_interpretabilidad.png", "Fichas anónimas para C5"),
    ]
    out += ["", "### 1.6 Figuras", ""]
    for fname, cap in figs:
        if (folder / "figuras" / fname).exists():
            out.append(f"- {cap}: `figuras/{fname}`")
    dendros = sorted(p.name for p in (folder / "figuras").glob("dendrograma_*.png"))
    if dendros:
        out.append(f"- Dendrogramas de Ward contiguo: {', '.join(f'`figuras/{d}`' for d in dendros)}")
    out += [
        "",
        "### 1.7 Limitaciones",
        "",
        "- C4 mide el ruido de ΔNDVI en píxeles «estables»; puede contener cambios reales no registrados.",
        "- La mejora se mide en solo dos pares de validación; la prueba definitiva es la coherencia en los pares de reserva (Z9).",
        "- Ninguna métrica dice si B2Z detecta mejor los deslizamientos: eso requiere etiquetas (Anexo A del plan).",
        "",
        REPORT_END,
    ]
    block = "\n".join(out)

    path = folder / "informe_zonificacion.md"
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if REPORT_START in text and REPORT_END in text:
            a = text.index(REPORT_START)
            b = text.index(REPORT_END) + len(REPORT_END)
            text = text[:a] + block + text[b:]
        else:
            text = text.rstrip() + "\n\n" + block + "\n"
    else:
        text = "# Informe de zonificación — Cotacachi\n\n" + block + "\n"
    path.write_text(text, encoding="utf-8")
    return path


def _load_interpretability(path: str | None, folder: Path | None = None) -> dict[str, float]:
    """Lee las puntuaciones C5: ``{clave: puntaje}`` o ``{clave: [persona1, persona2]}`` (media).

    La clave puede ser el ``run_id`` o el código anónimo de la ficha (ZA, ZB…), que se traduce con
    ``fichas_interpretabilidad_claves.json``. Los valores ``null`` (aún sin puntuar) se ignoran.
    """
    if not path:
        return {}
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if folder is not None:
        from deslizamientos.zoning_c5 import resolve_codes

        raw = resolve_codes(raw, Path(folder) / "fichas_interpretabilidad_claves.json")
    out: dict[str, float] = {}
    for rid, val in raw.items():
        if str(rid).startswith("_"):
            continue  # claves de instrucciones en la plantilla
        vals = val if isinstance(val, list) else [val]
        nums = [float(v) for v in vals if v is not None]
        if not nums:
            continue
        if any(not 1 <= v <= 3 for v in nums):
            raise ValueError(f"Interpretabilidad de {rid} fuera de la rúbrica 1–3: {nums}")
        out[str(rid)] = round(float(np.mean(nums)), 3)
    return out


def _labels_in_hist_order(corr_dir: Path, run_id: str, cell_ids: Sequence[str]) -> np.ndarray:
    c_df = pd.read_csv(corr_dir / f"{run_id}.csv")
    z_map = dict(zip(c_df["cell_id"].astype(str), c_df["zona"].astype(int), strict=True))
    return np.array([z_map[cid] for cid in cell_ids], dtype=int)


def _labels_by_cell(corr_dir: Path, run_id: str) -> dict[str, int]:
    c_df = pd.read_csv(corr_dir / f"{run_id}.csv")
    return dict(zip(c_df["cell_id"].astype(str), c_df["zona"].astype(int), strict=True))


def _save_interpretability_sheets(
    folder: Path,
    grid: Any,
    ranked: pd.DataFrame,
    sheet_ids: Sequence[str],
    df_vars: pd.DataFrame,
    existing: Mapping[str, float],
) -> None:
    """Fichas C5 (sin métricas C4) + mapas anónimos + plantilla JSON para dos evaluadores."""
    corr_dir = folder / "corridas"
    labels = {rid: _labels_by_cell(corr_dir, rid) for rid in sheet_ids}
    # Códigos anónimos: quien puntúa no ve el método ni el puntaje.
    codes = {rid: f"Z{chr(ord('A') + i)}" for i, rid in enumerate(sheet_ids)}
    sheets = zsel.interpretability_sheets(ranked, labels, df_vars)
    sheets.insert(0, "codigo", sheets["run_id"].map(codes))
    sheets.drop(columns=["run_id", "metodo"]).to_csv(folder / "fichas_interpretabilidad.csv", index=False)
    (folder / "fichas_interpretabilidad_claves.json").write_text(
        json.dumps({codes[r]: r for r in sheet_ids}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    template = {
        "_instrucciones": (
            "Lo más cómodo: abra fichas_interpretabilidad.html, puntúe y pulse «Descargar notas». "
            "A mano: ponga [persona1, persona2] de 1 a 3 en cada código (rúbrica de "
            "plan_zonificacion.md §9.5). Luego: deslizamientos zonas seleccionar "
            "--interpretabilidad <este json>. Los códigos se traducen solos a run_id."
        ),
        **{codes[r]: existing.get(r) for r in sheet_ids},
    }
    tpl_path = folder / "interpretabilidad_plantilla.json"
    if not tpl_path.exists():
        tpl_path.write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")

    from deslizamientos import zoning_c5

    zoning_c5.write_sheets_html(
        folder / "fichas_interpretabilidad.html",
        grid.cells,
        df_vars,
        [codes[r] for r in sheet_ids],
        {codes[r]: labels[r] for r in sheet_ids},
        {codes[r]: sheets[sheets["codigo"] == codes[r]] for r in sheet_ids},
        zoning_c5.parish_points(Path("data/sngr/sngr_cotacachi_2010_2023.csv")),
        existing={codes[r]: existing.get(r) for r in sheet_ids},
    )

    fig_dir = folder / "figuras"
    fig_dir.mkdir(parents=True, exist_ok=True)
    n = len(sheet_ids)
    if n == 0:
        return
    ncols = min(4, n)
    nrows = int(np.ceil(n / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(4.2 * ncols, 4.0 * nrows), dpi=150)
    axes_arr = np.atleast_1d(axes).ravel()
    for ax, rid in zip(axes_arr, sheet_ids, strict=False):
        mg = grid.cells[["cell_id", "geometry"]].copy()
        mg["cell_id"] = mg["cell_id"].astype(str)
        mg["zona"] = mg["cell_id"].map(labels[rid])
        mg.plot(column="zona", categorical=True, cmap="tab10", ax=ax, legend=True, edgecolor="none",
                legend_kwds={"fontsize": 6, "loc": "lower left"})
        ax.set_title(f"{codes[rid]} · K={len(set(labels[rid].values()))}", fontsize=10)
        ax.set_axis_off()
    for ax in axes_arr[n:]:
        ax.set_axis_off()
    fig.suptitle("Fichas de interpretabilidad (códigos anónimos, sin métricas de ruido)", fontsize=10)
    fig.tight_layout()
    fig.savefig(fig_dir / "fichas_interpretabilidad.png")
    plt.close(fig)


def _save_method_summary_figure(folder: Path, ranked: pd.DataFrame) -> None:
    """Mejora frente a R1 (transferencia de σ) según K, por método; los que pasan, rellenos."""
    fig_dir = folder / "figuras"
    fig_dir.mkdir(parents=True, exist_ok=True)
    df = ranked[ranked["method"].astype(str) != "R1"].copy()
    if df.empty:
        return
    df["mejora_pct"] = 100.0 * (df["rmse_log_sigma_r1_val"] - df["rmse_log_sigma_val"]) / df["rmse_log_sigma_r1_val"]
    methods = [m for m in METHOD_COMPLEXITY_ORDER if m in set(df["method"].astype(str))]
    cmap = plt.get_cmap("tab10")
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), dpi=150)
    for i, m in enumerate(methods):
        sub = df[df["method"].astype(str) == m]
        ok = sub["pasa_filtros"].astype(bool)
        jitter = (i - len(methods) / 2) * 0.06
        for ax, ycol in zip(axes, ("mejora_pct", "cv_excedencia_val"), strict=True):
            ax.scatter(sub.loc[~ok, "k_eff"] + jitter, sub.loc[~ok, ycol], s=14, facecolors="none",
                       edgecolors=cmap(i), linewidths=0.8)
            ax.scatter(sub.loc[ok, "k_eff"] + jitter, sub.loc[ok, ycol], s=18, color=cmap(i), label=m)
    r1 = ranked[ranked["method"].astype(str) == "R1"]
    axes[0].axhline(0, color="k", lw=1, ls="--")
    axes[0].set_ylabel("Mejora del error de log σ frente a R1 (%)")
    axes[1].set_ylabel("CV de la tasa de excedencia por celda (validación)")
    if not r1.empty:
        axes[1].axhline(float(r1.iloc[0]["cv_excedencia_val"]), color="k", lw=1, ls="--", label="R1")
    for ax in axes:
        ax.set_xlabel("Número de zonas K")
        ax.grid(alpha=0.3)
    axes[1].legend(fontsize=7, ncol=2, title="Relleno = pasa filtros", title_fontsize=7)
    fig.suptitle("Comparación de métodos en los pares de validación", fontsize=11)
    fig.tight_layout()
    fig.savefig(fig_dir / "metricas_por_metodo.png")
    plt.close(fig)


def cmd_zonas_discrepancias(args: argparse.Namespace) -> int:
    """Objetos donde B2 y B2Z discrepan (más controles), para etiquetarlos en la app (Anexo A)."""
    from concurrent.futures import ThreadPoolExecutor

    from deslizamientos.app import services
    from deslizamientos.domain import zone_labels as zl
    from deslizamientos.gee import session
    from deslizamientos.gee import zone_labels as gee_zl
    from deslizamientos.gee.analysis import Analysis
    from deslizamientos.gee.aoi import resolve_aoi

    settings = _load_settings_from_args(args)
    zonas_path = settings.zonificacion.path()
    if not zonas_path.exists():
        raise FileNotFoundError(f"No existe la zonificación congelada {zonas_path} (zonas congelar).")
    out_dir = Path(args.salida)
    out_dir.mkdir(parents=True, exist_ok=True)
    label_path = out_dir / "zonas_b2_b2z.csv"
    key_path = out_dir / "zonas_b2_b2z_claves.csv"
    if label_path.exists() and key_path.exists() and not args.reemplazar:
        done = zl.progress(zl.from_csv(label_path.read_text(encoding="utf-8"), key_path.read_text(encoding="utf-8")))
        raise FileExistsError(
            f"Ya existen {done['total']} objetos ({done['etiquetados']} etiquetados) en {label_path}. "
            "Use --reemplazar para generarlos de nuevo (se pierden las etiquetas)."
        )

    pairs = []
    for token in str(args.pares).split(","):
        a, b = token.strip().replace("→", "-").split("-")
        pairs.append(YearPair(int(a), int(b), Quality.RELIABLE))

    s_b2z = replace(
        settings,
        deteccion=replace(settings.deteccion, variant_mode="B2Z"),
        zonificacion=replace(settings.zonificacion, modo="zonas"),
    )
    session.initialize(settings.gee.project, interactive_auth=True)
    aoi = resolve_aoi(settings.aoi)
    services.register_aoi(aoi)

    def _pair_pixels(pair: YearPair) -> tuple[str, list[dict[str, Any]]]:
        analysis = Analysis(s_b2z, aoi)
        px = gee_zl.disagreement_pixels(
            analysis, pair, n_tiles=int(args.teselas), controls_per_tile=int(args.controles_por_tesela)
        )
        n1 = sum(1 for p in px if int(p["c"]) == gee_zl.SOLO_B2)
        n2 = sum(1 for p in px if int(p["c"]) == gee_zl.SOLO_B2Z)
        print(f"{pair.label}: B2Z añade {n2 / 100:.2f} ha y quita {n1 / 100:.2f} ha", flush=True)
        return pair.label, px

    with ThreadPoolExecutor(max_workers=min(3, len(pairs))) as pool:
        pixels_by_pair = dict(pool.map(_pair_pixels, pairs))
    areas = zl.stratum_areas(pixels_by_pair)
    n_req = {zl.SOLO_B2Z: int(args.puntos_anade), zl.SOLO_B2: int(args.puntos_quita), zl.AMBAS: int(args.controles)}
    objects = zl.sample_points(pixels_by_pair, n_req, seed=int(args.semilla))

    label_path.write_text(zl.to_label_csv(objects), encoding="utf-8")
    key_path.write_text(zl.to_key_csv(objects), encoding="utf-8")
    (out_dir / "zonas_b2_b2z.json").write_text(
        json.dumps(
            run_metadata(
                s_b2z,
                pares=[p.label for p in pairs],
                zonas_sha256=hashlib.sha256(zonas_path.read_bytes()).hexdigest(),
                diseno={
                    "tipo": "muestra aleatoria de píxeles en discrepancia, autoponderada por área",
                    "puntos_pedidos": n_req,
                    "puntos_obtenidos": {s: sum(1 for o in objects if o.stratum == s) for s in n_req},
                    "semilla": int(args.semilla),
                    "distancia_minima_m": 30,
                    "teselas": int(args.teselas),
                },
                areas_m2={p: {s: {str(z): v for z, v in d.items()} for s, d in sd.items()} for p, sd in areas.items()},
                total_puntos=len(objects),
            ),
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    print(f"{len(objects)} puntos para etiquetar -> {label_path} (claves en {key_path.name})")
    return 0


def cmd_zonas_fichas(args: argparse.Namespace) -> int:
    """Regenera las fichas C5 (HTML, CSV, PNG) a partir de ``ranking.json`` sin rehacer el ranking."""
    folder = Path(args.carpeta)
    ranked = pd.read_csv(folder / "ranking.csv")
    meta = json.loads((folder / "ranking.json").read_text(encoding="utf-8"))
    sheet_ids = [str(r) for r in meta.get("fichas_c5", [])]
    if not sheet_ids:
        raise ValueError("ranking.json no tiene candidatas para C5 (fichas_c5); ejecute 'zonas seleccionar'.")
    grid = grid_from_geojson(json.loads((folder / "malla_1km.geojson").read_text(encoding="utf-8")), 1000)
    df_vars = pd.read_csv(folder / "variables_celdas_1km.csv")
    _save_interpretability_sheets(folder, grid, ranked, sheet_ids, df_vars, {})
    print(f"Fichas C5 -> {folder / 'fichas_interpretabilidad.html'}")
    return 0


def cmd_zonas_seleccionar(args: argparse.Namespace) -> int:
    settings = _load_settings_from_args(args)
    folder = Path(args.carpeta)
    proto, proto_sha, _ = _active_protocol(folder)
    df_m = pd.read_csv(folder / "metricas_metodos.csv")
    interp_map = _load_interpretability(args.interpretabilidad, folder)
    if interp_map:
        df_m["interpretabilidad"] = df_m["run_id"].astype(str).map(interp_map)

    ranked = score_and_rank(df_m, proto)
    grid = grid_from_geojson(json.loads((folder / "malla_1km.geojson").read_text(encoding="utf-8")), 1000)
    df_vars = pd.read_csv(folder / "variables_celdas_1km.csv")
    hist = load_noise_histograms(folder / "ruido", include_reserve=False)
    corr_dir = folder / "corridas"
    sel = proto["seleccion"]
    top_n = int(getattr(args, "candidatas", 25) or 25)

    cands = zsel.candidate_set(ranked, top_n=top_n)
    winner_id: str | None = None
    tiebreak_applied = False
    tied_ids: list[str] = []
    if not cands.empty:
        labels_by_id = {
            str(rid): _labels_in_hist_order(corr_dir, str(rid), hist.cell_ids) for rid in cands["run_id"]
        }
        boot = zsel.bootstrap_ranking(cands, labels_by_id, hist, proto)
        winner_id, tiebreak_applied, tied_ids = zsel.choose_winner(
            cands, boot.observed, boot.sd, sel.get("orden_simplicidad", METHOD_COMPLEXITY_ORDER)
        )
        boot_df = pd.DataFrame(
            {
                "run_id": list(boot.run_ids),
                "puntaje_candidatas": np.round(boot.observed, 6),
                "bootstrap_win_pct": np.round(boot.win_pct, 2),
                "bootstrap_score_sd": np.round(boot.sd, 4),
            }
        )
        ranked = ranked.merge(boot_df, on="run_id", how="left")
    else:
        for col in ("puntaje_candidatas", "bootstrap_win_pct", "bootstrap_score_sd"):
            ranked[col] = np.nan
    ranked["empatada_con_mejor"] = ranked["run_id"].astype(str).isin(tied_ids)
    ranked["seleccionada"] = ranked["run_id"].astype(str) == (winner_id or "")
    ranked = ranked.sort_values(["pasa_filtros", "rank", "rmse_log_sigma_val"], ascending=[False, True, True])
    out_csv = folder / "ranking.csv"
    ranked.to_csv(out_csv, index=False)

    summary = zsel.summarize_by_method(ranked)
    summary.to_csv(folder / "resumen_por_metodo.csv", index=False)

    profiles: list[dict[str, Any]] = []
    if winner_id is not None:
        profiles = zsel.zone_profiles(_labels_by_cell(corr_dir, winner_id), df_vars).to_dict("records")

    c5_done = bool(interp_map)
    sheet_ids = zsel.sheet_candidates(cands) if not cands.empty else []
    _save_interpretability_sheets(folder, grid, ranked, sheet_ids, df_vars, interp_map)

    (folder / "ranking.json").write_text(
        json.dumps(
            run_metadata(
                settings,
                protocolo_sha256=proto_sha,
                total_combinaciones=len(ranked),
                pasan_filtros=int(ranked["pasa_filtros"].astype(bool).sum()),
                candidatas_bootstrap=len(cands),
                ganadora=winner_id,
                estado="definitiva" if c5_done else "provisional_sin_C5",
                nota_c5=(
                    "Interpretabilidad (C5, 15 %) incluida."
                    if c5_done
                    else "Falta la interpretabilidad (C5, 15 %): el puntaje se reparte entre C1–C4. "
                    "Puntúe interpretabilidad_plantilla.json y vuelva a ejecutar con --interpretabilidad."
                ),
                desempate_aplicado=tiebreak_applied,
                empatadas_con_mejor=tied_ids,
                fichas_c5=sheet_ids,
                perfiles_ganadora=profiles,
            ),
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )

    _save_selection_figures(folder, grid, corr_dir, ranked, hist, proto)
    _save_method_summary_figure(folder, ranked)
    write_comparison_report(folder)
    n_ok = int(ranked["pasa_filtros"].astype(bool).sum())
    estado = "definitiva" if c5_done else "PROVISIONAL (falta C5)"
    print(f"Ranking guardado en {out_csv} ({n_ok}/{len(ranked)} pasan filtros; ganadora={winner_id}, {estado})")
    return 0


def cmd_zonas_congelar(args: argparse.Namespace) -> int:
    from deslizamientos.gee.aoi import resolve_aoi

    settings = _load_settings_from_args(args)
    folder = Path(args.carpeta)
    out_dir = Path(args.salida)
    out_dir.mkdir(parents=True, exist_ok=True)

    run_id = str(args.corrida).strip()
    run_csv = folder / "corridas" / f"{run_id}.csv"
    run_json = folder / "corridas" / f"{run_id}.json"
    if not run_csv.exists():
        raise FileNotFoundError(f"No existe la corrida {run_csv}.")

    c_df = pd.read_csv(run_csv)
    c_df["cell_id"] = c_df["cell_id"].astype(str)
    zones_sorted = sorted(set(c_df["zona"].astype(int).tolist()))
    names = [n.strip() for n in str(args.nombres).split(",") if n.strip()]
    if len(names) != len(zones_sorted):
        raise ValueError(
            f"Se esperan {len(zones_sorted)} nombres en --nombres para zonas {zones_sorted}, recibidos {len(names)}."
        )
    name_map = dict(zip(zones_sorted, names, strict=True))

    grid = grid_from_geojson(json.loads((folder / "malla_1km.geojson").read_text(encoding="utf-8")), 1000)
    df_vars = pd.read_csv(folder / "variables_celdas_1km.csv")
    df_vars["cell_id"] = df_vars["cell_id"].astype(str)
    cells_z = grid.cells.merge(c_df, on="cell_id", how="inner").merge(
        df_vars.drop(columns=[c for c in ("area_km2_aoi", "frac_aoi", "centroid_lat", "centroid_lon", "es_agua") if c in df_vars.columns]),
        on="cell_id",
        how="left",
    )

    aoi = resolve_aoi(settings.aoi)
    aoi_utm = gpd.GeoSeries([shape(geometry_of(aoi.geojson))], crs="EPSG:4326").to_crs(WORKING_CRS).iloc[0]

    summary_cols = [
        c
        for c in (
            "elev_med",
            "elev_rango",
            "pend_media",
            "rugosidad",
            "hand_med",
            "lluvia_anual",
            "frac_limpia",
            "nobs_med",
            "ndvi_med",
            "dw_trees",
            "dw_crops",
            "vertiente",
        )
        if c in cells_z.columns
    ]
    zone_rows: list[dict[str, Any]] = []
    for z_val in zones_sorted:
        sub = cells_z[cells_z["zona"] == z_val]
        poly = sub.geometry.union_all().intersection(aoi_utm)
        rec: dict[str, Any] = {
            "zona": int(z_val),
            "nombre": name_map[z_val],
            "area_km2": round(float(poly.area) / 1e6, 2),
            "geometry": poly,
        }
        for col in summary_cols:
            rec[col] = round(float(pd.to_numeric(sub[col], errors="coerce").mean()), 3)
        zone_rows.append(rec)

    gdf_out = gpd.GeoDataFrame(zone_rows, geometry="geometry", crs=WORKING_CRS).to_crs("EPSG:4326")
    geojson_path = out_dir / "zonas_v1.geojson"
    geojson_text = gdf_out.to_json(na="null") + "\n"
    geojson_path.write_text(geojson_text, encoding="utf-8")
    geojson_sha = hashlib.sha256(geojson_path.read_bytes()).hexdigest()

    c_export = c_df[["cell_id", "zona"]].copy()
    c_export["nombre"] = c_export["zona"].astype(int).map(name_map)
    celdas_path = out_dir / "zonas_v1_celdas.csv"
    c_export.to_csv(celdas_path, index=False)

    run_meta = json.loads(run_json.read_text(encoding="utf-8")) if run_json.exists() else {}
    _, proto_sha, _ = _active_protocol(folder)
    if not (folder / "protocolo.json").exists() and not (folder / "protocolo_v2.json").exists():
        proto_sha = None
    rank_info: dict[str, Any] = {}
    if (folder / "ranking.csv").exists():
        rk = pd.read_csv(folder / "ranking.csv")
        hit = rk[rk["run_id"] == run_id]
        if not hit.empty:
            rank_info = {
                "rank": None if pd.isna(hit.iloc[0]["rank"]) else int(hit.iloc[0]["rank"]),
                "puntaje": None if pd.isna(hit.iloc[0]["puntaje"]) else float(hit.iloc[0]["puntaje"]),
                "rmse_log_sigma_val": float(hit.iloc[0]["rmse_log_sigma_val"]),
                "cv_excedencia_val": float(hit.iloc[0]["cv_excedencia_val"]),
            }

    json_path = out_dir / "zonas_v1.json"
    json_path.write_text(
        json.dumps(
            run_metadata(
                settings,
                run_id=run_id,
                method=run_meta.get("method"),
                params=run_meta.get("params"),
                nombres=name_map,
                ranking=rank_info,
                protocolo_sha256=proto_sha,
                zonas_geojson_sha256=geojson_sha,
                n_zonas=len(zones_sorted),
                n_celdas=len(c_export),
                seleccionada_por_ranking=bool(
                    (folder / "ranking.json").exists()
                    and json.loads((folder / "ranking.json").read_text(encoding="utf-8")).get("ganadora") == run_id
                ),
                justificacion=getattr(args, "justificacion", None),
            ),
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    print(f"Zonificación congelada: {geojson_path} (SHA-256={geojson_sha[:12]}…) y {celdas_path}")
    return 0


def _cell_labels_and_coords(
    hist: NoiseHistograms, zones_gdf: gpd.GeoDataFrame, folder: Path, zonas_path: Path, campo_zona: str
) -> tuple[np.ndarray, dict[str, tuple[float, float]] | None, np.ndarray | None, float]:
    """Alinea etiquetas ``1..K``, coordenadas y pesos de transición para ``hist.cell_ids``."""
    celdas_csv = zonas_path.with_name(f"{zonas_path.stem}_celdas.csv")
    z_map: dict[str, int] = {}
    if celdas_csv.exists():
        c_df = pd.read_csv(celdas_csv)
        c_df["cell_id"] = c_df["cell_id"].astype(str)
        z_map = dict(zip(c_df["cell_id"], c_df[campo_zona].astype(int), strict=True))

    coords: dict[str, tuple[float, float]] | None = None
    grid_obj = None
    malla_path = folder / "malla_1km.geojson"
    var_path = folder / "variables_celdas_1km.csv"
    if malla_path.exists():
        grid_obj = grid_from_geojson(json.loads(malla_path.read_text(encoding="utf-8")), 1000)
        coords = {
            str(r.cell_id): (float(r.centroid_lat), float(r.centroid_lon))
            for r in grid_obj.cells.itertuples(index=False)
        }
    elif var_path.exists():
        dv = pd.read_csv(var_path)
        if {"cell_id", "centroid_lat", "centroid_lon"}.issubset(dv.columns):
            coords = {
                str(r.cell_id): (float(r.centroid_lat), float(r.centroid_lon))
                for r in dv.itertuples(index=False)
            }

    if all(cid in z_map for cid in hist.cell_ids):
        labels = np.array([z_map[cid] for cid in hist.cell_ids], dtype=int)
    elif coords is not None:
        z_wgs = zones_gdf.to_crs("EPSG:4326")
        geoms = z_wgs.geometry.tolist()
        z_vals = z_wgs[campo_zona].astype(int).tolist()
        labels_list: list[int] = []
        for cid in hist.cell_ids:
            lat, lon = coords[cid]
            pt = Point(lon, lat)
            hit_z = None
            for zv, gm in zip(z_vals, geoms, strict=True):
                if gm.covers(pt):
                    hit_z = zv
                    break
            if hit_z is None:
                hit_z = min(zip(z_vals, geoms, strict=True), key=lambda t: t[1].distance(pt))[0]
            labels_list.append(int(hit_z))
        labels = np.array(labels_list, dtype=int)
    else:
        raise ValueError("No se encontraron etiquetas cell_id -> zona ni coordenadas para mapear zonas.")
    return labels, coords, None, 0.0


def _save_coherence_figures(
    fig_dir: Path,
    kef_frames: Sequence[pd.DataFrame],
    exc_frames: Sequence[pd.DataFrame],
    grid_obj: Any | None,
    profiles_by_pair: Mapping[str, pd.DataFrame],
) -> None:
    fig_dir.mkdir(parents=True, exist_ok=True)
    # 1. Boxplot de k_ef por zona (B2 vs B2Z)
    if kef_frames:
        all_kef = pd.concat(kef_frames, ignore_index=True)
        fig, ax = plt.subplots(figsize=(8.2, 4.4), dpi=150)
        zones = sorted(all_kef["zona"].unique())
        pos_b2, pos_b2z = [], []
        data_b2, data_b2z = [], []
        for idx, z in enumerate(zones):
            pos_b2.append(idx * 3.0 + 0.8)
            pos_b2z.append(idx * 3.0 + 1.8)
            data_b2.append(all_kef[(all_kef["zona"] == z) & (all_kef["variante"] == "B2")]["k_ef"].to_numpy())
            data_b2z.append(all_kef[(all_kef["zona"] == z) & (all_kef["variante"] == "B2Z")]["k_ef"].to_numpy())
        bp1 = ax.boxplot(data_b2, positions=pos_b2, widths=0.75, patch_artist=True, showfliers=False)
        bp2 = ax.boxplot(data_b2z, positions=pos_b2z, widths=0.75, patch_artist=True, showfliers=False)
        for p in bp1["boxes"]:
            p.set_facecolor("#2a78d6")
        for p in bp2["boxes"]:
            p.set_facecolor("#eb6834")
        ax.axhline(5.5, color="black", linestyle="--", linewidth=1.0, label="Objetivo k = 5,5")
        ax.set_xticks([idx * 3.0 + 1.3 for idx in range(len(zones))])
        ax.set_xticklabels([f"Zona {z}" for z in zones])
        ax.set_ylabel("k efectivo por celda")
        ax.set_title("Distribución de k efectivo por zona: B2 (azul) vs B2Z (naranja)")
        fig.tight_layout()
        fig.savefig(fig_dir / "k_ef_zonas.png")
        plt.close(fig)

    # 2. Mapas por celda de k_ef y excedencia si hay malla
    if grid_obj is not None and kef_frames and exc_frames:
        k_df = pd.concat(kef_frames, ignore_index=True)
        e_df = pd.concat(exc_frames, ignore_index=True)
        fig, axes = plt.subplots(2, 2, figsize=(9.5, 8.2), dpi=150)
        for col_i, var in enumerate(("B2", "B2Z")):
            k_mean = k_df[k_df["variante"] == var].groupby("celda", as_index=False)["k_ef"].mean()
            m1 = grid_obj.cells[["cell_id", "geometry"]].merge(k_mean, left_on="cell_id", right_on="celda", how="left")
            m1.plot(column="k_ef", ax=axes[0, col_i], legend=True, cmap="coolwarm", vmin=3.0, vmax=8.5)
            axes[0, col_i].set_title(f"k_ef medio por celda ({var})")
            axes[0, col_i].set_axis_off()

            e_mean = e_df[e_df["variante"] == var].groupby("celda", as_index=False)["tasa_excedencia"].mean()
            m2 = grid_obj.cells[["cell_id", "geometry"]].merge(e_mean, left_on="cell_id", right_on="celda", how="left")
            m2.plot(column="tasa_excedencia", ax=axes[1, col_i], legend=True, cmap="magma_r")
            axes[1, col_i].set_title(f"Tasa de excedencia estable ({var})")
            axes[1, col_i].set_axis_off()
        fig.tight_layout()
        fig.savefig(fig_dir / "mapas_coherencia.png")
        plt.close(fig)

    # 3. Perfiles a través de fronteras representativas
    valid_prof = [df for df in profiles_by_pair.values() if not df.empty]
    if valid_prof:
        prof = valid_prof[0]
        top_edges = prof.groupby(["zona_a", "zona_b"]).size().sort_values(ascending=False).head(2).index
        fig, axes = plt.subplots(1, len(top_edges), figsize=(5.0 * max(1, len(top_edges)), 3.8), dpi=150)
        axes_arr = np.atleast_1d(axes).ravel()
        for ax, (za, zb) in zip(axes_arr, top_edges, strict=True):
            sub = prof[(prof["zona_a"] == za) & (prof["zona_b"] == zb)]
            ax.boxplot(
                [sub["umbral_a"].to_numpy(), sub["umbral_b"].to_numpy()],
                tick_labels=[f"Zona {za}", f"Zona {zb}"],
            )
            ax.set_ylabel("Umbral aplicado ΔNDVI")
            ax.set_title(f"Frontera Zona {za} vs Zona {zb}")
        fig.tight_layout()
        fig.savefig(fig_dir / "perfiles_borde.png")
        plt.close(fig)


def cmd_zonas_coherencia(args: argparse.Namespace) -> int:
    settings = _load_settings_from_args(args)
    folder = Path(args.carpeta)
    folder.mkdir(parents=True, exist_ok=True)
    proto, proto_sha, _ = _active_protocol(folder)
    if not (folder / "protocolo.json").exists() and not (folder / "protocolo_v2.json").exists():
        proto_sha = None

    zonas_path = Path(args.zonas) if args.zonas else settings.zonificacion.path()
    if not zonas_path.exists():
        raise FileNotFoundError(f"No existe archivo de zonificación congelado: {zonas_path}")
    zonas_sha = hashlib.sha256(zonas_path.read_bytes()).hexdigest()
    zones_gdf = gpd.read_file(zonas_path)

    # ÚNICO comando autorizado a cargar pares de reserva (§9.4 / §12)
    hist = load_noise_histograms(folder / "ruido", include_reserve=True)
    labels, coords, _, _ = _cell_labels_and_coords(
        hist, zones_gdf, folder, zonas_path, settings.zonificacion.campo_zona
    )

    grid_obj = None
    malla_path = folder / "malla_1km.geojson"
    if malla_path.exists():
        grid_obj = grid_from_geojson(json.loads(malla_path.read_text(encoding="utf-8")), 1000)

    # Pesos de transición aproximados en malla si transicion > 0
    trans_m = float(args.transicion)
    cell_weights: np.ndarray | None = None
    if trans_m > 0 and grid_obj is not None:
        z_utm = zones_gdf.to_crs(WORKING_CRS)
        zones_sorted = sorted(set(labels.tolist()))
        z_polys = {int(r[settings.zonificacion.campo_zona]): r.geometry for _, r in z_utm.iterrows()}
        cents = grid_obj.cells.set_index("cell_id").loc[list(hist.cell_ids)].geometry.centroid
        bufs = cents.buffer(trans_m / 2.0)
        w_mat = np.zeros((len(hist.cell_ids), len(zones_sorted)), dtype=np.float64)
        for ci, buf in enumerate(bufs):
            for zi, zv in enumerate(zones_sorted):
                poly = z_polys.get(zv)
                if poly is not None and buf.intersects(poly):
                    w_mat[ci, zi] = float(buf.intersection(poly).area)
            tot = float(w_mat[ci].sum())
            if tot > 0:
                w_mat[ci] /= tot
            else:
                zi = zones_sorted.index(int(labels[ci]))
                w_mat[ci, zi] = 1.0
        cell_weights = w_mat

    rc = proto["ruido_y_coherencia"]
    k = float(rc["k_adaptativo"])
    min_drop = float(rc["adaptive_min_drop"])
    min_px = int(rc["sigma_min_pixeles"])
    min_px_cell = int(rc.get("min_pixels_cell", 500))
    block_km = float(rc.get("block_km", 5.0))
    n_boot = int(rc.get("bootstrap_coherencia_n", 1000))
    seed = int(proto.get("semilla_maestra", DEFAULT_SEED))

    reserve_pairs = [p for p in proto["pares"]["reserva"] if p in hist.pairs]
    if not reserve_pairs:
        reserve_pairs = [p for p in hist.pairs if p in RESERVE_PAIRS] or list(hist.pairs)

    analysis = None
    aoi = None
    settings_b2z = replace(
        settings,
        deteccion=replace(settings.deteccion, variant_mode="B2Z"),
        zonificacion=replace(settings.zonificacion, archivo=str(zonas_path), modo="zonas", transicion_m=trans_m),
    )
    settings_b2 = replace(settings, deteccion=replace(settings.deteccion, variant_mode="B2"), zonificacion=ZoningConfig())
    if not args.sin_gee:
        from deslizamientos.app import services
        from deslizamientos.gee import detection as gee_det
        from deslizamientos.gee import export as gee_export
        from deslizamientos.gee import session
        from deslizamientos.gee import stats as gee_stats
        from deslizamientos.gee import zoning as gee_zoning
        from deslizamientos.gee.analysis import Analysis
        from deslizamientos.gee.aoi import resolve_aoi

        session.initialize(settings.gee.project, interactive_auth=True)
        aoi = resolve_aoi(settings.aoi)
        services.register_aoi(aoi)
        analysis = Analysis(settings_b2z, aoi)

    # Descriptiva SNGR por zona en pares <= 2023 (comprobación de seguridad §12.6 #4)
    sngr_diff_min_pp: float | None = None
    sngr_min_b2: float | None = None
    sngr_min_b2z: float | None = None
    if analysis is not None and settings.sngr.extract_path().exists():
        records = sngr.load_extract_file(settings.sngr.extract_path())
        ev_diffs: list[float] = []
        mins_2, mins_z = [], []
        for yr in (2019, 2020, 2021, 2022):
            yp_s = YearPair(yr, yr + 1, Quality.RELIABLE)
            evs = tuple(sngr.select(records, sngr.MASS_MOVEMENT, yr, yr + 1))
            if not evs:
                continue
            h2 = services.sngr_event_hits(settings_b2, aoi.key, yp_s, evs, settings.sngr.buffer_m)
            hz = services.sngr_event_hits(settings_b2z, aoi.key, yp_s, evs, settings.sngr.buffer_m)
            z_wgs = zones_gdf.to_crs("EPSG:4326")
            geoms_z = z_wgs.geometry.tolist()
            z_vals = z_wgs[settings.zonificacion.campo_zona].astype(int).tolist()
            ev_zone = {}
            for e in evs:
                pt = Point(e.lon, e.lat)
                z_hit = min(zip(z_vals, geoms_z, strict=True), key=lambda t: t[1].distance(pt))[0]
                ev_zone[e.id] = z_hit
            for zv in sorted(set(z_vals)):
                e_ids = {eid for eid, zz in ev_zone.items() if zz == zv}
                sub2 = [h for h in h2 if h["sngr_id"] in e_ids and h.get("evaluable")]
                subz = [h for h in hz if h["sngr_id"] in e_ids and h.get("evaluable")]
                if len(sub2) >= 2 and len(subz) >= 2:
                    r2 = 100.0 * sum(1 for h in sub2 if h.get("detectado_B")) / len(sub2)
                    rz = 100.0 * sum(1 for h in subz if h.get("detectado_B")) / len(subz)
                    mins_2.append(r2)
                    mins_z.append(rz)
                    ev_diffs.append(rz - r2)
        if ev_diffs:
            sngr_diff_min_pp = round(float(min(ev_diffs)), 2)
            sngr_min_b2 = round(float(min(mins_2)), 2)
            sngr_min_b2z = round(float(min(mins_z)), 2)

    out_rows: list[dict[str, Any]] = []
    summary_by_pair: dict[str, dict[str, Any]] = {}
    kef_frames: list[pd.DataFrame] = []
    exc_frames: list[pd.DataFrame] = []
    profiles_by_pair: dict[str, pd.DataFrame] = {}
    levene_details: dict[str, Any] = {}

    for pair in reserve_pairs:
        thr_b2 = applied_threshold(hist, pair, None, k=k, min_drop=min_drop, min_pixels=min_px)
        thr_b2z = applied_threshold(
            hist, pair, labels, k=k, min_drop=min_drop, min_pixels=min_px, cell_zone_weights=cell_weights
        )

        slug = _pair_slug(pair)
        (folder / f"sigmas_{slug}_B2.json").write_text(
            json.dumps({"par": pair, "variante": "B2", "sigmas": list(thr_b2.sigma_table)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (folder / f"sigmas_{slug}_B2Z.json").write_text(
            json.dumps({"par": pair, "variante": "B2Z", "sigmas": list(thr_b2z.sigma_table)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        kef2 = effective_k(hist, thr_b2, min_pixels_cell=min_px_cell, labels=labels, cell_coords=coords, block_km=block_km)
        kefz = effective_k(hist, thr_b2z, min_pixels_cell=min_px_cell, labels=labels, cell_coords=coords, block_km=block_km)
        kef2["variante"] = "B2"
        kefz["variante"] = "B2Z"
        kef_frames.extend([kef2, kefz])

        exc2 = exceedance_by_cell(hist, thr_b2, labels=labels, cell_coords=coords, block_km=block_km)
        excz = exceedance_by_cell(hist, thr_b2z, labels=labels, cell_coords=coords, block_km=block_km)
        exc2["variante"] = "B2"
        excz["variante"] = "B2Z"
        exc_frames.extend([exc2, excz])

        sum2 = coherence_summary(kef2, exc2)
        sumz = coherence_summary(kefz, excz)
        iqr_ic = paired_block_bootstrap(kef2, kefz, _weighted_iqr_kef, block_km=block_km, n=n_boot, seed=seed)
        cv_ic = paired_block_bootstrap(exc2, excz, _weighted_cv_exc, block_km=block_km, n=n_boot, seed=seed)
        levene_details[pair] = {"B2": levene_log_k_ef(kef2), "B2Z": levene_log_k_ef(kefz)}

        prof_b2z = pd.DataFrame()
        bm_b2: dict[str, Any] = {"salto_borde_medio": None, "densidad_borde_vs_interior": None}
        bm_b2z: dict[str, Any] = {"salto_borde_medio": None, "densidad_borde_vs_interior": None}
        area_b2, area_b2z = None, None
        if analysis is not None:
            yp = _parse_year_pair(pair)
            zones_img, n_zones = analysis.zone_layer
            pre_img = analysis.annual_b2(yp.year_from)
            post_img = analysis.annual_b2(yp.year_to)
            valid_img = pre_img.select("n_obs").gte(settings_b2z.variante_b2.min_obs).And(
                post_img.select("n_obs").gte(settings_b2z.variante_b2.min_obs)
            )
            d_ndvi = post_img.select("NDVI").subtract(pre_img.select("NDVI")).rename("dNDVI")
            thr_img_z = gee_det.adaptive_threshold(
                d_ndvi,
                pre_img.select("NDVI"),
                valid_img,
                analysis.terrain.slope,
                analysis.aoi,
                k,
                min_drop,
                zones=zones_img,
                n_zones=n_zones,
                min_pixels=min_px,
                transition_m=trans_m,
            )
            prof_b2z = gee_zoning.threshold_profiles(
                thr_img_z, zones_gdf, campo_zona=settings.zonificacion.campo_zona
            )
            profiles_by_pair[pair] = prof_b2z

            ch_b2 = analysis.pair_change_b2(yp, use_zones=False)
            ch_b2z = analysis.pair_change_b2(yp, use_zones=True)
            st_b2 = gee_stats.change_stats(ch_b2, analysis.aoi, settings_b2.variante_b2.stats_scale, pair)
            st_b2z = gee_stats.change_stats(ch_b2z, analysis.aoi, settings_b2z.variante_b2.stats_scale, pair)
            area_b2 = round(float(st_b2.total_km2), 3)
            area_b2z = round(float(st_b2z.total_km2), 3)

            feats_b2 = services.candidate_features(settings_b2, aoi.key, yp, 10, 500.0, 2000, "B2").get("features", [])
            feats_b2z = services.candidate_features(settings_b2z, aoi.key, yp, 10, 500.0, 2000, "B2Z").get("features", [])
            gdf_c2 = (
                gpd.GeoDataFrame(geometry=[shape(f["geometry"]) for f in feats_b2], crs="EPSG:4326")
                if feats_b2
                else gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
            )
            gdf_cz = (
                gpd.GeoDataFrame(geometry=[shape(f["geometry"]) for f in feats_b2z], crs="EPSG:4326")
                if feats_b2z
                else gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
            )
            bm_b2 = border_metrics(pd.DataFrame(), gdf_c2, zones_gdf)
            bm_b2z = border_metrics(prof_b2z, gdf_cz, zones_gdf)
            del gee_export

        summary_by_pair[pair] = {
            "iqr_k_ef_ic95": iqr_ic,
            "cv_excedencia_ic95": cv_ic,
            "densidad_borde_vs_interior": bm_b2z.get("densidad_borde_vs_interior"),
            "recall_sngr_diff_min_zona": sngr_diff_min_pp,
            "b2": sum2,
            "b2z": sumz,
            "salto_b2z": bm_b2z.get("salto_borde_medio"),
        }

        iqr_ic_str = f"[{iqr_ic[0]:+.4f}; {iqr_ic[1]:+.4f}, {iqr_ic[2]:+.4f}]"
        cv_ic_str = f"[{cv_ic[0]:+.4f}; {cv_ic[1]:+.4f}, {cv_ic[2]:+.4f}]"
        for var_lbl, s_dict, ic_i, ic_c, bm_d, area_v, sngr_v in (
            ("B2", sum2, "0 [ref]", "0 [ref]", bm_b2, area_b2, sngr_min_b2),
            ("B2Z", sumz, iqr_ic_str, cv_ic_str, bm_b2z, area_b2z, sngr_min_b2z),
        ):
            out_rows.append(
                {
                    "par": pair,
                    "variante": var_lbl,
                    "zonas_sha256": zonas_sha,
                    "transicion_m": trans_m if var_lbl == "B2Z" else 0.0,
                    "iqr_k_ef": s_dict["iqr_k_ef"],
                    "iqr_k_ef_ic95": ic_i,
                    "frac_k_ef_lt4": s_dict["frac_k_ef_lt4"],
                    "frac_k_ef_gt8": s_dict["frac_k_ef_gt8"],
                    "cv_excedencia": s_dict["cv_excedencia"],
                    "cv_excedencia_ic95": ic_c,
                    "frac_celdas_3x": s_dict["frac_celdas_3x"],
                    "cv_entre_zonas": s_dict["cv_entre_zonas"],
                    "salto_borde_medio": bm_d.get("salto_borde_medio"),
                    "densidad_borde_vs_interior": bm_d.get("densidad_borde_vs_interior"),
                    "area_km2": area_v,
                    "recall_sngr_min_zona": sngr_v,
                    "decision": "",
                    "nota": "Precisión no verificada sin etiquetas (evaluación de coherencia)",
                }
            )

    decision = decide(summary_by_pair, proto)
    for r in out_rows:
        r["decision"] = decision

    out_csv = folder / "evaluacion_coherencia.csv"
    pd.DataFrame(out_rows).to_csv(out_csv, index=False)
    (folder / "evaluacion_coherencia.json").write_text(
        json.dumps(
            run_metadata(
                settings_b2z,
                protocolo_sha256=proto_sha,
                zonas_sha256=zonas_sha,
                transicion_m=trans_m,
                decision=decision,
                resumen_por_par=summary_by_pair,
                levene_log_k_ef=levene_details,
                nota="Precisión no verificada con fotointerpretación (solo coherencia del umbral).",
            ),
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )

    _save_coherence_figures(folder / "figuras", kef_frames, exc_frames, grid_obj, profiles_by_pair)
    print(f"Evaluación de coherencia escrita en {out_csv} -> decisión: {decision}")
    return 0
