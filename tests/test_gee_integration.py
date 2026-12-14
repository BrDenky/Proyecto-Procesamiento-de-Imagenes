"""Pruebas de integración contra Earth Engine real.

Se ejecutan solo si ``EE_PROJECT`` está definido y la cuenta tiene acceso::

    EE_PROJECT=mi-proyecto pytest -m gee
"""

import os

import pytest

pytestmark = pytest.mark.gee

if not os.environ.get("EE_PROJECT"):
    pytest.skip(
        "EE_PROJECT no definido: se omiten pruebas de Earth Engine.", allow_module_level=True
    )


@pytest.fixture(scope="module")
def analysis():
    from deslizamientos.config import load_settings
    from deslizamientos.gee import session
    from deslizamientos.gee.analysis import Analysis
    from deslizamientos.gee.aoi import resolve_aoi

    settings = load_settings()
    session.initialize(settings.gee.project)
    return Analysis(settings, resolve_aoi(settings.aoi))


def test_coverage_returns_all_years(analysis):
    from deslizamientos.gee import stats

    years = (2019, 2020)
    covs = stats.year_coverages(analysis, years, scale=200)
    assert [c.year for c in covs] == list(years)
    assert all(c.n_scenes > 0 and c.coverage_any > 0.5 for c in covs)


def test_slope_is_not_degenerate(analysis):
    """Regresión del bug del notebook: mosaic() sin reproyectar daba pendientes ~0."""
    import ee

    mean = analysis.terrain.slope.reduceRegion(ee.Reducer.mean(), analysis.aoi, 300, maxPixels=1e9)
    assert mean.getInfo()["slope"] > 5


def test_pair_stats_and_vectors(analysis):
    from deslizamientos.domain.quality import Quality, YearPair
    from deslizamientos.gee import export, stats

    pair = YearPair(2020, 2021, Quality.RELIABLE, persistence_year=2022)
    change = analysis.pair_change(pair)
    result = stats.change_stats(change, analysis.aoi, 100, pair.label)
    assert result.total_km2 >= 0 and result.persistence_checked

    fc = export.candidate_polygons(change, analysis.terrain, analysis.aoi, pair.label, scale=30)
    first = export.fetch_features(fc, limit=1)["features"]
    if first:
        assert {"area_m2", "score_max", "dNDVI", "slope"} <= set(first[0]["properties"])


def test_variant_b_is_subset_of_variant_a(analysis):
    from deslizamientos.domain.quality import Quality, YearPair
    from deslizamientos.gee import stats

    pair = YearPair(2022, 2023, Quality.RELIABLE, persistence_year=2024)
    result = stats.change_stats(analysis.pair_change(pair), analysis.aoi, 100, pair.label)
    assert result.variant_a_km2 >= result.total_km2 > 0


def test_stratified_sample_and_audit(analysis):
    from deslizamientos.domain.quality import Quality, YearPair
    from deslizamientos.domain.validation import Stratum
    from deslizamientos.gee import audit
    from deslizamientos.gee import validation as gv

    pair = YearPair(2022, 2023, Quality.RELIABLE)
    n = {Stratum.BOTH: 3, Stratum.A_ONLY: 2, Stratum.NONE: 3}
    samples = gv.stratified_sample(
        analysis.pair_change(pair),
        analysis.terrain,
        analysis.pair_confounders(pair),
        analysis.aoi,
        n,
        pair.label,
        scale=30,
    )
    assert {s.stratum for s in samples} <= set(Stratum)
    assert all(s.pred_a for s in samples if s.stratum == Stratum.BOTH)
    assert all(s.attrs["dNDVI"] is not None for s in samples)

    rows = audit.scene_audit(analysis.aoi, "2023-01-01", "2023-02-01", analysis.settings.sentinel2)
    assert rows and all("fecha" in r for r in rows)


def test_greenest_pixel_composite_has_no_masked_pixels_in_valid_zone(analysis):
    from dataclasses import replace

    import ee

    from deslizamientos.gee import sentinel2

    s2_max = replace(analysis.settings.sentinel2, composite="max_ndvi")
    comp = sentinel2.annual_composite(analysis.aoi, 2020, s2_max)
    # Donde n_obs >= 3, NDVI debe estar presente sin enmascarar (mask > 0 excluye fracción parcial de clip(aoi) en el borde)
    valid = comp.select("n_obs").gte(3)
    has_ndvi = comp.select("NDVI").mask().gt(0).updateMask(valid)
    frac = has_ndvi.reduceRegion(ee.Reducer.mean(), analysis.aoi, 120, maxPixels=1e9).getInfo()["NDVI"]
    assert frac == pytest.approx(1.0, abs=1e-4)


