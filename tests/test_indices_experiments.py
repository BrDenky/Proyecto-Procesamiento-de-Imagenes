"""Pruebas unitarias para índices nuevos, reglas, bootstrap pareado, ranking, IIGE y runlog."""

from __future__ import annotations

import math

import pytest

from deslizamientos.config import Settings
from deslizamientos.domain.iige import IigeSusceptibility
from deslizamientos.domain.indices import dnbr, nbr, rdndvi, recovery_fraction
from deslizamientos.domain.runlog import method_differences, run_metadata
from deslizamientos.domain.validation import (
    CALIBRATION,
    LANDSLIDE,
    NOT_LANDSLIDE,
    Stratum,
    ValidationError,
    ValidationSample,
    average_precision,
    binary_metrics,
    context_rule_predictor,
    evaluate,
    f_beta,
    mcnemar_test,
    paired_bootstrap_diff,
    pr_curve,
    precision_at_k,
)


def _sample(i: int, stratum: int, label: str | None, split: str = CALIBRATION, **attrs):
    return ValidationSample(
        id=f"s{i}",
        lat=0.31,
        lon=-78.60,
        stratum=Stratum(stratum),
        attrs=attrs,
        split=split,
        label=label,
    )


def test_spectral_indices_known_values():
    # rdNDVI: (0.2 - 0.8) / sqrt(1.0) = -0.6
    assert rdndvi(0.8, 0.2) == pytest.approx(-0.6)
    assert rdndvi(-0.2, 0.1) is None  # pre + post <= 0
    assert rdndvi(None, 0.2) is None

    # NBR & dNBR: pre (0.8, 0.2) -> 0.6/1.0 = 0.6; post (0.4, 0.4) -> 0.0; dNBR = 0.6
    pre_nbr = nbr(0.8, 0.2)
    post_nbr = nbr(0.4, 0.4)
    assert pre_nbr == pytest.approx(0.6)
    assert post_nbr == pytest.approx(0.0)
    assert dnbr(pre_nbr, post_nbr) == pytest.approx(0.6)
    assert dnbr(None, 0.1) is None

    # recovery_fraction: (0.5 - 0.2) / (0.8 - 0.2) = 0.5
    assert recovery_fraction(0.8, 0.2, 0.5) == pytest.approx(0.5)
    assert recovery_fraction(0.5, 0.6, 0.7) is None  # no vegetation loss


def test_f_beta_and_ranking_metrics():
    assert f_beta(0.8, 0.5, beta=2.0) == pytest.approx(5 * 0.8 * 0.5 / (4 * 0.8 + 0.5))
    m = binary_metrics(tp=8, fp=2, fn=8, tn=82)
    assert m.f2 == pytest.approx(f_beta(m.precision, m.recall, beta=2.0))
    with pytest.raises(ValidationError):
        f_beta(0.5, 0.5, beta=0)

    y_true = [True, False, True, False, True]
    y_score = [0.9, 0.8, 0.7, 0.4, 0.2]
    assert precision_at_k(y_true, y_score, 1) == pytest.approx(1.0)
    assert precision_at_k(y_true, y_score, 3) == pytest.approx(2 / 3)
    assert precision_at_k(y_true, y_score, 10) == pytest.approx(3 / 5)
    curve = pr_curve(y_true, y_score)
    assert len(curve) == 5
    # AP = (1/3)*1.0 + (1/3)*(2/3) + (1/3)*(3/5)
    assert average_precision(y_true, y_score) == pytest.approx((1.0 + 2 / 3 + 3 / 5) / 3)


def test_weighted_estimator_when_map_differs_from_strata():
    # Stehman (2014): predictor predicts positive on A_ONLY point, negative on BOTH point.
    areas = {Stratum.BOTH: 1.0, Stratum.A_ONLY: 2.0, Stratum.NONE: 100.0}
    pts = [
        _sample(1, 2, LANDSLIDE, dNDVI=-0.3, slope=30, NDVI_pre=0.8),
        _sample(2, 2, NOT_LANDSLIDE, dNDVI=-0.1, slope=30, NDVI_pre=0.8),
        _sample(3, 1, LANDSLIDE, dNDVI=-0.3, slope=14, slope_p90_30m=20, NDVI_pre=0.8),
        _sample(4, 1, NOT_LANDSLIDE, dNDVI=-0.3, slope=5, slope_p90_30m=6, NDVI_pre=0.8),
        _sample(5, 0, NOT_LANDSLIDE, dNDVI=0.0, slope=20, NDVI_pre=0.8),
        _sample(6, 0, NOT_LANDSLIDE, dNDVI=0.0, slope=20, NDVI_pre=0.8),
    ]
    pred = context_rule_predictor(slope_min_deg=15.0, slope_attr="slope_p90_30m", index_max=-0.2)
    # Only s3 in A_ONLY has slope_p90_30m=20 > 15 and dNDVI=-0.3 < -0.2.
    # s1 in BOTH lacks slope_p90_30m -> False! s2 has dNDVI=-0.1 -> False!
    ev = evaluate(pts, pred, areas)
    assert ev.weighted is not None
    # s3 represents 2.0 / 2 = 1.0 km² TP; s1 represents 1.0 / 2 = 0.5 km² FN;
    # s2 (0.5), s4 (1.0), s5+s6 (100.0) are TN.
    assert ev.weighted.tp == pytest.approx(1.0)
    assert ev.weighted.fn == pytest.approx(0.5)
    assert ev.weighted.fp == pytest.approx(0.0)
    assert ev.weighted.tn == pytest.approx(101.5)


