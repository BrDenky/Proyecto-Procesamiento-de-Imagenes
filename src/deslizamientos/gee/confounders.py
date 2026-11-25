"""Factores de confusión: superficies cuyo cambio se parece al de un deslizamiento.

La revisión de literatura (secciones 4.2 y 5.1) señala que la tala, la agricultura, los
incendios y los cambios de cauce también reducen la vegetación. Este módulo marca esas
superficies con productos globales independientes para:

- describir cada candidato (fracción quemada, fracción con pérdida de bosque, cobertura);
- excluir opcionalmente las áreas quemadas en la variante B.

Productos (resolución nativa entre paréntesis):

- MODIS MCD64A1 v6.1, área quemada mensual (500 m).
- Hansen / UMD Global Forest Change v1.13, año de pérdida de cobertura arbórea (30 m).
  Ojo: Hansen registra *cualquier* pérdida de dosel, incluidos los propios deslizamientos en
  bosque; por eso se usa solo como atributo descriptivo, nunca como filtro.
- ESA WorldCover 2021 (10 m), ver ``landcover.py``.
"""

from __future__ import annotations

import ee

from deslizamientos.gee.landcover import WORLDCOVER
from deslizamientos.gee.terrain import WORKING_CRS

MODIS_BURNED = "MODIS/061/MCD64A1"
HANSEN_GFC = "UMD/hansen/global_forest_change_2025_v1_13"
JRC_GSW = "JRC/GSW1_4/GlobalSurfaceWater"
DYNAMIC_WORLD = "GOOGLE/DYNAMICWORLD/V1"


def burned(start: str, end: str) -> ee.Image:
    """1 donde MODIS detectó quema entre ``start`` y ``end`` (fin exclusivo), 0 en el resto."""
    return (
        ee.ImageCollection(MODIS_BURNED)
        .filterDate(start, end)
        .select("BurnDate")
        .map(lambda img: ee.Image(img).gt(0))
        .max()
        .unmask(0)
        .rename("burned")
        .toUint8()
    )


def forest_loss(year_from: int, year_to: int) -> ee.Image:
    """1 donde Hansen registra pérdida de dosel en los años ``year_from``..``year_to``."""
    loss_year = ee.Image(HANSEN_GFC).select("lossyear")  # 1 = 2001, ..., 25 = 2025
    return (
        loss_year.gte(year_from - 2000)
        .And(loss_year.lte(year_to - 2000))
        .unmask(0)
        .rename("forest_loss")
        .toUint8()
    )


def landcover_class() -> ee.Image:
    """Clase ESA WorldCover 2021 (10 = árboles, 20 = arbustos, 30 = pastizal, 40 = cultivo...)."""
    return ee.ImageCollection(WORLDCOVER).first().select("Map").rename("landcover")


def jrc_water_occurrence() -> ee.Image:
    """Ocurrencia histórica de agua superficial JRC (0–100 %, desenmascarada con 0)."""
    return ee.Image(JRC_GSW).select("occurrence").unmask(0).rename("jrc_occ").toFloat()


def jrc_water_mask(margin_m: float = 0) -> ee.Image:
    """Máscara 1/0 de agua JRC (occurrence > 0) dilatada ``margin_m`` metros."""
    water = ee.Image(JRC_GSW).select("occurrence").unmask(0).gt(0)
    if margin_m > 0:
        water = water.reproject(crs=WORKING_CRS, scale=10).focalMax(margin_m, "circle", "meters")
    return water.unmask(0).rename(f"jrc_water_{int(margin_m)}m").toUint8()


def dynamic_world_probs(
    aoi: ee.Geometry, start: str, end: str, prefix: str = "dw"
) -> ee.Image:
    """Probabilidad media de ``crops``, ``grass`` y ``bare`` en Dynamic World (10 m)."""
    bands = ["crops", "grass", "bare"]
    names = [f"{prefix}_{b}" for b in bands]
    fallback = ee.Image.constant([0.0, 0.0, 0.0]).rename(bands).toFloat().updateMask(ee.Image(0))
    col = ee.ImageCollection(DYNAMIC_WORLD).filterBounds(aoi).filterDate(start, end).select(bands)
    safe = col.map(lambda img: ee.Image(img).toFloat()).merge(ee.ImageCollection([fallback]))
    return safe.mean().rename(names).toFloat()