def test_hand_and_dynamic_world_in_range_on_known_points(analysis):
    import ee

    from deslizamientos.config import PROJECT_ROOT
    from deslizamientos.domain.validation import samples_from_csv
    from deslizamientos.gee import confounders, terrain

    samples = samples_from_csv(
        (PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv").read_text(
            encoding="utf-8-sig"
        )
    )[:5]
    fc = ee.FeatureCollection(
        [ee.Feature(ee.Geometry.Point([s.lon, s.lat]), {"sid": s.id}) for s in samples]
    )
    img = ee.Image.cat(
        terrain.hand(analysis.aoi),
        confounders.dynamic_world_probs(analysis.aoi, "2019-01-01", "2021-01-01", prefix="dw"),
    )
    feats = img.reduceRegions(fc, ee.Reducer.first(), scale=30).getInfo()["features"]
    assert len(feats) == 5
    hands = [f["properties"].get("hand") for f in feats]
    assert all(h is not None and h >= 0 for h in hands)
    crops = [f["properties"].get("dw_crops") for f in feats if f["properties"].get("dw_crops") is not None]
    assert len(crops) >= 3
    assert all(0.0 <= c <= 1.0 for c in crops)


def test_variant_b2_runs_and_is_subset_of_its_a(analysis):
    from deslizamientos.domain.quality import Quality, YearPair
    from deslizamientos.gee import stats

    pair = YearPair(2019, 2020, Quality.RELIABLE, persistence_year=2021)
    ch = analysis.pair_change_b2(pair)
    res = stats.change_stats(ch, analysis.aoi, 100, pair.label)
    assert res.variant_a_km2 >= res.total_km2 >= 0


def test_chirps_year_grid_sane(analysis):
    import numpy as np

    from deslizamientos.domain.precipitation import aoi_daily_mean, pixel_mask_for_aoi
    from deslizamientos.gee import precipitation as gp

    region = gp.grid_region(analysis.aoi_source.geojson, 10.0)
    grid = gp.fetch_year("chirps", region, 2020)
    mask = pixel_mask_for_aoi(grid, analysis.aoi_source.geojson)
    sub = grid.values[:, mask]
    valid = sub[np.isfinite(sub)]
    assert np.all(valid >= 0.0)
    nan_frac = float(np.mean(~np.isfinite(sub)))
    assert nan_frac <= 0.02
    annual_mm = float(aoi_daily_mean(grid, mask).sum())
    assert 1000.0 <= annual_mm <= 2500.0


def test_imerg_local_day_matches_pure_function(analysis):
    from datetime import UTC, date, datetime

    import ee

    from deslizamientos.domain.precipitation import aggregate_halfhourly
    from deslizamientos.gee import precipitation as gp

    pt = ee.Geometry.Point([-78.60, 0.35])
    col = ee.ImageCollection(gp.PRODUCTS["imerg"].collection).filterDate(
        "2020-03-01T05:00:00", "2020-03-02T05:00:00"
    ).select("precipitation")
    proj = ee.Image(col.first()).projection().getInfo()
    raw = col.getRegion(pt, crs=proj["crs"], crsTransform=proj["transform"]).getInfo()
    times = [
        datetime.fromtimestamp(float(row[3]) / 1000.0, tz=UTC)
        for row in raw[1:]
        if row[3] is not None and row[4] is not None
    ]
    vals = [float(row[4]) for row in raw[1:] if row[3] is not None and row[4] is not None]
    pure_mm = aggregate_halfhourly(times, vals, utc_offset=-5)[date(2020, 3, 1)]

    ee_day = ee.Image(gp.daily_collection("imerg", "2020-03-01", "2020-03-02").first())
    ee_rows = ee_day.reduceRegion(
        ee.Reducer.first(), pt, crs=proj["crs"], crsTransform=proj["transform"]
    ).getInfo()
    ee_mm = float(ee_rows["precip"])
    assert abs(ee_mm - pure_mm) <= 0.01


def test_era5_units_mm(analysis):
    import numpy as np

    from deslizamientos.domain.precipitation import aoi_daily_mean, pixel_mask_for_aoi
    from deslizamientos.gee import precipitation as gp

    region = gp.grid_region(analysis.aoi_source.geojson, 10.0)
    grid = gp.fetch_year("era5", region, 2020)
    mask = pixel_mask_for_aoi(grid, analysis.aoi_source.geojson)
    assert np.all(grid.values[np.isfinite(grid.values)] >= 0.0)
    annual_mm = float(aoi_daily_mean(grid, mask).sum())
    assert 2000.0 <= annual_mm <= 6000.0


