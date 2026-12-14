"""Pruebas unitarias offline de zonificación (§15.1)."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from scipy.sparse import csgraph
from shapely.geometry import box

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.precipitation import RainClimatology, RainGrid
from deslizamientos.domain.zoning import (
    FeatureSpec,
    Grid,
    NoiseHistograms,
    apply_features,
    build_grid,
    default_protocol,
    flag_water,
    homogeneity,
    impute_missing_by_neighbors,
    interpolate_rain,
    load_noise_histograms,
    noise_utility,
    postprocess,
    prepare_features,
    renumber_by_elevation,
    save_noise_histograms,
    score_and_rank,
    shape_metrics,
    stability,
    validate_physical_ranges,
)
from deslizamientos.domain.zoning_eval import (
    applied_threshold,
    coherence_summary,
    decide,
    effective_k,
    exceedance_by_cell,
    paired_block_bootstrap,
)
from deslizamientos.domain.zoning_methods import run_method


def _square_grid(nrows: int = 6, ncols: int = 6, size_m: int = 1000, island: bool = False) -> Grid:
    rows = []
    coords = [(r, c) for r in range(nrows) for c in range(ncols)]
    if island:
        coords.append((nrows // 2, ncols + 3))
    for r, c in coords:
        rows.append(
            {
                "cell_id": f"{r}_{c}",
                "row": r,
                "col": c,
                "area_km2_aoi": 1.0,
                "frac_aoi": 1.0,
                "centroid_lat": 0.3 + r * 0.009,
                "centroid_lon": -78.6 + c * 0.009,
                "es_agua": False,
                "geometry": box(c * size_m, r * size_m, (c + 1) * size_m, (r + 1) * size_m),
            }
        )
    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:32617")
    return Grid(cells=gdf, size_m=size_m)


def _hist_from_samples(samples_by_cell_slope: dict[tuple[str, int, int], np.ndarray], pairs: tuple[str, ...], cell_ids: tuple[str, ...], slope_classes: tuple[int, ...]) -> NoiseHistograms:
    edges = np.linspace(-0.6, 0.6, 121)
    counts = np.zeros((len(pairs), len(cell_ids), len(slope_classes), 120), dtype=np.int64)
    for (pair, ci, si), vals in samples_by_cell_slope.items():
        pi = pairs.index(pair)
        clipped = np.clip(vals, -0.5999, 0.5999)
        h, _ = np.histogram(clipped, bins=edges)
        counts[pi, ci, si, :] = h
    return NoiseHistograms(pairs=pairs, cell_ids=cell_ids, slope_classes=slope_classes, edges=edges, counts=counts)


def test_build_grid_cells_and_area():
    # Rectángulo en UTM 17N equivalente a ~3.5 km × 3.0 km (fracciones 1.0 y 0.5, descartando bordes < 0.25)
    rect_utm = gpd.GeoSeries([box(770000, 30000, 773400, 33200)], crs="EPSG:32617").to_crs("EPSG:4326").iloc[0]
    grid = build_grid(rect_utm.__geo_interface__, size_m=1000, min_frac=0.25)
    assert len(grid.cells) > 0
    assert (grid.cells["frac_aoi"] >= 0.25).all()
    assert (grid.cells["area_km2_aoi"] <= 1.0001).all()
    assert abs(float(grid.cells["area_km2_aoi"].sum()) - 3.4 * 3.2) < 1.2


def test_adjacency_rook_queen_symmetric():
    grid = _square_grid(4, 4)
    W_rook = grid.adjacency("rook")
    W_queen = grid.adjacency("queen")
    assert (W_rook != W_rook.T).nnz == 0
    assert (W_queen != W_queen.T).nnz == 0
    assert int(W_rook[0].sum()) == 2  # esquina (0,0)
    assert int(W_queen[0].sum()) == 3
    interior = 1 * 4 + 1  # (1,1)
    assert int(W_rook[interior].sum()) == 4
    assert int(W_queen[interior].sum()) == 8


def test_graph_connected_after_island_fix():
    grid = _square_grid(5, 5, island=True)
    W = grid.adjacency("rook")
    n_comp, _ = csgraph.connected_components(W, directed=False)
    assert n_comp == 1
    assert W[-1].sum() >= 1


def test_prepare_features_weights_groups():
    rng = np.random.default_rng(7)
    n = 120
    # Grupo A con 5 variables i.i.d.; Grupo B con 1 variable i.i.d. (sin PCA para medir distancias exactas)
    df = pd.DataFrame(
        {
            "cell_id": [str(i) for i in range(n)],
            "a1": rng.normal(size=n),
            "a2": rng.normal(size=n),
            "a3": rng.normal(size=n),
            "a4": rng.normal(size=n),
            "a5": rng.normal(size=n),
            "b1": rng.normal(size=n),
        }
    )
    spec = FeatureSpec(
        groups={"A": ("a1", "a2", "a3", "a4", "a5"), "B": ("b1",)},
        log_vars=(),
        logit_vars=(),
        winsor=(0.0, 100.0),
        scaling="zscore",
        pca_variance=None,
    )
    fm = prepare_features(df, spec)
    var_a = float(np.sum(np.var(fm.X[:, :5], axis=0)))
    var_b = float(np.var(fm.X[:, 5]))
    assert abs(var_a - var_b) < 1e-6


def test_prepare_features_robust_to_outliers():
    base = np.linspace(10.0, 20.0, 100)
    df1 = pd.DataFrame({"cell_id": [str(i) for i in range(100)], "v": base})
    out = base.copy()
    out[-1] = 1e6
    df2 = pd.DataFrame({"cell_id": [str(i) for i in range(100)], "v": out})
    spec = FeatureSpec(groups={"g": ("v",)}, log_vars=(), logit_vars=(), winsor=(1.0, 99.0), scaling="robust", pca_variance=None)
    fm1 = prepare_features(df1, spec)
    fm2 = prepare_features(df2, spec)
    assert np.max(np.abs(fm1.X[:-1] - fm2.X[:-1])) < 0.05


def test_apply_features_same_transform():
    df_1km = pd.read_csv(PROJECT_ROOT / "tests" / "data" / "zonas_sinteticas.csv")
    spec = FeatureSpec(
        groups={"t": ("elev_med", "pend_media", "rugosidad"), "c": ("lluvia_anual", "lluvia_p95_5d")},
        log_vars=("rugosidad", "lluvia_p95_5d"),
        logit_vars=(),
    )
    fm = prepare_features(df_1km, spec)
    X_applied = apply_features(df_1km, fm, spec)
    assert np.allclose(X_applied, fm.X, atol=1e-9)


def test_postprocess_contiguity_and_min_area():
    grid = _square_grid(6, 6)  # 36 km²
    W = grid.adjacency("rook")
    raw = np.ones(36, dtype=int)
    raw[:12] = 1
    raw[12:34] = 2
    raw[34:] = 3  # fragmento de 2 km² < 5 km²
    lbl, info = postprocess(raw, grid, W, min_area_km2=5.0)
    assert info["n_zones_after"] == 2
    assert info["n_merges"] >= 1
    sm = shape_metrics(grid, lbl)
    assert sm["k_eff"] == 2 and 0.0 < sm["polsby_popper"] <= 1.0
    for z in set(lbl.tolist()):
        m = lbl == z
        n_comp, _ = csgraph.connected_components(W[m][:, m], directed=False)
        assert n_comp == 1
        assert float(grid.cells.loc[m, "area_km2_aoi"].sum()) >= 5.0


def test_postprocess_merges_to_longest_border():
    # Fila única de 3 celdas x=0,1,2 más extensión arriba de celda x=0 (más frontera con zona 1)
    geoms = [
        box(0, 0, 1000, 1000),   # 0: zona 1
        box(0, 1000, 1000, 2000),  # 1: fragmento pequeño (0.5 km²), comparte 1000m con zona 1 y esquina con zona 2
        box(1000, 1000, 2000, 2000),  # 2: zona 2 (solo 200 m de frontera compartida arriba)
    ]
    # Reemplazamos con contacto largo vs corto explícito:
    geoms = [
        box(0, 0, 1000, 3000),       # 0: zona 1, 3 km² (comparte 3000 m verticales con fragmento)
        box(1000, 0, 1200, 3000),    # 1: fragmento pequeño, 0.6 km² (< 2.0 km²)
        box(1200, 2500, 3200, 4500), # 2: zona 2, 4 km² (comparte solo 500 m verticales)
    ]
    gdf = gpd.GeoDataFrame(
        {
            "cell_id": ["0", "1", "2"],
            "row": [0, 0, 1],
            "col": [0, 1, 2],
            "area_km2_aoi": [3.0, 0.6, 4.0],
            "frac_aoi": [1.0, 1.0, 1.0],
            "es_agua": [False, False, False],
            "geometry": geoms,
        },
        geometry="geometry",
        crs="EPSG:32617",
    )
    W = np.array([[0, 1, 0], [1, 0, 1], [0, 1, 0]], dtype=np.int8)
    from scipy import sparse

    lbl, _ = postprocess(np.array([1, 3, 2]), Grid(cells=gdf, size_m=1000), sparse.csr_matrix(W), min_area_km2=2.0)
    assert lbl[1] == lbl[0]


def test_renumber_by_elevation():
    labels = np.array([3, 3, 1, 1, 2, 2])
    elev = np.array([3500, 3600, 2000, 2200, 800, 900], dtype=float)
    out = renumber_by_elevation(labels, elev)
    assert list(out) == [3, 3, 2, 2, 1, 1]


def test_homogeneity_perfect_partition():
    X = np.vstack([np.zeros((10, 3)), np.ones((10, 3)) * 5.0, np.ones((10, 3)) * -5.0])
    labels = np.array([1] * 10 + [2] * 10 + [3] * 10)
    m = homogeneity(X, labels)
    assert m["r2"] == pytest.approx(1.0, abs=1e-9)
    assert m["silhouette"] == pytest.approx(1.0, abs=1e-9)


def test_stability_identical_runs():
    part = np.array([1, 1, 2, 2, 3, 3])
    assert stability([part, part.copy(), part.copy()]) == pytest.approx(1.0, abs=1e-9)


def test_noise_histogram_sigma_matches_exact():
    rng = np.random.default_rng(123)
    vals = rng.normal(0.0, 0.035, size=25000)
    exact_sig = float((np.percentile(vals, 75.0) - np.percentile(vals, 25.0)) / 1.349)
    hist = _hist_from_samples({("2019→2020", 0, 0): vals}, ("2019→2020",), ("c0",), (0,))
    hist_sig = hist.sigma(np.array([True]), 0, 0)
    assert abs(hist_sig - exact_sig) < 0.001


def test_noise_utility_prefers_true_zones():
    rng = np.random.default_rng(11)
    cell_ids = tuple(f"c{i}" for i in range(20))
    pairs = ("2019→2020", "2020→2021", "2021→2022")
    slope_classes = (0,)
    # Dos zonas claras con ruido diferente (0.025 vs 0.055)
    sig_map = {**{i: 0.025 for i in range(10)}, **{i: 0.055 for i in range(10, 20)}}
    samples = {}
    for p in pairs:
        for ci in range(20):
            samples[(p, ci, 0)] = rng.normal(0.0, sig_map[ci], size=1200)
    hist = _hist_from_samples(samples, pairs, cell_ids, slope_classes)
    true_z = np.array([1] * 10 + [2] * 10)
    wrong_z = np.array([1 if i % 2 == 0 else 2 for i in range(20)])

    u_true = noise_utility(hist, true_z, ("2019→2020", "2020→2021"), ("2021→2022",), min_pixels=500)
    u_wrong = noise_utility(hist, wrong_z, ("2019→2020", "2020→2021"), ("2021→2022",), min_pixels=500)
    assert u_true["rmse_log_sigma_val"] < u_true["rmse_log_sigma_r1_val"]
    assert u_true["rmse_log_sigma_val"] < u_wrong["rmse_log_sigma_val"]
    assert u_true["cv_excedencia_val"] < u_wrong["cv_excedencia_val"]


def test_noise_utility_fallback():
    rng = np.random.default_rng(17)
    cell_ids = ("c0", "c1", "c2", "c3")
    pairs = ("2019→2020", "2021→2022")
    samples = {}
    # Zona 2 (c2,c3) tiene muy pocos píxeles (< 2000) -> debe activar fallback
    for p in pairs:
        samples[(p, 0, 0)] = rng.normal(0, 0.03, 1500)
        samples[(p, 1, 0)] = rng.normal(0, 0.03, 1500)
        samples[(p, 2, 0)] = rng.normal(0, 0.05, 50)
        samples[(p, 3, 0)] = rng.normal(0, 0.05, 50)
    hist = _hist_from_samples(samples, pairs, cell_ids, (0,))
    u = noise_utility(hist, np.array([1, 1, 2, 2]), ("2019→2020",), ("2021→2022",), min_pixels=2000, min_pixels_cell=40)
    assert u["fallback_frac"] >= 0.5


def test_score_and_rank_filters_and_tiebreak():
    proto = default_protocol()
    proto["seleccion"]["min_area_km2"] = 100.0
    df = pd.DataFrame(
        [
            {
                "run_id": "r1",
                "method": "R1",
                "k_eff": 1,
                "min_zone_km2": 1800.0,
                "frac_reassigned": 0.0,
                "stability_ari": 1.0,
                "rmse_log_sigma_val": 0.30,
                "rmse_log_sigma_r1_val": 0.30,
                "cv_excedencia_val": 0.50,
                "r2": 0.0,
                "polsby_popper": 0.5,
            },
            {
                "run_id": "bad_size",
                "method": "M1",
                "k_eff": 4,
                "min_zone_km2": 80.0,  # < 100
                "frac_reassigned": 0.0,
                "stability_ari": 0.9,
                "rmse_log_sigma_val": 0.10,
                "rmse_log_sigma_r1_val": 0.30,
                "cv_excedencia_val": 0.2,
                "r2": 0.8,
                "polsby_popper": 0.6,
            },
            {
                "run_id": "win_r0",
                "method": "R0",  # Empatado con M5 -> debe ganar R0 por simplicidad
                "k_eff": 4,
                "min_zone_km2": 150.0,
                "frac_reassigned": 0.0,
                "stability_ari": 1.0,
                "rmse_log_sigma_val": 0.20,
                "rmse_log_sigma_r1_val": 0.30,
                "cv_excedencia_val": 0.25,
                "r2": 0.65,
                "polsby_popper": 0.55,
            },
            {
                "run_id": "tie_m5",
                "method": "M5",
                "k_eff": 4,
                "min_zone_km2": 150.0,
                "frac_reassigned": 0.0,
                "stability_ari": 1.0,
                "rmse_log_sigma_val": 0.20,
                "rmse_log_sigma_r1_val": 0.30,
                "cv_excedencia_val": 0.25,
                "r2": 0.65,
                "polsby_popper": 0.55,
            },
        ]
    )
    ranked = score_and_rank(df, proto)
    passed = ranked[ranked["pasa_filtros"]]
    assert len(passed) == 2
    assert passed.iloc[0]["run_id"] == "win_r0"


def test_independence_no_old_sample_columns():
    df_1km = pd.read_csv(PROJECT_ROOT / "tests" / "data" / "zonas_sinteticas.csv").head(30).copy()
    spec = FeatureSpec(groups={"g": ("elev_med", "pend_media")}, log_vars=(), logit_vars=(), pca_variance=None)
    for forbidden in ("etiqueta", "estrato", "particion", "dNDVI", "iige_class"):
        bad = df_1km.copy()
        bad[forbidden] = 0
        with pytest.raises(ValueError, match="independencia"):
            prepare_features(bad, spec)

    grid = _square_grid(5, 6)
    fm = prepare_features(df_1km, spec)
    fm_bad = FeatureMatrix_like_bad(fm)
    with pytest.raises(ValueError, match="independencia"):
        run_method("M1", fm_bad, grid, grid.adjacency("rook"), {"k": 2}, seed=1, df_raw=df_1km)


def FeatureMatrix_like_bad(fm):
    from dataclasses import replace

    return replace(fm, columns=("elev_med", "etiqueta"))


def test_reserve_pairs_not_loaded_by_default(tmp_path):
    counts = np.ones((4, 1, 120), dtype=np.int64)
    cids = ("0_0", "0_1", "1_0", "1_1")
    save_noise_histograms(tmp_path, "2019→2020", cids, counts, is_reserve=False)
    save_noise_histograms(tmp_path, "2023→2024", cids, counts, is_reserve=True)
    save_noise_histograms(tmp_path, "2024→2025", cids, counts, is_reserve=True)

    h_default = load_noise_histograms(tmp_path)
    assert h_default.pairs == ("2019→2020",)
    h_all = load_noise_histograms(tmp_path, include_reserve=True)
    assert set(h_all.pairs) == {"2019→2020", "2023→2024", "2024→2025"}


def test_noise_utility_rejects_reserve_pairs(tmp_path):
    counts = np.ones((4, 1, 120), dtype=np.int64) * 20
    cids = ("0_0", "0_1", "1_0", "1_1")
    save_noise_histograms(tmp_path, "2019→2020", cids, counts, is_reserve=False)
    save_noise_histograms(tmp_path, "2023→2024", cids, counts, is_reserve=True)
    hist = load_noise_histograms(tmp_path, include_reserve=True)
    with pytest.raises(ValueError, match="reserva"):
        noise_utility(hist, np.array([1, 1, 2, 2]), ("2019→2020",), ("2023→2024",))


def test_effective_k_perfect_coherence():
    rng = np.random.default_rng(3)
    cell_ids = tuple(f"c{i}" for i in range(6))
    samples = {}
    for ci in range(6):
        # σ = 0.04 -> k * σ = 0.22 > 0.15 (piso no manda)
        samples[("2023→2024", ci, 0)] = rng.normal(0, 0.04, 1200)
    hist = _hist_from_samples(samples, ("2023→2024",), cell_ids, (0,))
    lbl = np.array([1, 1, 1, 2, 2, 2])
    thr = applied_threshold(hist, "2023→2024", lbl, k=5.5, min_drop=-0.15, min_pixels=500)
    kef = effective_k(hist, thr, min_pixels_cell=500, labels=lbl)
    assert len(kef) == 6
    assert np.allclose(kef["k_ef"], 5.5, atol=0.35)


def test_effective_k_detects_incoherence():
    rng = np.random.default_rng(4)
    cell_ids = tuple(f"c{i}" for i in range(12))
    samples = {}
    for ci in range(6):
        samples[("2023→2024", ci, 0)] = rng.normal(0, 0.032, 1500)
    for ci in range(6, 12):
        samples[("2023→2024", ci, 0)] = rng.normal(0, 0.070, 1500)
    hist = _hist_from_samples(samples, ("2023→2024",), cell_ids, (0,))
    lbl = np.array([1] * 6 + [2] * 6)
    thr_b2 = applied_threshold(hist, "2023→2024", None, min_pixels=500)
    thr_b2z = applied_threshold(hist, "2023→2024", lbl, min_pixels=500)
    sum_b2 = coherence_summary(effective_k(hist, thr_b2, 500, lbl), exceedance_by_cell(hist, thr_b2, lbl))
    sum_b2z = coherence_summary(effective_k(hist, thr_b2z, 500, lbl), exceedance_by_cell(hist, thr_b2z, lbl))
    assert sum_b2["iqr_k_ef"] > sum_b2z["iqr_k_ef"]


def test_exceedance_matches_histogram():
    rng = np.random.default_rng(99)
    vals = rng.normal(0.0, 0.05, size=20000)
    hist = _hist_from_samples({("2023→2024", 0, 0): vals}, ("2023→2024",), ("c0",), (0,))
    exact_rate = float(np.mean(vals < -0.10))
    est_rate = hist.exceed_rate(0, 0, 0, -0.10)
    assert abs(est_rate - exact_rate) <= 0.005


def test_paired_block_bootstrap_deterministic():
    df1 = pd.DataFrame(
        {
            "celda": [f"c{i}" for i in range(20)],
            "bloque": [f"b{i // 2}" for i in range(20)],
            "k_ef": np.linspace(4.0, 7.0, 20),
            "n_estables": [1000] * 20,
        }
    )
    df2 = df1.assign(k_ef=np.full(20, 5.5))

    def stat(d: pd.DataFrame) -> float:
        return float(np.percentile(d["k_ef"], 75) - np.percentile(d["k_ef"], 25))

    r1 = paired_block_bootstrap(df1, df2, stat, n=200, seed=42)
    r2 = paired_block_bootstrap(df1, df2, stat, n=200, seed=42)
    assert r1 == r2
    assert r1[2] < 0.0
    assert paired_block_bootstrap(df1, df1, stat, n=100, seed=42) == (0.0, 0.0, 0.0)


def test_decide_rules():
    proto = default_protocol()
    good = {
        "iqr_k_ef_ic95": (-0.6, -0.8, -0.4),
        "cv_excedencia_ic95": (-0.2, -0.3, -0.05),
        "densidad_borde_vs_interior": 1.1,
        "recall_sngr_diff_min_zona": 0.0,
    }
    bad = {
        "iqr_k_ef_ic95": (0.2, 0.05, 0.4),
        "cv_excedencia_ic95": (0.1, 0.0, 0.2),
        "densidad_borde_vs_interior": 1.1,
        "recall_sngr_diff_min_zona": 0.0,
    }
    assert decide({"2023→2024": good, "2024→2025": good}, proto) == "coherente"
    assert decide({"2023→2024": bad, "2024→2025": bad}, proto) == "no_coherente"
    assert decide({"2023→2024": good, "2024→2025": bad}, proto) == "no_concluyente"


def test_interpolate_rain_and_impute_and_ranges():
    grid = _square_grid(3, 3)
    dates = np.array(["2020-01-01", "2020-01-02"], dtype="datetime64[D]")
    rain = RainGrid(
        product="chirps",
        dates=dates,
        lats=np.array([0.33, 0.28]),
        lons=np.array([-78.62, -78.57]),
        values=np.ones((2, 2, 2), dtype=np.float32) * 5.0,
        pixel_deg=0.05,
        day_convention="d",
        collection_id="C",
    )
    clim = RainClimatology(
        product="chirps",
        base=(2001, 2025),
        windows=(5,),
        quantiles=np.full((1, 101, 2, 2), 80.0, dtype=np.float32),
        annual_mean=np.array([[1200.0, 1800.0], [1400.0, 2000.0]], dtype=np.float32),
        monthly_mean=np.full((12, 2, 2), 120.0, dtype=np.float32),
    )
    df_r = interpolate_rain(grid, rain, clim)
    assert len(df_r) == 9
    assert df_r["lluvia_anual"].between(1200.0, 2000.0).all()

    df_bad = pd.DataFrame(
        {
            "cell_id": grid.cells["cell_id"],
            "elev_med": [1500.0, np.nan] + [1600.0] * 7,
            "pend_media": [20.0] * 9,
            "frac_limpia": [0.7] * 9,
            "lluvia_anual": df_r["lluvia_anual"],
        }
    )
    # 1/9 > 2% -> falla con 0.02, pasa con limit=0.20 y se imputa por vecinos
    with pytest.raises(ValueError):
        impute_missing_by_neighbors(df_bad, grid.adjacency("rook"), ["elev_med"], frac_limit=0.02)
    fixed = impute_missing_by_neighbors(df_bad, grid.adjacency("rook"), ["elev_med"], frac_limit=0.20)
    assert not fixed["elev_med"].isna().any()
    assert validate_physical_ranges(fixed) == []

    g_water = flag_water(grid, {"0_0": 0.9}, threshold=0.5)
    assert bool(g_water.cells.iloc[0]["es_agua"]) is True


def test_coherence_command_writes_outputs(tmp_path):
    import json

    from deslizamientos.cli import main as cli_main
    from deslizamientos.domain.zoning import grid_to_geojson, write_protocol

    # 1. Protocolo sintético con par de reserva
    proto = default_protocol()
    write_protocol(tmp_path / "protocolo.json", proto)

    # 2. Malla y variables mínimas de 8 celdas (4 en zona 1, 4 en zona 2)
    grid = _square_grid(2, 4)
    (tmp_path / "malla_1km.geojson").write_text(json.dumps(grid_to_geojson(grid)), encoding="utf-8")

    # 3. Zonificación GeoJSON sintética cubierta por la malla
    b1 = grid.cells.iloc[:4].geometry.union_all()
    b2 = grid.cells.iloc[4:].geometry.union_all()
    gdf_z = gpd.GeoDataFrame(
        {
            "zona": [1, 2],
            "nombre": ["Zona Baja", "Zona Alta"],
            "area_km2": [4.0, 4.0],
            "geometry": [b1, b2],
        },
        crs="EPSG:32617",
    ).to_crs("EPSG:4326")
    z_geo = tmp_path / "zonas_v1.geojson"
    z_geo.write_text(gdf_z.to_json(), encoding="utf-8")
    pd.DataFrame(
        {
            "cell_id": grid.cells["cell_id"].astype(str).tolist(),
            "zona": [1] * 4 + [2] * 4,
            "nombre": ["Zona Baja"] * 4 + ["Zona Alta"] * 4,
        }
    ).to_csv(tmp_path / "zonas_v1_celdas.csv", index=False)

    # 4. Histogramas sintéticos en ruido/reserva/
    rng = np.random.default_rng(11)
    cids = tuple(grid.cells["cell_id"].astype(str).tolist())
    edges = np.linspace(-0.6, 0.6, 121)
    for pair in ("2023→2024", "2024→2025"):
        counts = np.zeros((8, 2, 120), dtype=np.int64)
        for ci in range(8):
            sig = 0.030 if ci < 4 else 0.065
            for si in range(2):
                vals = rng.normal(0.0, sig, size=2500)
                hist_c, _ = np.histogram(np.clip(vals, -0.599, 0.599), bins=edges)
                counts[ci, si, :] = hist_c
        save_noise_histograms(tmp_path / "ruido", pair, cids, counts, is_reserve=True)

    rc = cli_main(
        [
            "zonas",
            "coherencia",
            "--transicion",
            "0",
            "--sin-gee",
            "--carpeta",
            str(tmp_path),
            "--zonas",
            str(z_geo),
        ]
    )
    assert rc == 0
    coh_csv = tmp_path / "evaluacion_coherencia.csv"
    assert coh_csv.exists()
    assert (tmp_path / "evaluacion_coherencia.json").exists()
    assert (tmp_path / "sigmas_2023_2024_B2.json").exists()
    assert (tmp_path / "sigmas_2023_2024_B2Z.json").exists()
    df_coh = pd.read_csv(coh_csv)
    expected_cols = [
        "par",
        "variante",
        "zonas_sha256",
        "transicion_m",
        "iqr_k_ef",
        "iqr_k_ef_ic95",
        "frac_k_ef_lt4",
        "frac_k_ef_gt8",
        "cv_excedencia",
        "cv_excedencia_ic95",
        "frac_celdas_3x",
        "cv_entre_zonas",
        "salto_borde_medio",
        "densidad_borde_vs_interior",
        "area_km2",
        "recall_sngr_min_zona",
        "decision",
        "nota",
    ]
    assert list(df_coh.columns) == expected_cols
    assert len(df_coh) == 4
    assert set(df_coh["variante"]) == {"B2", "B2Z"}
    assert df_coh["decision"].iloc[0] == "coherente"
