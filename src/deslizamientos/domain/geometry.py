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


def _polygons(geom: GeoJSON) -> Iterator[list]:
    """Anillos de cada polígono (lista de anillos) de una geometría cualquiera."""
    kind = geom.get("type")
    if kind == "Polygon":
        yield geom["coordinates"]
    elif kind == "MultiPolygon":
        yield from geom["coordinates"]
    elif kind == "GeometryCollection":
        for g in geom.get("geometries", []):
            yield from _polygons(g)


def outside_mask(geojson: GeoJSON, margin_deg: float = 1.0) -> GeoJSON:
    """Polígono que cubre un rectángulo amplio alrededor del AOI **excepto** el AOI.

    Sirve para oscurecer en el mapa todo lo que queda fuera del cantón: el rectángulo es el
    anillo exterior y el contorno exterior de cada polígono del AOI es un hueco.
    """
    min_lon, min_lat, max_lon, max_lat = bounds(geojson)
    w, s = min_lon - margin_deg, min_lat - margin_deg
    e, n = max_lon + margin_deg, max_lat + margin_deg
    outer = [[w, s], [e, s], [e, n], [w, n], [w, s]]
    holes = [rings[0] for rings in _polygons(geometry_of(geojson)) if rings]
    if not holes:
        raise ValueError("El AOI no contiene polígonos.")
    return {
        "type": "Feature",
        "properties": {},
        "geometry": {"type": "Polygon", "coordinates": [outer, *holes]},
    }
