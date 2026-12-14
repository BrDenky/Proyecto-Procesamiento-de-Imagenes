"""Modelo aprendido de probabilidad por candidato con validación cruzada espacial (T29)."""

from __future__ import annotations

import json
import math
import pickle
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.base import clone
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold, StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.iige import IigeSusceptibility
from deslizamientos.domain.indices import rdndvi
from deslizamientos.domain.shapes import polygon_shape_metrics
from deslizamientos.domain.validation import (
    ValidationSample,
    average_precision,
    pr_curve,
    precision_at_k,
)

DEFAULT_MODEL_PATH = PROJECT_ROOT / "resultados" / "modelo_probabilidad.pkl"
DEFAULT_META_PATH = PROJECT_ROOT / "resultados" / "modelo_probabilidad.json"

MODEL_FEATURES: tuple[str, ...] = (
    "dNDVI",
    "rdNDVI",
    "dMSAVI",
    "dNDMI",
    "dBSI",
    "dNBR",
    "NDVI_pre",
    "slope",
    "slope_p90_30m",
    "elevation",
    "hand",
    "curvature",
    "tpi",
    "dw_crops_pair",
    "jrc_occ",
    "burned",
    "forest_loss",
    "recurrence_a",
    "iige_class",
    "recovery",
    "elongation",
    "compactness",
    "rectangularity",
    "slope_alignment_deg",
)

# Variables experimentales de lluvia (Fase P8): no alteran MODEL_FEATURES ni modelo_probabilidad.pkl.
RAIN_FEATURES: tuple[str, ...] = (
    "rain5_max_pair",
    "rain5_pct_max_pair",
    "rain_days_p95_pair",
)


def extract_feature_vector(
    attrs: Mapping[str, Any], features: Sequence[str] = MODEL_FEATURES
) -> list[float]:
    """Extrae el vector numérico ordenado de ``features`` (``nan`` si falta un atributo)."""
    vec: list[float] = []
    for name in features:
        val = attrs.get(name)
        if val is None and name == "rdNDVI":
            pre = attrs.get("NDVI_pre")
            dndvi = attrs.get("dNDVI")
            if pre is not None and dndvi is not None:
                val = rdndvi(float(pre), float(pre) + float(dndvi))
        if val is None:
            vec.append(float("nan"))
        else:
            fval = float(val)
            vec.append(float("nan") if math.isnan(fval) or math.isinf(fval) else fval)
    return vec


def build_training_matrix(
    samples: Sequence[ValidationSample],
    shape_attrs_by_id: Mapping[str, Mapping[str, Any]] | None = None,
    features: Sequence[str] = MODEL_FEATURES,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str]]:
    """Convierte muestras etiquetadas (sin inciertos) en ``(X, y, groups, ids)``."""
    rows: list[list[float]] = []
    labels: list[int] = []
    groups: list[str] = []
    ids: list[str] = []
    shape_map = shape_attrs_by_id or {}

    for s in samples:
        if s.truth is None:
            continue
        merged = {**s.attrs, **shape_map.get(s.id, {})}
        rows.append(extract_feature_vector(merged, features))
        labels.append(1 if s.truth else 0)
        groups.append(s.block or s.id)
        ids.append(s.id)

    X = np.asarray(rows, dtype=float) if rows else np.empty((0, len(features)), dtype=float)
    y = np.asarray(labels, dtype=int)
    g = np.asarray(groups, dtype=str)
    return X, y, g, ids


def _make_splitter(y: np.ndarray, groups: np.ndarray, n_splits: int = 5):
    unique_groups = len(set(groups))
    pos_groups = len(set(groups[y == 1])) if np.any(y == 1) else 0
    k = min(n_splits, unique_groups)
    if k < 2:
        raise ValueError("Se requieren al menos 2 bloques espaciales para validación cruzada.")
    if pos_groups >= 2:
        return StratifiedGroupKFold(n_splits=min(k, pos_groups))
    return GroupKFold(n_splits=k)


