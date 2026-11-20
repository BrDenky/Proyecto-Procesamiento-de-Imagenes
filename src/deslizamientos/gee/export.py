"""Vectorización de candidatos (inventario) y exportación a Google Drive o descarga directa."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import ee

from deslizamientos.gee.detection import ChangeResult
from deslizamientos.gee.terrain import WORKING_CRS, Terrain

MAX_DIRECT_FEATURES = 5000  # límite práctico de getInfo; más allá, exportar a Drive
VECTOR_FORMATS = ("SHP", "GeoJSON", "KML", "CSV")


def candidate_polygons(
    change: ChangeResult,
    terrain: Terrain,
    region: ee.Geometry,
    pair_label: str,
    scale: int = 10,
    min_area_m2: float = 500,
    confounders: ee.Image | None = None,
    variant: str = "B",
) -> ee.FeatureCollection:
    """Polígonos de candidatos con atributos útiles para la validación en campo / QGIS.

    Se vectoriza la máscara binaria (no el puntaje) para no fragmentar una misma cicatriz en
    varios polígonos; el puntaje máximo de cada polígono se guarda como atributo.

    Atributos: ``area_m2``, ``lat``, ``lon``, ``score_max`` (1-3), ``dNDVI``, ``dBSI``,
    ``slope`` (°), ``elevation`` (m), ``pair``, ``variant`` y, si se pasan ``confounders``,
    ``burned`` y ``forest_loss`` (fracción del polígono quemada / con pérdida de bosque).

    ``variant="A"`` vectoriza el cambio espectral sin filtros (útil para ver qué eliminan los
    filtros de contexto); por defecto se usa la variante B.
    """
    if variant not in ("A", "B"):
        raise ValueError("variant debe ser 'A' o 'B'.")
    source = change.mask_b if variant == "B" else change.mask_a
    binary = source.eq(1).selfMask().toInt().rename("candidate")
    polygons = binary.reduceToVectors(
        geometry=region,
        scale=scale,
        crs=WORKING_CRS,
        geometryType="polygon",
        eightConnected=True,
        labelProperty="candidate",
        maxPixels=1e10,
        tileScale=4,
    )

    def add_geometry_attrs(feature: ee.Feature) -> ee.Feature:
        geom = feature.geometry()
        centroid = geom.centroid(1).coordinates()
        return feature.set(
            {
                "area_m2": geom.area(1),
                "lon": centroid.get(0),
                "lat": centroid.get(1),
                "pair": pair_label,
                "variant": variant,
            }
        )

    polygons = polygons.map(add_geometry_attrs).filter(ee.Filter.gte("area_m2", min_area_m2))

    # Imagen multibanda + reductor de una salida: cada propiedad toma el nombre de su banda.
    bands = [change.d_ndvi, change.d_bsi, terrain.slope, terrain.elevation]
    if confounders is not None:
        bands += [confounders.select("burned"), confounders.select("forest_loss")]
    attributes = ee.Image.cat(bands)
    polygons = attributes.reduceRegions(
        collection=polygons, reducer=ee.Reducer.mean(), scale=scale, crs=WORKING_CRS, tileScale=4
    )
    # Banda y salida con el mismo nombre: la propiedad queda como "score_max" en cualquier caso.
    polygons = (
        change.score.unmask(0)
        .rename("score_max")
        .reduceRegions(
            collection=polygons,
            reducer=ee.Reducer.max().setOutputs(["score_max"]),
            scale=scale,
            crs=WORKING_CRS,
            tileScale=4,
        )
    )
    return polygons.sort("area_m2", False)


def fetch_features(fc: ee.FeatureCollection, limit: int = MAX_DIRECT_FEATURES) -> dict[str, Any]:
    """Trae hasta ``limit`` entidades como GeoJSON (FeatureCollection)."""
    return fc.limit(limit).getInfo()


def safe_task_name(name: str) -> str:
    """Nombre válido para tareas/archivos de Earth Engine (letras, dígitos, ``_ - . ,``; ≤100)."""
    cleaned = re.sub(r"[^A-Za-z0-9_.,:;-]+", "_", name.replace("→", "_")).strip("_")
    return (cleaned or "export")[:100]


@dataclass(frozen=True)
class StartedTask:
    id: str
    description: str


def export_vectors_to_drive(
    fc: ee.FeatureCollection, description: str, folder: str, file_format: str = "SHP"
) -> StartedTask:
    if file_format not in VECTOR_FORMATS:
        raise ValueError(f"Formato no soportado: {file_format}. Use uno de {VECTOR_FORMATS}.")
    name = safe_task_name(description)
    task = ee.batch.Export.table.toDrive(
        collection=fc, description=name, folder=folder, fileNamePrefix=name, fileFormat=file_format
    )
    task.start()
    return StartedTask(task.id, name)


def export_raster_to_drive(
    image: ee.Image, region: ee.Geometry, description: str, folder: str, scale: int = 10
) -> StartedTask:
    """Exporta un ráster (p. ej. el puntaje de confianza) como GeoTIFF en UTM 17N."""
    name = safe_task_name(description)
    task = ee.batch.Export.image.toDrive(
        image=image,
        description=name,
        folder=folder,
        fileNamePrefix=name,
        region=region,
        scale=scale,
        crs=WORKING_CRS,
        maxPixels=1e10,
        fileFormat="GeoTIFF",
    )
    task.start()
    return StartedTask(task.id, name)


def recent_tasks(limit: int = 10) -> list[dict[str, Any]]:
    """Estado de las últimas tareas de exportación de la cuenta."""
    rows = []
    for task in ee.batch.Task.list()[:limit]:
        status = task.status()
        rows.append(
            {
                "descripción": status.get("description"),
                "estado": status.get("state"),
                "tipo": status.get("task_type"),
                "error": status.get("error_message", ""),
            }
        )
    return rows
