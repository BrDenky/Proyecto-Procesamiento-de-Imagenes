"""Prueba de no regresión contra la línea base v1 congelada (revision.md §10.1)."""

from __future__ import annotations

import json

import pytest

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.validation import (
    CALIBRATION,
    TEST,
    SampleDesign,
    bootstrap_intervals,
    evaluate,
    predict_a,
    predict_b,
    samples_from_csv,
)


def test_baseline_v1_metrics_do_not_regress():
    snap_path = PROJECT_ROOT / "tests" / "data" / "linea_base_v1.json"
    assert snap_path.exists(), "Falta tests/data/linea_base_v1.json"
    expected = json.loads(snap_path.read_text(encoding="utf-8"))["metricas"]

    samples = samples_from_csv(
        (PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv").read_text(
            encoding="utf-8-sig"
        )
    )
    design = SampleDesign.from_json(
        (PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json").read_text(
            encoding="utf-8"
        )
    )
    areas = design.stratum_area_km2

    for split_slug, split_val in (("cal", CALIBRATION), ("prueba", TEST), ("todas", None)):
        for var_name, pred_fn in (("A", predict_a), ("B", predict_b)):
            ref = expected[f"{var_name}_{split_slug}"]
            ev = evaluate(samples, pred_fn, areas, split_val)
            assert ev.n_labeled == ref["n_labeled"]
            assert ev.n_uncertain == ref["n_uncertain"]
            assert (int(ev.counts.tp), int(ev.counts.fp), int(ev.counts.fn), int(ev.counts.tn)) == (
                ref["counts"]["tp"],
                ref["counts"]["fp"],
                ref["counts"]["fn"],
                ref["counts"]["tn"],
            )
            assert ev.weighted is not None
            for metric in ("precision", "recall", "f1", "f2", "mcc", "overall_accuracy"):
                assert getattr(ev.weighted, metric) == pytest.approx(ref["weighted"][metric], rel=1e-9)
            ci = bootstrap_intervals(samples, pred_fn, areas, split_val)
            for key in ("precision", "recall", "f1", "mcc"):
                if ref["ci_95"][key] is None:
                    assert ci[key] is None
                else:
                    assert ci[key] == pytest.approx(tuple(ref["ci_95"][key]), rel=1e-9)
