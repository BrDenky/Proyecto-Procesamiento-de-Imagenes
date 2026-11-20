"""Sentinel-1 (radar SAR, banda C): detección de cambio independiente de las nubes.

Complementa a Sentinel-2 donde el diagnóstico de cobertura muestra huecos persistentes
(típicamente la zona de Intag / Chocó). La pérdida de vegetación por un deslizamiento reduce
la retrodispersión de volumen (VH) y cambia la rugosidad (VV).

Limitaciones a tener presentes en la interpretación:

- No se mezclan órbitas ascendentes y descendentes (geometrías de iluminación distintas).
- En laderas orientadas hacia el sensor hay *layover* y en las opuestas *sombra radar*; ahí
  el cambio de retrodispersión no es interpretable. No se corrige el relieve (RTC).
- Desde diciembre de 2021 (falla de Sentinel-1B) hasta la entrada de Sentinel-1C (2025) la
  revisita es menor; revisar el número de imágenes de cada ventana.
"""

from __future__ import annotations

from dataclasses import dataclass

import ee

from deslizamientos.config import Sentinel1Config

S1_GRD = "COPERNICUS/S1_GRD"


@dataclass(frozen=True)
class SarChangeResult:
    d_vh: ee.Image  # dB, post - pre
    d_vv: ee.Image
    candidates: ee.Image  # 1 donde |ΔVH| supera el umbral en pendiente
    n_pre: ee.Number
    n_post: ee.Number


def s1_collection(aoi: ee.Geometry, start: str, end: str, orbit_pass: str) -> ee.ImageCollection:
    """Escenas IW de doble polarización (VV+VH) en una sola dirección de órbita (valores en dB)."""
    return (
        ee.ImageCollection(S1_GRD)
        .filterBounds(aoi)
        .filterDate(start, end)
        .filter(ee.Filter.eq("instrumentMode", "IW"))
        .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
        .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH"))
        .filter(ee.Filter.eq("orbitProperties_pass", orbit_pass))
        .select(["VV", "VH"])
    )


def _median_db(col: ee.ImageCollection, speckle_radius_m: float) -> ee.Image:
    # La mediana es invariante a la transformación logarítmica: mediana(dB) = dB(mediana).
    median = col.median()
    if speckle_radius_m > 0:
        median = median.focalMedian(speckle_radius_m, "circle", "meters")
    return median


def sar_change(
    aoi: ee.Geometry,
    pre: tuple[str, str],
    post: tuple[str, str],
    slope: ee.Image,
    slope_min_deg: float,
    cfg: Sentinel1Config,
) -> SarChangeResult:
    """Cambio de retrodispersión entre dos ventanas ``(inicio, fin_exclusivo)``."""
    col_pre = s1_collection(aoi, *pre, cfg.orbit_pass)
    col_post = s1_collection(aoi, *post, cfg.orbit_pass)
    before = _median_db(col_pre, cfg.speckle_radius_m)
    after = _median_db(col_post, cfg.speckle_radius_m)

    d_vh = after.select("VH").subtract(before.select("VH")).rename("dVH").clip(aoi)
    d_vv = after.select("VV").subtract(before.select("VV")).rename("dVV").clip(aoi)
    candidates = (
        d_vh.abs().gt(cfg.change_db).And(slope.gt(slope_min_deg)).selfMask().rename("sar_candidate")
    )
    return SarChangeResult(d_vh, d_vv, candidates, col_pre.size(), col_post.size())
