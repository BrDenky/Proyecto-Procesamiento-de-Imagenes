"""Modelo digital de elevación y derivados (pendiente, orientación, sombreado)."""

from __future__ import annotations

from dataclasses import dataclass

import ee

DEM_COLLECTION = "COPERNICUS/DEM/GLO30_2024_1"
MERIT_HYDRO = "MERIT/Hydro/v1_0_1"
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


def hand(aoi: ee.Geometry) -> ee.Image:
    """Altura sobre el drenaje más cercano (HAND, m) de MERIT Hydro."""
    return ee.Image(MERIT_HYDRO).select("hnd").rename("hand").clip(aoi)


def slope_p90(slope: ee.Image, radius_m: float = 30) -> ee.Image:
    """Percentil 90 de la pendiente en un radio circular de ``radius_m`` m."""
    return (
        slope.reduceNeighborhood(ee.Reducer.percentile([90]), ee.Kernel.circle(radius_m, "meters"))
        .rename("slope_p90_30m")
    )


def slope_max(slope: ee.Image, radius_m: float = 30) -> ee.Image:
    """Pendiente máxima en un radio circular de ``radius_m`` m."""
    return slope.focalMax(radius_m, "circle", "meters").rename("slope_max_30m")


def tpi(elevation: ee.Image, radius_m: float = 90) -> ee.Image:
    """Índice de Posición Topográfica: elevación menos la media en ``radius_m`` m."""
    return elevation.subtract(elevation.focalMean(radius_m, "circle", "meters")).rename("tpi")


def curvature(elevation: ee.Image) -> ee.Image:
    """Aproximación laplaciana de la curvatura del terreno (1/m)."""
    return elevation.convolve(ee.Kernel.laplacian8()).divide(DEM_SCALE_M**2).rename("curvature")
