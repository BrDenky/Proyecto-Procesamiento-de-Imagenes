"""Validación de las detecciones frente a una referencia independiente.

Implementa la evaluación propuesta en la revisión de literatura (secciones 6.2 y 6.4):

1. **Muestra estratificada** de puntos sobre el área con datos válidos, en tres estratos que
   anidan las dos variantes (B ⊆ A):

   - ``BOTH`` (2): detectado por A y por B;
   - ``A_ONLY`` (1): detectado por A pero eliminado por los filtros de contexto de B;
   - ``NONE`` (0): no detectado (incluye las superficies confundibles que no cambiaron).

2. **Etiquetado independiente** de cada punto por fotointerpretación de imagen de alta
   resolución (p. ej. historial de Google Earth Pro) o en campo: ``deslizamiento``,
   ``no_deslizamiento`` o ``incierto``, con la causa del cambio observado (quema, tala,
   cultivo, vía, río...), que documenta las muestras negativas de confusión.

3. **Partición espacial** calibración / prueba por bloques de ``block_km`` km, para que los
   puntos usados al ajustar umbrales no estén junto a los usados para evaluar (fuga espacial).

4. **Métricas** P, R, F1, MCC, exactitud global, omisión y comisión, tanto con conteos
   simples como con **estimadores ponderados por área de estrato** (Olofsson et al., 2014,
   *Good practices for estimating area and assessing accuracy of land change*): cada punto
   del estrato *h* representa ``área_h / n_h``. Sin la ponderación, el sobremuestreo de los
   estratos raros (los detectados) sesgaría precisión y exhaustividad.

Los cocientes con denominador cero se reportan como ``None`` ("no definido"), como pide la
revisión, en lugar de 0 o 1. El F1 se calcula como ``2·TP / (2·TP + FP + FN)``: coincide con
la media armónica de P y R cuando ambas existen, vale 0 cuando no hay aciertos pero sí errores
(p. ej., un detector que no marca nada) y solo es ``None`` si TP = FP = FN = 0. Desde el commit
5bc4712 los intervalos *bootstrap* del F1 cuentan esas réplicas sin aciertos como 0 en lugar de
descartarlas, por lo que su límite inferior puede ser menor que el publicado antes.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import random
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from enum import IntEnum
from typing import Any
from xml.sax.saxutils import escape

from deslizamientos.config import DetectionConfig
from deslizamientos.domain.indices import rdndvi

LANDSLIDE = "deslizamiento"
NOT_LANDSLIDE = "no_deslizamiento"
UNCERTAIN = "incierto"
LABELS = (LANDSLIDE, NOT_LANDSLIDE, UNCERTAIN)

SLOPE_BINS = (0, 5, 15, 25, 35, 45, 90)

# Causas del cambio observado; documentan las muestras negativas de confusión.
CAUSES = (
    "deslizamiento",
    "quema",
    "tala o desbroce",
    "cultivo o pasto",
    "vía o construcción",
    "río o erosión fluvial",
    "nube o sombra residual",
    "sin cambio visible",
    "otro",
)

BASE_ATTRIBUTES = (
    "score",
    "dNDVI",
    "dNDMI",
    "dMSAVI",
    "dBSI",
    "NDVI_pre",
    "slope",
    "elevation",
    "landcover",
    "burned",
    "forest_loss",
)
EXTRA_ATTRIBUTES = (
    "slope_p90_30m",
    "slope_max_30m",
    "hand",
    "jrc_occ",
    "jrc_water_20m",
    "jrc_water_30m",
    "dw_crops_pre",
    "dw_crops_pair",
    "dw_grass_pair",
    "dw_bare_pair",
    "dNBR",
    "rdNDVI",
    "recurrence_a",
    "recurrence_b",
    "recovery",
    "curvature",
    "tpi",
    "iige_class",
    "rain5_max_pair",
    "rain5_pct_max_pair",
    "rain_days_p95_pair",
    "rain_anom_pair",
)
ATTRIBUTES = (*BASE_ATTRIBUTES, *EXTRA_ATTRIBUTES)
CHANGE_INDICES = ("dNDVI", "rdNDVI", "dMSAVI", "dNDMI")

CALIBRATION = "calibracion"
TEST = "prueba"


class ValidationError(ValueError):
    """Datos de validación inválidos."""


class Stratum(IntEnum):
    NONE = 0
    A_ONLY = 1
    BOTH = 2

    @property
    def label(self) -> str:
        return {0: "ninguna variante", 1: "solo variante A", 2: "variantes A y B"}[self.value]

    @property
    def color(self) -> str:  # para KML / mapas
        return {0: "#2b83ba", 1: "#fdae61", 2: "#d7191c"}[self.value]


# --- Partición espacial ------------------------------------------------------------------


def spatial_block(lat: float, lon: float, block_km: float = 5.0) -> str:
    """Identificador de la celda de una grilla regular de ``block_km`` km (aprox. en grados)."""
    if block_km <= 0:
        raise ValidationError("block_km debe ser positivo.")
    step = block_km / 111.32  # km por grado cerca del ecuador
    return f"{math.floor(lat / step)}_{math.floor(lon / step)}"


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(a))


def filter_far_from(
    samples: Sequence[ValidationSample],
    excluded: Sequence[tuple[float, float]],
    min_distance_m: float,
    n_per_stratum: Mapping[Stratum, int],
    seed: int = 0,
) -> tuple[list[ValidationSample], int]:
    """Quita los puntos a menos de ``min_distance_m`` de ``excluded`` y recorta cada estrato.

    Sirve para sortear una muestra de confirmación independiente de una muestra ya etiquetada
    (sin fuga: ningún punto nuevo repite el terreno de uno usado para calibrar). El recorte se
    hace en un orden aleatorio con semilla (Earth Engine puede devolver los puntos ordenados por
    tesela), así que no introduce sesgo espacial. Devuelve los puntos conservados, en su orden
    original, y cuántos se descartaron por cercanía.
    """
    order = list(range(len(samples)))
    random.Random(seed).shuffle(order)
    keep_idx: set[int] = set()
    taken = dict.fromkeys(Stratum, 0)
    dropped = 0
    for i in order:
        s = samples[i]
        if any(_distance_m(s.lat, s.lon, la, lo) < min_distance_m for la, lo in excluded):
            dropped += 1
            continue
        if taken[s.stratum] < n_per_stratum.get(s.stratum, 0):
            keep_idx.add(i)
            taken[s.stratum] += 1
    return [s for i, s in enumerate(samples) if i in keep_idx], dropped


def assign_split(block: str, test_fraction: float = 0.5, seed: int = 42) -> str:
    """Asigna un bloque completo a calibración o prueba (determinista dado ``seed``)."""
    if not 0 < test_fraction < 1:
        raise ValidationError("test_fraction debe estar en (0, 1).")
    digest = hashlib.sha256(f"{seed}:{block}".encode()).digest()
    value = int.from_bytes(digest[:8], "big") / 2**64
    return TEST if value < test_fraction else CALIBRATION


# --- Muestras ---------------------------------------------------------------------------


def normalize_label(value: Any) -> str | None:
    """Acepta variantes habituales al etiquetar a mano (sí/no, 1/0, mayúsculas...)."""
    text = str(value or "").strip().lower().replace(" ", "_")
    if not text:
        return None
    if text in {"deslizamiento", "si", "sí", "1", "true", "verdadero", "d"}:
        return LANDSLIDE
    if text in {"no_deslizamiento", "no", "0", "false", "falso", "n", "nd"}:
        return NOT_LANDSLIDE
    if text in {"incierto", "?", "dudoso", "i", "no_se", "no_sé"}:
        return UNCERTAIN
    raise ValidationError(f"Etiqueta no reconocida: {value!r}. Use una de {LABELS}.")


@dataclass(frozen=True)
class ValidationSample:
    id: str
    lat: float
    lon: float
    stratum: Stratum
    attrs: Mapping[str, float | None] = field(default_factory=dict)
    block: str = ""
    split: str = TEST
    label: str | None = None
    cause: str = ""
    interpreter: str = ""
    notes: str = ""

    def __post_init__(self) -> None:
        if self.label is not None and self.label not in LABELS:
            raise ValidationError(f"Etiqueta inválida: {self.label!r}.")
        if self.split not in (CALIBRATION, TEST):
            raise ValidationError(f"Partición inválida: {self.split!r}.")

    @property
    def pred_a(self) -> bool:
        return self.stratum >= Stratum.A_ONLY

    @property
    def pred_b(self) -> bool:
        return self.stratum == Stratum.BOTH

    @property
    def truth(self) -> bool | None:
        """Verdad de referencia; ``None`` si no está etiquetado o es incierto."""
        if self.label == LANDSLIDE:
            return True
        if self.label == NOT_LANDSLIDE:
            return False
        return None

    def labeled(self, label: str | None, cause: str = "", interpreter: str = "", notes: str = ""):
        return replace(
            self, label=normalize_label(label), cause=cause, interpreter=interpreter, notes=notes
        )


def predict_a(sample: ValidationSample) -> bool:
    return sample.pred_a


def predict_b(sample: ValidationSample) -> bool:
    return sample.pred_b


@dataclass(frozen=True)
class SampleDesign:
    """Metadatos del diseño muestral, necesarios para los estimadores ponderados."""

    pair_label: str
    stratum_area_km2: Mapping[Stratum, float]
    n_requested: Mapping[Stratum, int]
    seed: int = 42
    block_km: float = 5.0
    test_fraction: float = 0.5
    scale_m: int = 10

    def to_json(self) -> str:
        data = asdict(self)
        data["stratum_area_km2"] = {s.name: v for s, v in self.stratum_area_km2.items()}
        data["n_requested"] = {s.name: v for s, v in self.n_requested.items()}
        return json.dumps(data, ensure_ascii=False, indent=2)

    @classmethod
    def from_json(cls, text: str) -> SampleDesign:
        data = json.loads(text)
        if "diseno" in data:  # archivo de metadatos completo (ver runlog)
            data = data["diseno"]
        data["stratum_area_km2"] = {
            Stratum[k]: float(v) for k, v in data["stratum_area_km2"].items()
        }
        data["n_requested"] = {Stratum[k]: int(v) for k, v in data["n_requested"].items()}
        return cls(**data)


# --- Métricas ---------------------------------------------------------------------------


def _ratio(num: float, den: float) -> float | None:
    return None if den == 0 else num / den


def f_beta(precision: float | None, recall: float | None, beta: float = 2.0) -> float | None:
    """Media armónica ponderada F_beta (beta=2 prioriza no perder deslizamientos)."""
    if beta <= 0:
        raise ValidationError("beta debe ser positivo.")
    if precision is None or recall is None:
        return None
    b2 = beta**2
    denom = b2 * precision + recall
    return None if denom == 0 else (1 + b2) * precision * recall / denom


@dataclass(frozen=True)
class BinaryMetrics:
    tp: float
    fp: float
    fn: float
    tn: float
    precision: float | None
    recall: float | None
    f1: float | None
    mcc: float | None
    overall_accuracy: float | None
    omission: float | None  # 1 - recall: deslizamientos no detectados
    commission: float | None  # 1 - precision: detecciones que no eran deslizamientos

    @property
    def f2(self) -> float | None:
        return f_beta(self.precision, self.recall, beta=2.0)


def binary_metrics(tp: float, fp: float, fn: float, tn: float) -> BinaryMetrics:
    """Métricas a partir de la matriz de confusión (conteos o proporciones de área)."""
    for value in (tp, fp, fn, tn):
        if value < 0:
            raise ValidationError("La matriz de confusión no admite valores negativos.")
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    f1 = _ratio(2 * tp, 2 * tp + fp + fn)
    denominator = math.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
    mcc = None if denominator == 0 else (tp * tn - fp * fn) / denominator
    return BinaryMetrics(
        tp=tp,
        fp=fp,
        fn=fn,
        tn=tn,
        precision=precision,
        recall=recall,
        f1=f1,
        mcc=mcc,
        overall_accuracy=_ratio(tp + tn, tp + fp + fn + tn),
        omission=None if recall is None else 1 - recall,
        commission=None if precision is None else 1 - precision,
    )


Predictor = Callable[[ValidationSample], bool]


@dataclass(frozen=True)
class Evaluation:
    """Resultado de evaluar un predictor con una muestra etiquetada."""

    counts: BinaryMetrics  # conteos de puntos (sin ponderar)
    weighted: BinaryMetrics | None  # proporciones de área estimadas (km²)
    n_labeled: int
    n_uncertain: int
    n_by_stratum: Mapping[Stratum, int]
    missing_strata: tuple[Stratum, ...]  # estratos con área > 0 sin puntos etiquetados

    @property
    def reliable(self) -> bool:
        return self.weighted is not None and not self.missing_strata


def evaluate(
    samples: Iterable[ValidationSample],
    predict: Predictor,
    stratum_area_km2: Mapping[Stratum, float] | None = None,
    split: str | None = None,
) -> Evaluation:
    """Evalúa ``predict`` contra las etiquetas. ``split`` limita a calibración o prueba."""
    pool = [s for s in samples if split is None or s.split == split]
    labeled = [s for s in pool if s.truth is not None]
    uncertain = sum(1 for s in pool if s.label == UNCERTAIN)
    n_by_stratum = {h: sum(1 for s in labeled if s.stratum == h) for h in Stratum}

    def cell(sample: ValidationSample) -> str:
        pred, truth = predict(sample), sample.truth
        return ("t" if pred == truth else "f") + ("p" if pred else "n")

    counts = dict.fromkeys(("tp", "fp", "fn", "tn"), 0.0)
    for sample in labeled:
        counts[cell(sample)] += 1

    weighted = None
    missing: list[Stratum] = []
    if stratum_area_km2 is not None:
        area = dict.fromkeys(("tp", "fp", "fn", "tn"), 0.0)
        for h in Stratum:
            a_h = float(stratum_area_km2.get(h, 0.0))
            if a_h <= 0:
                continue
            members = [s for s in labeled if s.stratum == h]
            if not members:
                missing.append(h)
                continue
            for sample in members:
                area[cell(sample)] += a_h / len(members)
        weighted = binary_metrics(**area) if labeled else None

    return Evaluation(
        counts=binary_metrics(**counts),
        weighted=weighted,
        n_labeled=len(labeled),
        n_uncertain=uncertain,
        n_by_stratum=n_by_stratum,
        missing_strata=tuple(missing),
    )


METRIC_NAMES = ("precision", "recall", "f1", "f2", "mcc", "overall_accuracy")


def bootstrap_intervals(
    samples: Sequence[ValidationSample],
    predict: Predictor,
    stratum_area_km2: Mapping[Stratum, float] | None = None,
    split: str | None = None,
    n_boot: int = 1000,
    level: float = 0.95,
    seed: int = 0,
) -> dict[str, tuple[float, float] | None]:
    """Intervalos de confianza por *bootstrap* estratificado (percentiles).

    Se remuestrea con reemplazo **dentro de cada estrato**, conservando su tamaño, y se
    recalculan las métricas (ponderadas si se pasan las áreas). Con objetivos raros como los
    deslizamientos los intervalos son anchos: informarlos evita leer una cifra puntual con más
    certeza de la que tiene. ``None`` si la métrica no se pudo calcular en suficientes réplicas.
    """
    import random

    rng = random.Random(seed)
    pool = [s for s in samples if (split is None or s.split == split) and s.truth is not None]
    by_stratum = {h: [s for s in pool if s.stratum == h] for h in Stratum}
    values: dict[str, list[float]] = {m: [] for m in METRIC_NAMES}
    for _ in range(n_boot):
        replica = [rng.choice(members) for members in by_stratum.values() for _ in members]
        result = evaluate(replica, predict, stratum_area_km2)
        metrics = result.weighted or result.counts
        for name in METRIC_NAMES:
            value = getattr(metrics, name)
            if value is not None:
                values[name].append(value)

    alpha = (1 - level) / 2
    intervals: dict[str, tuple[float, float] | None] = {}
    for name, vals in values.items():
        if len(vals) < n_boot * 0.5:  # métrica indefinida en la mayoría de réplicas
            intervals[name] = None
            continue
        vals.sort()
        lo = vals[int(alpha * (len(vals) - 1))]
        hi = vals[int((1 - alpha) * (len(vals) - 1))]
        intervals[name] = (lo, hi)
    return intervals


def paired_bootstrap_diff(
    samples: Sequence[ValidationSample],
    predict_new: Predictor,
    predict_base: Predictor,
    stratum_area_km2: Mapping[Stratum, float] | None = None,
    split: str | None = None,
    metric: str = "f1",
    n_boot: int = 1000,
    level: float = 0.95,
    seed: int = 0,
) -> dict[str, Any]:
    """Bootstrap estratificado pareado de la diferencia ``metric(new) - metric(base)``.

    Usa exactamente las mismas réplicas para ambos predictores; ``significant`` es True solo
    cuando el intervalo de confianza no incluye el 0.
    """
    import random

    pool = [s for s in samples if (split is None or s.split == split) and s.truth is not None]
    res_new = evaluate(pool, predict_new, stratum_area_km2)
    res_base = evaluate(pool, predict_base, stratum_area_km2)
    m_new = res_new.weighted or res_new.counts
    m_base = res_base.weighted or res_base.counts
    pt_new = getattr(m_new, metric)
    pt_base = getattr(m_base, metric)
    point_diff = None if (pt_new is None or pt_base is None) else pt_new - pt_base

    rng = random.Random(seed)
    by_stratum = {h: [s for s in pool if s.stratum == h] for h in Stratum}
    diffs: list[float] = []
    for _ in range(n_boot):
        replica = [rng.choice(members) for members in by_stratum.values() for _ in members]
        rn = evaluate(replica, predict_new, stratum_area_km2)
        rb = evaluate(replica, predict_base, stratum_area_km2)
        vn = getattr(rn.weighted or rn.counts, metric)
        vb = getattr(rb.weighted or rb.counts, metric)
        if vn is not None and vb is not None:
            diffs.append(vn - vb)

    ci: tuple[float, float] | None = None
    significant = False
    if len(diffs) >= n_boot * 0.5:
        diffs.sort()
        alpha = (1 - level) / 2
        lo = diffs[int(alpha * (len(diffs) - 1))]
        hi = diffs[int((1 - alpha) * (len(diffs) - 1))]
        ci = (lo, hi)
        significant = (lo > 0) or (hi < 0)
    return {
        "metric": metric,
        "point_new": pt_new,
        "point_base": pt_base,
        "diff": point_diff,
        "ci": ci,
        "significant": significant,
        "n_valid": len(diffs),
    }


def mcnemar_test(
    samples: Sequence[ValidationSample],
    predict_new: Predictor,
    predict_base: Predictor,
    split: str | None = None,
) -> dict[str, Any]:
    """Prueba exacta de McNemar (binomial bilateral) sobre los aciertos discordantes."""
    pool = [s for s in samples if (split is None or s.split == split) and s.truth is not None]
    b = sum(1 for s in pool if predict_new(s) == s.truth and predict_base(s) != s.truth)
    c = sum(1 for s in pool if predict_new(s) != s.truth and predict_base(s) == s.truth)
    n_disc = b + c
    if n_disc == 0:
        p_val = 1.0
    else:
        tail = sum(math.comb(n_disc, k) for k in range(0, min(b, c) + 1))
        p_val = min(1.0, (2 * tail) / (2**n_disc))
    return {
        "new_only_correct": b,
        "base_only_correct": c,
        "discordant": n_disc,
        "p_value": p_val,
    }


# --- Métricas de ranking (probabilidad) ---------------------------------------------------


def precision_at_k(y_true: Sequence[bool], y_score: Sequence[float], k: int) -> float | None:
    """Precisión entre los ``k`` elementos con mayor puntaje."""
    if len(y_true) != len(y_score):
        raise ValidationError("y_true y y_score deben tener la misma longitud.")
    if k <= 0 or not y_true:
        return None
    ranked = sorted(zip(y_score, y_true, strict=True), key=lambda t: t[0], reverse=True)
    top = ranked[: min(k, len(ranked))]
    return sum(1 for _, truth in top if truth) / len(top)


def pr_curve(y_true: Sequence[bool], y_score: Sequence[float]) -> list[dict[str, float]]:
    """Curva precisión-exhaustividad ordenada por umbral descendente."""
    if len(y_true) != len(y_score):
        raise ValidationError("y_true y y_score deben tener la misma longitud.")
    positives = sum(1 for y in y_true if y)
    if positives == 0 or not y_true:
        return []
    ranked = sorted(zip(y_score, y_true, strict=True), key=lambda t: t[0], reverse=True)
    tp = 0
    fp = 0
    curve: list[dict[str, float]] = []
    i = 0
    n = len(ranked)
    while i < n:
        thresh = float(ranked[i][0])
        while i < n and ranked[i][0] == thresh:
            if ranked[i][1]:
                tp += 1
            else:
                fp += 1
            i += 1
        curve.append(
            {
                "threshold": thresh,
                "precision": tp / (tp + fp),
                "recall": tp / positives,
            }
        )
    return curve


def average_precision(y_true: Sequence[bool], y_score: Sequence[float]) -> float | None:
    """Área bajo la curva precisión-exhaustividad (AP por escalones)."""
    curve = pr_curve(y_true, y_score)
    if not curve:
        return None
    ap = 0.0
    prev_recall = 0.0
    for pt in curve:
        ap += (pt["recall"] - prev_recall) * pt["precision"]
        prev_recall = pt["recall"]
    return ap


# --- Calibración de umbrales --------------------------------------------------------------


def slope_bin(slope_deg: float) -> int:
    """Índice de clase de pendiente en ``SLOPE_BINS`` (0..len(SLOPE_BINS)-2)."""
    for idx in range(len(SLOPE_BINS) - 1):
        lo, hi = SLOPE_BINS[idx], SLOPE_BINS[idx + 1]
        if lo <= slope_deg < hi:
            return idx
    return len(SLOPE_BINS) - 2


def _attr_value(sample: ValidationSample, index: str) -> float | None:
    val = sample.attrs.get(index)
    if val is not None:
        return val
    if index == "rdNDVI":
        pre = sample.attrs.get("NDVI_pre")
        dndvi = sample.attrs.get("dNDVI")
        if pre is not None and dndvi is not None:
            return rdndvi(pre, pre + dndvi)
    return None


def excluded_landcover(cfg: DetectionConfig) -> set[int]:
    """Clases de ESA WorldCover excluidas por los filtros de contexto (ver ``landcover.py``)."""
    classes = {70}  # nieve / hielo
    if cfg.exclude_water:
        classes.add(80)
    if cfg.exclude_builtup:
        classes.add(50)
    if cfg.exclude_cropland:
        classes.add(40)
    return classes


def rule_predictor(
    index: str, threshold: float, with_context: bool, cfg: DetectionConfig
) -> Predictor:
    """Predictor por reglas sobre los atributos del punto (sin unidad mínima cartográfica).

    Permite estimar, con la misma muestra, el desempeño de otros umbrales o índices: cada
    punto lleva sus valores de ΔNDVI, rdNDVI, ΔMSAVI, ΔNDMI, pendiente, etc.
    """
    if index not in CHANGE_INDICES:
        raise ValidationError(f"Índice no soportado: {index}. Use uno de {CHANGE_INDICES}.")
    excluded = excluded_landcover(cfg)

    def predict(sample: ValidationSample) -> bool:
        a = sample.attrs
        value = _attr_value(sample, index)
        if value is None or not value < threshold:
            return False
        if not with_context:
            return True
        landcover = a.get("landcover")
        return (
            (a.get("slope") or 0) > cfg.slope_min_deg
            and (a.get("NDVI_pre") if a.get("NDVI_pre") is not None else -1) > cfg.ndvi_pre_min
            and (landcover is None or int(landcover) not in excluded)
            and not (cfg.exclude_burned and (a.get("burned") or 0) > 0)
        )

    return predict


def context_rule_predictor(
    *,
    slope_min_deg: float | None = 15.0,
    slope_attr: str = "slope",
    ndvi_pre_min: float | None = 0.40,
    hand_min_m: float | None = None,
    jrc_margin_m: int | None = None,
    dw_crops_max: float | None = None,
    dw_attr: str = "dw_crops_pair",
    exclude_burned: bool = False,
    dnbr_burn_min: float | None = None,
    dnbr_elev_min: float | None = None,
    elev_max: float | None = None,
    exclude_water: bool = True,
    exclude_builtup: bool = True,
    exclude_cropland: bool = False,
    require_persistence: bool = False,
    max_recovery: float = 0.50,
    max_recurrence: int | None = None,
    recurrence_attr: str = "recurrence_b",
    index: str = "dNDVI",
    index_max: float | None = None,
    adaptive_min_drop: float | None = None,
    adaptive_k: float | None = None,
    slope_sigmas: Mapping[int, float] | None = None,
    require_pred_a: bool = True,
) -> Predictor:
    """Predictor parametrizable sobre atributos enriquecidos para los experimentos de Fase 1."""
    if index not in CHANGE_INDICES:
        raise ValidationError(f"Índice no soportado: {index}. Use uno de {CHANGE_INDICES}.")
    excluded = {70}
    if exclude_water:
        excluded.add(80)
    if exclude_builtup:
        excluded.add(50)
    if exclude_cropland:
        excluded.add(40)

    def predict(sample: ValidationSample) -> bool:
        a = sample.attrs
        if require_pred_a and not sample.pred_a:
            return False

        if index_max is not None:
            val = _attr_value(sample, index)
            if val is None or not val < index_max:
                return False

        if adaptive_min_drop is not None or adaptive_k is not None:
            val = _attr_value(sample, index)
            if val is None:
                return False
            if adaptive_k is not None and slope_sigmas is not None:
                s_val = a.get("slope")
                if s_val is None:
                    return False
                sigma = slope_sigmas.get(slope_bin(float(s_val)))
                if sigma is None:
                    return False
                thresh = -adaptive_k * sigma
                if adaptive_min_drop is not None:
                    thresh = min(adaptive_min_drop, thresh)
            elif adaptive_min_drop is not None:
                thresh = adaptive_min_drop
            else:
                thresh = 0.0
            if not val < thresh:
                return False

        if slope_min_deg is not None:
            s_val = a.get(slope_attr)
            if s_val is None or not s_val > slope_min_deg:
                return False

        if ndvi_pre_min is not None:
            pre_val = a.get("NDVI_pre")
            if pre_val is None or not pre_val > ndvi_pre_min:
                return False

        landcover = a.get("landcover")
        if landcover is not None and int(landcover) in excluded:
            return False

        if exclude_burned and (a.get("burned") or 0) > 0:
            return False

        if hand_min_m is not None and hand_min_m > 0:
            hand_val = a.get("hand")
            if (hand_val if hand_val is not None else 999.0) < hand_min_m:
                return False

        if jrc_margin_m is not None and jrc_margin_m >= 0:
            if jrc_margin_m == 0:
                if (a.get("jrc_occ") or 0) > 0:
                    return False
            else:
                key = f"jrc_water_{int(jrc_margin_m)}m"
                if (a.get(key) or 0) > 0:
                    return False

        if dw_crops_max is not None and dw_crops_max < 1.0 and (a.get(dw_attr) or 0.0) > dw_crops_max:
            return False

        if dnbr_burn_min is not None:
            dnbr_val = a.get("dNBR")
            elev_val = a.get("elevation")
            if (
                dnbr_val is not None
                and dnbr_val > dnbr_burn_min
                and (dnbr_elev_min is None or (elev_val is not None and elev_val >= dnbr_elev_min))
            ):
                return False

        if elev_max is not None:
            elev_val = a.get("elevation")
            if elev_val is not None and elev_val >= elev_max:
                return False

        if require_persistence:
            rec = a.get("recovery")
            if rec is not None and rec >= max_recovery:
                return False

        if max_recurrence is not None:
            rec_cnt = a.get(recurrence_attr)
            if rec_cnt is not None and rec_cnt >= max_recurrence:
                return False

        return True

    return predict


def threshold_sweep(
    samples: Sequence[ValidationSample],
    stratum_area_km2: Mapping[Stratum, float] | None,
    index: str,
    thresholds: Iterable[float],
    with_context: bool,
    cfg: DetectionConfig,
    split: str | None = CALIBRATION,
) -> list[dict[str, Any]]:
    """F1, precisión y exhaustividad para cada umbral, por defecto en la partición de calibración."""
    rows = []
    for threshold in thresholds:
        result = evaluate(
            samples, rule_predictor(index, threshold, with_context, cfg), stratum_area_km2, split
        )
        metrics = result.weighted or result.counts
        rows.append(
            {
                "indice": index,
                "umbral": round(threshold, 4),
                "con_contexto": with_context,
                "precision": metrics.precision,
                "exhaustividad": metrics.recall,
                "f1": metrics.f1,
                "mcc": metrics.mcc,
                "n": result.n_labeled,
            }
        )
    return rows


# --- Entrada / salida ---------------------------------------------------------------------

BASE_COLUMNS = ("id", "lat", "lon", "estrato", "pred_A", "pred_B", "bloque", "particion")
LABEL_COLUMNS = ("etiqueta", "causa", "interprete", "notas")


def samples_to_csv(samples: Iterable[ValidationSample]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow((*BASE_COLUMNS, *ATTRIBUTES, *LABEL_COLUMNS))
    for s in samples:
        writer.writerow(
            (
                s.id,
                f"{s.lat:.6f}",
                f"{s.lon:.6f}",
                int(s.stratum),
                int(s.pred_a),
                int(s.pred_b),
                s.block,
                s.split,
                *("" if s.attrs.get(a) is None else s.attrs[a] for a in ATTRIBUTES),
                s.label or "",
                s.cause,
                s.interpreter,
                s.notes,
            )
        )
    return out.getvalue()


def _float_or_none(value: str) -> float | None:
    value = (value or "").strip()
    return None if value == "" else float(value.replace(",", "."))


def samples_from_csv(text: str) -> list[ValidationSample]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    missing = [c for c in ("id", "lat", "lon", "estrato") if c not in (reader.fieldnames or [])]
    if missing:
        raise ValidationError(f"Faltan columnas en la muestra: {missing}.")
    samples = []
    for line, row in enumerate(reader, start=2):
        try:
            lat, lon = float(row["lat"]), float(row["lon"])
            stratum = Stratum(int(float(row["estrato"])))
            attrs = {a: _float_or_none(row.get(a, "")) for a in ATTRIBUTES}
            samples.append(
                ValidationSample(
                    id=row["id"],
                    lat=lat,
                    lon=lon,
                    stratum=stratum,
                    attrs=attrs,
                    block=row.get("bloque", "") or spatial_block(lat, lon),
                    split=row.get("particion", "") or TEST,
                    label=normalize_label(row.get("etiqueta")),
                    cause=(row.get("causa") or "").strip(),
                    interpreter=(row.get("interprete") or "").strip(),
                    notes=(row.get("notas") or "").strip(),
                )
            )
        except (ValueError, KeyError) as exc:
            raise ValidationError(f"Línea {line}: {exc}") from exc
    return samples


def samples_to_kml(samples: Iterable[ValidationSample], title: str) -> str:
    """KML para fotointerpretar en Google Earth Pro (usar el historial de imágenes)."""
    styles = "".join(
        f'<Style id="e{h.value}"><IconStyle><color>ff{h.color[5:7]}{h.color[3:5]}{h.color[1:3]}</color>'
        f"<scale>0.9</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png"
        f"</href></Icon></IconStyle></Style>"
        for h in Stratum
    )
    placemarks = []
    for s in samples:
        description = (
            f"Estrato: {s.stratum.label}. Partición: {s.split}. "
            f"ΔNDVI: {s.attrs.get('dNDVI')}. Pendiente: {s.attrs.get('slope')}°. "
            "Compare imágenes históricas antes y después del par de años y anote la etiqueta "
            "(deslizamiento / no_deslizamiento / incierto) y la causa del cambio."
        )
        placemarks.append(
            f"<Placemark><name>{escape(s.id)}</name><description>{escape(description)}</description>"
            f"<styleUrl>#e{s.stratum.value}</styleUrl>"
            f"<Point><coordinates>{s.lon:.6f},{s.lat:.6f},0</coordinates></Point></Placemark>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"<name>{escape(title)}</name>{styles}{''.join(placemarks)}</Document></kml>"
    )


def labeling_progress(samples: Sequence[ValidationSample]) -> dict[str, int]:
    labeled = sum(1 for s in samples if s.label is not None)
    return {"total": len(samples), "etiquetados": labeled, "pendientes": len(samples) - labeled}
