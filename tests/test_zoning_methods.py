"""Pruebas de métodos de zonificación M1–M7, R0 y R1 sobre regiones sintéticas (§15.2)."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from scipy import sparse
from scipy.sparse import csgraph
from shapely.geometry import box
from sklearn.metrics import adjusted_rand_score

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.zoning import FeatureSpec, Grid, prepare_features
from deslizamientos.domain.zoning_methods import method_grid, run_method


def _synthetic_bundle():
    df = pd.read_csv(PROJECT_ROOT / "tests" / "data" / "zonas_sinteticas.csv")
    # Usar las 400 celdas contiguas de la malla 20x20
    df_main = df[df["col"] < 20].sort_values(["row", "col"]).reset_index(drop=True)
    geoms = [
        box(int(c) * 1000, int(r) * 1000, (int(c) + 1) * 1000, (int(r) + 1) * 1000)
        for r, c in zip(df_main["row"], df_main["col"], strict=True)
    ]
    gdf = gpd.GeoDataFrame(
        {
            "cell_id": df_main["cell_id"],
            "row": df_main["row"],
            "col": df_main["col"],
            "area_km2_aoi": df_main["area_km2_aoi"],
            "frac_aoi": df_main["frac_aoi"],
            "centroid_lat": df_main["centroid_lat"],
            "centroid_lon": df_main["centroid_lon"],
            "es_agua": df_main["es_agua"],
            "elev_med": df_main["elev_med"],
        },
        geometry=geoms,
        crs="EPSG:32617",
    )
    grid = Grid(cells=gdf, size_m=1000)
    spec = FeatureSpec(
        groups={
            "terreno": ("elev_med", "pend_media", "rugosidad"),
            "clima": ("lluvia_anual", "lluvia_p95_5d"),
            "cobertura": ("ndvi_med", "dw_trees", "frac_limpia"),
        },
        log_vars=("rugosidad", "lluvia_p95_5d"),
        logit_vars=("dw_trees", "frac_limpia"),
        pca_variance=None,
    )
    fm = prepare_features(df_main, spec)
    W = grid.adjacency("rook")
    truth = df_main["true_region"].to_numpy(dtype=int)
    return df_main, grid, fm, W, truth


def _synthetic_snic_from_regions(grid: Grid, fm) -> dict[str, object]:
    """Superpíxeles sintéticos 2x2 alineados a bloques para probar M7 offline."""
    rows = grid.cells["row"].to_numpy(dtype=int)
    cols = grid.cells["col"].to_numpy(dtype=int)
    sp_coords = sorted({(r // 2, c // 2) for r, c in zip(rows, cols, strict=True)})
    sp_idx = {rc: i for i, rc in enumerate(sp_coords)}
    cell_to_sp = np.array([sp_idx[(int(r) // 2, int(c) // 2)] for r, c in zip(rows, cols, strict=True)])
    X_sp = np.vstack([np.mean(fm.X[cell_to_sp == i], axis=0) for i in range(len(sp_coords))])
    edges_r, edges_c = [], []
    for i, (sr, sc) in enumerate(sp_coords):
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            j = sp_idx.get((sr + dr, sc + dc))
            if j is not None:
                edges_r.append(i)
                edges_c.append(j)
    W_sp = sparse.csr_matrix(
        (np.ones(len(edges_r), dtype=np.int8), (edges_r, edges_c)),
        shape=(len(sp_coords), len(sp_coords)),
    )
    return {"X_sp": X_sp, "W_sp": W_sp, "cell_to_sp": cell_to_sp}


@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("M1", {"k": 3, "min_area_km2": 50.0}),
        ("M2", {"k": 3, "covariance_type": "diag", "min_area_km2": 50.0}),
        ("M3", {"k": 3, "min_area_km2": 50.0}),
        ("M7", {"k": 3, "min_area_km2": 50.0}),
    ],
)
def test_sklearn_methods_recover_synthetic_regions(method, params):
    df_main, grid, fm, W, truth = _synthetic_bundle()
    snic = _synthetic_snic_from_regions(grid, fm) if method == "M7" else None
    res = run_method(method, fm, grid, W, params, seed=42, df_raw=df_main, snic_data=snic)
    ari = adjusted_rand_score(truth, res.labels)
    assert ari >= 0.90
    if method in ("M3",):
        for z in set(res.raw_labels.tolist()):
            m = res.raw_labels == z
            nc, _ = csgraph.connected_components(W[m][:, m], directed=False)
            assert nc == 1


@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("M4", {"k": 3, "min_area_km2": 80.0}),
        ("M5", {"k": 3, "linkage": "fullorder-wardlinkage", "min_area_km2": 80.0}),
        ("M6", {"min_area_km2": 100.0}),
    ],
)
def test_pygeoda_methods_recover_regions_and_are_contiguous_before_postprocess(method, params):
    pytest.importorskip("pygeoda")
    df_main, grid, fm, W, truth = _synthetic_bundle()
    res = run_method(method, fm, grid, W, params, seed=42, df_raw=df_main)
    for z in set(res.raw_labels.tolist()):
        m = res.raw_labels == z
        nc, _ = csgraph.connected_components(W[m][:, m], directed=False)
        assert nc == 1
    if method in ("M4", "M5"):
        assert adjusted_rand_score(truth, res.labels) >= 0.90
    else:
        assert res.extra["n_zones_after"] >= 3


def test_maxp_returns_more_zones_with_smaller_min_area():
    pytest.importorskip("pygeoda")
    df_main, grid, fm, W, _ = _synthetic_bundle()
    small = run_method("M6", fm, grid, W, {"min_area_km2": 60.0}, seed=11, df_raw=df_main)
    large = run_method("M6", fm, grid, W, {"min_area_km2": 160.0}, seed=11, df_raw=df_main)
    assert small.extra["k_raw"] > large.extra["k_raw"]


def test_r0_r1_and_determinism():
    df_main, grid, fm, W, _ = _synthetic_bundle()
    r1 = run_method("R1", fm, grid, W, {}, seed=None, df_raw=df_main)
    assert set(r1.labels.tolist()) == {1}

    r0 = run_method("R0", fm, grid, W, {"min_area_km2": 20.0}, seed=None, df_raw=df_main)
    assert 2 <= len(set(r0.labels.tolist())) <= 4

    a = run_method("M1", fm, grid, W, {"k": 3, "min_area_km2": 50.0}, seed=99)
    b = run_method("M1", fm, grid, W, {"k": 3, "min_area_km2": 50.0}, seed=99)
    assert np.array_equal(a.labels, b.labels)

    grid_items = method_grid(
        {
            "semilla_maestra": 1,
            "metodos": {
                "R1": {"params": [{}]},
                "M1": {"k": [3], "features": ["F1"], "n_seeds": 2},
            },
        }
    )
    assert len(grid_items) == 3
