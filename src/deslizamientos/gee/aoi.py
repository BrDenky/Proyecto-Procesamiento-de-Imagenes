"""Área de interés (AOI): shapefile local, GeoJSON o límite FAO GAUL como respaldo."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import ee

from deslizamientos.config import AoiConfig
from deslizamientos.domain.geometry import GeoJSON, geometry_of, looks_geographic
from deslizamientos.gee.terrain import WORKING_CRS

log = logging.getLogger(__name__)

GAUL_LEVEL2 = "FAO/GAUL/2025/level2"  # GAUL 2015 está obsoleto en el catálogo


@dataclass(frozen=True)
class AoiSource:
    """AOI ya resuelto: geometría GeoJSON en EPSG:4326 y descripción de su origen.

    ``key`` es un identificador de contenido (hash de la geometría) que permite usar el AOI
    como clave de caché sin volver a recorrer toda la geometría en cada consulta.
    """

    geojson: GeoJSON
    description: str
    key: str = field(init=False)

    def __post_init__(self) -> None:
        digest = hashlib.sha1(json.dumps(self.geojson, sort_keys=True).encode()).hexdigest()
        object.__setattr__(self, "key", digest[:16])

    def to_ee(self) -> ee.Geometry:
        # Bordes planos en EPSG:4326, como en el shapefile de origen.
        return ee.Geometry(geometry_of(self.geojson), "EPSG:4326", False)


# Simplificación del borde (m). El límite oficial CONALI tiene ~40 000 vértices (1,7 MB en cada
# petición a Earth Engine); con 5 m (medio píxel de Sentinel-2) queda en ~5 500 vértices, el área
# no cambia (1864,92 km²) y el borde se desplaza como máximo 5 m.
SIMPLIFY_TOLERANCE_M = 5.0


def from_shapefile(path: Path, tolerance_m: float = SIMPLIFY_TOLERANCE_M) -> AoiSource:
    """Lee el shapefile (cualquier CRS), simplifica el borde y lo pasa a EPSG:4326.

    Requiere geopandas. La simplificación se hace en una CRS métrica (UTM 17N) para que la
    tolerancia esté en metros.
    """
    import geopandas as gpd  # dependencia opcional

    gdf = gpd.read_file(path)
    if gdf.empty:
        raise ValueError(f"El shapefile {path} no contiene geometrías.")
    if gdf.crs is None:
        raise ValueError(f"El shapefile {path} no tiene sistema de coordenadas (.prj).")
    metric = gdf.to_crs(WORKING_CRS)
    geom = metric.geometry.union_all() if len(metric) > 1 else metric.geometry.iloc[0]
    if tolerance_m > 0:
        geom = geom.simplify(tolerance_m, preserve_topology=True)
    geom = gpd.GeoSeries([geom], crs=WORKING_CRS).to_crs(epsg=4326).iloc[0]
    detail = f", borde simplificado a {tolerance_m:g} m" if tolerance_m > 0 else ""
    return AoiSource(geom.__geo_interface__, f"Shapefile local: {path.name}{detail}")


def from_geojson(geojson: GeoJSON, name: str = "GeoJSON") -> AoiSource:
    geom = geometry_of(geojson)
    if not looks_geographic(geom):
        raise ValueError(
            "Las coordenadas no parecen lon/lat (EPSG:4326). Reproyecte el GeoJSON antes de cargarlo."
        )
    return AoiSource(geom, f"Archivo cargado: {name}")


def from_gaul(name: str, province: str) -> AoiSource:
    """Límite cantonal desde FAO GAUL 2025 nivel 2 (hace una petición al servidor)."""
    fc = (
        ee.FeatureCollection(GAUL_LEVEL2)
        .filter(ee.Filter.eq("GAUL2_NAME", name))
        .filter(ee.Filter.eq("GAUL1_NAME", province))
    )
    geometry = fc.geometry().getInfo()
    if not geometry or not geometry.get("coordinates"):
        raise ValueError(f"No se encontró '{name}' ({province}) en {GAUL_LEVEL2}.")
    return AoiSource(geometry, f"FAO GAUL 2025 nivel 2: {name}, {province}")


def resolve_aoi(cfg: AoiConfig) -> AoiSource:
    """Shapefile configurado si existe y geopandas está instalado; si no, FAO GAUL."""
    path = cfg.shapefile_path()
    if path.exists():
        try:
            return from_shapefile(path)
        except ImportError:
            log.warning("geopandas no está instalado; se usa FAO GAUL en lugar de %s", path)
    else:
        log.info("No existe %s; se usa FAO GAUL como AOI.", path)
    return from_gaul(cfg.gaul_name, cfg.gaul_province)
