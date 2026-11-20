"""Utilidades geométricas sobre GeoJSON (sin dependencias externas)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

GeoJSON = dict[str, Any]


def _iter_positions(coords: Any) -> Iterator[tuple[float, float]]:
    if isinstance(coords, (list, tuple)) and coords and isinstance(coords[0], (int, float)):
        yield float(coords[0]), float(coords[1])
        return
    for item in coords or ():
        yield from _iter_positions(item)


def geometry_of(geojson: GeoJSON) -> GeoJSON:
    """Devuelve la geometría de un Feature/FeatureCollection/Geometry (unión de geometrías)."""
    kind = geojson.get("type")
    if kind == "Feature":
        return geojson["geometry"]
    if kind == "FeatureCollection":
        geoms = [f["geometry"] for f in geojson.get("features", []) if f.get("geometry")]
        if not geoms:
            raise ValueError("La FeatureCollection no contiene geometrías.")
        if len(geoms) == 1:
            return geoms[0]
        return {"type": "GeometryCollection", "geometries": geoms}
    if kind in {"Polygon", "MultiPolygon", "GeometryCollection", "Point", "LineString"}:
        return geojson
    raise ValueError(f"Tipo GeoJSON no soportado: {kind!r}")


def _all_positions(geom: GeoJSON) -> Iterator[tuple[float, float]]:
    if geom.get("type") == "GeometryCollection":
        for g in geom.get("geometries", []):
            yield from _all_positions(g)
    else:
        yield from _iter_positions(geom.get("coordinates"))


def bounds(geojson: GeoJSON) -> tuple[float, float, float, float]:
    """(min_lon, min_lat, max_lon, max_lat)."""
    positions = list(_all_positions(geometry_of(geojson)))
    if not positions:
        raise ValueError("Geometría sin coordenadas.")
    lons, lats = zip(*positions, strict=True)
    return min(lons), min(lats), max(lons), max(lats)


def center(geojson: GeoJSON) -> tuple[float, float]:
    """Centro del rectángulo envolvente como (lat, lon), útil para centrar mapas."""
    min_lon, min_lat, max_lon, max_lat = bounds(geojson)
    return (min_lat + max_lat) / 2, (min_lon + max_lon) / 2


def looks_geographic(geojson: GeoJSON) -> bool:
    """True si las coordenadas parecen lon/lat en grados (y no, p. ej., UTM en metros)."""
    min_lon, min_lat, max_lon, max_lat = bounds(geojson)
    return -180 <= min_lon <= max_lon <= 180 and -90 <= min_lat <= max_lat <= 90
