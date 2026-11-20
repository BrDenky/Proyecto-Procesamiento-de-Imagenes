"""Máscara de coberturas excluidas (agua, zonas urbanas, cultivos) con ESA WorldCover."""

from __future__ import annotations

import ee

from deslizamientos.config import DetectionConfig
from deslizamientos.domain.validation import excluded_landcover

WORLDCOVER = "ESA/WorldCover/v200"  # 10 m, año 2021

CROPLAND = 40
BUILT_UP = 50
SNOW_ICE = 70
WATER = 80


def excluded_classes(cfg: DetectionConfig) -> list[int]:
    """Clases excluidas; la misma regla que usa la calibración (``domain.validation``)."""
    return sorted(excluded_landcover(cfg))


def allowed_mask(cfg: DetectionConfig) -> ee.Image:
    """1 donde la cobertura permite buscar deslizamientos, 0 donde se excluye.

    Las cosechas y la expansión urbana producen caídas de NDVI muy parecidas a un
    deslizamiento; excluir esas coberturas reduce falsos positivos a costa de no detectar
    deslizamientos que ocurran sobre ellas.
    """
    classes = excluded_classes(cfg)
    landcover = ee.ImageCollection(WORLDCOVER).first().select("Map")
    return landcover.remap(classes, [0] * len(classes), 1).rename("allowed")
