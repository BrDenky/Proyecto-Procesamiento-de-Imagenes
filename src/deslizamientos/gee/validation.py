"""Validación en Earth Engine: estratos, muestra estratificada, IoU y miniaturas.

La lógica estadística (métricas, ponderación, partición) es pura y vive en
``deslizamientos.domain.validation``; aquí solo se construyen los objetos ``ee`` y se traen
los resultados al cliente.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

import ee

from deslizamientos.domain.iige import IigeSusceptibility
from deslizamientos.domain.quality import YearPair
from deslizamientos.domain.validation import (
    BASE_ATTRIBUTES,
    EXTRA_ATTRIBUTES,
    Stratum,
    ValidationSample,
    assign_split,
    spatial_block,
)
from deslizamientos.gee import confounders as confounders_mod
from deslizamientos.gee import terrain as terrain_mod
from deslizamientos.gee.detection import ChangeResult, recurrence
from deslizamientos.gee.terrain import WORKING_CRS, Terrain

MAX_PIXELS = 1e10


def stratum_image(change: ChangeResult) -> ee.Image:
    """0 = ninguna, 1 = solo A, 2 = A y B; enmascarado donde no hay evidencia."""
    return change.mask_a.add(change.mask_b).rename("stratum").toInt()


def stratum_areas(
    change: ChangeResult, region: ee.Geometry, scale: int = 30
) -> dict[Stratum, float]:
    """Área (km²) de cada estrato dentro de la población evaluable (con datos válidos)."""
    groups = (
        ee.Image.pixelArea()
        .addBands(stratum_image(change))
        .reduceRegion(
            reducer=ee.Reducer.sum().group(groupField=1, groupName="stratum"),
            geometry=region,
            scale=scale,
            maxPixels=MAX_PIXELS,
            tileScale=4,
        )
        .get("groups")
        .getInfo()
    )
    areas = dict.fromkeys(Stratum, 0.0)
    for g in groups or []:
        areas[Stratum(int(g["stratum"]))] = float(g["sum"]) / 1e6
    return areas


def slope_range_code(slope: ee.Image) -> ee.Image:
    """Código de rango de pendiente de ``domain.slope_ranges``; -1 donde no hay dato.

    0 = <15°, 1 = 15–20°, …, 5 = 35–40°, 6 = 40–45° (45° incluido), 7 = >45°.
    """
    code = ee.Image.constant(0)
    for edge in (15, 20, 25, 30, 35, 40):
        code = code.add(slope.gte(edge))
    return code.add(slope.gt(45)).unmask(-1).rename("slope_range").toInt()


def stratum_slope_areas(
    change: ChangeResult, slope: ee.Image, region: ee.Geometry, scale: int = 30
) -> dict[tuple[int, int], float]:
    """Área (km²) con evidencia de cada cruce ``(estrato, código de rango de pendiente)``.

    Se reduce en ``WORKING_CRS``: sin una CRS métrica explícita, Earth Engine evalúa los
    filtros de vecindad (p. ej. ``slope_p90``) en EPSG:4326 y el percentil se degrada a la
    pendiente del propio píxel.
    """
    combined = (
        stratum_image(change)
        .multiply(100)
        .add(slope_range_code(slope).add(1))
        .rename("cruce")
    )
    groups = (
        ee.Image.pixelArea()
        .addBands(combined)
        .reduceRegion(
            reducer=ee.Reducer.sum().group(groupField=1, groupName="cruce"),
            geometry=region,
            scale=scale,
            crs=WORKING_CRS,
            maxPixels=MAX_PIXELS,
            tileScale=4,
        )
        .get("groups")
        .getInfo()
    )
    areas: dict[tuple[int, int], float] = {}
    for g in groups or []:
        stratum, code = divmod(int(g["cruce"]), 100)
        areas[(stratum, code - 1)] = float(g["sum"]) / 1e6
    return areas


def _attributes_image(change: ChangeResult, terrain: Terrain, confounders: ee.Image) -> ee.Image:
    return ee.Image.cat(
        change.score.unmask(0).rename("score"),
        change.deltas.select(["dNDVI", "dNDMI", "dMSAVI", "dBSI"]),
        change.ndvi_pre,
        terrain.slope,
        terrain.elevation,
        confounders.select(["landcover", "burned", "forest_loss"]),
    )


def enrich_samples(
    analysis: Any,
    pair: YearPair,
    series: Sequence[YearPair],
    samples: Sequence[ValidationSample],
    scale: int = 10,
    rain: tuple[Any, Any, int] | None = None,
) -> list[ValidationSample]:
    """Muestrea en una sola petición GEE los atributos de Fase 0 sobre los puntos existentes."""
    if not samples:
        return []
    change = analysis.pair_change(pair)
    all_changes = [analysis.pair_change(p) for p in series] if series else [change]
    rec_a = recurrence([c.mask_a for c in all_changes]).unmask(0).rename("recurrence_a")
    rec_b = recurrence([c.score for c in all_changes]).unmask(0).rename("recurrence_b")
    recovery = (
        change.recovery
        if change.recovery is not None
        else ee.Image.constant(0).toFloat().updateMask(ee.Image(0)).rename("recovery")
    )
    dw_pre = confounders_mod.dynamic_world_probs(
        analysis.aoi, f"{pair.year_from}-01-01", f"{pair.year_from + 1}-01-01", prefix="dw_pre"
    ).select(["dw_pre_crops"], ["dw_crops_pre"])
    dw_pair = confounders_mod.dynamic_world_probs(
        analysis.aoi, f"{pair.year_from}-01-01", f"{pair.year_to + 1}-01-01", prefix="dw_pair"
    ).select(
        ["dw_pair_crops", "dw_pair_grass", "dw_pair_bare"],
        ["dw_crops_pair", "dw_grass_pair", "dw_bare_pair"],
    )

    image = ee.Image.cat(
        terrain_mod.slope_p90(analysis.terrain.slope, 30),
        terrain_mod.slope_max(analysis.terrain.slope, 30),
        terrain_mod.hand(analysis.aoi),
        confounders_mod.jrc_water_occurrence(),
        confounders_mod.jrc_water_mask(20),
        confounders_mod.jrc_water_mask(30),
        dw_pre,
        dw_pair,
        change.d_nbr,
        change.rd_ndvi,
        rec_a,
        rec_b,
        recovery,
        terrain_mod.curvature(analysis.terrain.elevation),
        terrain_mod.tpi(analysis.terrain.elevation, 90),
    )

    fc = ee.FeatureCollection(
        [ee.Feature(ee.Geometry.Point([s.lon, s.lat]), {"sid": s.id}) for s in samples]
    )
    feats = image.reduceRegions(
        collection=fc,
        reducer=ee.Reducer.first(),
        scale=scale,
        crs=WORKING_CRS,
        tileScale=4,
    ).getInfo()["features"]
    by_id = {f["properties"]["sid"]: f["properties"] for f in feats}

    try:
        iige = IigeSusceptibility.load()
        iige_classes = iige.classes_at([(s.lat, s.lon) for s in samples])
    except FileNotFoundError:
        iige_classes = [None] * len(samples)

    enriched: list[ValidationSample] = []
    rain_grid, rain_clim, rain_win = rain if rain is not None else (None, None, 5)
    pair_rain_fn = None
    acc_cache = None
    if rain_grid is not None and rain_clim is not None:
        from deslizamientos.domain.precipitation import pair_rain_summary, rolling_sum

        pair_rain_fn = pair_rain_summary
        acc_cache = rolling_sum(rain_grid.values, rain_win)

    for sample, iige_cls in zip(samples, iige_classes, strict=True):
        props = by_id.get(sample.id, {})
        attrs = dict(sample.attrs)
        for key in EXTRA_ATTRIBUTES:
            if key == "iige_class":
                attrs[key] = float(iige_cls) if iige_cls is not None else attrs.get(key)
            elif key in props:
                attrs[key] = props[key]
        if pair_rain_fn is not None:
            pr_sum = pair_rain_fn(
                rain_grid,
                rain_clim,
                sample.lat,
                sample.lon,
                pair.year_from,
                pair.year_to,
                rain_win,
                _acc_cache=acc_cache,
            )
            attrs["rain5_max_pair"] = pr_sum["max_acc_mm"]
            attrs["rain5_pct_max_pair"] = pr_sum["max_percentile"]
            attrs["rain_days_p95_pair"] = pr_sum["days_over_p95"]
            attrs["rain_anom_pair"] = pr_sum["anomaly_pct"]
        enriched.append(replace(sample, attrs=attrs))
    return enriched


def stratified_sample(
    change: ChangeResult,
    terrain: Terrain,
    confounders: ee.Image,
    region: ee.Geometry,
    n_per_stratum: Mapping[Stratum, int],
    pair_label: str,
    seed: int = 42,
    scale: int = 10,
    block_km: float = 5.0,
    test_fraction: float = 0.5,
) -> list[ValidationSample]:
    """Muestra aleatoria estratificada de puntos (una petición al servidor).

    El tamaño por estrato lo fija el usuario (asignación no proporcional: los estratos
    detectados son raros y se sobremuestrean; la ponderación por área corrige el sesgo).
    """
    image = stratum_image(change).addBands(_attributes_image(change, terrain, confounders))
    classes = [int(h) for h in Stratum]
    points = image.stratifiedSample(
        numPoints=0,
        classBand="stratum",
        region=region,
        scale=scale,
        projection=WORKING_CRS,
        seed=seed,
        classValues=classes,
        classPoints=[int(n_per_stratum.get(Stratum(h), 0)) for h in classes],
        dropNulls=True,
        tileScale=4,
        geometries=True,
    )
    features = points.getInfo()["features"]

    prefix = pair_label.replace("→", "_")
    samples = []
    for i, feature in enumerate(features, start=1):
        lon, lat = feature["geometry"]["coordinates"]
        props = feature["properties"]
        block = spatial_block(lat, lon, block_km)
        samples.append(
            ValidationSample(
                id=f"{prefix}-{i:04d}",
                lat=lat,
                lon=lon,
                stratum=Stratum(int(props["stratum"])),
                attrs={a: props.get(a) for a in BASE_ATTRIBUTES},
                block=block,
                split=assign_split(block, test_fraction, seed),
            )
        )
    return samples


def reference_iou(
    change: ChangeResult,
    reference_geojson: dict[str, Any],
    buffer_m: float = 200,
    scale: int = 10,
) -> dict[str, Any]:
    """IoU = |D ∩ T| / |D ∪ T| entre cada variante (D) y polígonos de referencia (T).

    Se evalúa dentro de los polígonos de referencia ampliados ``buffer_m`` metros: fuera de
    ellos no se sabe si hay deslizamientos no inventariados, por lo que no se cuentan.
    """
    raw_features = (
        reference_geojson.get("features")
        if reference_geojson.get("type") == "FeatureCollection"
        else [{"geometry": reference_geojson.get("geometry", reference_geojson)}]
    )
    geometries = [f["geometry"] for f in raw_features or [] if f.get("geometry")]
    if not geometries:
        raise ValueError("El GeoJSON de referencia no contiene polígonos.")
    reference = ee.FeatureCollection(
        [ee.Feature(ee.Geometry(g, "EPSG:4326", False)) for g in geometries]
    )
    region = reference.geometry(1).buffer(buffer_m, 1)
    truth = ee.Image(0).byte().paint(reference, 1).rename("T")
    area = ee.Image.pixelArea()

    def iou_for(mask: ee.Image) -> ee.Dictionary:
        detected = mask.unmask(0).eq(1)
        sums = ee.Image.cat(
            area.updateMask(detected.And(truth)).rename("inter"),
            area.updateMask(detected.Or(truth)).rename("union"),
            area.updateMask(truth).rename("ref"),
            area.updateMask(detected).rename("det"),
        ).reduceRegion(ee.Reducer.sum(), region, scale, maxPixels=MAX_PIXELS, tileScale=4)
        return ee.Dictionary(sums)

    raw = ee.Dictionary({"A": iou_for(change.mask_a), "B": iou_for(change.mask_b)}).getInfo()
    result: dict[str, Any] = {}
    for variant, sums in raw.items():
        inter, union = float(sums.get("inter") or 0), float(sums.get("union") or 0)
        result[variant] = {
            "iou": None if union == 0 else inter / union,
            "area_referencia_ha": float(sums.get("ref") or 0) / 1e4,
            "area_detectada_ha": float(sums.get("det") or 0) / 1e4,
            "area_comun_ha": inter / 1e4,
        }
    return result


def rgb_thumbnail_url(image: ee.Image, lat: float, lon: float, half_size_m: float = 300) -> str:
    """URL de una miniatura RGB (reflectancia 0–0,3) centrada en el punto."""
    region = ee.Geometry.Point([lon, lat]).buffer(half_size_m).bounds()
    return image.getThumbURL(
        {
            "region": region,
            "dimensions": 256,
            "bands": ["B4", "B3", "B2"],
            "min": 0,
            "max": 0.3,
            "gamma": 1.2,
            "format": "png",
        }
    )


def circle_stats(
    change: ChangeResult,
    points: list[tuple[str, float, float]],  # (id, lat, lon)
    buffer_m: float,
    scale: int = 10,
) -> dict[str, dict[str, Any]]:
    """Para cada círculo de radio ``buffer_m``: evidencia, presencia y área de A/B, ΔNDVI mínimo.

    ``evaluable`` exige datos válidos en al menos la mitad del círculo. Una sola petición.
    """
    if not points:
        return {}
    fc = ee.FeatureCollection(
        [
            ee.Feature(ee.Geometry.Point([lon, lat]).buffer(buffer_m), {"pid": pid})
            for pid, lat, lon in points
        ]
    )
    image = ee.Image.cat(
        change.mask_a.unmask(0).rename("A"),
        change.mask_b.unmask(0).rename("B"),
        change.evidence.unmask(0).rename("evidencia"),
        change.d_ndvi.rename("dNDVI_min"),
    )
    reduced = image.reduceRegions(
        collection=fc,
        reducer=ee.Reducer.max()
        .combine(ee.Reducer.mean(), sharedInputs=True)
        .combine(ee.Reducer.min(), sharedInputs=True),
        scale=scale,
        crs=WORKING_CRS,
        tileScale=4,
    ).getInfo()["features"]

    circle = math.pi * buffer_m**2
    out = {}
    for f in reduced:
        p = f["properties"]
        evidence = p.get("evidencia_mean") or 0.0
        out[str(p["pid"])] = {
            "evidencia_%": round(100 * evidence, 1),
            "evaluable": evidence >= 0.5,
            "detectado_A": bool(p.get("A_max")),
            "detectado_B": bool(p.get("B_max")),
            "area_A_m2": round((p.get("A_mean") or 0.0) * circle),
            "area_B_m2": round((p.get("B_mean") or 0.0) * circle),
            "dNDVI_min": None if p.get("dNDVI_min_min") is None else round(p["dNDVI_min_min"], 3),
        }
    return out


def event_hits(
    change: ChangeResult,
    events: list[Any],  # SngrRecord
    buffer_m: float,
    scale: int = 10,
) -> list[dict[str, Any]]:
    """Por cada evento SNGR: ¿hay píxeles candidatos A/B a ≤ ``buffer_m`` del punto reportado?"""
    stats = circle_stats(change, [(e.id, e.lat, e.lon) for e in events], buffer_m, scale)
    empty = {"evidencia_%": 0.0, "evaluable": False, "detectado_A": False, "detectado_B": False}
    return [
        {
            "sngr_id": e.id,
            "fecha": e.date.isoformat(),
            "tipo": e.type,
            "parroquia": e.parish,
            "sector": e.sector,
            "lat": e.lat,
            "lon": e.lon,
            "metros_via": e.road_m,
            **stats.get(e.id, empty),
        }
        for e in events
    ]


def random_points(region: ee.Geometry, n: int, seed: int = 42) -> list[tuple[str, float, float]]:
    """``n`` puntos uniformes dentro del AOI (una petición)."""
    feats = ee.FeatureCollection.randomPoints(region, n, seed).getInfo()["features"]
    return [
        (f"azar-{i:04d}", f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0])
        for i, f in enumerate(feats, start=1)
    ]


def control_hits(
    change: ChangeResult,
    controls: dict[str, list[tuple[str, float, float]]],  # nombre → puntos
    buffer_m: float,
    scale: int = 10,
) -> dict[str, list[dict[str, Any]]]:
    """Mismo cálculo que ``event_hits`` sobre puntos de control (línea base al azar)."""
    out = {}
    for name, points in controls.items():
        stats = circle_stats(change, points, buffer_m, scale)
        out[name] = [
            {"id": pid, "lat": lat, "lon": lon, **stats[pid]}
            for pid, lat, lon in points
            if pid in stats
        ]
    return out