def test_products_agree_roughly(analysis):
    from deslizamientos.domain.precipitation import pixel_mask_for_aoi, product_agreement
    from deslizamientos.gee import precipitation as gp

    region = gp.grid_region(analysis.aoi_source.geojson, 10.0)
    g_ch = gp.fetch_range("chirps", region, 2019, 2020)
    g_im = gp.fetch_range("imerg", region, 2019, 2020)
    ag = product_agreement(
        g_ch,
        g_im,
        pixel_mask_for_aoi(g_ch, analysis.aoi_source.geojson),
        pixel_mask_for_aoi(g_im, analysis.aoi_source.geojson),
        window=5,
    )
    assert ag["pearson"] is not None and ag["pearson"] > 0.5


def test_latest_date_recent():
    from datetime import date

    from deslizamientos.gee import precipitation as gp

    latest = gp.latest_date("imerg")
    assert (date.today() - latest).days < 120


def test_rain_events_regression(analysis):
    from deslizamientos.app import services
    from deslizamientos.domain import sngr
    from deslizamientos.domain.precipitation import climatology, event_vs_control_auc

    services.register_aoi(analysis.aoi_source)
    pc = analysis.settings.precipitacion
    grid = services.rain_grid(pc, analysis.aoi_source.key, "chirps", pc.base_inicio, 2023)
    clim = climatology(grid, (pc.base_inicio, min(pc.base_fin, 2023)), (5,))
    records = sngr.select(
        sngr.load_extract_file(analysis.settings.sngr.extract_path()), sngr.MASS_MOVEMENT, 2010, 2023
    )
    res = event_vs_control_auc(grid, clim, records, window=5, n_controls=10, seed=42)
    assert res["median_event_mm"] is not None
    assert 40.0 <= res["median_event_mm"] <= 50.0
    assert res["auc_global"] is not None and res["auc_global"] >= 0.75


def test_noise_by_group_equals_noise_by_slope(analysis):
    import json

    from deslizamientos.config import PROJECT_ROOT
    from deslizamientos.domain.validation import SLOPE_BINS
    from deslizamientos.gee import detection as gee_det

    pre = analysis.annual(2019)
    post = analysis.annual(2020)
    valid = pre.select("n_obs").gte(analysis.settings.calidad.min_obs).And(
        post.select("n_obs").gte(analysis.settings.calidad.min_obs)
    )
    d_ndvi = post.select("NDVI").subtract(pre.select("NDVI")).rename("dNDVI")
    ndvi_pre = pre.select("NDVI")
    n_slope = len(SLOPE_BINS) - 1
    overall = gee_det._overall_noise_sigma(d_ndvi, ndvi_pre, valid, analysis.aoi)

    via_slope = gee_det.noise_by_slope(d_ndvi, ndvi_pre, valid, analysis.terrain.slope, analysis.aoi).getInfo()
    via_group = gee_det.noise_by_group(
        d_ndvi,
        ndvi_pre,
        valid,
        gee_det.slope_class(analysis.terrain.slope),
        n_slope,
        analysis.aoi,
        min_pixels=1,
        fallback=overall,
    ).getInfo()
    assert len(via_group) == len(via_slope) == n_slope
    for a, b in zip(via_group, via_slope, strict=True):
        assert abs(float(a) - float(b)) <= 1e-6

    ref_path = PROJECT_ROOT / "resultados" / "experimentos" / "sigmas_2019_2020.json"
    if ref_path.exists():
        ref = json.loads(ref_path.read_text(encoding="utf-8"))["sigmas"]
        for i in range(n_slope):
            assert abs(float(via_group[i]) - float(ref[str(i)])) <= 1e-6


def test_adaptive_threshold_without_zones_unchanged(analysis):
    import ee

    from deslizamientos.domain.quality import Quality, YearPair
    from deslizamientos.gee import stats as gee_stats

    pair = YearPair(2019, 2020, Quality.RELIABLE, persistence_year=2021)
    ch_explicit = analysis.pair_change_b2(pair, use_zones=False)
    ch_default = analysis.pair_change(pair, variant="B2")
    st_exp = gee_stats.change_stats(ch_explicit, analysis.aoi, 100, pair.label)
    st_def = gee_stats.change_stats(ch_default, analysis.aoi, 100, pair.label)
    assert abs(st_exp.total_km2 - st_def.total_km2) <= 1e-6
    diff_px = (
        ch_explicit.mask_b.unmask(0)
        .neq(ch_default.mask_b.unmask(0))
        .reduceRegion(ee.Reducer.sum(), analysis.aoi, 100, maxPixels=1e9)
        .getInfo()
    )
    assert int(next(iter(diff_px.values())) or 0) == 0


