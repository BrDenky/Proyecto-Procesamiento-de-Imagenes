"""Operaciones en Earth Engine para zonificación, histogramas de ruido y variante B2Z.

Extrae variables físicas de malla (§5.1), superpíxeles SNIC (§4.5), histogramas
de ΔNDVI estable (§9.4), imágenes y pesos de transición suave de zonas (§11.1)
y perfiles de umbral a través de fronteras (§12.3).
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

import ee
import geopandas as gpd
import numpy as np
import pandas as pd
from scipy import sparse

from deslizamientos.config import Settings, ZoningConfig
from deslizamientos.domain.quality import YearPair
from deslizamientos.domain.zoning import Grid, _connect_components
from deslizamientos.gee import confounders as confounders_mod
from deslizamientos.gee import sentinel2
from deslizamientos.gee import terrain as terrain_mod
from deslizamientos.gee.detection import STABLE_NDVI_PRE, slope_class
from deslizamientos.gee.terrain import WORKING_CRS

log = logging.getLogger(__name__)

HYBAS_LEVEL6 = "WWF/HydroSHEDS/v1/Basins/hybas_6"
INTERANDEAN_HYBAS_ID = 6060033230


def _with_batch_retry(
    fc_items: Sequence[ee.Feature],
    fn: Callable[[ee.FeatureCollection], Any],
    batch_size: int = 300,
    min_batch: int = 25,
) -> list[dict[str, Any]]:
    """Ejecuta ``reduceRegions`` por lotes con subdivisión automática y reintentos 2/4/8 s."""
    out: list[dict[str, Any]] = []
    idx = 0
    cur_batch = max(min_batch, int(batch_size))
    n = len(fc_items)
    while idx < n:
        end = min(n, idx + cur_batch)
        sub_fc = ee.FeatureCollection(list(fc_items[idx:end]))
        last_exc: Exception | None = None
        feats: list[dict[str, Any]] | None = None
        for attempt in range(3):
            try:
                feats = fn(sub_fc).getInfo()["features"]
                break
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                if cur_batch > min_batch and any(
                    k in msg for k in ("too many", "memory", "timeout", "payload", "limit")
                ):
                    cur_batch = max(min_batch, cur_batch // 2)
                    break
                time.sleep(2 ** (attempt + 1))
        if feats is None:
            if cur_batch > min_batch and end - idx > min_batch:
                cur_batch = max(min_batch, (end - idx) // 2)
                continue
            assert last_exc is not None
            raise last_exc
        out.extend(feats)
        idx = end
    return out


def _clean_observation_ratio(
    aoi: ee.Geometry, settings: Settings, years: Sequence[int]
) -> ee.Image:
    """Fracción ``clean / total`` de observaciones Sentinel-2 con Cloud Score+ ≥ umbral B2."""
    s2_b2 = replace(settings.sentinel2, cs_threshold=settings.variante_b2.cs_threshold)
    cs_thresh = s2_b2.cs_threshold
    scores = ee.ImageCollection(sentinel2.S2_CLOUD_SCORE_PLUS)
    zero = ee.Image.constant(0).toFloat()
    zero_c = zero.rename("c").updateMask(ee.Image(0))
    zero_o = zero.rename("o").updateMask(ee.Image(0))
    clean_total = zero.rename("c")
    obs_total = zero.rename("o")

    for y in years:
        col = sentinel2._scenes(aoi, f"{y}-01-01", f"{y + 1}-01-01", s2_b2).linkCollection(
            scores, ["cs_cdf"]
        )
        yr_clean = (
            col.map(
                lambda img: ee.Image(img)
                .select("cs_cdf")
                .gte(cs_thresh)
                .unmask(0)
                .updateMask(ee.Image(img).select("B4").mask())
                .toFloat()
                .rename("c")
            )
            .merge(ee.ImageCollection([zero_c]))
            .sum()
        )
        yr_obs = (
            col.map(lambda img: ee.Image(img).select("B4").mask().gt(0).toFloat().rename("o"))
            .merge(ee.ImageCollection([zero_o]))
            .sum()
        )
        clean_total = clean_total.add(yr_clean.unmask(0))
        obs_total = obs_total.add(yr_obs.unmask(0))

    return clean_total.divide(obs_total.max(1)).updateMask(obs_total.gt(0)).rename("frac_limpia")


def _annual_ndvi_amplitude(
    aoi: ee.Geometry, settings: Settings, years: Sequence[int]
) -> ee.Image:
    """Media anual de ``P90 - P10`` del NDVI en observaciones limpias (2018–2025)."""
    s2_b2 = replace(settings.sentinel2, cs_threshold=settings.variante_b2.cs_threshold)
    fallback = ee.Image.constant(0).toFloat().rename("ndvi_amp").updateMask(ee.Image(0))
    amp_imgs: list[ee.Image] = []
    for y in years:
        col = (
            sentinel2.cloud_masked_collection(aoi, f"{y}-01-01", f"{y + 1}-01-01", s2_b2)
            .map(lambda img: ee.Image(img).normalizedDifference(["B8", "B4"]).rename("NDVI"))
        )
        q = col.reduce(ee.Reducer.percentile([10, 90]))
        amp = q.select("NDVI_p90").subtract(q.select("NDVI_p10")).rename("ndvi_amp").toFloat()
        amp_imgs.append(amp)
    return ee.ImageCollection(amp_imgs).merge(ee.ImageCollection([fallback])).mean().rename("ndvi_amp")


def _watershed_mask(aoi: ee.Geometry) -> ee.Image:
    """1 = vertiente oriental interandina (Ambi/Mira), 0 = occidental (Intag)."""
    basins = ee.FeatureCollection(HYBAS_LEVEL6).filterBounds(aoi).map(
        lambda f: ee.Feature(f).set(
            "vert",
            ee.Algorithms.If(ee.Number(f.get("HYBAS_ID")).eq(INTERANDEAN_HYBAS_ID), 1, 0),
        )
    )
    return (
        basins.reduceToImage(["vert"], ee.Reducer.first())
        .unmask(0)
        .toFloat()
        .rename("vertiente")
        .clip(aoi)
    )


def physical_stack(
    aoi: ee.Geometry,
    settings: Settings,
    years: Sequence[int] = (2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025),
    include_cloud_ndvi_amp: bool = True,
) -> dict[str, ee.Image]:
    """Construye las capas físicas del AOI agrupadas por reductor para ``reduceRegions``."""
    terr = terrain_mod.terrain(aoi)
    aspect_rad = terr.aspect.multiply(math.pi / 180.0)
    slope_rad = terr.slope.multiply(math.pi / 180.0)
    slope_w = slope_rad.sin()
    northness = aspect_rad.cos().multiply(slope_w).rename("northness")
    eastness = aspect_rad.sin().multiply(slope_w).rename("eastness")
    rugosidad = (
        terr.elevation.reduceNeighborhood(ee.Reducer.stdDev(), ee.Kernel.square(45, "meters"))
        .rename("rugosidad")
        .toFloat()
    )
    tpi_img = terrain_mod.tpi(terr.elevation, 90).rename("tpi_med")
    hand_img = terrain_mod.hand(aoi).rename("hand_med")
    water_flag = confounders_mod.jrc_water_occurrence().gt(50).toFloat().rename("water_flag")
    vert_img = _watershed_mask(aoi)

    s2_b2 = replace(settings.sentinel2, cs_threshold=settings.variante_b2.cs_threshold)
    annuals = [sentinel2.annual_composite(aoi, y, s2_b2) for y in years]
    nobs_med = ee.ImageCollection([c.select("n_obs") for c in annuals]).median().rename("nobs_med")
    ndvi_med = ee.ImageCollection([c.select("NDVI") for c in annuals]).median().rename("ndvi_med")

    y0, y1 = min(years), max(years)
    dw_bands = ["trees", "crops", "grass", "bare", "built"]
    dw_names = [f"dw_{b}" for b in dw_bands]
    dw_mean = (
        ee.ImageCollection(confounders_mod.DYNAMIC_WORLD)
        .filterBounds(aoi)
        .filterDate(f"{y0}-01-01", f"{y1 + 1}-01-01")
        .select(dw_bands)
        .mean()
        .rename(dw_names)
        .toFloat()
    )

    mean_img = ee.Image.cat(
        terr.slope.rename("pend_media"),
        rugosidad,
        northness,
        eastness,
        water_flag,
        dw_mean,
        vert_img,
    )
    med_img = ee.Image.cat(
        terr.elevation.rename("elev_med"),
        tpi_img,
        hand_img,
        nobs_med,
        ndvi_med,
    )
    pct_img = ee.Image.cat(
        terr.elevation.rename("elev"),
        terr.slope.rename("pend"),
    )
    result = {"mean": mean_img, "median": med_img, "pct": pct_img}
    if include_cloud_ndvi_amp:
        result["coarse"] = ee.Image.cat(
            _clean_observation_ratio(aoi, settings, years),
            _annual_ndvi_amplitude(aoi, settings, years),
        )
    return result


def cell_features(
    grid: Grid,
    settings: Settings,
    aoi: ee.Geometry,
    years: tuple[int, ...] = (2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025),
    batch_size: int = 300,
) -> pd.DataFrame:
    """Extrae variables físicas §5.1 desde Earth Engine por lotes sobre las celdas de ``grid``."""
    stack = physical_stack(aoi, settings, years, include_cloud_ndvi_amp=True)
    cells_wgs = grid.cells.to_crs("EPSG:4326")
    fc_items = [
        ee.Feature(ee.Geometry(row.geometry.__geo_interface__, "EPSG:4326", False), {"cell_id": str(row.cell_id)})
        for row in cells_wgs.itertuples(index=False)
    ]

    def _run_reduce(img: ee.Image, reducer: ee.Reducer, scale: int, cur_bs: int) -> dict[str, dict]:
        feats = _with_batch_retry(
            fc_items,
            lambda sub: img.reduceRegions(
                collection=sub,
                reducer=reducer,
                scale=scale,
                crs=WORKING_CRS,
                tileScale=4,
            ),
            batch_size=cur_bs,
        )
        return {str(f["properties"]["cell_id"]): f["properties"] for f in feats}

    log.info("Extrayendo variables medias/medianas para %d celdas…", len(fc_items))
    mean_map = _run_reduce(stack["mean"], ee.Reducer.mean(), 30, batch_size)
    med_map = _run_reduce(stack["median"], ee.Reducer.median(), 30, batch_size)
    pct_map = _run_reduce(stack["pct"], ee.Reducer.percentile([5, 90, 95]), 30, batch_size)
    coarse_map = _run_reduce(stack["coarse"], ee.Reducer.mean(), 100, batch_size)

    rows: list[dict[str, Any]] = []
    for row in grid.cells.itertuples(index=False):
        cid = str(row.cell_id)
        m1 = mean_map.get(cid, {})
        m2 = med_map.get(cid, {})
        m3 = pct_map.get(cid, {})
        m4 = coarse_map.get(cid, {})
        p5 = m3.get("elev_p5")
        p95 = m3.get("elev_p95")
        elev_rango = (float(p95) - float(p5)) if (p5 is not None and p95 is not None) else None
        vert_raw = m1.get("vertiente")
        rows.append(
            {
                "cell_id": cid,
                "elev_med": m2.get("elev_med"),
                "elev_rango": elev_rango,
                "pend_media": m1.get("pend_media"),
                "pend_p90": m3.get("pend_p90"),
                "rugosidad": m1.get("rugosidad"),
                "northness": m1.get("northness"),
                "eastness": m1.get("eastness"),
                "tpi_med": m2.get("tpi_med"),
                "hand_med": m2.get("hand_med"),
                "frac_limpia": m4.get("frac_limpia"),
                "nobs_med": m2.get("nobs_med"),
                "ndvi_med": m2.get("ndvi_med"),
                "ndvi_amp": m4.get("ndvi_amp"),
                "dw_trees": m1.get("dw_trees"),
                "dw_crops": m1.get("dw_crops"),
                "dw_grass": m1.get("dw_grass"),
                "dw_bare": m1.get("dw_bare"),
                "dw_built": m1.get("dw_built"),
                "vertiente": 1 if (vert_raw is not None and float(vert_raw) >= 0.5) else 0,
                "water_frac": m1.get("water_flag") or 0.0,
            }
        )
    return pd.DataFrame(rows)


def snic_superpixels(
    aoi: ee.Geometry,
    settings: Settings,
    df_cells: pd.DataFrame,
    grid: Grid,
    size: int = 10,
    compactness: float = 1.0,
) -> tuple[gpd.GeoDataFrame, sparse.csr_matrix, np.ndarray]:
    """Segmenta el AOI con SNIC a 90 m y asigna cada celda de ``grid`` a su superpíxel."""
    terr = terrain_mod.terrain(aoi)
    s2_b2 = replace(settings.sentinel2, cs_threshold=settings.variante_b2.cs_threshold)
    ndvi_med = (
        ee.ImageCollection([sentinel2.annual_composite(aoi, y, s2_b2).select("NDVI") for y in range(2019, 2026)])
        .median()
        .rename("ndvi")
    )
    img = (
        ee.Image.cat(
            terr.elevation.divide(1000.0).rename("elev_km"),
            terr.slope.divide(30.0).rename("slope_n"),
            ndvi_med,
            _watershed_mask(aoi),
        )
        .reproject(crs=WORKING_CRS, scale=90)
        .clip(aoi)
    )
    snic = (
        ee.Algorithms.Image.Segmentation.SNIC(
            image=img,
            size=int(size),
            compactness=float(compactness),
            connectivity=8,
            neighborhoodSize=int(2 * size),
        )
        .select("clusters")
        .toInt32()
        .reproject(crs=WORKING_CRS, scale=90)
    )

    vec = snic.reduceToVectors(
        geometry=aoi,
        scale=90,
        geometryType="polygon",
        eightConnected=True,
        maxPixels=1e9,
        bestEffort=True,
    ).map(lambda f: ee.Feature(f).simplify(90))
    feats = vec.getInfo()["features"]
    from shapely.geometry import shape

    sp_geoms = [shape(f["geometry"]) for f in feats]
    sp_ids = [int(f["properties"].get("label", i)) for i, f in enumerate(feats)]
    sp_gdf = gpd.GeoDataFrame({"sp_id": sp_ids, "geometry": sp_geoms}, crs="EPSG:4326").to_crs(WORKING_CRS)
    sp_gdf = sp_gdf.dissolve(by="sp_id", as_index=False)

    # Asociar celdas al superpíxel que contiene su centroide (o más cercano) y promediar variables de celda
    c_cent = gpd.GeoDataFrame(
        {"cell_idx": np.arange(len(grid.cells)), "geometry": grid.cells.geometry.centroid},
        crs=WORKING_CRS,
    )
    joined = gpd.sjoin(c_cent, sp_gdf[["sp_id", "geometry"]], how="left", predicate="within")
    joined = joined.drop_duplicates(subset=["cell_idx"]).sort_values("cell_idx")

    sp_xs = sp_gdf.geometry.centroid.x.to_numpy(dtype=float)
    sp_ys = sp_gdf.geometry.centroid.y.to_numpy(dtype=float)
    c_xs = grid.cells.geometry.centroid.x.to_numpy(dtype=float)
    c_ys = grid.cells.geometry.centroid.y.to_numpy(dtype=float)
    sp_id_to_pos = {int(sid): pos for pos, sid in enumerate(sp_gdf["sp_id"])}

    cell_to_sp = np.empty(len(grid.cells), dtype=int)
    for idx, sp_val in enumerate(joined["sp_id"]):
        if pd.notna(sp_val) and int(sp_val) in sp_id_to_pos:
            cell_to_sp[idx] = sp_id_to_pos[int(sp_val)]
        else:
            d2 = (sp_xs - c_xs[idx]) ** 2 + (sp_ys - c_ys[idx]) ** 2
            cell_to_sp[idx] = int(np.argmin(d2))

    # Conservar solo superpíxeles que recibieron al menos 1 celda y reindexar 0..S-1
    used_pos = sorted(set(cell_to_sp.tolist()))
    pos_remap = {old: new for new, old in enumerate(used_pos)}
    cell_to_sp = np.array([pos_remap[p] for p in cell_to_sp], dtype=int)
    sp_gdf = sp_gdf.iloc[used_pos].reset_index(drop=True)

    # Vecindad de superpíxeles por intersección + reparación de componentes aislados
    s_geoms = sp_gdf.geometry.tolist()
    e_r, e_c = [], []
    sindex = sp_gdf.sindex
    for i, gi in enumerate(s_geoms):
        for j in sindex.intersection(gi.bounds):
            if i < j and gi.intersects(s_geoms[j]):
                e_r.extend([i, j])
                e_c.extend([j, i])
    W_sp, _ = _connect_components(
        e_r,
        e_c,
        sp_gdf.geometry.centroid.x.to_numpy(dtype=float),
        sp_gdf.geometry.centroid.y.to_numpy(dtype=float),
    )

    # Promediar df_cells por superpíxel
    sp_gdf["cell_to_sp"] = np.arange(len(sp_gdf))
    del df_cells
    return sp_gdf, W_sp, cell_to_sp


def export_noise_histograms(
    analysis: Any,
    grid: Grid,
    pair: YearPair,
    batch_size: int = 200,
) -> np.ndarray:
    """Exporta histogramas ``[n_cells, 6, 120]`` de ΔNDVI estable a 30 m (§9.4)."""
    b2 = analysis.settings.variante_b2
    pre = analysis.annual_b2(pair.year_from)
    post = analysis.annual_b2(pair.year_to)
    valid = pre.select("n_obs").gte(b2.min_obs).And(post.select("n_obs").gte(b2.min_obs))
    d_ndvi = post.select("NDVI").subtract(pre.select("NDVI")).rename("dNDVI")
    ndvi_pre = pre.select("NDVI")

    stable = (
        valid.And(ndvi_pre.gt(STABLE_NDVI_PRE))
        .And(confounders_mod.forest_loss(pair.year_from, pair.year_to).Not())
        .And(analysis.pair_burned(pair).Not())
        .And(confounders_mod.jrc_water_mask(b2.jrc_water_margin_m).Not())
        .And(analysis.pair_dw_crops(pair).unmask(0).lt(min(0.3, b2.dw_crops_max)))
    )
    clamped = d_ndvi.updateMask(stable).max(-0.5999).min(0.5999).rename("dNDVI")
    img = clamped.addBands(slope_class(analysis.terrain.slope))
    reducer = ee.Reducer.fixedHistogram(-0.6, 0.6, 120).group(groupField=1, groupName="cls")

    cells_wgs = grid.cells.to_crs("EPSG:4326")
    cid_to_idx = {str(cid): idx for idx, cid in enumerate(grid.cells["cell_id"])}
    fc_items = [
        ee.Feature(
            ee.Geometry(row.geometry.__geo_interface__, "EPSG:4326", False),
            {"cell_id": str(row.cell_id)},
        )
        for row in cells_wgs.itertuples(index=False)
    ]

    log.info("Exportando histogramas de ruido 30 m para %s (%d celdas)…", pair.label, len(fc_items))
    feats = _with_batch_retry(
        fc_items,
        lambda sub: img.reduceRegions(
            collection=sub,
            reducer=reducer,
            scale=30,
            crs=WORKING_CRS,
            tileScale=4,
        ),
        batch_size=batch_size,
        min_batch=20,
    )

    counts = np.zeros((len(grid.cells), 6, 120), dtype=np.int64)
    for f in feats:
        props = f["properties"]
        ci = cid_to_idx.get(str(props["cell_id"]))
        if ci is None:
            continue
        for grp in props.get("groups") or []:
            sc = int(grp["cls"])
            if not (0 <= sc < 6):
                continue
            for edge_val, cnt in grp.get("histogram") or []:
                bi = round((float(edge_val) - (-0.6)) / 0.01)
                if 0 <= bi < 120:
                    counts[ci, sc, bi] = round(float(cnt))
    return counts


# ---------------------------------------------------------------------------
# Operación Z8: FeatureCollection, imagen de zonas, pesos y perfiles de frontera
# ---------------------------------------------------------------------------


def zones_feature_collection(cfg: ZoningConfig) -> tuple[ee.FeatureCollection, int]:
    """Lee el GeoJSON local, simplifica a 30 m y devuelve ``(FeatureCollection, n_zones)``."""
    path = cfg.path()
    if not path.exists():
        raise FileNotFoundError(f"No existe archivo de zonificación: {path}")
    gdf = gpd.read_file(path).to_crs(WORKING_CRS)
    if cfg.campo_zona not in gdf.columns:
        raise KeyError(f"El GeoJSON no tiene el campo '{cfg.campo_zona}'.")
    gdf[cfg.campo_zona] = gdf[cfg.campo_zona].astype(int)
    gdf["geometry"] = gdf.geometry.simplify(30.0, preserve_topology=True)
    gdf_wgs = gdf.to_crs("EPSG:4326")
    feats = [
        ee.Feature(
            ee.Geometry(row.geometry.__geo_interface__, "EPSG:4326", False),
            {cfg.campo_zona: int(getattr(row, cfg.campo_zona))},
        )
        for row in gdf_wgs.itertuples(index=False)
    ]
    n_zones = int(gdf_wgs[cfg.campo_zona].nunique())
    return ee.FeatureCollection(feats), n_zones


def zone_image(cfg: ZoningConfig, aoi: ee.Geometry) -> tuple[ee.Image, int]:
    """Rasteriza las zonas ``1..K`` a 30 m en UTM 17N rellenando bordes con ``focalMode``."""
    fc, n_zones = zones_feature_collection(cfg)
    raw = fc.reduceToImage([cfg.campo_zona], ee.Reducer.first()).reproject(crs=WORKING_CRS, scale=30)
    filled = raw.unmask(raw.focalMode(150, "square", "meters")).unmask(1).toUint8().rename("zone")
    return filled.clip(aoi), n_zones


def zone_weights(zones: ee.Image, n_zones: int, transition_m: float) -> ee.Image:
    """Bandas ``w_1..w_K`` que suman 1 en cada píxel (``transition_m=0`` equivale a one-hot)."""
    bands = [zones.eq(z).toFloat().rename(f"w_{z}") for z in range(1, int(n_zones) + 1)]
    raw = ee.Image.cat(bands)
    if transition_m <= 0:
        return raw
    radius = float(transition_m) / 2.0
    # Se calcula en la malla de 30 m de las zonas: a 10 m el núcleo de 500 m promedia ~7800
    # píxeles por píxel y la detección B2Z agota el tiempo de Earth Engine. Las zonas ya están
    # rasterizadas a 30 m, así que no se pierde detalle.
    smoothed = (
        raw.reproject(crs=WORKING_CRS, scale=30)
        .reduceNeighborhood(
            reducer=ee.Reducer.mean(),
            kernel=ee.Kernel.circle(radius, "meters"),
            skipMasked=False,
        )
        .reproject(crs=WORKING_CRS, scale=30)
        .rename([f"w_{z}" for z in range(1, int(n_zones) + 1)])
    )
    tot = smoothed.reduce(ee.Reducer.sum()).max(1e-6)
    return smoothed.divide(tot).rename([f"w_{z}" for z in range(1, int(n_zones) + 1)]).toFloat()


def threshold_profiles(
    threshold_img: ee.Image,
    zones_gdf: gpd.GeoDataFrame,
    campo_zona: str = "zona",
    offset_m: float = 250.0,
    spacing_m: float = 500.0,
) -> pd.DataFrame:
    """Muestrea el umbral a ±``offset_m`` perpendicular a cada frontera interna cada ``spacing_m``."""
    z_utm = zones_gdf.to_crs(WORKING_CRS)
    geoms = z_utm.geometry.tolist()
    z_vals = z_utm[campo_zona].astype(int).tolist()
    feats: list[ee.Feature] = []
    meta: list[dict[str, Any]] = []
    pid = 0

    for i in range(len(geoms)):
        for j in range(i + 1, len(geoms)):
            inter = geoms[i].boundary.intersection(geoms[j].boundary)
            if inter.is_empty or inter.length < spacing_m:
                continue
            lines = (
                list(inter.geoms)
                if hasattr(inter, "geoms")
                else [inter]
            )
            for ln in lines:
                if ln.length < 50.0:
                    continue
                n_pts = max(1, int(ln.length // spacing_m))
                for step in range(1, n_pts + 1):
                    d = min(ln.length - 10.0, step * spacing_m - 0.5 * spacing_m)
                    d0 = max(0.0, d - 10.0)
                    d1 = min(ln.length, d + 10.0)
                    p0, p1 = ln.interpolate(d0), ln.interpolate(d1)
                    tx, ty = p1.x - p0.x, p1.y - p0.y
                    norm = math.hypot(tx, ty)
                    if norm <= 1e-6:
                        continue
                    nx, ny = -ty / norm, tx / norm
                    pm = ln.interpolate(d)
                    pa_utm = (pm.x + offset_m * nx, pm.y + offset_m * ny)
                    pb_utm = (pm.x - offset_m * nx, pm.y - offset_m * ny)
                    # Verificar cuál lado pertenece a zona i vs j
                    from shapely.geometry import Point

                    pt_a, pt_b = Point(pa_utm), Point(pb_utm)
                    if geoms[j].contains(pt_a) and geoms[i].contains(pt_b):
                        pa_utm, pb_utm = pb_utm, pa_utm
                        pt_a, pt_b = pt_b, pt_a

                    pts_wgs = gpd.GeoSeries([pt_a, pt_b], crs=WORKING_CRS).to_crs("EPSG:4326")
                    wa, wb = pts_wgs.iloc[0], pts_wgs.iloc[1]
                    feats.append(ee.Feature(ee.Geometry.Point([wa.x, wa.y]), {"pid": f"a_{pid}"}))
                    feats.append(ee.Feature(ee.Geometry.Point([wb.x, wb.y]), {"pid": f"b_{pid}"}))
                    meta.append(
                        {
                            "pid": pid,
                            "zona_a": z_vals[i],
                            "zona_b": z_vals[j],
                            "lon_a": wa.x,
                            "lat_a": wa.y,
                            "lon_b": wb.x,
                            "lat_b": wb.y,
                        }
                    )
                    pid += 1

    if not feats:
        return pd.DataFrame(
            columns=["pid", "zona_a", "zona_b", "umbral_a", "umbral_b", "lon_a", "lat_a", "lon_b", "lat_b"]
        )

    band_name = threshold_img.bandNames().get(0).getInfo()
    sampled = _with_batch_retry(
        feats,
        lambda sub: threshold_img.reduceRegions(
            collection=sub,
            reducer=ee.Reducer.first(),
            scale=30,
            crs=WORKING_CRS,
        ),
        batch_size=400,
    )
    vals = {
        str(f["properties"]["pid"]): f["properties"].get("first", f["properties"].get(band_name))
        for f in sampled
    }
    out_rows: list[dict[str, Any]] = []
    for m in meta:
        va = vals.get(f"a_{m['pid']}")
        vb = vals.get(f"b_{m['pid']}")
        if va is None or vb is None:
            continue
        out_rows.append({**m, "umbral_a": float(va), "umbral_b": float(vb)})
    return pd.DataFrame(out_rows)
