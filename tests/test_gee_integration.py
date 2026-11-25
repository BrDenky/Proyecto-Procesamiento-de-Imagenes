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

