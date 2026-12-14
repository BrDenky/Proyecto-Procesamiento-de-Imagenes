"""Fase P8 (T29): experimento de lluvia como variable del modelo probabilístico ML.

Regla estricta contra fuga de datos (plan_precipitacion.md §12):
    Todo se entrena y evalúa mediante validación cruzada espacial sobre ``calibracion``.
    Se compara:
      - ``F4-LLUVIA-a-cal``: ``MODEL_FEATURES`` (sin lluvia)
      - ``F4-LLUVIA-b-cal``: ``MODEL_FEATURES + RAIN_FEATURES``
      - ``F4-LLUVIA-c-cal``: ``MODEL_FEATURES + ("rain5_pct_max_pair",)``

    Regla de decisión fijada a priori:
      Adoptar solo si ΔAP >= 0,03 AND no empeora P@10 AND la variable no es redundante
      (|Spearman ρ| <= 0,70 frente a ``elevation`` y ``NDVI_pre``). En caso contrario, registrar
      ``decision = "descartado"`` sin tocar ``prueba`` ni ``resultados/modelo_probabilidad.pkl``.

Uso:
    .\\.venv\\Scripts\\python.exe resultados/experimentos/fase4_lluvia.py
"""

from __future__ import annotations

import contextlib
import csv
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from deslizamientos.app import services
from deslizamientos.config import PROJECT_ROOT, load_settings
from deslizamientos.domain.experiments import evaluate_experiment, upsert_registry_rows
from deslizamientos.domain.ml import (
    MODEL_FEATURES,
    RAIN_FEATURES,
    build_training_matrix,
    candidate_estimators,
    evaluate_ranking,
    extract_feature_vector,
    permutation_importance_spatial,
    spatial_oof_probabilities,
)
from deslizamientos.domain.precipitation import pair_rain_summary, rolling_sum
from deslizamientos.domain.validation import (
    CALIBRATION,
    SampleDesign,
    predict_b,
    samples_from_csv,
)
from deslizamientos.gee import session
from deslizamientos.gee.aoi import resolve_aoi


