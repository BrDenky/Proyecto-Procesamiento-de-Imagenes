import json
import math

import pytest

from deslizamientos.config import DetectionConfig, Settings
from deslizamientos.domain.runlog import run_metadata
from deslizamientos.domain.validation import (
    CALIBRATION,
    LANDSLIDE,
    NOT_LANDSLIDE,
    TEST,
    UNCERTAIN,
    SampleDesign,
    Stratum,
    ValidationError,
    ValidationSample,
    assign_split,
    binary_metrics,
    evaluate,
    excluded_landcover,
    normalize_label,
    predict_a,
    predict_b,
    rule_predictor,
    samples_from_csv,
    samples_to_csv,
    samples_to_kml,
    spatial_block,
    threshold_sweep,
)


def sample(i, stratum, label, split=TEST, **attrs):
    return ValidationSample(
        id=f"p{i}",
        lat=0.3,
        lon=-78.5,
        stratum=Stratum(stratum),
        attrs=attrs,
        split=split,
        label=label,
    )


# --- Métricas -----------------------------------------------------------------------------


def test_binary_metrics_known_values():
    m = binary_metrics(tp=8, fp=2, fn=4, tn=86)
    assert m.precision == pytest.approx(0.8)
    assert m.recall == pytest.approx(8 / 12)
    assert m.f1 == pytest.approx(2 * 0.8 * (8 / 12) / (0.8 + 8 / 12))
    expected_mcc = (8 * 86 - 2 * 4) / math.sqrt(10 * 12 * 88 * 90)
    assert m.mcc == pytest.approx(expected_mcc)
    assert m.overall_accuracy == pytest.approx(0.94)
    assert m.commission == pytest.approx(0.2)
    assert m.omission == pytest.approx(1 - 8 / 12)


def test_undefined_ratios_are_none_not_zero():
    m = binary_metrics(tp=0, fp=0, fn=3, tn=10)
    assert m.precision is None and m.f1 == 0 and m.commission is None
    assert m.recall == 0 and m.mcc is None
    assert binary_metrics(tp=0, fp=0, fn=0, tn=10).f1 is None


def test_negative_counts_rejected():
    with pytest.raises(ValidationError):
        binary_metrics(-1, 0, 0, 0)


# --- Evaluación y ponderación -----------------------------------------------------------------


SAMPLES = [
    # estrato A y B: 3 deslizamientos, 1 no
    sample(1, 2, LANDSLIDE),
    sample(2, 2, LANDSLIDE),
    sample(3, 2, LANDSLIDE),
    sample(4, 2, NOT_LANDSLIDE),
    # solo A: 1 deslizamiento, 3 no
    sample(5, 1, LANDSLIDE),
    sample(6, 1, NOT_LANDSLIDE),
    sample(7, 1, NOT_LANDSLIDE),
    sample(8, 1, NOT_LANDSLIDE),
    # ninguna: 1 deslizamiento omitido, 3 no; más uno incierto y uno sin etiqueta
    sample(9, 0, LANDSLIDE),
    sample(10, 0, NOT_LANDSLIDE),
    sample(11, 0, NOT_LANDSLIDE),
    sample(12, 0, NOT_LANDSLIDE),
    sample(13, 0, UNCERTAIN),
    sample(14, 0, None),
]


def test_unweighted_counts_for_both_variants():
    ev_b = evaluate(SAMPLES, predict_b)
    assert (ev_b.counts.tp, ev_b.counts.fp, ev_b.counts.fn, ev_b.counts.tn) == (3, 1, 2, 6)
    ev_a = evaluate(SAMPLES, predict_a)
    assert (ev_a.counts.tp, ev_a.counts.fp, ev_a.counts.fn, ev_a.counts.tn) == (4, 4, 1, 3)
    assert ev_b.n_labeled == 12 and ev_b.n_uncertain == 1


def test_weighted_estimates_follow_stratum_areas():
    areas = {Stratum.BOTH: 1.0, Stratum.A_ONLY: 2.0, Stratum.NONE: 100.0}
    ev = evaluate(SAMPLES, predict_b, areas)
    w = ev.weighted
    # BOTH: 3/4 de 1 km² son TP y 1/4 FP; A_ONLY (predicción negativa en B): 1/4 de 2 km² FN.
    # NONE: 1/4 de 100 km² FN, 3/4 TN.
    assert w.tp == pytest.approx(0.75) and w.fp == pytest.approx(0.25)
    assert w.fn == pytest.approx(0.5 + 25) and w.tn == pytest.approx(1.5 + 75)
    # La exhaustividad ponderada es muy inferior a la de conteos: el estrato "ninguna" es enorme.
    assert w.recall < ev.counts.recall
    assert ev.reliable


