"""Pruebas de la selección final de zonificación (Z7): candidatas, bootstrap, desempate, resúmenes."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from deslizamientos.domain import zoning_select as zsel
from deslizamientos.domain.zoning import NoiseHistograms, default_protocol, score_and_rank


def _row(run_id: str, method: str, rmse: float, **kw: float) -> dict:
    base = {
        "run_id": run_id,
        "method": method,
        "features": "F1",
        "k_eff": 4,
        "min_zone_km2": 150.0,
        "frac_reassigned": 0.0,
        "stability_ari": 0.9,
        "estabilidad_media": 0.9,
        "rmse_log_sigma_val": rmse,
        "rmse_log_sigma_r1_val": 0.40,
        "cv_excedencia_val": 0.30,
        "r2": 0.6,
        "polsby_popper": 0.5,
        "ari_vs_r0": 0.3,
    }
    base.update(kw)
    return base


def _metrics() -> pd.DataFrame:
    return pd.DataFrame(
        [
            _row("r1", "R1", 0.40, k_eff=1),
            _row("r0", "R0", 0.35, r2=0.5),
            _row("m1a", "M1", 0.30),
            _row("m3a", "M3", 0.31),
            _row("m5a", "M5", 0.29, stability_ari=0.5),  # inestable: se descarta
            _row("m2a", "M2", 0.45),  # no mejora R1
        ]
    )


def test_rank_scores_lower_is_better():
    w = {
        k: 1.0
        for k in ("c4_transferencia", "c4_uniformidad", "c3_estabilidad", "c1_r2", "c2_compacidad")
    }
    sc = zsel.rank_scores([0.1, 0.2], [0.1, 0.2], [0.9, 0.8], [0.7, 0.6], [0.5, 0.4], w)
    assert sc[0] < sc[1]
    assert sc[0] == pytest.approx(1.0)


def test_rank_scores_unscored_c5_is_worst():
    w = {
        k: 1.0
        for k in ("c4_transferencia", "c4_uniformidad", "c3_estabilidad", "c1_r2", "c2_compacidad")
    }
    w["c5_interpretabilidad"] = 1.0
    sc = zsel.rank_scores(
        [0.1, 0.1], [0.1, 0.1], [0.9, 0.9], [0.7, 0.7], [0.5, 0.5], w, [np.nan, 2.0]
    )
    assert sc[1] < sc[0]


def test_candidate_set_includes_r0_if_passes():
    proto = default_protocol()
    ranked = score_and_rank(_metrics(), proto)
    cands = zsel.candidate_set(ranked, top_n=1)
    assert "R0" in set(cands["method"])
    assert len(cands) == 2
    assert not cands["method"].isin(["R1", "M5", "M2"]).any()


def test_choose_winner_prefers_simpler_within_one_sd():
    cands = pd.DataFrame(
        [
            {"run_id": "m5", "method": "M5", "rmse_log_sigma_val": 0.29},
            {"run_id": "m3", "method": "M3", "rmse_log_sigma_val": 0.30},
            {"run_id": "r0", "method": "R0", "rmse_log_sigma_val": 0.35},
        ]
    )
    obs = np.array([1.0, 1.2, 3.0])
    win, tie, tied = zsel.choose_winner(cands, obs, np.array([0.5, 0.5, 0.5]))
    assert win == "m3" and tie and set(tied) == {"m5", "m3"}
    win, tie, tied = zsel.choose_winner(cands, obs, np.array([0.1, 0.1, 0.1]))
    assert win == "m5" and not tie and tied == ["m5"]
    win, _, _ = zsel.choose_winner(cands, obs, np.array([5.0, 5.0, 5.0]))
    assert win == "r0"


def _toy_hist(n_cells: int = 40, seed: int = 0) -> tuple[NoiseHistograms, np.ndarray]:
    rng = np.random.default_rng(seed)
    proto = default_protocol()
    pairs = tuple(proto["pares"]["entrenamiento"] + proto["pares"]["validacion"])
    edges = np.linspace(-1, 1, 201)
    zones = np.repeat([1, 2], n_cells // 2)
    counts = np.zeros((len(pairs), n_cells, 2, len(edges) - 1))
    for p in range(len(pairs)):
        for c in range(n_cells):
            sd = 0.03 if zones[c] == 1 else 0.10
            for s in range(2):
                counts[p, c, s] = np.histogram(rng.normal(0, sd, 600), bins=edges)[0]
    hist = NoiseHistograms(
        pairs=pairs,
        cell_ids=tuple(f"c{i}" for i in range(n_cells)),
        slope_classes=(0, 1),
        edges=edges,
        counts=counts,
    )
    return hist, zones


def test_bootstrap_ranking_deterministic_and_prefers_true_zones():
    hist, zones = _toy_hist()
    proto = default_protocol()
    proto["ruido_y_coherencia"]["sigma_min_pixeles"] = 50
    cands = pd.DataFrame(
        [
            _row("verdad", "M1", 0.2),
            _row("azar", "M3", 0.2),
        ]
    )
    rng = np.random.default_rng(1)
    labels = {"verdad": zones, "azar": rng.permutation(zones)}
    b1 = zsel.bootstrap_ranking(cands, labels, hist, proto, n_boot=15, seed=7)
    b2 = zsel.bootstrap_ranking(cands, labels, hist, proto, n_boot=15, seed=7)
    np.testing.assert_allclose(b1.scores, b2.scores)
    assert b1.wins.sum() == 15
    assert b1.win_pct[0] > b1.win_pct[1]


def test_summarize_by_method_counts_reasons():
    ranked = score_and_rank(_metrics(), default_protocol())
    summ = zsel.summarize_by_method(ranked).set_index("metodo")
    assert summ.loc["M5", "pasan_filtros"] == 0
    assert "estabilidad<0.70" in summ.loc["M5", "descartes"]
    assert "no_mejora_R1" in summ.loc["M2", "descartes"]
    assert summ.loc["M1", "mejora_vs_r1_pct"] == pytest.approx(25.0)
    assert summ.index[0] == "R1"


def test_interpretability_sheets_hide_c4():
    ranked = score_and_rank(_metrics(), default_protocol())
    df_vars = pd.DataFrame(
        {
            "cell_id": ["a", "b", "c"],
            "area_km2_aoi": [1.0, 1.0, 0.5],
            "elev_med": [1000.0, 2000.0, 3000.0],
            "pend_media": [10.0, 20.0, 30.0],
        }
    )
    sheets = zsel.interpretability_sheets(ranked, {"m1a": {"a": 1, "b": 1, "c": 2}}, df_vars)
    assert set(sheets["zona"]) == {1, 2}
    assert sheets.loc[sheets["zona"] == 1, "elev_med"].iloc[0] == pytest.approx(1500.0)
    assert not set(zsel.HIDDEN_FOR_C5) & set(sheets.columns)


def test_c5_codes_resolve_to_run_ids(tmp_path):
    import json

    from deslizamientos.zoning_c5 import _normalize, resolve_codes
    from deslizamientos.zoning_cli import _load_interpretability

    (tmp_path / "fichas_interpretabilidad_claves.json").write_text(
        json.dumps({"ZA": "M2_x", "ZB": "R0_y"}), encoding="utf-8"
    )
    assert resolve_codes({"ZA": 3}, tmp_path / "fichas_interpretabilidad_claves.json") == {"M2_x": 3}
    notes = tmp_path / "notas.json"
    notes.write_text(json.dumps({"ZA": [3, 2], "ZB": [None, None], "_x": "y"}), encoding="utf-8")
    assert _load_interpretability(str(notes), tmp_path) == {"M2_x": 2.5}
    notes.write_text(json.dumps({"ZA": [4, 2]}), encoding="utf-8")
    with pytest.raises(ValueError):
        _load_interpretability(str(notes), tmp_path)
    assert _normalize("Vacas Galindo (El Churo) (Cab.En San Miguel Alto") == "Vacas Galindo"
