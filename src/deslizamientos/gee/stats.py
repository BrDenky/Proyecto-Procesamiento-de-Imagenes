"""Cálculos que traen resultados al cliente (``getInfo``). Agrupados para minimizar peticiones."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import ee

from deslizamientos.domain.quality import YearCoverage
from deslizamientos.domain.results import PairStats, parse_grouped_areas
from deslizamientos.gee import sentinel2
from deslizamientos.gee.analysis import Analysis
from deslizamientos.gee.detection import ChangeResult

MAX_PIXELS = 1e10
TILE_SCALE = 4  # reparte el cómputo en más teselas para evitar errores de memoria


def year_coverages(analysis: Analysis, years: Sequence[int], scale: int = 60) -> list[YearCoverage]:
    """Diagnóstico de cobertura de todos los años en una sola petición.

    Para la *fracción* de cobertura basta una escala de 60 m; acelera mucho el cálculo.
    """
    min_obs = analysis.settings.calidad.min_obs
    reducer = ee.Reducer.mean().combine(ee.Reducer.median(), sharedInputs=True)

    per_year = {}
    for year in years:
        comp = analysis.annual(year)
        n_obs = comp.select("n_obs")
        stats = ee.Image.cat(
            n_obs.gte(1).rename("any"), n_obs.gte(min_obs).rename("min"), n_obs.rename("nobs")
        ).reduceRegion(
            reducer=reducer,
            geometry=analysis.aoi,
            scale=scale,
            maxPixels=MAX_PIXELS,
            tileScale=TILE_SCALE,
        )
        per_year[str(year)] = ee.Dictionary(stats).set("n_scenes", comp.get("n_scenes"))

    raw: dict[str, dict[str, Any]] = ee.Dictionary(per_year).getInfo()
    result = []
    for year in years:
        values = raw[str(year)]
        cov_any = float(values.get("any_mean") or 0.0)
        result.append(
            YearCoverage(
                year=year,
                n_scenes=int(values.get("n_scenes") or 0),
                coverage_any=cov_any,
                coverage_min_obs=min(float(values.get("min_mean") or 0.0), cov_any),
                median_obs=values.get("nobs_median"),
            )
        )
    return result


def change_stats(change: ChangeResult, region: ee.Geometry, scale: int, label: str) -> PairStats:
    """Áreas de la variante A, de la B por nivel de confianza y sin evidencia (una petición)."""
    area = ee.Image.pixelArea()
    grouped = area.addBands(change.score).reduceRegion(
        reducer=ee.Reducer.sum().group(groupField=1, groupName="score"),
        geometry=region,
        scale=scale,
        maxPixels=MAX_PIXELS,
        tileScale=TILE_SCALE,
    )
    no_evidence = area.updateMask(change.no_evidence).reduceRegion(
        reducer=ee.Reducer.sum(),
        geometry=region,
        scale=scale,
        maxPixels=MAX_PIXELS,
        tileScale=TILE_SCALE,
    )
    variant_a = area.updateMask(change.mask_a).reduceRegion(
        reducer=ee.Reducer.sum(),
        geometry=region,
        scale=scale,
        maxPixels=MAX_PIXELS,
        tileScale=TILE_SCALE,
    )
    raw = ee.Dictionary(
        {
            "groups": grouped.get("groups"),
            "no_evidence": no_evidence.get("area"),
            "variant_a": variant_a.get("area"),
        }
    ).getInfo()
    return PairStats(
        pair_label=label,
        area_km2_by_confidence=parse_grouped_areas(raw.get("groups")),
        no_evidence_km2=float(raw.get("no_evidence") or 0.0) / 1e6,
        persistence_checked=change.persistence_checked,
        variant_a_km2=float(raw.get("variant_a") or 0.0) / 1e6,
    )


def composite_summary(image: ee.Image, region: ee.Geometry, scale: int = 30) -> dict[str, Any]:
    """Escenas y cobertura (fracción con >= 1 observación) de un composite arbitrario."""
    cov = (
        image.select("n_obs")
        .gte(1)
        .reduceRegion(ee.Reducer.mean(), region, scale, maxPixels=MAX_PIXELS, tileScale=TILE_SCALE)
    )
    raw = ee.Dictionary({"n_scenes": image.get("n_scenes"), "coverage": cov.get("n_obs")}).getInfo()
    return {
        "n_scenes": int(raw.get("n_scenes") or 0),
        "coverage": float(raw.get("coverage") or 0.0),
    }


def point_ndvi_series(
    analysis: Analysis, lat: float, lon: float, years: Sequence[int]
) -> dict[str, Any]:
    """NDVI anual (composite) y de cada observación limpia en un punto, en una petición."""
    point = ee.Geometry.Point([lon, lat])
    region = point.buffer(15)
    annual = {
        str(y): analysis.annual(y)
        .select("NDVI")
        .reduceRegion(ee.Reducer.mean(), region, 10)
        .get("NDVI")
        for y in years
    }
    observations = sentinel2.ndvi_observations(
        point, f"{min(years)}-01-01", f"{max(years) + 1}-01-01", analysis.settings.sentinel2
    )
    elevation = analysis.terrain.elevation.reduceRegion(ee.Reducer.mean(), region, 30).get(
        "elevation"
    )
    slope = analysis.terrain.slope.reduceRegion(ee.Reducer.mean(), region, 30).get("slope")
    raw = ee.Dictionary(
        {
            "annual": ee.Dictionary(annual),
            "dates": observations.aggregate_array("date"),
            "ndvi": observations.aggregate_array("ndvi"),
            "elevation": elevation,
            "slope": slope,
        }
    ).getInfo()
    return {
        "annual": {int(y): v for y, v in raw["annual"].items() if v is not None},
        "observations": list(zip(raw["dates"], raw["ndvi"], strict=True)),
        "elevation": raw.get("elevation"),
        "slope": raw.get("slope"),
    }


def sar_scene_counts(n_pre: ee.Number, n_post: ee.Number) -> tuple[int, int]:
    raw = ee.List([n_pre, n_post]).getInfo()
    return int(raw[0]), int(raw[1])