def test_missing_stratum_is_reported():
    areas = {Stratum.BOTH: 1.0, Stratum.A_ONLY: 2.0, Stratum.NONE: 100.0}
    only_detected = [s for s in SAMPLES if s.stratum != Stratum.NONE]
    ev = evaluate(only_detected, predict_b, areas)
    assert ev.missing_strata == (Stratum.NONE,) and not ev.reliable


def test_split_filter():
    mixed = [sample(1, 2, LANDSLIDE, CALIBRATION), sample(2, 2, NOT_LANDSLIDE, TEST)]
    assert evaluate(mixed, predict_b, split=TEST).counts.fp == 1
    assert evaluate(mixed, predict_b, split=CALIBRATION).counts.tp == 1


# --- Partición espacial ---------------------------------------------------------------------


def test_spatial_blocks_group_nearby_points():
    assert spatial_block(0.3001, -78.5001, 5) == spatial_block(0.3002, -78.5002, 5)
    assert spatial_block(0.30, -78.50, 5) != spatial_block(0.40, -78.50, 5)
    with pytest.raises(ValidationError):
        spatial_block(0, 0, 0)


def test_assign_split_is_deterministic_and_balanced():
    blocks = [f"{i}_{j}" for i in range(30) for j in range(30)]
    splits = [assign_split(b, 0.5, seed=7) for b in blocks]
    assert splits == [assign_split(b, 0.5, seed=7) for b in blocks]
    assert 0.4 < splits.count(TEST) / len(splits) < 0.6
    assert splits != [assign_split(b, 0.5, seed=8) for b in blocks]


# --- Calibración ---------------------------------------------------------------------------


def test_rule_predictor_applies_context_filters():
    cfg = DetectionConfig(slope_min_deg=15, ndvi_pre_min=0.4, exclude_burned=True)
    steep = {"dNDVI": -0.4, "slope": 30, "NDVI_pre": 0.8, "landcover": 10, "burned": 0}
    s_ok = sample(1, 2, LANDSLIDE, **steep)
    s_flat = sample(2, 2, LANDSLIDE, **{**steep, "slope": 5})
    s_city = sample(3, 2, LANDSLIDE, **{**steep, "landcover": 50})
    s_burn = sample(4, 2, LANDSLIDE, **{**steep, "burned": 1})
    with_ctx = rule_predictor("dNDVI", -0.25, True, cfg)
    without = rule_predictor("dNDVI", -0.25, False, cfg)
    assert [with_ctx(s) for s in (s_ok, s_flat, s_city, s_burn)] == [True, False, False, False]
    assert all(without(s) for s in (s_ok, s_flat, s_city, s_burn))
    assert not rule_predictor("dNDVI", -0.5, False, cfg)(s_ok)
    with pytest.raises(ValidationError):
        rule_predictor("dXYZ", -0.2, False, cfg)


def test_excluded_landcover_matches_config():
    assert excluded_landcover(DetectionConfig()) == {50, 70, 80}
    assert 40 in excluded_landcover(DetectionConfig(exclude_cropland=True))


def test_threshold_sweep_finds_separating_threshold():
    cfg = DetectionConfig()
    pts = [sample(i, 2, LANDSLIDE, CALIBRATION, dNDVI=-0.5) for i in range(5)]
    pts += [sample(10 + i, 0, NOT_LANDSLIDE, CALIBRATION, dNDVI=-0.15) for i in range(5)]
    rows = threshold_sweep(pts, None, "dNDVI", [-0.1, -0.3, -0.6], False, cfg)
    f1 = {r["umbral"]: r["f1"] for r in rows}
    assert f1[-0.3] == pytest.approx(1.0)
    assert f1[-0.1] < 1.0
    assert f1[-0.6] == 0


# --- Entrada / salida ----------------------------------------------------------------------


def test_csv_roundtrip_preserves_labels_and_attributes():
    original = [
        sample(1, 2, LANDSLIDE, dNDVI=-0.41, slope=33.2, landcover=10),
        sample(2, 0, None),
    ]
    original[0] = original[0].labeled("deslizamiento", "deslizamiento", "Ana", "cicatriz clara")
    restored = samples_from_csv(samples_to_csv(original))
    assert restored[0].label == LANDSLIDE and restored[0].cause == "deslizamiento"
    assert restored[0].interpreter == "Ana" and restored[0].attrs["dNDVI"] == pytest.approx(-0.41)
    assert restored[1].label is None and restored[1].stratum == Stratum.NONE


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Sí", LANDSLIDE),
        ("no", NOT_LANDSLIDE),
        ("?", UNCERTAIN),
        ("", None),
        ("No deslizamiento", NOT_LANDSLIDE),
    ],
)
def test_label_normalization(raw, expected):
    assert normalize_label(raw) == expected


