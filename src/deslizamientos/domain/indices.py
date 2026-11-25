"""Cálculos espectrales y temporales puros (sin Earth Engine)."""

from __future__ import annotations

import math


def _is_valid(value: float | None) -> bool:
    return value is not None and not math.isnan(value) and not math.isinf(value)


def rdndvi(ndvi_pre: float | None, ndvi_post: float | None) -> float | None:
    """ΔNDVI relativo (HazMapper / Scheip y Wegmann, 2021): ``(post - pre) / sqrt(pre + post)``.

    Normaliza la caída por la densidad vegetal inicial. Devuelve ``None`` si ``pre + post <= 0``.
    """
    if not (_is_valid(ndvi_pre) and _is_valid(ndvi_post)):
        return None
    assert ndvi_pre is not None and ndvi_post is not None
    total = ndvi_pre + ndvi_post
    if total <= 0:
        return None
    return (ndvi_post - ndvi_pre) / math.sqrt(total)


def nbr(nir: float | None, swir2: float | None) -> float | None:
    """Índice Normalizado de Área Quemada: ``(B8 - B12) / (B8 + B12)``."""
    if not (_is_valid(nir) and _is_valid(swir2)):
        return None
    assert nir is not None and swir2 is not None
    denom = nir + swir2
    if abs(denom) <= 1e-12:
        return None
    return (nir - swir2) / denom


def dnbr(nbr_pre: float | None, nbr_post: float | None) -> float | None:
    """Diferencia de NBR (Key y Benson, 2006): ``NBR_pre - NBR_post`` (positivo en quemas)."""
    if not (_is_valid(nbr_pre) and _is_valid(nbr_post)):
        return None
    assert nbr_pre is not None and nbr_post is not None
    return nbr_pre - nbr_post


def recovery_fraction(
    ndvi_pre: float | None, ndvi_post: float | None, ndvi_after: float | None
) -> float | None:
    """Fracción de la caída de NDVI recuperada al año posterior ``(after - post) / (pre - post)``."""
    if not (_is_valid(ndvi_pre) and _is_valid(ndvi_post) and _is_valid(ndvi_after)):
        return None
    assert ndvi_pre is not None and ndvi_post is not None and ndvi_after is not None
    lost = ndvi_pre - ndvi_post
    if lost <= 1e-6:
        return None
    return (ndvi_after - ndvi_post) / lost