def test_paired_bootstrap_and_mcnemar():
    pts = [_sample(i, 2, LANDSLIDE if i < 12 else NOT_LANDSLIDE) for i in range(20)]
    pts += [_sample(100 + i, 0, NOT_LANDSLIDE) for i in range(20)]
    areas = {Stratum.BOTH: 2.0, Stratum.A_ONLY: 0.0, Stratum.NONE: 100.0}

    # New predictor gets all 20 BOTH right; base only gets first 12 right (FP on last 8).
    def new_pred(s):
        return s.label == LANDSLIDE

    def base_pred(s):
        return s.stratum == Stratum.BOTH

    diff = paired_bootstrap_diff(pts, new_pred, base_pred, areas, metric="precision", n_boot=300, seed=1)
    assert diff["diff"] == pytest.approx(1.0 - 12 / 20)
    assert diff["significant"] is True and diff["ci"][0] > 0

    mc = mcnemar_test(pts, new_pred, base_pred)
    assert mc["new_only_correct"] == 8 and mc["base_only_correct"] == 0
    assert mc["p_value"] == pytest.approx(2 / (2**8))


def test_context_rule_predictor_filters():
    base = {
        "dNDVI": -0.30,
        "NDVI_pre": 0.80,
        "slope": 25.0,
        "slope_p90_30m": 28.0,
        "elevation": 1800.0,
        "landcover": 10.0,
        "burned": 0.0,
        "hand": 45.0,
        "jrc_occ": 0.0,
        "jrc_water_20m": 0.0,
        "dw_crops_pair": 0.05,
        "dNBR": 0.08,
        "recovery": 0.10,
        "recurrence_b": 1.0,
    }
    ok = _sample(1, 2, LANDSLIDE, **base)
    valley = _sample(2, 1, NOT_LANDSLIDE, **{**base, "hand": 2.0})
    river = _sample(3, 1, NOT_LANDSLIDE, **{**base, "jrc_water_20m": 1.0})
    crop = _sample(4, 2, NOT_LANDSLIDE, **{**base, "dw_crops_pair": 0.65})
    paramo_burn = _sample(5, 2, NOT_LANDSLIDE, **{**base, "dNBR": 0.25, "elevation": 2900.0})
    recovered = _sample(6, 2, NOT_LANDSLIDE, **{**base, "recovery": 0.80})

    pred = context_rule_predictor(
        slope_min_deg=15.0,
        ndvi_pre_min=0.60,
        hand_min_m=5.0,
        jrc_margin_m=20,
        dw_crops_max=0.40,
        dnbr_burn_min=0.15,
        dnbr_elev_min=2600.0,
        require_persistence=True,
        max_recovery=0.50,
    )
    assert pred(ok) is True
    assert all(pred(x) is False for x in (valley, river, crop, paramo_burn, recovered))


def test_iige_raster_lookup_and_method_lock_compat():
    iige = IigeSusceptibility.load()
    # Inside Cotacachi (sample point 2019_2020-0101 at 0.278991, -78.563909)
    cls_id = iige.class_at(0.278991, -78.563909)
    assert cls_id in (1, 2, 3, 4, 5)
    # Far outside Cotacachi extent
    assert iige.class_at(10.0, -78.5) is None

    saved_v07 = run_metadata(Settings())["parametros"]
    # Simulate v0.7 JSON without new keys
    saved_v07["sentinel2"].pop("composite", None)
    saved_v07["deteccion"].pop("require_persistence", None)
    saved_v07["deteccion"].pop("variant_mode", None)
    assert method_differences(saved_v07, Settings()) == []

    # Changing variant_mode to B2 triggers method difference warning
    s_b2 = Settings.from_dict({"deteccion": {"variant_mode": "B2"}})
    assert any("variant_mode" in d for d in method_differences(saved_v07, s_b2))
    assert not math.isnan(0.0)