def test_cell_features_ranges(analysis):

    from deslizamientos.domain.zoning import Grid, build_grid, validate_physical_ranges
    from deslizamientos.gee.zoning import cell_features

    full_grid = build_grid(analysis.aoi_source.geojson, size_m=1000, min_frac=0.25)
    sub_cells = full_grid.cells.sample(min(50, len(full_grid.cells)), random_state=2026).reset_index(drop=True)
    sub_grid = Grid(cells=sub_cells, size_m=1000)
    df = cell_features(sub_grid, analysis.settings, analysis.aoi, years=(2019, 2020), batch_size=50)
    assert len(df) == len(sub_cells)
    issues = validate_physical_ranges(df)
    assert issues == [], f"Alertas de rango físico: {issues}"


def _write_two_zone_geojson(analysis, tmp_path):
    import geopandas as gpd
    from shapely.geometry import box

    from deslizamientos.domain.geometry import bounds as geo_bounds

    w, s, e, n = geo_bounds(analysis.aoi_source.geojson)
    mid = (w + e) / 2.0
    gdf = gpd.GeoDataFrame(
        {
            "zona": [1, 2],
            "nombre": ["Oeste", "Este"],
            "geometry": [box(w - 0.01, s - 0.01, mid, n + 0.01), box(mid, s - 0.01, e + 0.01, n + 0.01)],
        },
        crs="EPSG:4326",
    )
    p = tmp_path / "z2.geojson"
    p.write_text(gdf.to_json(), encoding="utf-8")
    return p, mid, gdf


def test_zone_image_matches_geojson(analysis, tmp_path):
    import random

    import ee

    from deslizamientos.config import ZoningConfig
    from deslizamientos.domain.geometry import bounds as geo_bounds
    from deslizamientos.gee.zoning import zone_image

    z_path, mid, _ = _write_two_zone_geojson(analysis, tmp_path)
    cfg = ZoningConfig(archivo=str(z_path), modo="zonas")
    z_img, n_zones = zone_image(cfg, analysis.aoi)
    assert n_zones == 2

    rng = random.Random(7)
    w, s, e, n = geo_bounds(analysis.aoi_source.geojson)
    pts = []
    expected = []
    for _ in range(200):
        lon = rng.uniform(w + 0.02, e - 0.02)
        lat = rng.uniform(s + 0.02, n - 0.02)
        if abs(lon - mid) < 0.002:  # evitar la franja de <30-200 m del borde
            continue
        pts.append(ee.Feature(ee.Geometry.Point([lon, lat]), {"idx": len(expected)}))
        expected.append(1 if lon < mid else 2)

    sampled = z_img.reduceRegions(ee.FeatureCollection(pts), ee.Reducer.first(), scale=30).getInfo()["features"]
    matches = 0
    valid_cnt = 0
    for f in sampled:
        val = f["properties"].get("first")
        if val is None:
            continue
        valid_cnt += 1
        if int(val) == expected[int(f["properties"]["idx"])]:
            matches += 1
    assert valid_cnt >= 50
    assert matches / valid_cnt >= 0.95


def test_zone_weights_sum_to_one(analysis, tmp_path):
    import ee

    from deslizamientos.config import ZoningConfig
    from deslizamientos.gee.zoning import zone_image, zone_weights

    z_path, _, _ = _write_two_zone_geojson(analysis, tmp_path)
    cfg = ZoningConfig(archivo=str(z_path), modo="zonas")
    z_img, n_zones = zone_image(cfg, analysis.aoi)
    w_img = zone_weights(z_img, n_zones, transition_m=1000.0)
    tot = w_img.reduce(ee.Reducer.sum()).rename("w_sum")
    stats_d = tot.reduceRegion(
        ee.Reducer.minMax(), analysis.aoi, 200, maxPixels=1e9
    ).getInfo()
    assert abs(float(stats_d["w_sum_min"]) - 1.0) <= 1e-5
    assert abs(float(stats_d["w_sum_max"]) - 1.0) <= 1e-5