def spatial_oof_probabilities(
    estimator,
    X: np.ndarray,
    y: np.ndarray,
    groups: np.ndarray,
    *,
    n_splits: int = 5,
    extra_X: np.ndarray | None = None,
    extra_y: np.ndarray | None = None,
    extra_weight: float = 0.5,
) -> np.ndarray:
    """Probabilidades out-of-fold mediante validación cruzada espacial por bloques.

    Si se pasan positivos auxiliares (p. ej. eventos SNGR), solo entran en el ajuste de cada
    fold de entrenamiento con peso ``extra_weight``, nunca en la evaluación.
    """
    splitter = _make_splitter(y, groups, n_splits=n_splits)
    oof = np.zeros(len(y), dtype=float)

    for train_idx, val_idx in splitter.split(X, y, groups):
        X_tr, y_tr = X[train_idx], y[train_idx]
        w_tr = np.ones(len(y_tr), dtype=float)
        if extra_X is not None and extra_y is not None and len(extra_X) > 0:
            X_tr = np.vstack([X_tr, extra_X])
            y_tr = np.concatenate([y_tr, extra_y])
            w_tr = np.concatenate([w_tr, np.full(len(extra_y), extra_weight, dtype=float)])

        model = clone(estimator)
        # Intentar pasar sample_weight al último paso del Pipeline
        step_name = model.steps[-1][0] if hasattr(model, "steps") else None
        fit_kwargs = {}
        if step_name is not None:
            fit_kwargs[f"{step_name}__sample_weight"] = w_tr
        try:
            model.fit(X_tr, y_tr, **fit_kwargs)
        except TypeError:
            model.fit(X_tr, y_tr)
        oof[val_idx] = model.predict_proba(X[val_idx])[:, 1]

    return oof


def candidate_estimators() -> dict[str, Any]:
    """Modelos simples y regularizados adecuados para muestras pequeñas (revision.md §4.7)."""
    models: dict[str, Any] = {}
    for c_val in (0.05, 0.1, 0.3, 1.0):
        models[f"logreg_C{c_val}"] = Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
                ("scaler", StandardScaler()),
                (
                    "clf",
                    LogisticRegression(
                        C=c_val, class_weight="balanced", max_iter=1000, random_state=42
                    ),
                ),
            ]
        )
    for depth in (2, 3):
        models[f"rf_depth{depth}"] = Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
                (
                    "clf",
                    RandomForestClassifier(
                        n_estimators=200,
                        max_depth=depth,
                        min_samples_leaf=3,
                        class_weight="balanced",
                        random_state=42,
                    ),
                ),
            ]
        )
    models["hgb_depth2"] = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
            (
                "clf",
                HistGradientBoostingClassifier(
                    max_depth=2,
                    max_iter=50,
                    learning_rate=0.05,
                    min_samples_leaf=4,
                    class_weight="balanced",
                    random_state=42,
                ),
            ),
        ]
    )
    return models


def optimal_threshold_oof(
    y_true: Sequence[bool], y_score: Sequence[float], beta: float = 1.0
) -> tuple[float, float]:
    """Umbral que maximiza F_beta sobre probabilidades OOF."""
    curve = pr_curve(y_true, y_score)
    if not curve:
        return 0.5, 0.0
    b2 = beta**2
    best_thr, best_f = 0.5, -1.0
    for pt in curve:
        p, r = pt["precision"], pt["recall"]
        denom = b2 * p + r
        f = 0.0 if denom == 0 else (1 + b2) * p * r / denom
        if f > best_f:
            best_f = f
            best_thr = float(pt["threshold"])
    return best_thr, best_f


def evaluate_ranking(y_true: Sequence[bool], y_score: Sequence[float]) -> dict[str, Any]:
    y_bool = [bool(v) for v in y_true]
    scores = [float(s) for s in y_score]
    ap = average_precision(y_bool, scores)
    p_at_k = {k: precision_at_k(y_bool, scores, k) for k in (5, 10, 15, 20, 30)}
    thr_f1, best_f1 = optimal_threshold_oof(y_bool, scores, beta=1.0)
    thr_f2, best_f2 = optimal_threshold_oof(y_bool, scores, beta=2.0)
    return {
        "ap": ap,
        "precision_at_k": p_at_k,
        "threshold_f1": thr_f1,
        "f1_oof": best_f1,
        "threshold_f2": thr_f2,
        "f2_oof": best_f2,
    }


