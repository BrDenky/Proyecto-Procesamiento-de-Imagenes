"""Calidad de los composites anuales y selección de pares de años comparables.

Implementa el primer "paso a futuro" del notebook: decidir de forma explícita y reproducible
qué años son confiables, cuáles se usan con cautela y cuáles se excluyen de la serie.

La métrica clave no es el número de escenas sino la fracción del AOI con al menos ``min_obs``
observaciones limpias: una mediana calculada con 1 sola observación es, en la práctica, una
imagen individual con todo su ruido (nubes residuales, sombras, bordes de nube).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from deslizamientos.config import QualityConfig


class Quality(StrEnum):
    RELIABLE = "confiable"
    CAUTION = "precaución"
    EXCLUDED = "excluido"

    @property
    def rank(self) -> int:
        return {Quality.RELIABLE: 0, Quality.CAUTION: 1, Quality.EXCLUDED: 2}[self]

    @staticmethod
    def worst(*qualities: Quality) -> Quality:
        return max(qualities, key=lambda q: q.rank)


@dataclass(frozen=True)
class YearCoverage:
    """Diagnóstico de datos válidos de un composite anual."""

    year: int
    n_scenes: int
    coverage_any: float  # fracción del AOI con >= 1 observación limpia
    coverage_min_obs: float  # fracción del AOI con >= min_obs observaciones limpias
    median_obs: float | None = None  # mediana de observaciones limpias por píxel

    def __post_init__(self) -> None:
        for name in ("coverage_any", "coverage_min_obs"):
            value = getattr(self, name)
            if not 0 <= value <= 1:
                raise ValueError(f"{name} debe estar en [0, 1], se recibió {value}.")
        if self.coverage_min_obs > self.coverage_any + 1e-9:
            raise ValueError("coverage_min_obs no puede superar a coverage_any.")


def classify_year(cov: YearCoverage, cfg: QualityConfig) -> Quality:
    """Clasifica un año según su cobertura de datos limpios."""
    if cov.n_scenes == 0 or cov.coverage_min_obs < cfg.caution_coverage:
        return Quality.EXCLUDED
    if cov.n_scenes >= cfg.min_scenes and cov.coverage_min_obs >= cfg.reliable_coverage:
        return Quality.RELIABLE
    return Quality.CAUTION


def classify_years(coverages: Iterable[YearCoverage], cfg: QualityConfig) -> dict[int, Quality]:
    return {c.year: classify_year(c, cfg) for c in sorted(coverages, key=lambda c: c.year)}


@dataclass(frozen=True)
class YearPair:
    """Par de años a comparar, con el año posterior usado para verificar persistencia."""

    year_from: int
    year_to: int
    quality: Quality
    persistence_year: int | None = None

    def __post_init__(self) -> None:
        if self.year_to <= self.year_from:
            raise ValueError("year_to debe ser posterior a year_from.")
        if self.persistence_year is not None and self.persistence_year <= self.year_to:
            raise ValueError("persistence_year debe ser posterior a year_to.")

    @property
    def label(self) -> str:
        return f"{self.year_from}→{self.year_to}"


def usable_years(
    qualities: Mapping[int, Quality],
    include_caution: bool = True,
    overrides: Mapping[int, bool] | None = None,
) -> list[int]:
    """Años utilizables, ordenados.

    ``overrides`` permite al usuario forzar la inclusión (True) o exclusión (False) de un año,
    por ejemplo tras revisarlo visualmente.
    """
    allowed = {Quality.RELIABLE, Quality.CAUTION} if include_caution else {Quality.RELIABLE}
    overrides = overrides or {}
    return sorted(
        year for year, quality in qualities.items() if overrides.get(year, quality in allowed)
    )


def consecutive_pairs(
    qualities: Mapping[int, Quality],
    include_caution: bool = True,
    overrides: Mapping[int, bool] | None = None,
) -> list[YearPair]:
    """Pares consecutivos entre años utilizables.

    Si un año se excluye, el par "salta" sobre él (p. ej. 2019→2021) para no perder la
    detección de cambios ocurridos en ese intervalo. El año siguiente al par, si existe,
    se asigna para verificar persistencia.
    """
    years = usable_years(qualities, include_caution, overrides)
    pairs = []
    for i in range(len(years) - 1):
        y0, y1 = years[i], years[i + 1]
        y2 = years[i + 2] if i + 2 < len(years) else None
        pairs.append(
            YearPair(y0, y1, Quality.worst(qualities[y0], qualities[y1]), persistence_year=y2)
        )
    return pairs


def custom_pair(
    year_from: int, year_to: int, qualities: Mapping[int, Quality], available: Sequence[int]
) -> YearPair:
    """Par arbitrario definido por el usuario, con persistencia en el siguiente año disponible."""
    if year_from not in qualities or year_to not in qualities:
        raise ValueError("Ambos años deben pertenecer al periodo analizado.")
    later = [y for y in sorted(available) if y > year_to]
    return YearPair(
        year_from,
        year_to,
        Quality.worst(qualities[year_from], qualities[year_to]),
        persistence_year=later[0] if later else None,
    )
