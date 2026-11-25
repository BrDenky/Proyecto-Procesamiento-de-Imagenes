"""Fase 3 (T22): extrae polígonos, orientación de ladera y métricas de forma + positivos SNGR auxiliares.

Uso:
    .\\.venv\\Scripts\\python.exe resultados/experimentos/fase3_extraer_formas.py
"""

from __future__ import annotations

import csv
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import ee
from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

from deslizamientos.app import services
from deslizamientos.config import PROJECT_ROOT, load_settings
from deslizamientos.domain import sngr
from deslizamientos.domain.iige import IigeSusceptibility
from deslizamientos.domain.quality import (
    Quality,
    YearPair,
    classify_years,
    consecutive_pairs,
    usable_years,
)
from deslizamientos.domain.shapes import polygon_shape_metrics
from deslizamientos.domain.validation import TEST, samples_from_csv
from deslizamientos.gee import session
from deslizamientos.gee import terrain as terrain_mod
from deslizamientos.gee.analysis import Analysis
from deslizamientos.gee.aoi import resolve_aoi
from deslizamientos.precompute import SNGR_LAST_YEAR

_TO_3857 = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)


def _block_5km(lat: float, lon: float) -> str:
    x, y = _TO_3857.transform(lon, lat)
    return f"{math.floor(y / 5000.0)}_{math.floor(x / 5000.0)}"


