"""Pruebas unitarias para métricas de forma y alineación con la pendiente (T22)."""

from __future__ import annotations

import math

import numpy as np
import pytest
import shapely
from pyproj import Transformer
from shapely.geometry import Polygon, mapping

from deslizamientos.domain.shapes import polygon_shape_metrics

_TO_WGS84 = Transformer.from_crs("EPSG:32617", "EPSG:4326", always_xy=True)


def _to_wgs(coords: np.ndarray) -> np.ndarray:
    xs, ys = _TO_WGS84.transform(coords[:, 0], coords[:, 1])
    return np.column_stack([xs, ys])


def _utm_box(x0: float, y0: float, width: float, height: float) -> dict:
    poly = Polygon([(x0, y0), (x0 + width, y0), (x0 + width, y0 + height), (x0, y0 + height)])
    return mapping(shapely.transform(poly, _to_wgs))


def test_rectangle_shape_metrics():
    # Rectángulo 20 m (este-oeste) x 100 m (norte-sur) en Cotacachi UTM
    geom = _utm_box(760_000, 35_000, 20.0, 100.0)
    m = polygon_shape_metrics(geom, aspect_deg=0.0)
    assert m["area_m2"] == pytest.approx(2000.0, rel=1e-2)
    assert m["perimeter_m"] == pytest.approx(240.0, rel=1e-2)
    assert m["elongation"] == pytest.approx(5.0, rel=1e-2)
    assert m["rectangularity"] == pytest.approx(1.0, rel=1e-2)
    assert m["compactness"] == pytest.approx(4 * math.pi * 2000 / 240**2, rel=1e-2)
    # Eje mayor norte-sur (azimut ~0°), pendiente hacia el norte (0°) -> alineación ~0°
    assert m["slope_alignment_deg"] == pytest.approx(0.0, abs=1.0)

    # Si la ladera mira al este (90°), el mismo polígono N-S queda perpendicular (90°)
    m_perp = polygon_shape_metrics(geom, aspect_deg=90.0)
    assert m_perp["slope_alignment_deg"] == pytest.approx(90.0, abs=1.0)


def test_circle_like_polygon_has_high_compactness_and_low_elongation():
    # Cuadrado 50x50 m vs polígono elíptico aproximado
    cx, cy = 760_000, 35_000
    pts = [
        (cx + 40 * math.cos(a), cy + 10 * math.sin(a))
        for a in [i * 2 * math.pi / 32 for i in range(32)]
    ]
    wgs = shapely.transform(Polygon(pts), _to_wgs)
    m = polygon_shape_metrics(mapping(wgs), aspect_deg=90.0)
    assert m["elongation"] == pytest.approx(4.0, rel=0.05)
    assert m["rectangularity"] < 0.85  # elipse < rectángulo (pi/4 ~ 0.785)
    assert m["slope_alignment_deg"] == pytest.approx(0.0, abs=1.5)  # eje mayor E-O (90°)


def test_empty_geometry_returns_none_metrics():
    m = polygon_shape_metrics({})
    assert all(v is None for v in m.values())
