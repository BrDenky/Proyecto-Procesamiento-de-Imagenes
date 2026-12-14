"""Desempeño de un detector por rangos de pendiente, con conteos por punto.

Los seis rangos de 15° a 45° son los solicitados para la evaluación. ``<15°``, ``>45°`` y
``sin dato`` existen para que cada punto de la muestra quede asignado a una sola clase y los
totales se puedan reconciliar con la evaluación original.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from deslizamientos.domain.validation import LANDSLIDE, NOT_LANDSLIDE, UNCERTAIN, binary_metrics

BELOW = "<15°"
ABOVE = ">45°"
NO_DATA = "sin dato"
# (etiqueta, límite inferior incluido, límite superior, superior incluido)
REQUESTED_RANGES: tuple[tuple[str, float, float, bool], ...] = (
    ("15–20°", 15.0, 20.0, False),
    ("20–25°", 20.0, 25.0, False),
    ("25–30°", 25.0, 30.0, False),
    ("30–35°", 30.0, 35.0, False),
    ("35–40°", 35.0, 40.0, False),
    ("40–45°", 40.0, 45.0, True),
)
RANGE_ORDER: tuple[str, ...] = (
    BELOW,
    *(name for name, *_ in REQUESTED_RANGES),
    ABOVE,
    NO_DATA,
)


def slope_range(value: Any) -> str:
    """Rango de pendiente de ``value`` en grados; ``sin dato`` si falta o no es finito."""
    try:
        slope = float(value)
    except (TypeError, ValueError):
        return NO_DATA
    if not math.isfinite(slope):
        return NO_DATA
    if slope < REQUESTED_RANGES[0][1]:
        return BELOW
    for name, low, high, closed in REQUESTED_RANGES:
        if low <= slope < high or (closed and slope == high):
            return name
    return ABOVE


@dataclass(frozen=True)
class PointOutcome:
    """Un punto de la muestra: su rango, su etiqueta y la predicción (``None`` si falta)."""

    range_name: str
    label: str | None
    predicted: bool | None


def range_table(points: Iterable[PointOutcome]) -> list[dict[str, Any]]:
    """Conteos y métricas por rango, en el orden de ``RANGE_ORDER``.

    Los inciertos, los puntos sin etiqueta y los que no tienen predicción se cuentan, pero
    quedan fuera de la matriz de clasificación. Una métrica con denominador cero es ``None``.
    """
    rows: dict[str, dict[str, Any]] = {
        name: {
            "rango": name,
            "n_puntos": 0,
            "n_inciertos": 0,
            "n_sin_etiqueta": 0,
            "n_sin_prediccion": 0,
            "n_evaluados": 0,
            "positivos_ref": 0,
            "detecciones": 0,
            "vp": 0,
            "fp": 0,
            "fn": 0,
            "vn": 0,
        }
        for name in RANGE_ORDER
    }
    for point in points:
        if point.range_name not in rows:
            raise ValueError(f"Rango desconocido: {point.range_name!r}")
        row = rows[point.range_name]
        row["n_puntos"] += 1
        if point.label == UNCERTAIN:
            row["n_inciertos"] += 1
            continue
        if point.label not in (LANDSLIDE, NOT_LANDSLIDE):
            row["n_sin_etiqueta"] += 1
            continue
        if point.predicted is None:
            row["n_sin_prediccion"] += 1
            continue
        truth = point.label == LANDSLIDE
        row["n_evaluados"] += 1
        row["positivos_ref"] += int(truth)
        row["detecciones"] += int(point.predicted)
        cell = {(True, True): "vp", (True, False): "fp", (False, True): "fn"}.get(
            (point.predicted, truth), "vn"
        )
        row[cell] += 1

    out = []
    for name in RANGE_ORDER:
        row = rows[name]
        metrics = binary_metrics(row["vp"], row["fp"], row["fn"], row["vn"])
        out.append(
            {
                **row,
                "precision": metrics.precision,
                "sensibilidad": metrics.recall,
                "f1": metrics.f1,
            }
        )
    return out


def totals(table: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """Suma de los conteos de todas las filas, para reconciliar con la evaluación original."""
    keys = (
        "n_puntos",
        "n_inciertos",
        "n_sin_etiqueta",
        "n_sin_prediccion",
        "n_evaluados",
        "positivos_ref",
        "detecciones",
        "vp",
        "fp",
        "fn",
        "vn",
    )
    rows = list(table)
    return {key: sum(int(row[key]) for row in rows) for key in keys}


# --- Estimación por área ------------------------------------------------------------------

# Código entero que produce ``gee.validation.slope_range_code`` para cada rango.
RANGE_CODES: dict[int, str] = {
    -1: NO_DATA,
    0: BELOW,
    **{i + 1: name for i, (name, *_) in enumerate(REQUESTED_RANGES)},
    len(REQUESTED_RANGES) + 1: ABOVE,
}


@dataclass(frozen=True)
class StratifiedPoint:
    """Punto con su estrato de muestreo, para ponderar por el área del cruce."""

    stratum: int
    range_name: str
    label: str | None
    predicted: bool | None


def area_weighted_table(
    points: Iterable[StratifiedPoint],
    cross_area_km2: Mapping[tuple[int, str], float],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Métricas por rango ponderadas por el área de cada cruce ``estrato × rango``.

    Cada punto evaluado del cruce ``(h, r)`` representa ``A_hr / n_hr`` km². Un cruce con área
    y sin puntos evaluados es *no estimable*: su área queda fuera y el rango se marca como
    incompleto. Devuelve ``(filas por rango, filas por cruce)``.
    """
    evaluated: dict[tuple[int, str], list[StratifiedPoint]] = {}
    for p in points:
        if p.range_name not in RANGE_ORDER:
            raise ValueError(f"Rango desconocido: {p.range_name!r}")
        if p.label in (LANDSLIDE, NOT_LANDSLIDE) and p.predicted is not None:
            evaluated.setdefault((p.stratum, p.range_name), []).append(p)

    strata = sorted({h for h, _ in cross_area_km2} | {h for h, _ in evaluated})
    crosses: list[dict[str, Any]] = []
    by_range: dict[str, dict[str, Any]] = {}
    for name in RANGE_ORDER:
        acc = {"vp": 0.0, "fp": 0.0, "fn": 0.0, "vn": 0.0}
        area_total = area_covered = 0.0
        missing: list[int] = []
        for h in strata:
            area = float(cross_area_km2.get((h, name), 0.0))
            members = evaluated.get((h, name), [])
            if area <= 0 and not members:
                continue
            estimable = area <= 0 or bool(members)
            crosses.append(
                {
                    "estrato": h,
                    "rango": name,
                    "area_km2": area,
                    "n_evaluados": len(members),
                    "estimable": estimable,
                    "peso_km2_por_punto": area / len(members) if members else None,
                }
            )
            area_total += area
            if not members:
                missing.append(h)
                continue
            area_covered += area
            for p in members:
                truth = p.label == LANDSLIDE
                cell = {(True, True): "vp", (True, False): "fp", (False, True): "fn"}.get(
                    (bool(p.predicted), truth), "vn"
                )
                acc[cell] += area / len(members)
        metrics = binary_metrics(acc["vp"], acc["fp"], acc["fn"], acc["vn"])
        by_range[name] = {
            "rango": name,
            "area_km2": area_total,
            "area_estimable_km2": area_covered,
            "estratos_no_estimables": ";".join(str(h) for h in missing),
            "completo": not missing,
            "vp_km2": acc["vp"],
            "fp_km2": acc["fp"],
            "fn_km2": acc["fn"],
            "vn_km2": acc["vn"],
            "precision": metrics.precision,
            "sensibilidad": metrics.recall,
            "f1": metrics.f1,
        }
    return [by_range[name] for name in RANGE_ORDER], crosses
