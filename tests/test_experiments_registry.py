"""Pruebas sobre el registro de experimentos y congelamiento de línea base."""

from __future__ import annotations

import json

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.experiments import REGISTRY_COLUMNS, load_registry
from deslizamientos.domain.validation import (
    CALIBRATION,
    TEST,
    SampleDesign,
    evaluate,
    predict_a,
    predict_b,
    samples_from_csv,
)


def test_registry_schema_and_anti_leakage_splits():
    reg_path = PROJECT_ROOT / "resultados" / "experimentos" / "registro.csv"
    assert reg_path.exists()
    rows = load_registry(reg_path)
    assert len(rows) > 10
    assert tuple(rows[0].keys()) == REGISTRY_COLUMNS

    ids = {r["id"] for r in rows}
    for prefix in ("V1-A-cal", "V1-B-cal", "V1-A-prueba", "V1-B-prueba", "FINAL-B2-prueba", "FINAL-ML-prueba"):
        assert prefix in ids

    for r in rows:
        if r["id"].startswith("E"):
            assert r["particion"] == CALIBRATION, f"{r['id']} tocó {r['particion']}"


def test_baseline_v1_json_reproduces_metrics():
    snap_path = PROJECT_ROOT / "tests" / "data" / "linea_base_v1.json"
    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    samples = samples_from_csv(
        (PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv").read_text(encoding="utf-8-sig")
    )
    design = SampleDesign.from_json(
        (PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json").read_text(encoding="utf-8")
    )

    for key, split in [("B_cal", CALIBRATION), ("B_prueba", TEST), ("A_todas", None)]:
        pred = predict_a if key.startswith("A") else predict_b
        ev = evaluate(samples, pred, design.stratum_area_km2, split)
        stored = snap["metricas"][key]
        assert ev.counts.tp == stored["counts"]["tp"]
        assert ev.counts.fp == stored["counts"]["fp"]
        assert abs(ev.weighted.precision - stored["weighted"]["precision"]) < 1e-9


def test_b2_sample_cache_covers_all_160_points():
    b2_path = PROJECT_ROOT / "resultados" / "experimentos" / "b2_muestra_2019_2020.json"
    samples = samples_from_csv(
        (PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv").read_text(encoding="utf-8-sig")
    )
    b2 = json.loads(b2_path.read_text(encoding="utf-8"))
    assert len(b2) == len(samples)
    for s in samples:
        assert s.id in b2
        assert "b2_mask_b" in b2[s.id]
