"""Fase 3 (T22 + T29): análisis de forma (E14) y modelo ML con validación cruzada espacial (E15).

Regla estricta contra fuga de datos:
    Todo ajuste, selección de hiperparámetros, selección de umbral y registro E14/E15 ocurren
    exclusivamente sobre ``particion == "calibracion"``. Los positivos auxiliares SNGR (si aportan)
    solo entran dentro de los folds de entrenamiento con peso reducido (0.5).

Uso:
    .\\.venv\\Scripts\\python.exe resultados/experimentos/fase3_modelo.py
"""

from __future__ import annotations

import contextlib
import csv
import json
from pathlib import Path
from typing import Any

import numpy as np

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.experiments import evaluate_experiment, upsert_registry_rows
from deslizamientos.domain.ml import (
    DEFAULT_META_PATH,
    DEFAULT_MODEL_PATH,
    MODEL_FEATURES,
    build_training_matrix,
    candidate_estimators,
    evaluate_ranking,
    extract_feature_vector,
    permutation_importance_spatial,
    save_probability_model,
    spatial_oof_probabilities,
)
from deslizamientos.domain.validation import (
    CALIBRATION,
    SampleDesign,
    ValidationSample,
    predict_b,
    samples_from_csv,
)

BASE_NO_SHAPE_FEATURES = tuple(
    f
    for f in MODEL_FEATURES
    if f not in {"elongation", "compactness", "rectangularity", "slope_alignment_deg"}
)