def test_b2z_subset_logic(analysis, tmp_path):
    from dataclasses import replace

    import ee

    from deslizamientos.config import ZoningConfig
    from deslizamientos.domain.quality import Quality, YearPair

    z_path, _, _ = _write_two_zone_geojson(analysis, tmp_path)
    settings_z = replace(
        analysis.settings,
        deteccion=replace(analysis.settings.deteccion, variant_mode="B2Z"),
        zonificacion=ZoningConfig(archivo=str(z_path), modo="zonas", transicion_m=0.0, sigma_min_pixeles=200),
    )
    from deslizamientos.gee.analysis import Analysis

    an_z = Analysis(settings_z, analysis.aoi_source)
    pair = YearPair(2019, 2020, Quality.RELIABLE)
    ch_z = an_z.pair_change(pair, variant="B2Z")
    # En B2Z, todo píxel en mask_b debe también estar en mask_a (los filtros de contexto B2 siguen aplicándose)
    bad = (
        ch_z.mask_b.unmask(0)
        .And(ch_z.mask_a.unmask(0).Not())
        .reduceRegion(ee.Reducer.sum(), analysis.aoi, 100, maxPixels=1e9)
        .getInfo()
    )
    assert int(next(iter(bad.values())) or 0) == 0


def test_noise_histograms_export_small(analysis):
    import ee

    from deslizamientos.domain.quality import Quality, YearPair
    from deslizamientos.domain.zoning import Grid, build_grid
    from deslizamientos.gee import confounders as confounders_mod
    from deslizamientos.gee.detection import STABLE_NDVI_PRE
    from deslizamientos.gee.terrain import WORKING_CRS
    from deslizamientos.gee.zoning import export_noise_histograms

    full_grid = build_grid(analysis.aoi_source.geojson, size_m=1000, min_frac=0.25)
    sub_grid = Grid(cells=full_grid.cells.head(10).reset_index(drop=True), size_m=1000)
    pair = YearPair(2019, 2020, Quality.RELIABLE)
    counts = export_noise_histograms(analysis, sub_grid, pair, batch_size=10)
    assert counts.shape == (10, 6, 120)
    assert int(counts.sum()) > 0

    b2 = analysis.settings.variante_b2
    pre = analysis.annual_b2(pair.year_from)
    post = analysis.annual_b2(pair.year_to)
    valid = pre.select("n_obs").gte(b2.min_obs).And(post.select("n_obs").gte(b2.min_obs))
    stable = (
        valid.And(pre.select("NDVI").gt(STABLE_NDVI_PRE))
        .And(confounders_mod.forest_loss(pair.year_from, pair.year_to).Not())
        .And(analysis.pair_burned(pair).Not())
        .And(confounders_mod.jrc_water_mask(b2.jrc_water_margin_m).Not())
        .And(analysis.pair_dw_crops(pair).unmask(0).lt(min(0.3, b2.dw_crops_max)))
    )
    fc_10 = ee.FeatureCollection(
        [
            ee.Feature(ee.Geometry(row.geometry.__geo_interface__, "EPSG:4326", False))
            for row in sub_grid.cells.to_crs("EPSG:4326").itertuples(index=False)
        ]
    )
    direct = (
        stable.selfMask()
        .reduceRegions(fc_10, ee.Reducer.count(), scale=30, crs=WORKING_CRS, tileScale=4)
        .aggregate_sum("count")
        .getInfo()
    )
    assert abs(int(counts.sum()) - round(float(direct))) <= 20


def test_threshold_profiles_small(analysis, tmp_path):
    from deslizamientos.config import ZoningConfig
    from deslizamientos.gee import detection as gee_det
    from deslizamientos.gee.zoning import threshold_profiles, zone_image

    z_path, _, gdf_z = _write_two_zone_geojson(analysis, tmp_path)
    cfg = ZoningConfig(archivo=str(z_path), modo="zonas")
    z_img, n_zones = zone_image(cfg, analysis.aoi)
    pre = analysis.annual_b2(2019)
    post = analysis.annual_b2(2020)
    valid = pre.select("n_obs").gte(3).And(post.select("n_obs").gte(3))
    d_ndvi = post.select("NDVI").subtract(pre.select("NDVI")).rename("dNDVI")
    thr_img = gee_det.adaptive_threshold(
        d_ndvi,
        pre.select("NDVI"),
        valid,
        analysis.terrain.slope,
        analysis.aoi,
        k=5.5,
        min_drop=-0.15,
        zones=z_img,
        n_zones=n_zones,
        min_pixels=500,
        transition_m=0.0,
    )
    prof = threshold_profiles(thr_img, gdf_z, campo_zona="zona", offset_m=250.0, spacing_m=2000.0)
    assert not prof.empty
    assert {"umbral_a", "umbral_b"} <= set(prof.columns)
    assert (prof["umbral_a"] <= -0.15 + 1e-6).all()
    assert (prof["umbral_b"] <= -0.15 + 1e-6).all()

