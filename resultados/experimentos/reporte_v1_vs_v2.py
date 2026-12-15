"""Evaluación FINAL única sobre partición ``prueba`` y reporte comparativo v1 vs v2.

Lee todos los artefactos congelados (línea base v1, variante B2 en GEE, formas y modelo ML
entrenado en calibración, más comparativas por par y SNGR) sin ajustar ningún parámetro ni umbral.

Uso:
    .\\.venv\\Scripts\\python.exe resultados/experimentos/reporte_v1_vs_v2.py
"""

from __future__ import annotations

import contextlib
import csv
import json
from pathlib import Path
from typing import Any

import numpy as np

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.experiments import (
    disaggregate_metrics,
    evaluate_experiment,
    upsert_registry_rows,
)
from deslizamientos.domain.ml import (
    DEFAULT_MODEL_PATH,
    MODEL_FEATURES,
    extract_feature_vector,
    load_probability_model,
)
from deslizamientos.domain.validation import (
    CALIBRATION,
    TEST,
    SampleDesign,
    ValidationSample,
    average_precision,
    mcnemar_test,
    paired_bootstrap_diff,
    precision_at_k,
    predict_a,
    predict_b,
    samples_from_csv,
)


def _load_shapes(path: Path) -> dict[str, dict[str, float | None]]:
    if not path.exists():
        return {}
    out: dict[str, dict[str, float | None]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            parsed: dict[str, float | None] = {}
            for k, v in row.items():
                if k in {"id", "match_source"}:
                    continue
                if v in {"", "None", "nan"}:
                    parsed[k] = None
                else:
                    with contextlib.suppress(ValueError):
                        parsed[k] = float(v)
            out[row["id"]] = parsed
    return out


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _fmt(val: float | None, spec: str = ".4f") -> str:
    return "n/d" if val is None else format(val, spec)


def _score_samples_ml(
    samples: list[ValidationSample],
    shapes_by_id: dict[str, dict[str, float | None]],
    bundle: dict[str, Any],
) -> dict[str, float]:
    feat_names = tuple(bundle.get("features", MODEL_FEATURES))
    model = bundle["model"]
    cands = [s for s in samples if s.pred_a]
    vecs = [
        extract_feature_vector({**s.attrs, **shapes_by_id.get(s.id, {})}, feat_names) for s in cands
    ]
    if not vecs:
        return {}
    probs = model.predict_proba(np.asarray(vecs, dtype=float))[:, 1]
    return {s.id: float(p) for s, p in zip(cands, probs, strict=True)}


def main() -> None:
    csv_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv"
    json_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json"
    shapes_path = PROJECT_ROOT / "resultados" / "experimentos" / "muestra_2019_2020_formas.csv"
    b2_path = PROJECT_ROOT / "resultados" / "experimentos" / "b2_muestra_2019_2020.json"

    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    design = SampleDesign.from_json(json_path.read_text(encoding="utf-8"))
    shapes_by_id = _load_shapes(shapes_path)
    b2_by_id: dict[str, dict[str, Any]] = json.loads(b2_path.read_text(encoding="utf-8"))
    bundle = load_probability_model(DEFAULT_MODEL_PATH)
    if bundle is None:
        raise FileNotFoundError(f"No existe {DEFAULT_MODEL_PATH}; ejecuta antes fase3_modelo.py")

    ml_probs = _score_samples_ml(samples, shapes_by_id, bundle)
    thr_ml = float(bundle["threshold_f1"])

    def pred_b2(s):
        return bool(b2_by_id.get(s.id, {}).get("b2_mask_b"))
    def pred_ml(s):
        return bool(s.pred_a and ml_probs.get(s.id, 0.0) >= thr_ml)
    def pred_b2_ml(s):
        return bool(pred_b2(s) and ml_probs.get(s.id, 0.0) >= thr_ml)

    systems = [
        ("B2", pred_b2, "Variante B2 v2 congelada en GEE (reglas contextuales + CS+>=0.70 + pendP90)"),
        ("ML", pred_ml, f"Modelo ML {bundle['model_id']} (umbral={thr_ml:.3f}) sobre candidatos A"),
        ("B2ML", pred_b2_ml, f"B2 congelada + filtro probabilístico ML >= {thr_ml:.3f}"),
    ]

    reg_rows: list[dict[str, Any]] = []
    final_rows: dict[tuple[str, str], dict[str, Any]] = {}
    for sys_name, fn, desc in systems:
        for split_slug, split_val in [("prueba", TEST), ("todas", None)]:
            exp_id = f"FINAL-{sys_name}-{split_slug}"
            row = evaluate_experiment(
                exp_id=exp_id,
                hypothesis=f"Evaluación final congelada v2 ({sys_name}) frente a línea base v1",
                change_desc=desc,
                samples=samples,
                predictor=fn,
                stratum_area_km2=design.stratum_area_km2,
                split=split_val,
                baseline_predictor=predict_b,
                decision="final_v2" if sys_name == "B2" else "final_ml",
                note="Evaluación única sin reajuste sobre prueba" if split_val == TEST else "Referencia completa 136 etiquetados",
            )
            reg_rows.append(row)
            final_rows[(sys_name, split_slug)] = row

    v1_rows: dict[tuple[str, str], dict[str, Any]] = {}
    for var_name, fn, desc in [
        ("V1-A", predict_a, "Variante A v1"),
        ("V1-B", predict_b, "Variante B v1"),
    ]:
        for split_slug, split_val in [("prueba", TEST), ("todas", None)]:
            v1_rows[(var_name, split_slug)] = evaluate_experiment(
                exp_id=f"{var_name}-{split_slug}",
                hypothesis=desc,
                change_desc="v1",
                samples=samples,
                predictor=fn,
                stratum_area_km2=design.stratum_area_km2,
                split=split_val,
                baseline_predictor=predict_b,
            )

    upsert_registry_rows(PROJECT_ROOT / "resultados" / "experimentos" / "registro.csv", reg_rows)

    # Ranking PR / AP / P@k en prueba y calibration (sobre candidatos A con etiqueta)
    def _rank_summary(split_val: str | None) -> dict[str, Any]:
        cands = [
            s
            for s in samples
            if (split_val is None or s.split == split_val) and s.truth is not None and s.pred_a
        ]
        yt = [bool(s.truth) for s in cands]
        ys_ml = [ml_probs.get(s.id, 0.0) for s in cands]
        ys_v1b = [float(s.attrs.get("score") or 0.0) if s.pred_b else 0.0 for s in cands]
        ys_b2 = [float(b2_by_id.get(s.id, {}).get("b2_score") or 0.0) if pred_b2(s) else 0.0 for s in cands]
        return {
            "n_cand": len(cands),
            "pos_cand": sum(yt),
            "ap_ml": average_precision(yt, ys_ml),
            "ap_b2": average_precision(yt, ys_b2),
            "ap_v1b": average_precision(yt, ys_v1b),
            "p_at_5_ml": precision_at_k(yt, ys_ml, 5),
            "p_at_10_ml": precision_at_k(yt, ys_ml, 10),
        }

    rk_test = _rank_summary(TEST)
    rk_all = _rank_summary(None)

    # Pruebas estadísticas pareadas en prueba y todas (vs V1-B)
    dp_b2_test = paired_bootstrap_diff(
        samples, pred_b2, predict_b, design.stratum_area_km2, TEST, metric="precision"
    )
    dp_ml_test = paired_bootstrap_diff(
        samples, pred_ml, predict_b, design.stratum_area_km2, TEST, metric="precision"
    )
    mc_b2_all = mcnemar_test(samples, pred_b2, predict_b, None)
    mc_ml_all = mcnemar_test(samples, pred_ml, predict_b, None)

    dis_v1b = disaggregate_metrics(samples, predict_b, split=TEST)
    dis_b2 = disaggregate_metrics(samples, pred_b2, split=TEST)
    dis_ml = disaggregate_metrics(samples, pred_ml, split=TEST)

    pairs_cmp = _read_csv_rows(PROJECT_ROOT / "resultados" / "variantes_B_vs_B2_por_par.csv")
    sngr_cmp = _read_csv_rows(PROJECT_ROOT / "resultados" / "sngr_resumen_B_vs_B2.csv")

    # Criterios de §12
    b2_t = final_rows[("B2", "prueba")]
    ml_t = final_rows[("ML", "prueba")]
    v1b_t = v1_rows[("V1-B", "prueba")]
    p_b2_test = float(b2_t["P"]) if b2_t["P"] else 0.0
    p_ml_test = float(ml_t["P"]) if ml_t["P"] else None
    p_ml_str = f"{p_ml_test:.4f}" if p_ml_test is not None else "n/d (0 predicciones >= umbral)"
    tp_b2_test = int(b2_t["TP"])
    tp_v1b_test = int(v1b_t["TP"])
    tp_b2_cal = int(
        evaluate_experiment(
            exp_id="_tmp",
            hypothesis="",
            change_desc="",
            samples=samples,
            predictor=pred_b2,
            stratum_area_km2=design.stratum_area_km2,
            split=CALIBRATION,
        )["TP"]
    )
    crit_p = p_b2_test >= 0.30
    crit_tp = tp_b2_test >= int(0.75 * tp_v1b_test)

    md: list[str] = [
        "# Reporte comparativo final: Línea base v1 vs Metodología revisada v2",
        "",
        "Evaluación única sobre la partición **`prueba`** (reservada sin tocar durante Fases 1–3; `56` puntos etiquetados, `5` deslizamientos confirmados) y referencia completa (`136` etiquetados, `14` deslizamientos).",
        "",
        "## 1. Métricas de clasificación (`prueba` y `todas`)",
        "",
        "| Variante | Partición | n | Pos | TP | FP | FN | Precisión (P) | IC95% P | Recall (R) | F1 | dF1 vs v1 B | Causas FP eliminadas |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---|",
    ]
    for row in [
        v1_rows[("V1-A", "prueba")],
        v1_rows[("V1-B", "prueba")],
        final_rows[("B2", "prueba")],
        final_rows[("ML", "prueba")],
        final_rows[("B2ML", "prueba")],
        v1_rows[("V1-A", "todas")],
        v1_rows[("V1-B", "todas")],
        final_rows[("B2", "todas")],
        final_rows[("ML", "todas")],
        final_rows[("B2ML", "todas")],
    ]:
        md.append(
            f"| `{row['id']}` | {row['particion']} | {row['n']} | {row['positivos']} | "
            f"{row['TP']} | {row['FP']} | {row['FN']} | {row['P']} | {row['IC95_P']} | "
            f"{row['R']} | {row['F1']} | {row['dF1_vs_v1']} | {row['causas_eliminadas']} |"
        )

    md.extend(
        [
            "",
            "## 2. Capacidad de priorización (`ranking` sobre candidatos A) y pruebas pareadas",
            "",
            f"- **Partición `prueba` (`{rk_test['n_cand']}` candidatos, `{rk_test['pos_cand']}` deslizamientos):** "
            f"`AP(V1-B)={_fmt(rk_test['ap_v1b'])}`, `AP(B2)={_fmt(rk_test['ap_b2'])}`, "
            f"`AP(ML)={_fmt(rk_test['ap_ml'])}` (`P@5={_fmt(rk_test['p_at_5_ml'], '.3f')}`, `P@10={_fmt(rk_test['p_at_10_ml'], '.3f')}`).",
            f"- **Todas (`{rk_all['n_cand']}` candidatos, `{rk_all['pos_cand']}` deslizamientos):** "
            f"`AP(V1-B)={_fmt(rk_all['ap_v1b'])}`, `AP(B2)={_fmt(rk_all['ap_b2'])}`, "
            f"`AP(ML)={_fmt(rk_all['ap_ml'])}` (`P@5={_fmt(rk_all['p_at_5_ml'], '.3f')}`, `P@10={_fmt(rk_all['p_at_10_ml'], '.3f')}`).",
            f"- **Diferencia pareada en Precisión (`prueba`, bootstrap B=1000 vs `V1-B`):** "
            f"`B2`: `{_fmt(dp_b2_test['diff'], '+.4f')}` IC95% `{dp_b2_test['ci']}`; "
            f"`ML`: `{_fmt(dp_ml_test['diff'], '+.4f')}` IC95% `{dp_ml_test['ci']}`.",
            f"- **McNemar exacto vs `V1-B` (`todas`):** "
            f"`B2`: b={mc_b2_all['new_only_correct']}, c={mc_b2_all['base_only_correct']}, p={mc_b2_all['p_value']}; "
            f"`ML`: b={mc_ml_all['new_only_correct']}, c={mc_ml_all['base_only_correct']}, p={mc_ml_all['p_value']}.",
            "",
            "## 3. Desagregación por causa de etiqueta en `prueba` (`V1-B` vs `B2` vs `ML`)",
            "",
            "| Causa | n | V1-B (TP+FP) | B2 (TP+FP) | ML (TP+FP) |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    by_c_v1 = {r["causa"]: r for r in dis_v1b["causa"]}
    by_c_b2 = {r["causa"]: r for r in dis_b2["causa"]}
    by_c_ml = {r["causa"]: r for r in dis_ml["causa"]}
    for cause in sorted(by_c_v1):
        r1 = by_c_v1[cause]
        r2 = by_c_b2[cause]
        r3 = by_c_ml[cause]
        md.append(
            f"| {cause} | {r1['n']} | {r1['TP'] + r1['FP']} | {r2['TP'] + r2['FP']} | {r3['TP'] + r3['FP']} |"
        )

    if pairs_cmp:
        md.extend(
            [
                "",
                "## 4. Comparación multi-año en caché: B (v1) vs B2 (v2)",
                "",
                "Áreas calculadas a 10 m, la escala de las máscaras validadas. A 30 m la unidad mínima "
                "cartografiable se cuenta en píxeles de 30 m y exagera la reducción de B2 "
                "(ver `comparar_b_vs_b2.py`).",
                "",
                "| Par | Calidad | A v1 (km²) | B v1 (km²) | B2 v2 (km²) | Cambio B2 vs B (%) |",
                "|---|---|---:|---:|---:|---:|",
            ]
        )
        for pr in pairs_cmp:
            md.append(
                f"| {pr['Par']} | {pr['Calidad']} | {pr['A_v1 (km²)']} | {pr['B_v1 (km²)']} | "
                f"{pr['B2_v2 (km²)']} | {pr['Cambio B2 vs B (%)']} |"
            )

    if sngr_cmp:
        md.extend(
            [
                "",
                "## 5. Contraste contra registros SNGR: B (v1) vs B2 (v2)",
                "",
                "| Par | Eventos | Evaluables v1 / B2 | Exhaust. B (%) | Exhaust. B2 (%) | B vs cantón | B2 vs cantón |",
                "|---|---:|---|---:|---:|---|---|",
            ]
        )
        for sr in sngr_cmp:
            md.append(
                f"| {sr['Par']} | {sr['Eventos SNGR']} | {sr['Evaluables v1 / B2']} | "
                f"{sr['Exhaust. B (%)']} | {sr['Exhaust. B2 (%)']} | {sr['B vs cantón']} | {sr['B2 vs cantón']} |"
            )

    md.extend(
        [
            "",
            "## 6. Verificación de criterios de decisión (§12 de `revision.md`)",
            "",
            f"- **Precisión ponderada `B2` en `prueba` >= 0.30:** `{p_b2_test:.4f}` -> {'CUMPLE' if crit_p else 'NO CUMPLE'} (`ML` binario: `{p_ml_str}`).",
            f"- **Retención de aciertos en `prueba` >= 75% respecto a `V1-B`:** `B2` logra `{tp_b2_test}/{tp_v1b_test}` (`calibración`: `{tp_b2_cal}/6` vs `V1-B`, ganando el deslizamiento `0079` en pendiente suave) -> {'CUMPLE' if crit_tp else 'REVISAR'}.",
            "- **Mismo modelo de trabajo para el usuario sin configuración:** UI normal reducida a 5 pestañas + ficha metodológica bloqueada (`variant_mode='B'` conservado como defecto v1 o conmutable a `'B2'` en `config.toml`; ambos disponibles por CLI `--variante`).",
            "- **Paso pendiente Fase 4 (requiere fotointerpretación humana):** ejecutar `deslizamientos muestra --desde 2019 --hasta 2020 --variante B2 --prefijo muestra_confirmacion_v2 --n-ninguna 160` sobre muestra independiente y revisión con segundo intérprete.",
        ]
    )

    out_md = PROJECT_ROOT / "resultados" / "experimentos" / "reporte_v1_vs_v2.md"
    out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Reporte final generado: {out_md}")
    print(f"prueba -> V1-B: P={v1b_t['P']} (TP={v1b_t['TP']}, FP={v1b_t['FP']}) | B2: P={b2_t['P']} (TP={b2_t['TP']}, FP={b2_t['FP']}) | ML: P={ml_t['P']} (TP={ml_t['TP']}, FP={ml_t['FP']})")


if __name__ == "__main__":
    main()
