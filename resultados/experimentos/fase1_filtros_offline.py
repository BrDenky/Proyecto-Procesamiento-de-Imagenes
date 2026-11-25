"""Fase 1 (E01–E09): experimentos fuera de línea sobre filtros de contexto y umbrales.

Evalúa TODOS los parámetros estrictamente en la partición de ``calibracion`` (84 puntos; 80
etiquetados sin inciertos) y registra los resultados en ``resultados/experimentos/registro.csv``.

Uso:
    .\\.venv\\Scripts\\python.exe resultados/experimentos/fase1_filtros_offline.py
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Mapping
from typing import Any

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.experiments import (
    disaggregate_metrics,
    evaluate_experiment,
    upsert_registry_rows,
)
from deslizamientos.domain.validation import (
    CALIBRATION,
    SampleDesign,
    Stratum,
    ValidationSample,
    context_rule_predictor,
    evaluate,
    predict_b,
    samples_from_csv,
)


def _load_data() -> tuple[list[ValidationSample], Mapping[Stratum, float], dict[int, float]]:
    csv_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv"
    json_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json"
    sig_path = PROJECT_ROOT / "resultados" / "experimentos" / "sigmas_2019_2020.json"

    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    design = SampleDesign.from_json(json_path.read_text(encoding="utf-8"))
    raw_sig = json.loads(sig_path.read_text(encoding="utf-8"))["sigmas"]
    sigmas = {int(k): float(v) for k, v in raw_sig.items()}
    return samples, design.stratum_area_km2, sigmas


def _metrics_tuple(samples, areas, predictor) -> tuple[float, float, float, float, int, int]:
    ev = evaluate(samples, predictor, areas, CALIBRATION)
    m = ev.weighted or ev.counts
    return (
        float(m.precision or 0.0),
        float(m.recall or 0.0),
        float(m.f1 or 0.0),
        float(m.f2 or 0.0),
        int(ev.counts.tp),
        int(ev.counts.fp),
    )


def main() -> None:
    samples, areas, sigmas = _load_data()
    rows: list[dict[str, Any]] = []
    summaries: list[str] = []

    def record(
        exp_id: str,
        hypothesis: str,
        change_desc: str,
        predictor,
        decision: str = "explorado",
        note: str = "",
        n_boot: int = 600,
    ) -> dict[str, Any]:
        row = evaluate_experiment(
            exp_id=exp_id,
            hypothesis=hypothesis,
            change_desc=change_desc,
            samples=samples,
            predictor=predictor,
            stratum_area_km2=areas,
            split=CALIBRATION,
            baseline_predictor=predict_b,
            decision=decision,
            note=note,
            n_boot=n_boot,
            seed=0,
        )
        rows.append(row)
        return row

    # E01: ndvi_pre_min (T13)
    e01_rows = []
    for val in (0.40, 0.50, 0.55, 0.60, 0.65):
        pred = context_rule_predictor(ndvi_pre_min=val)
        dec = "candidato" if val in (0.55, 0.60) else "explorado"
        r = record(
            f"E01-ndvi_pre-{val:.2f}",
            "Subir NDVI previo mínimo elimina ríos y cultivos sin perder deslizamientos",
            f"ndvi_pre_min={val:.2f}",
            pred,
            decision=dec,
        )
        e01_rows.append(r)
    summaries.append(_format_section("E01 · NDVI previo mínimo (T13)", e01_rows))

    # E02: HAND mínimo (T15)
    e02_rows = []
    for val in (0, 3, 5, 10, 15):
        pred = context_rule_predictor(hand_min_m=float(val) if val > 0 else None)
        r = record(
            f"E02-hand-{val}m",
            "Excluir fondos de valle (HAND bajo) elimina ríos y terrazas sin tocar laderas",
            f"hand_min_m={val}",
            pred,
        )
        e02_rows.append(r)
    summaries.append(_format_section("E02 · HAND mínimo (T15)", e02_rows))

    # E03: Agua JRC con margen (T16)
    e03_rows = []
    for margin in (0, 20, 30):
        pred = context_rule_predictor(jrc_margin_m=margin)
        r = record(
            f"E03-jrc-{margin}m",
            "Agua dinámica JRC elimina cambios fluviales omitidos por WorldCover",
            f"jrc_margin_m={margin}",
            pred,
        )
        e03_rows.append(r)
    summaries.append(_format_section("E03 · Agua superficial JRC (T16)", e03_rows))

    # E04: Cultivo Dynamic World (T17)
    e04_rows = []
    for attr_name, slug in (("dw_crops_pair", "par"), ("dw_crops_pre", "pre")):
        for thr in (0.30, 0.40, 0.50):
            pred = context_rule_predictor(dw_crops_max=thr, dw_attr=attr_name)
            r = record(
                f"E04-dw-{slug}-{thr:.1f}",
                "Probabilidad de cultivo Dynamic World elimina lotes agrícolas clasificados como árboles",
                f"{attr_name} <= {thr:.2f}",
                pred,
            )
            e04_rows.append(r)
    summaries.append(_format_section("E04 · Cultivos con Dynamic World (T17)", e04_rows))

    # E05: Pendiente del entorno P90 y Máx frente al píxel (T14)
    e05_rows = []
    for attr in ("slope", "slope_p90_30m", "slope_max_30m"):
        for deg in (12, 15, 17, 20):
            pred = context_rule_predictor(slope_min_deg=float(deg), slope_attr=attr)
            r = record(
                f"E05-{attr}-{deg}",
                "Pendiente P90/máx en 30 m recupera deslizamientos al pie de ladera",
                f"{attr} > {deg}°",
                pred,
            )
            e05_rows.append(r)
    summaries.append(_format_section("E05 · Pendiente P90 / máx vs píxel (T14)", e05_rows))

    # E06: Quemas: MODIS, dNBR, dNBR + elevación, elevación sola (T7, T19, T21)
    e06_rows = []
    e06_configs = [
        ("E06-modis", "exclude_burned=True (MODIS)", dict(exclude_burned=True)),
        ("E06-dnbr-0.10", "dNBR > 0.10 excluido", dict(dnbr_burn_min=0.10)),
        ("E06-dnbr-0.15", "dNBR > 0.15 excluido", dict(dnbr_burn_min=0.15)),
        ("E06-dnbr-0.27", "dNBR > 0.27 excluido", dict(dnbr_burn_min=0.27)),
        ("E06-dnbr-0.15-elev2600", "dNBR > 0.15 y elev >= 2600 m", dict(dnbr_burn_min=0.15, dnbr_elev_min=2600.0)),
        ("E06-dnbr-0.27-elev2600", "dNBR > 0.27 y elev >= 2600 m", dict(dnbr_burn_min=0.27, dnbr_elev_min=2600.0)),
        ("E06-dnbr-0.15-elev2800", "dNBR > 0.15 y elev >= 2800 m", dict(dnbr_burn_min=0.15, dnbr_elev_min=2800.0)),
        ("E06-modis-dnbr0.15-e2600", "MODIS + dNBR > 0.15 & elev >= 2600", dict(exclude_burned=True, dnbr_burn_min=0.15, dnbr_elev_min=2600.0)),
        ("E06-elev2600", "elevacion < 2600 m", dict(elev_max=2600.0)),
        ("E06-elev2800", "elevacion < 2800 m", dict(elev_max=2800.0)),
    ]
    for eid, desc, kw in e06_configs:
        r = record(
            eid,
            "dNBR y elevación filtran quemas de páramo que MODIS (500 m) omite",
            desc,
            context_rule_predictor(**kw),
        )
        e06_rows.append(r)
    summaries.append(_format_section("E06 · Quemas (MODIS, dNBR, elevación) (T7, T19, T21)", e06_rows))

    # E07: Caída mínima de ΔNDVI y k (T10)
    e07_rows = []
    for k in (4.5, 5.0, 5.5, 6.0, 6.5, 7.0):
        pred = context_rule_predictor(adaptive_k=k, adaptive_min_drop=-0.15, slope_sigmas=sigmas)
        e07_rows.append(
            record(
                f"E07-k-{k:.1f}",
                "Ajustar k reduce caídas leves ruidosas",
                f"adaptive_k={k:.1f}, min_drop=-0.15",
                pred,
            )
        )
    for drop in (-0.15, -0.175, -0.20, -0.225, -0.25, -0.30, -0.35):
        pred = context_rule_predictor(adaptive_k=5.5, adaptive_min_drop=drop, slope_sigmas=sigmas)
        e07_rows.append(
            record(
                f"E07-drop-{drop:.3f}",
                "Endurecer piso mínimo de caída ΔNDVI sube precisión",
                f"adaptive_k=5.5, min_drop={drop:.3f}",
                pred,
            )
        )
    summaries.append(_format_section("E07 · Umbral adaptativo k y piso mínimo (T10)", e07_rows))

    # E08: rdNDVI, dMSAVI, dNDMI frente a dNDVI (T5, T6) + dBSI (T8) + Recurrencia (T18)
    e08_rows = []
    for idx_name, thresh_list in (
        ("rdNDVI", (-0.08, -0.10, -0.12, -0.15, -0.18, -0.20, -0.25)),
        ("dMSAVI", (-0.10, -0.15, -0.20, -0.25)),
        ("dNDMI", (-0.10, -0.15, -0.20, -0.25)),
        ("dNDVI", (-0.15, -0.20, -0.25, -0.30)),
    ):
        for thr in thresh_list:
            pred = context_rule_predictor(index=idx_name, index_max=thr, require_pred_a=True)
            e08_rows.append(
                record(
                    f"E08-{idx_name}-{thr:.2f}",
                    "Comparar índices alternativos (rdNDVI, MSAVI, NDMI) frente a ΔNDVI",
                    f"{idx_name} < {thr:.2f} (sobre A + contexto B)",
                    pred,
                )
            )
    for rec_lim in (2, 3):
        e08_rows.append(
            record(
                f"E08-recB-lt{rec_lim}",
                "Excluir recurrencia repetida filtra cultivos rotativos",
                f"recurrence_b < {rec_lim}",
                context_rule_predictor(max_recurrence=rec_lim, recurrence_attr="recurrence_b"),
            )
        )
    for bsi_thr in (0.05, 0.10, 0.15, 0.20):
        # Probar dBSI como filtro adicional de suelo expuesto
        def _bsi_pred(s, t=bsi_thr):
            return predict_b(s) and (s.attrs.get("dBSI") or 0.0) > t

        e08_rows.append(
            record(
                f"E08-dBSI-gt{bsi_thr:.2f}",
                "Evaluar poder discriminante de dBSI como filtro",
                f"B + dBSI > {bsi_thr:.2f}",
                _bsi_pred,
            )
        )
    summaries.append(_format_section("E08 · Índices alternativos, recurrencia y dBSI (T5, T6, T8, T18)", e08_rows))

    # E09: Rejilla pequeña combinando los factores prometedores de E01–E08 en calibración
    grid_candidates = []
    for (
        slope_cfg,
        ndvi_pre,
        hand_min,
        jrc_m,
        dw_max,
        burn_cfg,
        min_drop,
    ) in itertools.product(
        [("slope", 15.0), ("slope_p90_30m", 15.0), ("slope_p90_30m", 17.0)],
        [0.40, 0.55, 0.60],
        [None, 5.0, 10.0],
        [None, 20],
        [None, 0.30, 0.40],
        [
            ("none", dict(exclude_burned=False, dnbr_burn_min=None, dnbr_elev_min=None)),
            ("modis", dict(exclude_burned=True, dnbr_burn_min=None, dnbr_elev_min=None)),
            ("modis+dnbr0.15_e2600", dict(exclude_burned=True, dnbr_burn_min=0.15, dnbr_elev_min=2600.0)),
            ("modis+dnbr0.27_e2600", dict(exclude_burned=True, dnbr_burn_min=0.27, dnbr_elev_min=2600.0)),
        ],
        [-0.15, -0.18, -0.20],
    ):
        slope_attr, slope_deg = slope_cfg
        burn_label, burn_kw = burn_cfg
        pred = context_rule_predictor(
            slope_attr=slope_attr,
            slope_min_deg=slope_deg,
            ndvi_pre_min=ndvi_pre,
            hand_min_m=hand_min,
            jrc_margin_m=jrc_m,
            dw_crops_max=dw_max,
            adaptive_k=5.5,
            adaptive_min_drop=min_drop,
            slope_sigmas=sigmas,
            **burn_kw,
        )
        p, r, f1, f2, tp, fp = _metrics_tuple(samples, areas, pred)
        grid_candidates.append(
            {
                "slope_attr": slope_attr,
                "slope_deg": slope_deg,
                "ndvi_pre": ndvi_pre,
                "hand_min": hand_min,
                "jrc_m": jrc_m,
                "dw_max": dw_max,
                "burn_label": burn_label,
                "burn_kw": burn_kw,
                "min_drop": min_drop,
                "P": p,
                "R": r,
                "F1": f1,
                "F2": f2,
                "TP": tp,
                "FP": fp,
                "pred": pred,
            }
        )

    # Criterio Fase 1: P >= 0.30 conservando >= 75 % de los deslizamientos detectables de calibración (TP >= 6 de 7 en A; idealmente 7 de 9 totales)
    feasible_total75 = [c for c in grid_candidates if c["P"] >= 0.30 and c["TP"] >= 7]
    feasible_cand75 = [c for c in grid_candidates if c["P"] >= 0.30 and c["TP"] >= 6]
    pool_best = feasible_total75 or feasible_cand75 or [c for c in grid_candidates if c["TP"] >= 6]
    pool_best.sort(key=lambda c: (c["TP"] >= 7, c["F1"], c["P"], -c["FP"]), reverse=True)

    # Registrar las top 5 combinaciones y la mejor que retiene TP >= 7 si es distinta
    top_combos: list[dict[str, Any]] = []
    seen_sigs = set()
    for c in pool_best:
        sig = (c["TP"], c["FP"], round(c["P"], 4))
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)
        top_combos.append(c)
        if len(top_combos) >= 5:
            break

    # También asegurar que incluimos la mejor con P máxima conservando TP >= 6
    by_f1_all = sorted(feasible_cand75, key=lambda c: (c["F1"], c["P"]), reverse=True)
    if by_f1_all and by_f1_all[0] not in top_combos:
        top_combos.append(by_f1_all[0])

    e09_rows = []
    for idx, c in enumerate(top_combos, start=1):
        desc = (
            f"{c['slope_attr']}>{c['slope_deg']}°, NDVIpre>{c['ndvi_pre']}, "
            f"HAND>={c['hand_min'] or 0}, JRC={c['jrc_m']}, DW<={c['dw_max']}, "
            f"quema={c['burn_label']}, drop<={c['min_drop']}"
        )
        decision = "adoptar_fase1" if idx == 1 else "alternativa"
        r = record(
            f"E09-combo-{idx:02d}",
            "Combinar mejores filtros de contexto (E01–E07) logra P>=0.30 conservando >=75% de positivos",
            desc,
            c["pred"],
            decision=decision,
            note=f"Evaluadas {len(grid_candidates)} combinaciones; TP={c['TP']}/9 (en A: {c['TP']}/7)",
            n_boot=1000,
        )
        e09_rows.append(r)

    summaries.append(_format_section("E09 · Mejores combinaciones en rejilla (calibración)", e09_rows))

    best = top_combos[0]
    best_cfg = {
        "slope_attr": best["slope_attr"],
        "slope_min_deg": best["slope_deg"],
        "ndvi_pre_min": best["ndvi_pre"],
        "hand_min_m": best["hand_min"],
        "jrc_margin_m": best["jrc_m"],
        "dw_crops_max": best["dw_max"],
        "burn_label": best["burn_label"],
        **best["burn_kw"],
        "adaptive_k": 5.5,
        "adaptive_min_drop": best["min_drop"],
        "cal_P": best["P"],
        "cal_R": best["R"],
        "cal_F1": best["F1"],
        "cal_TP": best["TP"],
        "cal_FP": best["FP"],
    }
    best_path = PROJECT_ROOT / "resultados" / "experimentos" / "fase1_mejor.json"
    best_path.write_text(json.dumps(best_cfg, indent=2, ensure_ascii=False), encoding="utf-8")

    # Desagregación del mejor de Fase 1 en calibración
    disagg = disaggregate_metrics(samples, best["pred"], CALIBRATION)
    dis_lines = ["\n## Desagregación de la mejor regla Fase 1 (partición calibración)\n"]
    for group_name, items in disagg.items():
        dis_lines.append(f"### Por {group_name}\n")
        if items:
            headers = list(items[0].keys())
            dis_lines.append("| " + " | ".join(headers) + " |")
            dis_lines.append("|" + "|".join("---" for _ in headers) + "|")
            for it in items:
                dis_lines.append("| " + " | ".join(str(it[h]) for h in headers) + " |")
        dis_lines.append("")

    reg_path = PROJECT_ROOT / "resultados" / "experimentos" / "registro.csv"
    upsert_registry_rows(reg_path, rows)

    md_path = PROJECT_ROOT / "resultados" / "experimentos" / "resumen_fase1.md"
    md_text = (
        "# Resumen de Fase 1 — Filtros de contexto fuera de línea (calibración)\n\n"
        f"Total de corridas registradas en Fase 1: **{len(rows)}** (partición `calibracion`, "
        f"n=80 etiquetados, 9 deslizamientos totales / 7 dentro de A).\n\n"
        f"**Mejor combinación (`E09-combo-01`):** `{best_cfg['slope_attr']} > {best_cfg['slope_min_deg']}°`, "
        f"`NDVI_pre > {best_cfg['ndvi_pre_min']}`, `HAND >= {best_cfg['hand_min_m'] or 0} m`, "
        f"`JRC margin = {best_cfg['jrc_margin_m']}`, `DW crops <= {best_cfg['dw_crops_max']}`, "
        f"`quema = {best_cfg['burn_label']}`, `min_drop = {best_cfg['adaptive_min_drop']}` → "
        f"**P = {best['P']:.3f}**, **TP = {best['TP']}/9** ({best['TP']}/7 de A), **FP = {best['FP']}**.\n\n"
        + "\n".join(summaries)
        + "\n".join(dis_lines)
    )
    md_path.write_text(md_text, encoding="utf-8")
    print(f"Fase 1 lista: {len(rows)} experimentos en {reg_path}. Resumen en {md_path}")


def _format_section(title: str, section_rows: list[dict[str, Any]]) -> str:
    cols = ["id", "cambio", "TP", "FP", "FN", "P", "R", "F1", "F2", "dF1_vs_v1", "causas_eliminadas", "aciertos_perdidos"]
    lines = [
        f"## {title}\n",
        "| " + " | ".join(cols) + " |",
        "|" + "|".join("---" for _ in cols) + "|",
    ]
    for r in section_rows:
        lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    main()
