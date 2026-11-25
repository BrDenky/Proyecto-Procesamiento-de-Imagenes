"""Fase 0: consolida la línea base v1 en registro.csv y tests/data/linea_base_v1.json.

Uso:
    .\\.venv\\Scripts\\python.exe resultados/experimentos/fase0_linea_base.py
"""

from __future__ import annotations

import json

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.experiments import evaluate_experiment, upsert_registry_rows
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


def main() -> None:
    csv_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv"
    json_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json"
    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    design = SampleDesign.from_json(json_path.read_text(encoding="utf-8"))
    areas = design.stratum_area_km2

    registry_rows = []
    snapshot: dict[str, object] = {
        "modelo": "linea_base_v1",
        "muestra": "data/validacion/muestra_2019_2020.csv",
        "n_total": len(samples),
        "metricas": {},
    }

    splits = [
        ("cal", CALIBRATION),
        ("prueba", TEST),
        ("todas", None),
    ]
    variants = [
        ("A", predict_a, "Variante A v1 (solo cambio espectral, umbral adaptativo por pendiente)"),
        ("B", predict_b, "Variante B v1 (A + pendiente > 15°, NDVI_pre > 0.40, WorldCover)"),
    ]

    for split_slug, split_val in splits:
        for var_name, pred_fn, desc in variants:
            exp_id = f"V1-{var_name}-{split_slug}"
            row = evaluate_experiment(
                exp_id=exp_id,
                hypothesis=desc,
                change_desc="Línea base congelada v0.7",
                samples=samples,
                predictor=pred_fn,
                stratum_area_km2=areas,
                split=split_val,
                baseline_predictor=predict_b,
                decision="linea_base",
                note="Referencia oficial v1 (160 puntos, 14 deslizamientos, 24 inciertos)",
            )
            registry_rows.append(row)

            ev = evaluate(samples, pred_fn, areas, split_val)
            ci = bootstrap_intervals(samples, pred_fn, areas, split_val)
            w = ev.weighted
            assert w is not None
            snapshot["metricas"][f"{var_name}_{split_slug}"] = {
                "n_labeled": ev.n_labeled,
                "n_uncertain": ev.n_uncertain,
                "counts": {
                    "tp": int(ev.counts.tp),
                    "fp": int(ev.counts.fp),
                    "fn": int(ev.counts.fn),
                    "tn": int(ev.counts.tn),
                },
                "weighted": {
                    "tp": w.tp,
                    "fp": w.fp,
                    "fn": w.fn,
                    "tn": w.tn,
                    "precision": w.precision,
                    "recall": w.recall,
                    "f1": w.f1,
                    "f2": w.f2,
                    "mcc": w.mcc,
                    "overall_accuracy": w.overall_accuracy,
                },
                "ci_95": {
                    k: list(v) if v is not None else None for k, v in ci.items()
                },
            }

    reg_path = PROJECT_ROOT / "resultados" / "experimentos" / "registro.csv"
    upsert_registry_rows(reg_path, registry_rows)

    snap_path = PROJECT_ROOT / "tests" / "data" / "linea_base_v1.json"
    snap_path.parent.mkdir(parents=True, exist_ok=True)
    snap_path.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Escrito {reg_path} ({len(registry_rows)} filas) y {snap_path}")


if __name__ == "__main__":
    main()
