"""Modelo digital de elevación y derivados (pendiente, orientación, sombreado)."""

from __future__ import annotations

from dataclasses import dataclass

import ee

DEM_COLLECTION = "COPERNICUS/DEM/GLO30_2024_1"
WORKING_CRS = "EPSG:32617"  # UTM 17N, CRS métrica del shapefile original
DEM_SCALE_M = 30


@dataclass(frozen=True)
class Terrain:
    elevation: ee.Image
    slope: ee.Image
    aspect: ee.Image
    hillshade: ee.Image


def terrain(aoi: ee.Geometry) -> Terrain:
    """Derivados topográficos del Copernicus DEM GLO-30.

    ``mosaic()`` sobre la colección no tiene una proyección real (queda en píxeles de 1°),
    por lo que ``ee.Terrain.slope`` daba pendientes casi nulas. Se reproyecta a una CRS
    métrica *antes* de derivar (corrección ya identificada en el notebook).
    """
    dem = (
        ee.ImageCollection(DEM_COLLECTION)
        .filterBounds(aoi)
        .select("DEM")
        .mosaic()
        .reproject(crs=WORKING_CRS, scale=DEM_SCALE_M)
        .rename("elevation")
    )
    return Terrain(
        elevation=dem.clip(aoi),
        slope=ee.Terrain.slope(dem).rename("slope").clip(aoi),
        aspect=ee.Terrain.aspect(dem).rename("aspect").clip(aoi),
        hillshade=ee.Terrain.hillshade(dem).rename("hillshade").clip(aoi),
    )
