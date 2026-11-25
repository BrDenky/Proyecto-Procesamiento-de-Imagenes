"""Niveles de confianza y conversión de resultados de Earth Engine a estructuras tabulares."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import Any


class Confidence(IntEnum):
    """Puntaje aditivo de cada píxel candidato.

    1 (baja): caída de NDVI en pendiente sobre vegetación previa.
    2 (media): además aumenta el índice de suelo desnudo (BSI) o el NDVI persiste bajo.
    3 (alta): cumple ambas condiciones (suelo expuesto y sin recuperación al año siguiente).
    """

    LOW = 1
    MEDIUM = 2
    HIGH = 3

    @property
    def label(self) -> str:
        return {1: "baja", 2: "media", 3: "alta"}[self.value]

    @property
    def color(self) -> str:
        return {1: "#ffd34d", 2: "#ff8c1a", 3: "#d7191c"}[self.value]


CONFIDENCE_PALETTE = [c.color for c in Confidence]

# Clases de ESA WorldCover 2021.
WORLDCOVER_NAMES = {
    10: "árboles",
    20: "arbustos",
    30: "pastizal",
    40: "cultivo",
    50: "urbano",
    60: "suelo desnudo / poca vegetación",
    70: "nieve / hielo",
    80: "agua",
    90: "humedal herbáceo",
    95: "manglar",
    100: "musgo / líquenes",
}


@dataclass(frozen=True)
class PairStats:
    pair_label: str
    area_km2_by_confidence: Mapping[Confidence, float]
    no_evidence_km2: float
    persistence_checked: bool
    variant_a_km2: float = 0.0  # cambio espectral sin filtros de contexto

    @property
    def total_km2(self) -> float:
        """Área de la variante B (cambio + filtros), repartida por confianza."""
        return sum(self.area_km2_by_confidence.values())

    @property
    def filtered_fraction(self) -> float | None:
        """Fracción del área de la variante A que eliminan los filtros de contexto."""
        if self.variant_a_km2 <= 0:
            return None
        return max(0.0, 1 - self.total_km2 / self.variant_a_km2)

    def as_row(self) -> dict[str, Any]:
        row: dict[str, Any] = {"Par": self.pair_label}
        row["Variante A (km²)"] = round(self.variant_a_km2, 3)
        row["Variante B (km²)"] = round(self.total_km2, 3)
        removed = self.filtered_fraction
        row["Filtrado por contexto (%)"] = None if removed is None else round(removed * 100, 1)
        for c in Confidence:
            row[f"Confianza {c.label} (km²)"] = round(self.area_km2_by_confidence.get(c, 0.0), 3)
        row["Sin evidencia (km²)"] = round(self.no_evidence_km2, 2)
        row["Persistencia verificada"] = "sí" if self.persistence_checked else "no"
        return row


def parse_grouped_areas(groups: Sequence[Mapping[str, Any]] | None) -> dict[Confidence, float]:
    """Convierte la salida de ``ee.Reducer.sum().group(groupName='score')`` a km² por nivel.

    Entrada típica: ``[{'score': 1, 'sum': 123456.0}, {'score': 3, 'sum': 9876.5}]`` (m²).
    Los grupos fuera de 1..3 se ignoran (p. ej. 0 si algún píxel no candidato se coló).
    """
    areas = dict.fromkeys(Confidence, 0.0)
    for group in groups or ():
        try:
            level = Confidence(round(float(group["score"])))
        except (KeyError, TypeError, ValueError):
            continue
        areas[level] += float(group.get("sum") or 0.0) / 1e6
    return areas


def features_to_rows(features: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Aplana las propiedades de un FeatureCollection de candidatos para una tabla."""
    rows = []
    for feat in features:
        props = dict(feat.get("properties") or {})
        score = props.get("score_max")
        row: dict[str, Any] = {
            "id": props.get("id", ""),
            "lat": _round(props.get("lat"), 5),
            "lon": _round(props.get("lon"), 5),
            "area_ha": _round(_div(props.get("area_m2"), 1e4), 3),
            "confianza": _confidence_label(score),
            "pendiente_media_deg": _round(props.get("slope"), 1),
            "dNDVI_medio": _round(props.get("dNDVI"), 3),
            "dBSI_medio": _round(props.get("dBSI"), 3),
            "elevacion_m": _round(props.get("elevation"), 0),
            "frac_quemada": _round(props.get("burned"), 2),
            "frac_perdida_bosque": _round(props.get("forest_loss"), 2),
            "par": props.get("pair", ""),
        }
        if "prob_deslizamiento" in props:
            row["prob_deslizamiento"] = _round(props.get("prob_deslizamiento"), 3)
        if "elongation" in props:
            row["elongacion"] = _round(props.get("elongation"), 2)
        if "rectangularity" in props:
            row["rectangularidad"] = _round(props.get("rectangularity"), 2)
        if "slope_alignment_deg" in props:
            row["alineacion_pendiente_deg"] = _round(props.get("slope_alignment_deg"), 1)
        rows.append(row)
    return rows


def _confidence_label(score: Any) -> str:
    if score in (1, 2, 3):
        return Confidence(int(score)).label
    if score == 0:
        return "solo variante A"
    return ""


def _div(value: Any, divisor: float) -> float | None:
    return None if value is None else float(value) / divisor


def _round(value: Any, ndigits: int) -> float | None:
    return None if value is None else round(float(value), ndigits)
