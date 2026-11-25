"""Contexto compartido por todas las vistas de la app."""

from __future__ import annotations

from dataclasses import dataclass

from deslizamientos.config import Settings
from deslizamientos.domain.geometry import center
from deslizamientos.domain.quality import Quality, YearCoverage, YearPair
from deslizamientos.gee.aoi import AoiSource


@dataclass(frozen=True)
class AppContext:
    settings: Settings
    aoi: AoiSource
    coverages: tuple[YearCoverage, ...]
    qualities: dict[int, Quality]
    pairs: tuple[YearPair, ...]  # pares consecutivos de la serie
    selected_pair: YearPair | None
    advanced_mode: bool = False

    @property
    def aoi_key(self) -> str:
        return self.aoi.key

    @property
    def center(self) -> tuple[float, float]:
        return center(self.aoi.geojson)