def _match_polygon(
    lat: float, lon: float, geoms: list[Any], tree: STRtree | None, max_deg: float = 0.0002
) -> int | None:
    if tree is None or not geoms:
        return None
    pt = Point(lon, lat)
    for idx in tree.query(pt):
        if geoms[int(idx)].covers(pt):
            return int(idx)
    best_idx: int | None = None
    best_dist = max_deg
    for idx in tree.query(pt.buffer(max_deg)):
        d = float(geoms[int(idx)].distance(pt))
        if d <= best_dist:
            best_dist = d
            best_idx = int(idx)
    return best_idx


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    settings = load_settings()
    settings_v1 = replace(settings, deteccion=replace(settings.deteccion, variant_mode="B"))
    settings_b2 = replace(settings, deteccion=replace(settings.deteccion, variant_mode="B2"))
    session.initialize(settings.gee.project)
    aoi = resolve_aoi(settings.aoi)
    services.register_aoi(aoi)

    csv_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv"
    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    candidates = [s for s in samples if s.pred_a]

    pair_2019 = YearPair(2019, 2020, Quality.RELIABLE, persistence_year=2021)
    cached_a = services.candidate_features(
        settings_v1, aoi.key, pair_2019, scale=10, min_area_m2=500.0, limit=2000, variant="A"
    )
    feats_a = cached_a.get("features", [])
    geoms_a = [shape(f["geometry"]) for f in feats_a if f.get("geometry")]
    tree_a = STRtree(geoms_a) if geoms_a else None

    terr = terrain_mod.terrain(aoi.to_ee())
    pts_fc = ee.FeatureCollection(
        [ee.Feature(ee.Geometry.Point([s.lon, s.lat]), {"sid": s.id}) for s in candidates]
    )
    aspect_feats = (
        terr.aspect.rename("aspect")
        .reduceRegions(
            collection=pts_fc,
            reducer=ee.Reducer.first(),
            scale=30,
            crs=terrain_mod.WORKING_CRS,
            tileScale=2,
        )
        .getInfo()["features"]
    )
    aspect_by_id = {
        str(f["properties"]["sid"]): f["properties"].get("aspect") for f in aspect_feats
    }

    matched_geom: dict[str, dict[str, Any]] = {}
    matched_src: dict[str, str] = {}
    unmatched = []
    for s in candidates:
        idx = _match_polygon(s.lat, s.lon, geoms_a, tree_a)
        if idx is not None:
            matched_geom[s.id] = feats_a[idx]["geometry"]
            matched_src[s.id] = "cache_A"
        else:
            unmatched.append(s)

    if unmatched:
        analysis_v1 = Analysis(settings_v1, aoi)
        ch_a = analysis_v1.pair_change(pair_2019, variant="A")
        buf_geom = ee.FeatureCollection(
            [ee.Feature(ee.Geometry.Point([s.lon, s.lat]).buffer(350)) for s in unmatched]
        ).geometry()
        vecs = (
            ch_a.mask_a.selfMask()
            .reduceToVectors(
                geometry=buf_geom,
                scale=10,
                geometryType="polygon",
                eightConnected=True,
                bestEffort=True,
                maxPixels=1_000_000,
                crs=terrain_mod.WORKING_CRS,
            )
            .getInfo()
            .get("features", [])
        )
        gee_geoms = [shape(f["geometry"]) for f in vecs if f.get("geometry")]
        gee_tree = STRtree(gee_geoms) if gee_geoms else None
        for s in unmatched:
            idx = _match_polygon(s.lat, s.lon, gee_geoms, gee_tree, max_deg=0.0003)
            if idx is not None:
                matched_geom[s.id] = vecs[idx]["geometry"]
                matched_src[s.id] = "gee_mask_a"
            else:
                matched_src[s.id] = "sin_poligono"

    shape_rows = []
    for s in candidates:
        asp = aspect_by_id.get(s.id)
        geom = matched_geom.get(s.id)
        m = polygon_shape_metrics(geom, aspect_deg=asp) if geom else {}
        shape_rows.append(
            {
                "id": s.id,
                "aspect": None if asp is None else round(float(asp), 2),
                "area_m2": None if m.get("area_m2") is None else round(float(m["area_m2"]), 1),
                "perimeter_m": (
                    None if m.get("perimeter_m") is None else round(float(m["perimeter_m"]), 1)
                ),
                "compactness": (
                    None if m.get("compactness") is None else round(float(m["compactness"]), 4)
                ),
                "elongation": (
                    None if m.get("elongation") is None else round(float(m["elongation"]), 4)
                ),
                "rectangularity": (
                    None
                    if m.get("rectangularity") is None
                    else round(float(m["rectangularity"]), 4)
                ),
                "major_axis_azimuth_deg": (
                    None
                    if m.get("major_axis_azimuth_deg") is None
                    else round(float(m["major_axis_azimuth_deg"]), 2)
                ),
                "slope_alignment_deg": (
                    None
                    if m.get("slope_alignment_deg") is None
                    else round(float(m["slope_alignment_deg"]), 2)
                ),
                "match_source": matched_src.get(s.id, "sin_poligono"),
            }
        )

    out_shapes = PROJECT_ROOT / "resultados" / "experimentos" / "muestra_2019_2020_formas.csv"
    _write_csv(out_shapes, shape_rows)
    n_matched = sum(1 for r in shape_rows if r["elongation"] is not None)
    print(f"Formas extraidas: {n_matched}/{len(candidates)} candidatos -> {out_shapes}")

    # Positivos auxiliares SNGR desde cachés B2 ya generados (0 peticiones GEE adicionales)
    covs = services.coverages(settings, aoi.key)
    qualities = classify_years(covs, settings.calidad)
    default_years = usable_years(qualities, include_caution=True)
    series = consecutive_pairs(qualities, overrides={y: y in default_years for y in qualities})

    test_blocks = {s.block for s in samples if s.split == TEST}
    all_sample_pts = [Point(s.lon, s.lat) for s in samples]
    test_pts = [Point(s.lon, s.lat) for s in samples if s.split == TEST]

    iige = IigeSusceptibility.load()
    records = sngr.load_extract_file(settings.sngr.extract_path())
    aux_rows: list[dict[str, Any]] = []
    seen_poly_keys: set[tuple[str, float, float]] = set()

    for pair in series:
        if pair.year_from > SNGR_LAST_YEAR:
            continue
        events = tuple(sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from, pair.year_to))
        hits = services.sngr_event_hits(settings_b2, aoi.key, pair, events, settings.sngr.buffer_m)
        detected_events = [h for h in hits if h.get("detectado_B") or h.get("detectado_A")]
        if not detected_events:
            continue
        fc_b2 = services.candidate_features(
            settings_b2, aoi.key, pair, scale=10, min_area_m2=500.0, limit=2000, variant="B2"
        )
        feats_b2 = fc_b2.get("features", [])
        if not feats_b2:
            continue
        geoms_b2 = [shape(f["geometry"]) for f in feats_b2 if f.get("geometry")]
        tree_b2 = STRtree(geoms_b2)
        buf_deg = settings.sngr.buffer_m / 111_000.0

        for h in detected_events:
            ev_pt = Point(float(h["lon"]), float(h["lat"]))
            cand_idxs = tree_b2.query(ev_pt.buffer(buf_deg))
            best_idx = None
            best_d = buf_deg
            for idx in cand_idxs:
                d = float(geoms_b2[int(idx)].distance(ev_pt))
                if d <= best_d:
                    best_d = d
                    best_idx = int(idx)
            if best_idx is None:
                continue

            feat = feats_b2[best_idx]
            props = feat.get("properties") or {}
            plat = float(props.get("lat") or h["lat"])
            plon = float(props.get("lon") or h["lon"])
            key = (pair.label, round(plat, 5), round(plon, 5))
            if key in seen_poly_keys:
                continue
            seen_poly_keys.add(key)

            blk = _block_5km(plat, plon)
            # Antileakage estricto: nunca tocar bloques de prueba ni puntos cercanos a prueba/muestra
            if blk in test_blocks:
                continue
            ppt = Point(plon, plat)
            if any(ppt.distance(tp) < 0.005 for tp in test_pts):
                continue
            if any(ppt.distance(sp) < 0.001 for sp in all_sample_pts):
                continue

            sm = polygon_shape_metrics(feat["geometry"], aspect_deg=props.get("aspect"))
            cls_id = iige.class_at(plat, plon)
            aux_rows.append(
                {
                    "id": f"SNGR_{pair.year_from}_{pair.year_to}_{h['sngr_id']}",
                    "lat": plat,
                    "lon": plon,
                    "bloque": blk,
                    "pair": pair.label,
                    "dNDVI": props.get("dNDVI"),
                    "rdNDVI": props.get("rdNDVI"),
                    "dMSAVI": props.get("dMSAVI"),
                    "dNDMI": props.get("dNDMI"),
                    "dBSI": props.get("dBSI"),
                    "dNBR": props.get("dNBR"),
                    "NDVI_pre": props.get("NDVI_pre"),
                    "slope": props.get("slope"),
                    "slope_p90_30m": props.get("slope_p90_30m"),
                    "elevation": props.get("elevation"),
                    "hand": props.get("hand"),
                    "curvature": props.get("curvature"),
                    "tpi": props.get("tpi"),
                    "dw_crops_pair": props.get("dw_crops_pair"),
                    "jrc_occ": props.get("jrc_occ"),
                    "burned": props.get("burned"),
                    "forest_loss": props.get("forest_loss"),
                    "recurrence_a": None,
                    "iige_class": cls_id,
                    "recovery": props.get("recovery"),
                    "elongation": sm.get("elongation"),
                    "compactness": sm.get("compactness"),
                    "rectangularity": sm.get("rectangularity"),
                    "slope_alignment_deg": sm.get("slope_alignment_deg"),
                }
            )

    out_aux = PROJECT_ROOT / "resultados" / "experimentos" / "sngr_aux_features.csv"
    _write_csv(out_aux, aux_rows)
    print(f"Positivos auxiliares SNGR (fuera de prueba): {len(aux_rows)} -> {out_aux}")


if __name__ == "__main__":
    main()