def test_unknown_label_rejected():
    with pytest.raises(ValidationError):
        normalize_label("quizás")


def test_kml_contains_all_points_and_escapes_text():
    kml = samples_to_kml([sample(1, 2, None), sample(2, 0, None)], "Muestra <2019→2020>")
    assert kml.count("<Placemark>") == 2
    assert "&lt;2019→2020&gt;" in kml


def test_design_json_roundtrip_including_runlog_wrapper():
    design = SampleDesign(
        "2019→2020",
        {Stratum.BOTH: 1.4, Stratum.A_ONLY: 1.7, Stratum.NONE: 1644.0},
        {Stratum.BOTH: 60, Stratum.A_ONLY: 40, Stratum.NONE: 60},
    )
    assert SampleDesign.from_json(design.to_json()) == design
    wrapped = json.dumps({"generado_utc": "x", "diseno": json.loads(design.to_json())})
    assert SampleDesign.from_json(wrapped) == design


def test_run_metadata_records_parameters_and_datasets():
    meta = run_metadata(Settings(), extra_info=1)
    assert meta["parametros"]["deteccion"]["ndvi_drop"] == -0.25
    assert "MODIS/061/MCD64A1" in meta["conjuntos_de_datos"].values()
    assert meta["extra_info"] == 1


def test_bootstrap_intervals_contain_point_estimate_and_are_reproducible():
    from deslizamientos.domain.validation import bootstrap_intervals

    pts = [sample(i, 2, LANDSLIDE if i % 4 else NOT_LANDSLIDE) for i in range(40)]
    pts += [sample(100 + i, 0, NOT_LANDSLIDE if i % 10 else LANDSLIDE) for i in range(40)]
    areas = {Stratum.BOTH: 1.0, Stratum.A_ONLY: 0.0, Stratum.NONE: 50.0}
    point = evaluate(pts, predict_b, areas).weighted
    ci = bootstrap_intervals(pts, predict_b, areas, n_boot=300, seed=1)
    lo, hi = ci["precision"]
    assert lo <= point.precision <= hi and 0 <= lo < hi <= 1
    assert ci == bootstrap_intervals(pts, predict_b, areas, n_boot=300, seed=1)


def test_bootstrap_undefined_metric_is_none():
    from deslizamientos.domain.validation import bootstrap_intervals

    pts = [sample(i, 0, NOT_LANDSLIDE) for i in range(10)]  # nada detectado, sin deslizamientos
    assert bootstrap_intervals(pts, predict_b, n_boot=50)["precision"] is None


# --- Muestra de confirmación: exclusión de puntos ya etiquetados -----------------------------


def _pt(i: int, lat: float, lon: float, stratum: Stratum) -> ValidationSample:
    return ValidationSample(id=f"p{i}", lat=lat, lon=lon, stratum=stratum)


def test_filter_far_from_drops_close_points_and_trims_per_stratum():
    from deslizamientos.domain.validation import filter_far_from

    old = [(0.30, -78.50)]
    samples = [
        _pt(1, 0.30, -78.5005, Stratum.BOTH),  # ~55 m del punto viejo: se descarta
        *[_pt(i, 0.30 + i * 0.01, -78.50, Stratum.BOTH) for i in range(2, 6)],
        *[_pt(i, 0.40 + i * 0.01, -78.60, Stratum.NONE) for i in range(6, 9)],
    ]
    kept, dropped = filter_far_from(samples, old, 100.0, {Stratum.BOTH: 3, Stratum.NONE: 3}, seed=1)
    assert dropped == 1
    assert "p1" not in {s.id for s in kept}
    assert sum(s.stratum == Stratum.BOTH for s in kept) == 3
    assert sum(s.stratum == Stratum.NONE for s in kept) == 3
    # conserva el orden original del sorteo
    ids = [s.id for s in kept]
    assert ids == sorted(ids, key=lambda x: int(x[1:]))
    again, _ = filter_far_from(samples, old, 100.0, {Stratum.BOTH: 3, Stratum.NONE: 3}, seed=1)
    assert [s.id for s in again] == ids
