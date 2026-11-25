"""Registro estructurado de experimentos y análisis desagregado (§3 y §6 de revision.md)."""

from __future__ import annotations

import csv
import subprocess
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.iige import class_name as iige_class_name
from deslizamientos.domain.validation import (
    LANDSLIDE,
    NOT_LANDSLIDE,
    Predictor,
    Stratum,
    ValidationSample,
    bootstrap_intervals,
    evaluate,
    paired_bootstrap_diff,
    predict_b,
)

REGISTRY_COLUMNS = (
    "id",
    "fecha",
    "commit",
    "hipotesis",
    "cambio",
    "particion",
    "n",
    "positivos",
    "TP",
    "FP",
    "FN",
    "TN",
    "P",
    "R",
    "F1",
    "F2",
    "MCC",
    "IC95_P",
    "IC95_R",
    "IC95_F1",
    "dF1_vs_v1",
    "IC95_dF1",
    "causas_eliminadas",
    "aciertos_perdidos",
    "decision",
    "nota",
)


def current_git_commit(repo_root: Path = PROJECT_ROOT) -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        return res.stdout.strip() or "sin-git"
    except Exception:
        return "sin-git"


def _fmt_num(val: float | None, digits: int = 4) -> str:
    return "" if val is None else f"{val:.{digits}f}"


def _fmt_ci(ci: tuple[float, float] | None, digits: int = 3) -> str:
    return "" if ci is None else f"[{ci[0]:.{digits}f}, {ci[1]:.{digits}f}]"


def _cause_delta_summary(
    pool: Sequence[ValidationSample],
    predictor: Predictor,
    baseline: Predictor,
) -> tuple[str, str]:
    eliminated_fp: Counter[str] = Counter()
    added_fp: Counter[str] = Counter()
    lost_tp = 0
    gained_tp = 0
    for s in pool:
        if s.truth is None:
            continue
        p_new = predictor(s)
        p_base = baseline(s)
        if s.truth is False:
            if p_base and not p_new:
                eliminated_fp[s.cause or "sin causa"] += 1
            elif not p_base and p_new:
                added_fp[s.cause or "sin causa"] += 1
        elif s.truth is True:
            if p_base and not p_new:
                lost_tp += 1
            elif not p_base and p_new:
                gained_tp += 1

    elim_parts = [f"{cnt} {cause}" for cause, cnt in eliminated_fp.most_common()]
    if added_fp:
        add_parts = ", ".join(f"{cnt} {cause}" for cause, cnt in added_fp.most_common())
        elim_parts.append(f"+FP: {add_parts}")
    elim_str = "; ".join(elim_parts) if elim_parts else "0"

    lost_str = f"{lost_tp} (ganados: {gained_tp})" if gained_tp else str(lost_tp)
    return elim_str, lost_str


def evaluate_experiment(
    *,
    exp_id: str,
    hypothesis: str,
    change_desc: str,
    samples: Sequence[ValidationSample],
    predictor: Predictor,
    stratum_area_km2: Mapping[Stratum, float] | None,
    split: str | None,
    baseline_predictor: Predictor = predict_b,
    decision: str = "",
    note: str = "",
    n_boot: int = 1000,
    seed: int = 0,
    commit: str | None = None,
    exp_date: str | None = None,
) -> dict[str, Any]:
    """Evalúa un experimento y devuelve un diccionario listo para ``registro.csv``."""
    ev = evaluate(samples, predictor, stratum_area_km2, split)
    m = ev.weighted if ev.weighted is not None else ev.counts
    c = ev.counts
    ci = bootstrap_intervals(samples, predictor, stratum_area_km2, split, n_boot=n_boot, seed=seed)
    diff = paired_bootstrap_diff(
        samples,
        predictor,
        baseline_predictor,
        stratum_area_km2,
        split,
        metric="f1",
        n_boot=n_boot,
        seed=seed,
    )
    pool = [s for s in samples if (split is None or s.split == split) and s.truth is not None]
    elim_str, lost_str = _cause_delta_summary(pool, predictor, baseline_predictor)

    return {
        "id": exp_id,
        "fecha": exp_date or date.today().isoformat(),
        "commit": commit or current_git_commit(),
        "hipotesis": hypothesis,
        "cambio": change_desc,
        "particion": split or "todas",
        "n": ev.n_labeled,
        "positivos": int(c.tp + c.fn),
        "TP": int(c.tp),
        "FP": int(c.fp),
        "FN": int(c.fn),
        "TN": int(c.tn),
        "P": _fmt_num(m.precision),
        "R": _fmt_num(m.recall),
        "F1": _fmt_num(m.f1),
        "F2": _fmt_num(m.f2),
        "MCC": _fmt_num(m.mcc),
        "IC95_P": _fmt_ci(ci.get("precision")),
        "IC95_R": _fmt_ci(ci.get("recall")),
        "IC95_F1": _fmt_ci(ci.get("f1")),
        "dF1_vs_v1": _fmt_num(diff["diff"]),
        "IC95_dF1": _fmt_ci(diff["ci"]),
        "causas_eliminadas": elim_str,
        "aciertos_perdidos": lost_str,
        "decision": decision,
        "nota": note,
    }