def _load_csv_by_id(path: Path) -> dict[str, dict[str, float | None]]:
    if not path.exists():
        return {}
    out: dict[str, dict[str, float | None]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            rid = row["id"]
            parsed: dict[str, float | None] = {}
            for k, v in row.items():
                if k in {"id", "match_source", "bloque", "pair"}:
                    continue
                if v in {"", "None", "nan"}:
                    parsed[k] = None
                else:
                    with contextlib.suppress(ValueError):
                        parsed[k] = float(v)
            out[rid] = parsed
    return out


def _load_sngr_aux(path: Path, features: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray]:
    if not path.exists():
        return np.empty((0, len(features)), dtype=float), np.empty(0, dtype=int)
    rows: list[list[float]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            parsed: dict[str, Any] = {}
            for k, v in row.items():
                if v in {"", "None", "nan"}:
                    parsed[k] = None
                else:
                    try:
                        parsed[k] = float(v)
                    except ValueError:
                        parsed[k] = v
            rows.append(extract_feature_vector(parsed, features))
    if not rows:
        return np.empty((0, len(features)), dtype=float), np.empty(0, dtype=int)
    X_aux = np.asarray(rows, dtype=float)
    y_aux = np.ones(len(rows), dtype=int)
    return X_aux, y_aux


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def _fit_full(estimator, X: np.ndarray, y: np.ndarray, extra_X=None, extra_y=None, extra_weight=0.5):
    from sklearn.base import clone

    m = clone(estimator)
    w = np.ones(len(y), dtype=float)
    if extra_X is not None and extra_y is not None and len(extra_X) > 0:
        X = np.vstack([X, extra_X])
        y = np.concatenate([y, extra_y])
        w = np.concatenate([w, np.full(len(extra_y), extra_weight, dtype=float)])
    step_name = m.steps[-1][0] if hasattr(m, "steps") else None
    if step_name is not None:
        try:
            m.fit(X, y, **{f"{step_name}__sample_weight": w})
            return m
        except TypeError:
            pass
    m.fit(X, y)
    return m


def main() -> None:
    csv_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv"
    json_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json"
    shapes_path = PROJECT_ROOT / "resultados" / "experimentos" / "muestra_2019_2020_formas.csv"
    b2_path = PROJECT_ROOT / "resultados" / "experimentos" / "b2_muestra_2019_2020.json"
    aux_path = PROJECT_ROOT / "resultados" / "experimentos" / "sngr_aux_features.csv"

    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    design = SampleDesign.from_json(json_path.read_text(encoding="utf-8"))
    shapes_by_id = _load_csv_by_id(shapes_path)
    b2_by_id: dict[str, dict[str, Any]] = json.loads(b2_path.read_text(encoding="utf-8"))

    cal_cand: list[ValidationSample] = [
        s for s in samples if s.split == CALIBRATION and s.truth is not None and s.pred_a
    ]

    registry_rows: list[dict[str, Any]] = []

    # E14: Reglas geométricas simples sobre B2 congelado en calibración
    def _b2_base(s: ValidationSample) -> bool:
        return bool(b2_by_id.get(s.id, {}).get("b2_mask_b"))

    def _b2_no_road_shape(s: ValidationSample) -> bool:
        if not _b2_base(s):
            return False
        sh = shapes_by_id.get(s.id, {})
        elong = sh.get("elongation")
        align = sh.get("slope_alignment_deg")
        return not (elong is not None and align is not None and elong >= 3.0 and align >= 60.0)

    def _b2_compact(s: ValidationSample) -> bool:
        if not _b2_base(s):
            return False
        sh = shapes_by_id.get(s.id, {})
        elong = sh.get("elongation")
        comp = sh.get("compactness")
        return not (elong is not None and comp is not None and elong > 5.0 and comp < 0.2)

    registry_rows.append(
        evaluate_experiment(
            exp_id="E14-forma-b2-vias",
            hypothesis="Regla geométrica perpendicular a ladera (elongación>=3 y ángulo>=60°) filtra vías en B2",
            change_desc="B2 + excluir elong>=3.0 y align>=60°",
            samples=samples,
            predictor=_b2_no_road_shape,
            stratum_area_km2=design.stratum_area_km2,
            split=CALIBRATION,
            baseline_predictor=predict_b,
            decision="explorado",
        )
    )
    registry_rows.append(
        evaluate_experiment(
            exp_id="E14-forma-b2-elong",
            hypothesis="Exclusión de parches extremos (elongación>5 y compacidad<0.20) reduce ruido lineal",
            change_desc="B2 + excluir elong>5.0 y compactness<0.20",
            samples=samples,
            predictor=_b2_compact,
            stratum_area_km2=design.stratum_area_km2,
            split=CALIBRATION,
            baseline_predictor=predict_b,
            decision="explorado",
        )
    )

    # Ablación de variables de forma en LogReg (OOF espacial sobre candidatos de calibración)
    estimators = candidate_estimators()
    for tag, feat_set in [("sin_forma", BASE_NO_SHAPE_FEATURES), ("con_forma", MODEL_FEATURES)]:
        X_ab, y_ab, g_ab, ids_ab = build_training_matrix(cal_cand, shapes_by_id, feat_set)
        oof = spatial_oof_probabilities(estimators["logreg_C0.3"], X_ab, y_ab, g_ab, n_splits=5)
        rank = evaluate_ranking(y_ab.tolist(), oof.tolist())
        thr = float(rank["threshold_f1"])
        score_map = dict(zip(ids_ab, oof.tolist(), strict=True))
        def pred_fn(s, sm=score_map, t=thr):
            return bool(s.pred_a and sm.get(s.id, 0.0) >= t)
        registry_rows.append(
            evaluate_experiment(
                exp_id=f"E14-logreg-{tag}",
                hypothesis="Variables geométricas de forma aportan señal adicional sobre espectro+terreno",
                change_desc=f"logreg_C0.3 ({len(feat_set)} vars, {tag}); thr_f1={thr:.3f}",
                samples=samples,
                predictor=pred_fn,
                stratum_area_km2=design.stratum_area_km2,
                split=CALIBRATION,
                baseline_predictor=predict_b,
                decision="ablacion_forma",
                note=f"OOF AP={rank['ap']:.4f}, F1_oof={rank['f1_oof']:.4f}, P@10={rank['precision_at_k'][10]:.3f}",
            )
        )

    # E15: Comparativa completa de modelos ML en validación cruzada espacial (con y sin SNGR auxiliar)
    X_cal, y_cal, g_cal, ids_cal = build_training_matrix(cal_cand, shapes_by_id, MODEL_FEATURES)
    X_aux, y_aux = _load_sngr_aux(aux_path, MODEL_FEATURES)

    model_summaries: list[dict[str, Any]] = []
    candidates_scored: list[tuple[float, float, str, bool, np.ndarray, dict[str, Any], dict[str, Any]]] = []

    aux_configs = [("base", None, None)]
    if len(X_aux) > 0:
        aux_configs.append(("sngr", X_aux, y_aux))

    for est_name, est in estimators.items():
        for aux_tag, ax, ay in aux_configs:
            oof = spatial_oof_probabilities(
                est, X_cal, y_cal, g_cal, n_splits=5, extra_X=ax, extra_y=ay, extra_weight=0.5
            )
            rank = evaluate_ranking(y_cal.tolist(), oof.tolist())
            thr = float(rank["threshold_f1"])
            score_map = dict(zip(ids_cal, oof.tolist(), strict=True))
            def pred_ml(s, sm=score_map, t=thr):
                return bool(s.pred_a and sm.get(s.id, 0.0) >= t)
            exp_id = f"E15-{est_name}-{aux_tag}"
            row = evaluate_experiment(
                exp_id=exp_id,
                hypothesis="Clasificador regularizado (OOF espacial) separa deslizamientos de falsos positivos",
                change_desc=f"{est_name} ({aux_tag}, n_aux={len(ax) if ax is not None else 0}), thr={thr:.3f}",
                samples=samples,
                predictor=pred_ml,
                stratum_area_km2=design.stratum_area_km2,
                split=CALIBRATION,
                baseline_predictor=predict_b,
                decision="explorado",
                note=f"OOF AP={rank['ap']:.4f}; P@10={rank['precision_at_k'][10]:.3f}; P@15={rank['precision_at_k'][15]:.3f}",
            )
            registry_rows.append(row)
            ap_val = float(rank["ap"] or 0.0)
            p_val = float(row["P"] or 0.0)
            tp_cnt = int(row["TP"])
            summary = {
                "exp_id": exp_id,
                "model": est_name,
                "aux": aux_tag,
                "ap": round(ap_val, 4),
                "f1_oof": round(float(rank["f1_oof"]), 4),
                "thr_f1": round(thr, 4),
                "thr_f2": round(float(rank["threshold_f2"]), 4),
                "p_at_5": round(float(rank["precision_at_k"][5] or 0.0), 4),
                "p_at_10": round(float(rank["precision_at_k"][10] or 0.0), 4),
                "p_at_15": round(float(rank["precision_at_k"][15] or 0.0), 4),
                "p_at_20": round(float(rank["precision_at_k"][20] or 0.0), 4),
                "cal_TP": tp_cnt,
                "cal_FP": int(row["FP"]),
                "cal_P": p_val,
                "cal_F1": float(row["F1"]),
            }
            model_summaries.append(summary)
            # Criterio de selección en calibración: prioriza retener >=6/9 TP (calibración) + mayor AP y F1_oof
            eligible = 1.0 if tp_cnt >= 6 else 0.0
            candidates_scored.append(
                (eligible, ap_val, float(rank["f1_oof"]), est_name, aux_tag == "sngr", oof, rank, row)
            )

    candidates_scored.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    _, best_ap, best_f1_oof, best_name, use_aux, best_oof, best_rank, best_row = candidates_scored[0]
    best_exp_id = best_row["id"]
    for row in registry_rows:
        if row["id"] == best_exp_id:
            row["decision"] = "adoptar_ml"

    # También evaluar combinación B2 + ML como ranking/filtro sobre calibración
    best_score_map = dict(zip(ids_cal, best_oof.tolist(), strict=True))
    best_thr = float(best_rank["threshold_f1"])
    def b2_ml_pred(s):
        return bool(
            b2_by_id.get(s.id, {}).get("b2_mask_b") and best_score_map.get(s.id, 0.0) >= best_thr
        )
    registry_rows.append(
        evaluate_experiment(
            exp_id="E15-combo-B2-ML",
            hypothesis="Filtrado contextual B2 seguido de score ML combina precisión de reglas y ranking probabilístico",
            change_desc=f"B2_congelado & {best_exp_id} >= {best_thr:.3f}",
            samples=samples,
            predictor=b2_ml_pred,
            stratum_area_km2=design.stratum_area_km2,
            split=CALIBRATION,
            baseline_predictor=predict_b,
            decision="alternativa",
            note=f"Sobre B2 en calibración usando {best_exp_id}",
        )
    )

    upsert_registry_rows(PROJECT_ROOT / "resultados" / "experimentos" / "registro.csv", registry_rows)

    # Importancia por permutación espacial sobre calibración
    best_est = estimators[best_name]
    imp_rows = permutation_importance_spatial(
        best_est, X_cal, y_cal, g_cal, MODEL_FEATURES, n_splits=5, n_repeats=10, seed=42
    )
    imp_path = PROJECT_ROOT / "resultados" / "experimentos" / "importancia_variables.csv"
    _write_csv(imp_path, imp_rows)

    # Entrenar modelo final SOLO en calibración y guardar
    fitted = _fit_full(
        best_est,
        X_cal,
        y_cal,
        extra_X=X_aux if use_aux else None,
        extra_y=y_aux if use_aux else None,
        extra_weight=0.5,
    )
    bundle = {
        "model": fitted,
        "model_id": best_exp_id,
        "estimator_name": best_name,
        "uses_sngr_aux": use_aux,
        "n_cal_candidates": len(cal_cand),
        "n_cal_positives": int(np.sum(y_cal)),
        "n_sngr_aux": len(X_aux) if use_aux else 0,
        "features": list(MODEL_FEATURES),
        "threshold_f1": round(best_thr, 6),
        "threshold_f2": round(float(best_rank["threshold_f2"]), 6),
        "oof_ap": round(best_ap, 6),
        "oof_f1": round(best_f1_oof, 6),
        "oof_precision_at_k": best_rank["precision_at_k"],
        "cal_counts": {"TP": int(best_row["TP"]), "FP": int(best_row["FP"]), "FN": int(best_row["FN"]), "TN": int(best_row["TN"])},
        "cal_precision": float(best_row["P"]),
        "top_features": imp_rows[:10],
    }
    save_probability_model(bundle, DEFAULT_MODEL_PATH, DEFAULT_META_PATH)

    # Resumen Markdown de Fase 3
    lines = [
        "# Resumen Fase 3 — Geometría (E14) y Modelo Probabilístico ML (E15)",
        "",
        f"- **Candidatos de calibración (`pred_A=1`, con etiqueta):** {len(cal_cand)} ({int(np.sum(y_cal))} deslizamientos en {len(set(g_cal[y_cal == 1]))} bloques espaciales).",
        f"- **Positivos auxiliares SNGR (fuera de bloques/puntos de prueba):** {len(X_aux)}.",
        f"- **Modelo seleccionado (OOF espacial en calibración):** `{best_exp_id}` (`AP={best_ap:.4f}`, `F1_oof={best_f1_oof:.4f}`, umbral `={best_thr:.3f}`).",
        f"- **En calibración (`n=80`):** `{best_row['TP']} TP`, `{best_row['FP']} FP`, `{best_row['FN']} FN`, `P={best_row['P']}` (vs `V1-B`: `6 TP`, `27 FP`, `P=0.1818`).",
        f"- **Modelo serializado en:** `{DEFAULT_MODEL_PATH.relative_to(PROJECT_ROOT)}`.",
        "",
        "## Comparativa OOF espacial en calibración (`E15`)",
        "",
        "| Experimento | Modelo | Aux SNGR | AP (PR) | F1 OOF | P@5 | P@10 | P@15 | Umbral | TP | FP | P (cal) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for ms in sorted(model_summaries, key=lambda r: (r["ap"], r["f1_oof"]), reverse=True):
        lines.append(
            f"| `{ms['exp_id']}` | `{ms['model']}` | {ms['aux']} | {ms['ap']:.4f} | {ms['f1_oof']:.4f} | "
            f"{ms['p_at_5']:.3f} | {ms['p_at_10']:.3f} | {ms['p_at_15']:.3f} | {ms['thr_f1']:.3f} | "
            f"{ms['cal_TP']} | {ms['cal_FP']} | {ms['cal_P']:.4f} |"
        )
    lines.extend(
        [
            "",
            "## Top 10 variables por importancia de permutación espacial (caída de AP)",
            "",
            "| Variable | AP base | Caída media AP | Desv. |",
            "|---|---:|---:|---:|",
        ]
    )
    for ir in imp_rows[:10]:
        lines.append(
            f"| `{ir['variable']}` | {ir['ap_base']:.4f} | {ir['caida_ap_media']:.4f} | {ir['caida_ap_std']:.4f} |"
        )

    res_md = PROJECT_ROOT / "resultados" / "experimentos" / "resumen_fase3.md"
    res_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Modelo guardado: {DEFAULT_MODEL_PATH} | Ganador OOF: {best_exp_id} (AP={best_ap:.4f})")


if __name__ == "__main__":
    main()
