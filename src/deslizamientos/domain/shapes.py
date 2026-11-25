"""Métricas geométricas de forma y alineación topográfica para polígonos candidatos (T22)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import shape

_TO_UTM = Transformer.from_crs("EPSG:4326", "EPSG:32617", always_xy=True)


def _to_utm_coords(coords: np.ndarray) -> np.ndarray:
    xs, ys = _TO_UTM.transform(coords[:, 0], coords[:, 1])
    return np.column_stack([xs, ys])


def _empty_metrics() -> dict[str, float | None]:
    return {
        "area_m2": None,
        "perimeter_m": None,
        "compactness": None,
        "elongation": None,
        "rectangularity": None,
        "major_axis_azimuth_deg": None,
        "slope_alignment_deg": None,
    }


def polygon_shape_metrics(
    geojson_geometry: Mapping[str, Any], aspect_deg: float | None = None
) -> dict[str, float | None]:
    """Calcula elongación, compacidad, rectangularidad y alineación con la ladera (EPSG:32617).

    ``slope_alignment_deg`` queda en ``[0, 90]`` (0° = eje mayor paralelo a la línea de máxima
    pendiente; 90° = perpendicular, típico de vías o bordes de terraza).
    """
    if not geojson_geometry:
        return _empty_metrics()
    geom = shape(geojson_geometry)
    if geom.is_empty:
        return _empty_metrics()

    proj = shapely.transform(geom, _to_utm_coords)
    area_m2 = float(proj.area)
    perimeter_m = float(proj.length)
    if area_m2 <= 0 or perimeter_m <= 0:
        return _empty_metrics()

    compactness = (4.0 * math.pi * area_m2) / (perimeter_m**2)
    mrr = proj.minimum_rotated_rectangle
    elongation: float | None = None
    rectangularity: float | None = None
    azimuth_deg: float | None = None
    alignment_deg: float | None = None

    if mrr.geom_type == "Polygon":
        coords = list(mrr.exterior.coords)
        if len(coords) >= 4:
            dx1, dy1 = coords[1][0] - coords[0][0], coords[1][1] - coords[0][1]
            dx2, dy2 = coords[2][0] - coords[1][0], coords[2][1] - coords[1][1]
            d1 = math.hypot(dx1, dy1)
            d2 = math.hypot(dx2, dy2)
            major, minor = (d1, d2) if d1 >= d2 else (d2, d1)
            mdx, mdy = (dx1, dy1) if d1 >= d2 else (dx2, dy2)
            if minor > 1e-6:
                elongation = major / minor
            mrr_area = float(mrr.area)
            if mrr_area > 1e-6:
                rectangularity = min(1.0, area_m2 / mrr_area)
            if major > 1e-6:
                azimuth_deg = math.degrees(math.atan2(mdx, mdy)) % 180.0
                if aspect_deg is not None and not math.isnan(aspect_deg):
                    aspect_axis = float(aspect_deg) % 180.0
                    diff = abs(azimuth_deg - aspect_axis)
                    alignment_deg = min(diff, 180.0 - diff)

    return {
        "area_m2": area_m2,
        "perimeter_m": perimeter_m,
        "compactness": compactness,
        "elongation": elongation,
        "rectangularity": rectangularity,
        "major_axis_azimuth_deg": azimuth_deg,
        "slope_alignment_deg": alignment_deg,
    }
