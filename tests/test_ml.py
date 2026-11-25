"""Pruebas unitarias para el módulo de aprendizaje automático espacial (T29)."""

from __future__ import annotations

import numpy as np
import pytest

from deslizamientos.domain.ml import (
    MODEL_FEATURES,
    build_training_matrix,
    candidate_estimators,
    evaluate_ranking,
    load_probability_model,
    save_probability_model,
    score_polygon_features,
    spatial_oof_probabilities,
)
from deslizamientos.domain.validation import LANDSLIDE, NOT_LANDSLIDE, Stratum, ValidationSample


def _synthetic_samples(n_blocks: int = 6):
    rng = np.random.default_rng(7)
    samples = []
    for i in range(n_blocks * 8):
        blk = f"b_{i % n_blocks}"
        is_pos = (i % 4 == 0)
        attrs = {
            "dNDVI": float(-0.35 if is_pos else -0.10) + float(rng.normal(0, 0.03)),
            "NDVI_pre": float(0.82 if is_pos else 0.55),
            "slope": float(28.0 if is_pos else 12.0),
            "slope_p90_30m": float(32.0 if is_pos else 14.0),
            "elevation": 1750.0,
            "dNBR": float(0.08 if is_pos else 0.25),
            "dw_crops_pair": float(0.05 if is_pos else 0.45),
        }
        samples.append(
            ValidationSample(
                id=f"p{i:03d}",
                lat=0.31,
                lon=-78.60,
                stratum=Stratum.BOTH if is_pos else Stratum.A_ONLY,
                attrs=attrs,
                block=blk,
                label=LANDSLIDE if is_pos else NOT_LANDSLIDE,
            )
        )
    return samples


def test_training_matrix_spatial_oof_and_roundtrip(tmp_path):
    samples = _synthetic_samples()
    X, y, groups, ids = build_training_matrix(samples)
    assert X.shape == (len(samples), len(MODEL_FEATURES))
    assert len(ids) == len(samples)

    est = candidate_estimators()["logreg_C0.3"]
    oof = spatial_oof_probabilities(est, X, y, groups, n_splits=5)
    assert len(oof) == len(y)
    assert np.all((oof >= 0.0) & (oof <= 1.0))

    ranking = evaluate_ranking(y.tolist(), oof.tolist())
    assert ranking["ap"] > 0.8
    assert ranking["precision_at_k"][5] == pytest.approx(1.0)

    est.fit(X, y)
    pkl_path = tmp_path / "model.pkl"
    meta_path = tmp_path / "model.json"
    save_probability_model(
        {"model": est, "features": list(MODEL_FEATURES), "threshold": 0.5, "model_name": "logreg_C0.3"},
        pkl_path,
        meta_path,
    )
    loaded = load_probability_model(pkl_path)
    assert loaded is not None and meta_path.exists()

    poly = {
        "type": "Feature",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[-78.600, 0.310], [-78.599, 0.310], [-78.599, 0.312], [-78.600, 0.312], [-78.600, 0.310]]],
        },
        "properties": {"lat": 0.311, "lon": -78.5995, "dNDVI": -0.35, "slope": 28.0, "aspect": 0.0},
    }
    scored = score_polygon_features([poly], model_bundle=loaded)
    props = scored[0]["properties"]
    assert 0.0 <= props["prob_deslizamiento"] <= 1.0
    assert props["elongation"] > 1.0
    assert props["slope_alignment_deg"] is not None
