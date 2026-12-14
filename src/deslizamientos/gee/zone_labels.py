"""Píxeles donde B2 y B2Z discrepan, para etiquetarlos (validación B2 vs B2Z, Anexo A).

B2 y B2Z coinciden en más del 90 % del área detectada, así que la comparación se decide solo
donde discrepan. En vez de vectorizar todo el cantón a 10 m (que agota el tiempo de cómputo de
Earth Engine), se toman **todos** los píxeles en discrepancia por teselas y se agrupan en objetos
en el cliente (``domain.zone_labels.cluster_objects``).

Para que cada tesela no repita la reducción del ruido sobre todo el cantón, los σ se calculan una
sola vez con ``detection.materialized_noise``.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import ee

from deslizamientos.domain.quality import YearPair
from deslizamientos.gee import detection
from deslizamientos.gee.terrain import WORKING_CRS

# Códigos de la imagen de clases
SOLO_B2 = 1
SOLO_B2Z = 2
AMBAS = 3
MAX_PER_TILE = 1_000_000  # sin tope práctico: se toman todos los píxeles


Box = tuple[float, float, float, float]  # x0, y0, x1, y1 (grados)


def _tiles(region: ee.Geometry, n: int) -> list[Box]:
    ring = region.bounds(1).coordinates().get(0).getInfo()
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    dx, dy = (x1 - x0) / n, (y1 - y0) / n
    return [
        (x0 + i * dx, y0 + j * dy, x0 + (i + 1) * dx, y0 + (j + 1) * dy)
        for i in range(n)
        for j in range(n)
    ]


def _split(box: Box) -> list[Box]:
    x0, y0, x1, y1 = box
    xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
    return [(x0, y0, xm, ym), (xm, y0, x1, ym), (x0, ym, xm, y1), (xm, ym, x1, y1)]


def class_image(analysis: Any, pair: YearPair) -> ee.Image:
    """Bandas ``c`` (1 solo B2, 2 solo B2Z, 3 ambas), ``zona``, ``slope``, ``elevation``, ``landcover``."""
    with detection.materialized_noise():
        m2 = analysis.pair_change_b2(pair, use_zones=False).mask_b
        mz = analysis.pair_change_b2(pair, use_zones=True).mask_b
    cls = (
        m2.unmask(0)
        .add(mz.unmask(0).multiply(2))
        .updateMask(m2.mask().Or(mz.mask()))
        .selfMask()
        .rename("c")
        .toInt()
    )
    zones, _ = analysis.zone_layer
    return ee.Image.cat(
        cls,
        zones.rename("zona"),
        analysis.terrain.slope.rename("slope"),
        analysis.terrain.elevation.rename("elevation"),
        analysis.pair_confounders(pair).select("landcover"),
    )


def disagreement_pixels(
    analysis: Any,
    pair: YearPair,
    n_tiles: int = 4,
    controls_per_tile: int = 4,
    seed: int = 20261213,
    workers: int = 8,
) -> list[dict[str, Any]]:
    """Todos los píxeles de 10 m en discrepancia y unos pocos de ``ambas`` (controles).

    Devuelve diccionarios con ``lat``, ``lon``, ``c``, ``zona``, ``slope``, ``elevation`` y
    ``landcover``. Las teselas con más de 5000 píxeles (límite de Earth Engine por petición) se
    parten en cuatro automáticamente.
    """
    img = class_image(analysis, pair)
    aoi = analysis.aoi

    def _one(task: tuple[int, Box, int, int]) -> list[dict[str, Any]]:
        i, box, n_controls, depth = task
        fc = img.stratifiedSample(
            numPoints=0,
            classBand="c",
            region=ee.Geometry.Rectangle(list(box)).intersection(aoi, 1),
            scale=10,
            projection=WORKING_CRS,
            seed=seed + i,
            classValues=[SOLO_B2, SOLO_B2Z, AMBAS],
            classPoints=[MAX_PER_TILE, MAX_PER_TILE, int(n_controls)],
            dropNulls=False,
            tileScale=4,
            geometries=True,
        )
        try:
            feats = fc.getInfo()["features"]
        except ee.EEException as exc:
            # Earth Engine devuelve como mucho 5000 elementos por petición: se parte en 4.
            if "5000" not in str(exc) or depth >= 4:
                raise
            sub = [
                (i * 4 + k + 1, b, max(1, n_controls // 4), depth + 1)
                for k, b in enumerate(_split(box))
            ]
            return [p for s in sub for p in _one(s)]
        out = []
        for f in feats:
            lon, lat = f["geometry"]["coordinates"]
            out.append({"lat": lat, "lon": lon, **f["properties"]})
        return out

    tasks = [
        (i * 1000, box, int(controls_per_tile), 0) for i, box in enumerate(_tiles(aoi, n_tiles))
    ]
    with ThreadPoolExecutor(max_workers=int(workers)) as pool:
        parts = list(pool.map(_one, tasks))
    return [p for part in parts for p in part]
