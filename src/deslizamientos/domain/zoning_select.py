"""Selección final de la zonificación (Fase Z7, §10 de plan_zonificacion.md).

``score_and_rank`` (en ``domain/zoning.py``) aplica los filtros eliminatorios y el puntaje por
rangos sobre **todas** las combinaciones que pasan. Este módulo añade lo que faltaba para cerrar
la comparación de forma coherente:

1. **Conjunto de candidatas** (``candidate_set``): las mejores combinaciones que pasan los
   filtros. El bootstrap y el desempate se calculan sobre este mismo conjunto, de modo que el
   puntaje observado y su variación están en la **misma escala de rangos** (antes el puntaje
   venía de rangos entre todas las elegibles y la variación de rangos entre las 25 primeras).
2. **Bootstrap del ranking** (``bootstrap_ranking``): remuestreo de celdas para el criterio C4
   (transferencia y uniformidad) y conteo de victorias.
3. **Desempate** (``choose_winner``, §10.3): todas las candidatas cuyo puntaje queda a menos de
   una desviación típica bootstrap de la mejor se consideran empatadas y gana la más simple
   (orden ``R0 < M3 < M1 < M2 < M4 < M5 < M7 < M6``). Así, si R0 queda empatada, gana R0.
4. **Resumen por método** (``summarize_by_method``) y **fichas de interpretabilidad**
   (``interpretability_sheets``) para el criterio C5, que puntúan personas sin ver C4.

Todo es determinista con la semilla del protocolo y no usa etiquetas.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from deslizamientos.domain.zoning import (
    METHOD_COMPLEXITY_ORDER,
    NoiseHistograms,
    noise_utility,
)

C4_COLUMNS = ("rmse_log_sigma_val", "cv_excedencia_val")
# Columnas que NO deben verse al puntuar la interpretabilidad (§9.5: "sin ver C4").
HIDDEN_FOR_C5 = (
    "rmse_log_sigma_val",
    "rmse_log_sigma_r1_val",
    "mejora_vs_r1",
    "cv_excedencia_val",
    "frac_celdas_3x_val",
    "delta_r2",
    "puntaje",
    "rank",
    "bootstrap_win_pct",
    "bootstrap_score_sd",
)
PROFILE_VARS = (
    "elev_med",
    "pend_media",
    "lluvia_anual",
    "lluvia_estac",
    "frac_limpia",
    "ndvi_med",
    "ndvi_amp",
    "dw_trees",
    "dw_crops",
    "dw_grass",
    "dw_bare",
    "vertiente",
)


def _weights(protocol: Mapping[str, Any], with_c5: bool) -> dict[str, float]:
    w = {k: float(v) for k, v in protocol["seleccion"]["pesos"].items()}
    if not with_c5:
        w.pop("c5_interpretabilidad", None)
    return w


def has_interpretability(df: pd.DataFrame) -> bool:
    return "interpretabilidad" in df.columns and bool(df["interpretabilidad"].notna().any())


def rank_scores(
    rmse: Sequence[float],
    cv: Sequence[float],
    stab: Sequence[float],
    r2: Sequence[float],
    comp: Sequence[float],
    weights: Mapping[str, float],
    interp: Sequence[float] | None = None,
) -> np.ndarray:
    """Puntaje ponderado de rangos (1 = mejor; menor puntaje = mejor), §10.2."""

    def rk(values: Sequence[float], ascending: bool) -> np.ndarray:
        return (
            pd.Series(list(values), dtype=float).rank(method="min", ascending=ascending).to_numpy()
        )

    score = (
        weights["c4_transferencia"] * rk(rmse, True)
        + weights["c4_uniformidad"] * rk(cv, True)
        + weights["c3_estabilidad"] * rk(stab, False)
        + weights["c1_r2"] * rk(r2, False)
        + weights["c2_compacidad"] * rk(comp, False)
    )
    w_sum = sum(
        weights[k]
        for k in ("c4_transferencia", "c4_uniformidad", "c3_estabilidad", "c1_r2", "c2_compacidad")
    )
    if interp is not None and "c5_interpretabilidad" in weights:
        # NaN en interpretabilidad = peor rango (no puntuada).
        vals = pd.Series(list(interp), dtype=float).fillna(-np.inf)
        score = (
            score
            + weights["c5_interpretabilidad"] * vals.rank(method="min", ascending=False).to_numpy()
        )
        w_sum += weights["c5_interpretabilidad"]
    return np.asarray(score, dtype=float) / max(w_sum, 1e-9)


def candidate_set(ranked: pd.DataFrame, top_n: int = 25) -> pd.DataFrame:
    """Las ``top_n`` mejores combinaciones que pasan los filtros, más R0 si pasa y quedó fuera.

    R0 se incluye siempre que pase los filtros porque el desempate (§10.3) la prefiere cuando
    empata con la mejor; si no estuviera en el conjunto no podría compararse.
    """
    elig = ranked[ranked["pasa_filtros"].astype(bool)].sort_values("puntaje")
    cands = elig.head(top_n)
    r0 = elig[elig["method"].astype(str) == "R0"]
    if not r0.empty and not r0.index.isin(cands.index).all():
        cands = pd.concat([cands, r0[~r0.index.isin(cands.index)]])
    return cands.reset_index(drop=True)


def _stab_col(df: pd.DataFrame) -> str:
    return "estabilidad_media" if "estabilidad_media" in df.columns else "stability_ari"


def observed_scores(cands: pd.DataFrame, protocol: Mapping[str, Any]) -> np.ndarray:
    """Puntaje de cada candidata recalculado **dentro** del conjunto de candidatas."""
    with_c5 = has_interpretability(cands)
    return rank_scores(
        cands["rmse_log_sigma_val"],
        cands["cv_excedencia_val"],
        cands[_stab_col(cands)],
        cands["r2"],
        cands["polsby_popper"],
        _weights(protocol, with_c5),
        cands["interpretabilidad"] if with_c5 else None,
    )


@dataclass(frozen=True)
class BootstrapRanking:
    run_ids: tuple[str, ...]
    observed: np.ndarray  # puntaje observado dentro del conjunto
    scores: np.ndarray  # [n_boot, n_cand]
    wins: np.ndarray  # [n_cand]

    @property
    def win_pct(self) -> np.ndarray:
        return 100.0 * self.wins / max(len(self.scores), 1)

    @property
    def sd(self) -> np.ndarray:
        return np.std(self.scores, axis=0)


def bootstrap_ranking(
    cands: pd.DataFrame,
    labels_by_id: Mapping[str, np.ndarray],
    hist: NoiseHistograms,
    protocol: Mapping[str, Any],
    n_boot: int | None = None,
    seed: int | None = None,
    utility_fn: Callable[..., Mapping[str, float]] = noise_utility,
) -> BootstrapRanking:
    """Bootstrap de celdas del criterio C4 y del puntaje (§10.2, "incertidumbre del ranking").

    ``labels_by_id[run_id]`` debe estar en el orden de ``hist.cell_ids``. C1, C2, C3 y C5 se
    mantienen fijos (no dependen de las celdas remuestreadas del ruido).
    """
    sel = protocol["seleccion"]
    n_boot = int(n_boot if n_boot is not None else sel.get("bootstrap_ranking_n", 200))
    rng = np.random.default_rng(
        int(seed if seed is not None else protocol.get("semilla_maestra", 20261209))
    )
    rc = protocol["ruido_y_coherencia"]
    train_p = protocol["pares"]["entrenamiento"]
    val_p = protocol["pares"]["validacion"]
    with_c5 = has_interpretability(cands)
    weights = _weights(protocol, with_c5)
    rids = tuple(str(r) for r in cands["run_id"])
    stab = cands[_stab_col(cands)].to_numpy(dtype=float)
    r2 = cands["r2"].to_numpy(dtype=float)
    comp = cands["polsby_popper"].to_numpy(dtype=float)
    interp = cands["interpretabilidad"].to_numpy(dtype=float) if with_c5 else None

    n_cells = len(hist.cell_ids)
    scores = np.zeros((n_boot, len(rids)), dtype=float)
    wins = np.zeros(len(rids), dtype=int)
    for b in range(n_boot):
        idx = rng.integers(0, n_cells, size=n_cells)
        b_hist = NoiseHistograms(
            pairs=hist.pairs,
            cell_ids=tuple(f"{i}_{hist.cell_ids[int(j)]}" for i, j in enumerate(idx)),
            slope_classes=hist.slope_classes,
            edges=hist.edges,
            counts=hist.counts[:, idx, :, :],
        )
        rmse, cv = [], []
        for rid in rids:
            nu = utility_fn(
                b_hist,
                np.asarray(labels_by_id[rid])[idx],
                train_p,
                val_p,
                k=float(rc["k_adaptativo"]),
                min_drop=float(rc["adaptive_min_drop"]),
                min_pixels=int(rc["sigma_min_pixeles"]),
                min_pixels_cell=int(rc.get("min_pixels_cell", 200)),
            )
            rmse.append(nu["rmse_log_sigma_val"])
            cv.append(nu["cv_excedencia_val"])
        sc = rank_scores(rmse, cv, stab, r2, comp, weights, interp)
        scores[b] = sc
        wins[int(np.argmin(sc))] += 1
    return BootstrapRanking(
        run_ids=rids, observed=observed_scores(cands, protocol), scores=scores, wins=wins
    )


def choose_winner(
    cands: pd.DataFrame,
    observed: np.ndarray,
    sd: np.ndarray,
    simplicity_order: Sequence[str] = METHOD_COMPLEXITY_ORDER,
) -> tuple[str | None, bool, list[str]]:
    """Ganadora según §10.3. Devuelve (run_id, desempate_aplicado, run_ids empatados)."""
    if cands.empty:
        return None, False, []
    simp = {m: i for i, m in enumerate(simplicity_order)}
    obs = np.asarray(observed, dtype=float)
    best = int(np.argmin(obs))
    tol = float(np.asarray(sd, dtype=float)[best])
    tied = [i for i in range(len(obs)) if obs[i] - obs[best] < tol or i == best]
    order = sorted(
        tied,
        key=lambda i: (
            simp.get(str(cands.iloc[i]["method"]), 99),
            obs[i],
            float(cands.iloc[i]["rmse_log_sigma_val"]),
        ),
    )
    chosen = order[0]
    tied_ids = [str(cands.iloc[i]["run_id"]) for i in tied]
    return str(cands.iloc[chosen]["run_id"]), chosen != best, tied_ids


def summarize_by_method(ranked: pd.DataFrame) -> pd.DataFrame:
    """Una fila por método: cuántas combinaciones pasan, motivos de descarte y su mejor combinación."""
    rows: list[dict[str, Any]] = []
    order = {m: i for i, m in enumerate(("R1", *(m for m in METHOD_COMPLEXITY_ORDER if m != "R1")))}
    for method, grp in sorted(ranked.groupby("method"), key=lambda kv: order.get(str(kv[0]), 99)):
        passed = grp[grp["pasa_filtros"].astype(bool)]
        reasons: Counter[str] = Counter()
        for motivo in grp["motivo_descarte"].astype(str):
            if motivo in ("ok", "linea_base_R1"):
                continue
            reasons.update(motivo.split(";"))
        best = (
            passed.sort_values("puntaje").iloc[0]
            if not passed.empty
            else grp.sort_values("rmse_log_sigma_val").iloc[0]
        )
        rows.append(
            {
                "metodo": method,
                "combinaciones": len(grp),
                "pasan_filtros": len(passed),
                "descartes": "; ".join(f"{k}: {v}" for k, v in reasons.most_common()) or "—",
                "mejor_run_id": best["run_id"],
                "mejor_pasa": bool(best["pasa_filtros"]),
                "mejor_rank": best.get("rank"),
                "mejor_puntaje": best.get("puntaje"),
                "K": int(best["k_eff"]),
                "conjunto": best.get("features"),
                "rmse_log_sigma_val": best["rmse_log_sigma_val"],
                "rmse_r1": best["rmse_log_sigma_r1_val"],
                "mejora_vs_r1_pct": round(
                    100.0
                    * (float(best["rmse_log_sigma_r1_val"]) - float(best["rmse_log_sigma_val"]))
                    / float(best["rmse_log_sigma_r1_val"]),
                    2,
                ),
                "cv_excedencia_val": best["cv_excedencia_val"],
                "estabilidad": best[_stab_col(ranked)],
                "r2": best["r2"],
                "polsby_popper": best["polsby_popper"],
                "min_zona_km2": best["min_zone_km2"],
                "ari_vs_r0": best.get("ari_vs_r0"),
            }
        )
    return pd.DataFrame(rows)


def zone_profiles(labels_by_cell: Mapping[str, int], df_vars: pd.DataFrame) -> pd.DataFrame:
    """Medias de las variables originales (sin escalar) por zona, con área y nº de celdas."""
    d = df_vars.copy()
    d["cell_id"] = d["cell_id"].astype(str)
    d["zona"] = d["cell_id"].map(labels_by_cell)
    d = d.dropna(subset=["zona"])
    cols = [c for c in PROFILE_VARS if c in d.columns]
    agg = d.groupby("zona").agg(
        area_km2=("area_km2_aoi", "sum") if "area_km2_aoi" in d.columns else ("cell_id", "size"),
        n_celdas=("cell_id", "size"),
        **{c: (c, "mean") for c in cols},
    )
    agg.index = agg.index.astype(int)
    return agg.reset_index().round(3)


def interpretability_sheets(
    ranked: pd.DataFrame,
    labels_by_id: Mapping[str, Mapping[str, int]],
    df_vars: pd.DataFrame,
) -> pd.DataFrame:
    """Fichas por zona de cada candidata, **sin** métricas C4 ni puntaje (rúbrica de §9.5)."""
    rows: list[pd.DataFrame] = []
    for rid, lbl in labels_by_id.items():
        prof = zone_profiles(lbl, df_vars)
        meta = ranked.loc[ranked["run_id"] == rid].iloc[0]
        prof.insert(0, "run_id", rid)
        prof.insert(1, "metodo", meta["method"])
        prof.insert(2, "K", int(meta["k_eff"]))
        rows.append(prof)
    out = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    leaked = [c for c in HIDDEN_FOR_C5 if c in out.columns]
    if leaked:  # pragma: no cover - defensa
        raise ValueError(f"Las fichas de interpretabilidad no deben incluir C4: {leaked}")
    return out


def sheet_candidates(cands: pd.DataFrame, max_n: int = 8) -> list[str]:
    """Candidatas a puntuar en C5: la mejor de cada método entre las candidatas, más R0."""
    seen: set[str] = set()
    out: list[str] = []
    for _, row in cands.sort_values("puntaje").iterrows():
        m = str(row["method"])
        if m in seen:
            continue
        seen.add(m)
        out.append(str(row["run_id"]))
        if len(out) >= max_n:
            break
    return out