def _load_csv_by_id(path: Path) -> dict[str, dict[str, float | None]]:
    if not path.exists():
        return {}
    out: dict[str, dict[str, float | None]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            parsed: dict[str, float | None] = {}
            for k, v in row.items():
                if k in {"id", "match_source", "bloque", "pair"}:
                    continue
                if v in {"", "None", "nan"}:
                    parsed[k] = None
                else:
                    with contextlib.suppress(ValueError):
                        parsed[k] = float(v)
            out[row["id"]] = parsed
    return out


def _load_sngr_aux_enriched(
    path: Path, grid, clim, win: int, features: tuple[str, ...]
) -> tuple[np.ndarray, np.ndarray]:
    if not path.exists():
        return np.empty((0, len(features)), dtype=float), np.empty(0, dtype=int)
    acc_cache = rolling_sum(grid.values, win)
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
            pair_lbl = str(row.get("pair") or "2019→2020").replace("->", "→")
            if "→" in pair_lbl and parsed.get("lat") is not None and parsed.get("lon") is not None:
                y0, y1 = (int(x) for x in pair_lbl.split("→"))
                pr_sum = pair_rain_summary(
                    grid,
                    clim,
                    float(parsed["lat"]),
                    float(parsed["lon"]),
                    y0,
                    y1,
                    win,
                    _acc_cache=acc_cache,
                )
                parsed["rain5_max_pair"] = pr_sum["max_acc_mm"]
                parsed["rain5_pct_max_pair"] = pr_sum["max_percentile"]
                parsed["rain_days_p95_pair"] = pr_sum["days_over_p95"]
                parsed["rain_anom_pair"] = pr_sum["anomaly_pct"]
            rows.append(extract_feature_vector(parsed, features))
    if not rows:
        return np.empty((0, len(features)), dtype=float), np.empty(0, dtype=int)
    return np.asarray(rows, dtype=float), np.ones(len(rows), dtype=int)


def _partial_dependence_1d(estimator, X: np.ndarray, y: np.ndarray, feat_idx: int, col_name: str):
    from sklearn.base import clone

    m = clone(estimator)
    m.fit(X, y)
    col = X[:, feat_idx]
    valid = col[np.isfinite(col)]
    grid_vals = np.quantile(valid, np.linspace(0.05, 0.95, 7))
    pdp = []
    for v in grid_vals:
        X_tmp = X.copy()
        X_tmp[:, feat_idx] = v
        p = float(np.mean(m.predict_proba(X_tmp)[:, 1]))
        pdp.append({"valor": round(float(v), 2), "prob_media": round(p, 4), "variable": col_name})
    return pdp


def main() -> None:
    settings = load_settings()
    pc = settings.precipitacion
    session.initialize(settings.gee.project)
    aoi = resolve_aoi(settings.aoi)
    services.register_aoi(aoi)

    csv_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv"
    json_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json"
    shapes_path = PROJECT_ROOT / "resultados" / "experimentos" / "muestra_2019_2020_formas.csv"
    aux_path = PROJECT_ROOT / "resultados" / "experimentos" / "sngr_aux_features.csv"

    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    design = SampleDesign.from_json(json_path.read_text(encoding="utf-8"))
    shapes_by_id = _load_csv_by_id(shapes_path)

    cal_cand = [s for s in samples if s.split == CALIBRATION and s.truth is not None and s.pred_a]

    # Control de proxy: correlación de Spearman sobre los candidatos de calibración
    df_cal = pd.DataFrame(
        [
            {
                "elevation": s.attrs.get("elevation"),
                "NDVI_pre": s.attrs.get("NDVI_pre"),
                "rain5_max_pair": s.attrs.get("rain5_max_pair"),
                "rain5_pct_max_pair": s.attrs.get("rain5_pct_max_pair"),
                "rain_days_p95_pair": s.attrs.get("rain_days_p95_pair"),
                "rain_anom_pair": s.attrs.get("rain_anom_pair"),
            }
            for s in cal_cand
        ]
    )
    proxy_rows = []
    max_abs_rho = 0.0
    for rcol in ("rain5_max_pair", "rain5_pct_max_pair", "rain_days_p95_pair", "rain_anom_pair"):
        rho_el = float(df_cal[rcol].corr(df_cal["elevation"], method="spearman"))
        rho_nd = float(df_cal[rcol].corr(df_cal["NDVI_pre"], method="spearman"))
        peak = max(abs(rho_el), abs(rho_nd))
        max_abs_rho = max(max_abs_rho, peak)
        proxy_rows.append(
            {
                "variable": rcol,
                "spearman_elevation": round(rho_el, 3),
                "spearman_NDVI_pre": round(rho_nd, 3),
                "redundante": peak > 0.70,
            }
        )

    rain_grid_full = services.rain_grid(
        pc, aoi.key, pc.producto_principal, pc.base_inicio, end_year=pc.base_fin
    )
    rain_clim = services.rain_climatology(pc, aoi.key, pc.producto_principal)

    estimators = candidate_estimators()
    # Mismo estimador ganador en calibración que Fase 3 (`hgb_depth2` con SNGR auxiliar)
    est = estimators["hgb_depth2"]

    variants: list[tuple[str, str, tuple[str, ...]]] = [
        ("F4-LLUVIA-a-cal", "Modelo base sin lluvia (24 variables)", MODEL_FEATURES),
        (
            "F4-LLUVIA-b-cal",
            "+ 3 variables de lluvia (RAIN_FEATURES)",
            MODEL_FEATURES + RAIN_FEATURES,
        ),
        (
            "F4-LLUVIA-c-cal",
            "+ solo percentil máximo de 5 d (rain5_pct_max_pair)",
            (*MODEL_FEATURES, "rain5_pct_max_pair"),
        ),
    ]

    reg_rows: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    imp_b: list[dict[str, Any]] = []
    pdp_c: list[dict[str, Any]] = []

    for exp_id, desc, feat_set in variants:
        X_cal, y_cal, g_cal, ids_cal = build_training_matrix(cal_cand, shapes_by_id, feat_set)
        X_aux, y_aux = _load_sngr_aux_enriched(
            aux_path, rain_grid_full, rain_clim, pc.ventana_episodio_dias, feat_set
        )
        oof = spatial_oof_probabilities(
            est, X_cal, y_cal, g_cal, n_splits=5, extra_X=X_aux, extra_y=y_aux, extra_weight=0.5
        )
        rank = evaluate_ranking(y_cal.tolist(), oof.tolist())
        thr = float(rank["threshold_f1"])
        score_map = dict(zip(ids_cal, oof.tolist(), strict=True))

        def pred_fn(s, sm=score_map, t=thr):
            return bool(s.pred_a and sm.get(s.id, 0.0) >= t)

        row = evaluate_experiment(
            exp_id=exp_id,
            hypothesis="Lluvia antecedente del par aporta señal independiente en calibración (OOF espacial)",
            change_desc=f"{desc}; hgb_depth2+sngr ({len(feat_set)} vars), thr={thr:.3f}",
            samples=samples,
            predictor=pred_fn,
            stratum_area_km2=design.stratum_area_km2,
            split=CALIBRATION,
            baseline_predictor=predict_b,
            decision="linea_base_p8" if exp_id.endswith("-a-cal") else "pendiente",
            note=(
                f"Producto {pc.producto_principal} (base {pc.base_inicio}-{pc.base_fin}); "
                f"OOF AP={rank['ap']:.4f}; P@10={rank['precision_at_k'][10]:.3f}"
            ),
        )
        reg_rows.append(row)
        summaries.append(
            {
                "exp_id": exp_id,
                "desc": desc,
                "n_vars": len(feat_set),
                "ap": float(rank["ap"] or 0.0),
                "p_at_10": float(rank["precision_at_k"][10] or 0.0),
                "f1_oof": float(rank["f1_oof"]),
                "TP": int(row["TP"]),
                "FP": int(row["FP"]),
                "P_cal": float(row["P"] or 0.0),
            }
        )
        if exp_id.endswith("-b-cal"):
            imp_b = permutation_importance_spatial(
                est, X_cal, y_cal, g_cal, feat_set, n_splits=5, n_repeats=10, seed=42
            )
        if exp_id.endswith("-c-cal"):
            pdp_c = _partial_dependence_1d(
                est, X_cal, y_cal, feat_set.index("rain5_pct_max_pair"), "rain5_pct_max_pair"
            )

    base_s = summaries[0]
    for s_item, row in zip(summaries[1:], reg_rows[1:], strict=True):
        dap = s_item["ap"] - base_s["ap"]
        dp10 = s_item["p_at_10"] - base_s["p_at_10"]
        col_red = (
            any(pr["redundante"] for pr in proxy_rows if pr["variable"] == "rain5_pct_max_pair")
            if s_item["exp_id"].endswith("-c-cal")
            else any(pr["redundante"] for pr in proxy_rows if pr["variable"] in RAIN_FEATURES)
        )
        adopt = (dap >= 0.03) and (dp10 >= 0.0) and (not col_red)
        dec = "adoptado" if adopt else "descartado"
        row["decision"] = dec
        s_item["decision"] = dec
        s_item["delta_ap"] = round(dap, 4)
        s_item["redundante"] = col_red
    base_s["decision"] = "referencia_sin_lluvia"
    base_s["delta_ap"] = 0.0
    base_s["redundante"] = False

    upsert_registry_rows(PROJECT_ROOT / "resultados" / "experimentos" / "registro.csv", reg_rows)

    md = [
        "# Resumen Fase 4 (P8) — Experimento de precipitación en el modelo ML",
        "",
        f"Evaluado estrictamente en validación cruzada espacial sobre **`calibracion`** (`{len(cal_cand)}` candidatos) con `{pc.producto_principal.upper()}` (base `{pc.base_inicio}–{pc.base_fin}`). Regla prefijada (§12.4): adoptar solo si `ΔAP ≥ 0.03`, no empeora `P@10` y `|Spearman ρ| ≤ 0.70` respecto a `elevation` y `NDVI_pre`.",
        "",
        "## 1. Comparativa de variantes",
        "",
        "| ID | Variante | Vars | AP (PR) | ΔAP vs a | P@10 | F1 OOF | TP | FP | P (cal) | Redundante | Decisión |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for sm in summaries:
        md.append(
            f"| `{sm['exp_id']}` | {sm['desc']} | {sm['n_vars']} | {sm['ap']:.4f} | {sm['delta_ap']:+.4f} | "
            f"{sm['p_at_10']:.3f} | {sm['f1_oof']:.4f} | {sm['TP']} | {sm['FP']} | {sm['P_cal']:.4f} | "
            f"{'sí' if sm['redundante'] else 'no'} | **{sm['decision']}** |"
        )

    md.extend(
        [
            "",
            "## 2. Control de proxy regional (Spearman ρ en calibración)",
            "",
            "| Variable | ρ vs elevación | ρ vs NDVI_pre | Redundante (|ρ| > 0,70) |",
            "|---|---:|---:|---|",
        ]
    )
    for pr in proxy_rows:
        md.append(
            f"| `{pr['variable']}` | {pr['spearman_elevation']} | {pr['spearman_NDVI_pre']} | {'sí' if pr['redundante'] else 'no'} |"
        )

    if pdp_c:
        md.extend(
            [
                "",
                "## 3. Dependencia parcial de `rain5_pct_max_pair` (modelo c en calibración)",
                "",
                "| Percentil máximo 5 d | Probabilidad media predicha |",
                "|---:|---:|",
            ]
        )
        for pt in pdp_c:
            md.append(f"| {pt['valor']} | {pt['prob_media']:.4f} |")

    if imp_b:
        rain_imp = [r for r in imp_b if r["variable"] in RAIN_FEATURES]
        md.extend(
            [
                "",
                "## 4. Importancia por permutación espacial de variables de lluvia (variante b)",
                "",
            ]
        )
        for ri in rain_imp:
            md.append(
                f"- `{ri['variable']}`: caída media AP = `{ri['caida_ap_media']}` (±`{ri['caida_ap_std']}`)"
            )

    out_md = PROJECT_ROOT / "resultados" / "experimentos" / "resumen_fase4.md"
    out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(
        f"Escrito {out_md} | Decisiones: {[(s['exp_id'], s['ap'], s['decision']) for s in summaries]}"
    )


if __name__ == "__main__":
    main()