def permutation_importance_spatial(
    estimator,
    X: np.ndarray,
    y: np.ndarray,
    groups: np.ndarray,
    feature_names: Sequence[str] = MODEL_FEATURES,
    *,
    n_splits: int = 5,
    n_repeats: int = 10,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Importancia por permutación en validación cruzada espacial (caída de AP)."""
    rng = np.random.default_rng(seed)
    splitter = _make_splitter(y, groups, n_splits=n_splits)
    folds = list(splitter.split(X, y, groups))
    fitted = []
    base_oof = np.zeros(len(y), dtype=float)
    for tr, va in folds:
        m = clone(estimator)
        m.fit(X[tr], y[tr])
        fitted.append((m, va))
        base_oof[va] = m.predict_proba(X[va])[:, 1]

    y_bool = [bool(v) for v in y]
    base_ap = average_precision(y_bool, base_oof.tolist()) or 0.0

    rows = []
    for col_idx, name in enumerate(feature_names):
        drops = []
        for _ in range(n_repeats):
            perm_oof = np.zeros(len(y), dtype=float)
            for m, va in fitted:
                X_va = X[va].copy()
                X_va[:, col_idx] = rng.permutation(X_va[:, col_idx])
                perm_oof[va] = m.predict_proba(X_va)[:, 1]
            perm_ap = average_precision(y_bool, perm_oof.tolist()) or 0.0
            drops.append(base_ap - perm_ap)
        rows.append(
            {
                "variable": name,
                "ap_base": round(base_ap, 4),
                "caida_ap_media": round(float(np.mean(drops)), 4),
                "caida_ap_std": round(float(np.std(drops)), 4),
            }
        )
    rows.sort(key=lambda r: r["caida_ap_media"], reverse=True)
    return rows


def save_probability_model(
    bundle: Mapping[str, Any],
    pkl_path: Path = DEFAULT_MODEL_PATH,
    meta_path: Path = DEFAULT_META_PATH,
) -> Path:
    pkl_path.parent.mkdir(parents=True, exist_ok=True)
    with pkl_path.open("wb") as fh:
        pickle.dump(dict(bundle), fh, protocol=pickle.HIGHEST_PROTOCOL)
    meta = {k: v for k, v in bundle.items() if k != "model"}
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return pkl_path


_MODEL_CACHE: dict[Path, tuple[float, dict[str, Any]]] = {}


def load_probability_model(pkl_path: Path = DEFAULT_MODEL_PATH) -> dict[str, Any] | None:
    if not pkl_path.exists():
        return None
    resolved = pkl_path.resolve()
    mtime = resolved.stat().st_mtime
    cached = _MODEL_CACHE.get(resolved)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    with resolved.open("rb") as fh:
        bundle = pickle.load(fh)
    _MODEL_CACHE[resolved] = (mtime, bundle)
    return bundle


def score_polygon_features(
    features: Sequence[dict[str, Any]],
    model_bundle: Mapping[str, Any] | None = None,
    iige: IigeSusceptibility | None = None,
) -> list[dict[str, Any]]:
    """Agrega atributos de forma, clase IIGE y probabilidad ML a cada polígono GeoJSON."""
    if model_bundle is None:
        model_bundle = load_probability_model()
    if iige is None:
        try:
            iige = IigeSusceptibility.load()
        except FileNotFoundError:
            iige = None

    feat_names = (
        tuple(model_bundle["features"])
        if model_bundle and "features" in model_bundle
        else MODEL_FEATURES
    )
    vectors: list[list[float]] = []
    scored: list[dict[str, Any]] = []

    for feat in features:
        props = dict(feat.get("properties") or {})
        shape_m = polygon_shape_metrics(
            feat.get("geometry") or {}, aspect_deg=props.get("aspect")
        )
        for key in ("elongation", "compactness", "rectangularity", "slope_alignment_deg"):
            if props.get(key) is None and shape_m.get(key) is not None:
                props[key] = round(float(shape_m[key]), 3)
        if props.get("iige_class") is None and iige is not None:
            lat, lon = props.get("lat"), props.get("lon")
            if lat is not None and lon is not None:
                cls_id = iige.class_at(float(lat), float(lon))
                if cls_id is not None:
                    props["iige_class"] = cls_id

        new_feat = {**feat, "properties": props}
        scored.append(new_feat)
        if model_bundle is not None:
            vectors.append(extract_feature_vector(props, feat_names))

    if model_bundle is not None and vectors:
        X = np.asarray(vectors, dtype=float)
        probs = model_bundle["model"].predict_proba(X)[:, 1]
        for feat, prob in zip(scored, probs, strict=True):
            feat["properties"]["prob_deslizamiento"] = round(float(prob), 4)

    return scored