def load_registry(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def upsert_registry_rows(path: Path, new_rows: Sequence[Mapping[str, Any]]) -> Path:
    """Inserta o actualiza filas por ``id`` preservando el orden existente."""
    existing = load_registry(path)
    by_id: dict[str, dict[str, Any]] = {row["id"]: dict(row) for row in existing if row.get("id")}
    order = [row["id"] for row in existing if row.get("id")]
    for row in new_rows:
        rid = str(row["id"])
        if rid not in by_id:
            order.append(rid)
        by_id[rid] = {col: row.get(col, "") for col in REGISTRY_COLUMNS}

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=REGISTRY_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for rid in order:
            writer.writerow(by_id[rid])
    return path


def _slope_band(slope: float | None) -> str:
    if slope is None:
        return "sin dato"
    if slope < 5:
        return "0–5°"
    if slope < 15:
        return "5–15°"
    if slope < 25:
        return "15–25°"
    if slope < 35:
        return "25–35°"
    return "≥35°"


def _elev_band(elev: float | None) -> str:
    if elev is None:
        return "sin dato"
    if elev < 1000:
        return "<1000 m"
    if elev < 2000:
        return "1000–2000 m"
    if elev < 2600:
        return "2000–2600 m"
    return "≥2600 m"


def disaggregate_metrics(
    samples: Sequence[ValidationSample],
    predictor: Predictor,
    split: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Desagrega conteos (n, pos, TP, FP, FN, TN, precisión) por estrato, pendiente, elevación, IIGE y causa."""
    pool = [s for s in samples if (split is None or s.split == split) and s.truth is not None]

    def summarize(group_name: str, group_fn) -> list[dict[str, Any]]:
        buckets: dict[str, list[ValidationSample]] = {}
        for s in pool:
            key = str(group_fn(s))
            buckets.setdefault(key, []).append(s)
        rows = []
        for key, items in buckets.items():
            tp = sum(1 for s in items if predictor(s) and s.label == LANDSLIDE)
            fp = sum(1 for s in items if predictor(s) and s.label == NOT_LANDSLIDE)
            fn = sum(1 for s in items if not predictor(s) and s.label == LANDSLIDE)
            tn = sum(1 for s in items if not predictor(s) and s.label == NOT_LANDSLIDE)
            pred_pos = tp + fp
            rows.append(
                {
                    group_name: key,
                    "n": len(items),
                    "positivos": tp + fn,
                    "TP": tp,
                    "FP": fp,
                    "FN": fn,
                    "TN": tn,
                    "precision_conteo": None if pred_pos == 0 else round(tp / pred_pos, 4),
                }
            )
        return rows

    return {
        "estrato": summarize("estrato", lambda s: s.stratum.label),
        "pendiente": summarize("pendiente", lambda s: _slope_band(s.attrs.get("slope"))),
        "elevacion": summarize("elevacion", lambda s: _elev_band(s.attrs.get("elevation"))),
        "iige": summarize("iige", lambda s: iige_class_name(int(s.attrs["iige_class"])) if s.attrs.get("iige_class") is not None else "Sin dato"),
        "causa": summarize("causa", lambda s: s.cause or "sin causa"),
    }
