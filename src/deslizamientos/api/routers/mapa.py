"""Endpoints de mapa: catálogo de capas, proxy de teselas, terreno DEM, estadísticas y candidatos."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query, Response

from deslizamientos.api import demo
from deslizamientos.api.esquemas import (
    ApiError,
    CapaCatalogo,
    EstadisticasParResponse,
    Variant,
)
from deslizamientos.api.teselas import (
    TILE_CACHE_CONTROL,
    fetch_or_cached_tile,
    tile_intersects_aoi,
)
from deslizamientos.domain.geometry import bounds as geo_bounds
from deslizamientos.servicios import capas, deteccion
from deslizamientos.servicios.contexto import get_contexto

router = APIRouter(tags=["mapa"])


def _resolve_pair(par: str):
    ctx = get_contexto()
    covs = demo.demo_coverages() if ctx.demo_mode else deteccion.coverages(ctx.settings, ctx.aoi_key)
    try:
        return deteccion.resolve_pair(ctx.settings, covs, par), covs
    except ValueError as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc


@router.get("/capas", response_model=list[CapaCatalogo])
def get_capas(
    par: str = Query(default="2019-2020", description="Par de años, p. ej. 2019-2020"),
    vis: str | None = Query(default=None, description="Sobrescrituras de paleta vis en JSON"),
) -> list[CapaCatalogo]:
    ctx = get_contexto()
    pair, covs = _resolve_pair(par)
    _, series = deteccion.pairs_series(ctx.settings, covs)
    vis_overrides = None
    if vis:
        try:
            vis_overrides = json.loads(vis)
        except json.JSONDecodeError as exc:
            raise ApiError("entrada_invalida", f"Parámetro vis inválido: {exc}", status_code=400) from exc

    catalog = capas.build_pair_catalog(
        ctx.settings,
        ctx.aoi_key,
        pair,
        series,
        vis_overrides=vis_overrides,
        demo=ctx.demo_mode,
    )
    return [CapaCatalogo(**item) for item in catalog]


@router.get("/teselas/{capa}/{z}/{x}/{y}.png")
def get_tesela(capa: str, z: int, x: int, y: int) -> Response:
    ctx = get_contexto()
    aoi_bounds = geo_bounds(ctx.aoi.geojson)
    if not tile_intersects_aoi(z, x, y, aoi_bounds):
        return Response(status_code=204, headers={"Cache-Control": TILE_CACHE_CONTROL})

    if ctx.demo_mode:
        png = demo.demo_tile_png(capa, z, x, y)
        return Response(content=png, media_type="image/png", headers={"Cache-Control": TILE_CACHE_CONTROL})

    try:
        data = fetch_or_cached_tile(capa, z, x, y, aoi_bounds)
    except KeyError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc
    if data is None:
        return Response(status_code=204, headers={"Cache-Control": TILE_CACHE_CONTROL})
    return Response(content=data, media_type="image/png", headers={"Cache-Control": TILE_CACHE_CONTROL})


@router.get("/terreno/{z}/{x}/{y}.png")
def get_terreno(z: int, x: int, y: int) -> Response:
    ctx = get_contexto()
    aoi_bounds = geo_bounds(ctx.aoi.geojson)
    if not tile_intersects_aoi(z, x, y, aoi_bounds):
        return Response(status_code=204, headers={"Cache-Control": TILE_CACHE_CONTROL})

    if ctx.demo_mode:
        png = demo.demo_terrarium_tile(z, x, y)
        return Response(content=png, media_type="image/png", headers={"Cache-Control": TILE_CACHE_CONTROL})

    entry = capas.register_terrain_layer(ctx.settings, ctx.aoi_key)
    data = fetch_or_cached_tile(entry.id, z, x, y, aoi_bounds)
    if data is None:
        return Response(status_code=204, headers={"Cache-Control": TILE_CACHE_CONTROL})
    return Response(content=data, media_type="image/png", headers={"Cache-Control": TILE_CACHE_CONTROL})


@router.get("/pares/{par}/estadisticas", response_model=EstadisticasParResponse)
def get_pair_estadisticas(
    par: str,
    variante: Variant = "B2",
) -> EstadisticasParResponse:
    ctx = get_contexto()
    pair, _ = _resolve_pair(par)
    st = (
        demo.demo_pair_stats(pair, variante)
        if ctx.demo_mode
        else deteccion.pair_stats(ctx.settings, ctx.aoi_key, pair, variant=variante)
    )
    return EstadisticasParResponse(
        par=f"{pair.year_from}-{pair.year_to}",
        variante=variante,
        total_km2=round(st.total_km2, 4),
        variante_a_km2=round(st.variant_a_km2, 4),
        sin_evidencia_km2=round(st.no_evidence_km2, 2),
        fraccion_filtrada=None if st.filtered_fraction is None else round(st.filtered_fraction, 4),
        persistencia_verificada=st.persistence_checked,
        por_confianza_km2={c.label: round(a, 4) for c, a in st.area_km2_by_confidence.items()},
    )


@router.get("/pares/{par}/candidatos")
def get_pair_candidatos(
    par: str,
    variante: Variant = "B2",
    escala: int = Query(default=10, ge=10, le=30),
    area_minima_m2: float = Query(default=500.0, ge=0.0, le=100_000.0),
    limite: int = Query(default=2000, ge=1, le=5000),
) -> dict[str, Any]:
    ctx = get_contexto()
    pair, _ = _resolve_pair(par)
    if ctx.demo_mode:
        fc = demo.demo_candidates(pair, variante)
        if area_minima_m2 > 0:
            fc = {
                "type": "FeatureCollection",
                "features": [
                    f for f in fc["features"] if (f["properties"].get("area_m2") or 0) >= area_minima_m2
                ][:limite],
            }
        return fc

    raw = deteccion.candidate_features(
        ctx.settings,
        ctx.aoi_key,
        pair,
        scale=escala,
        min_area_m2=area_minima_m2,
        limit=limite,
        variant=variante,
    )
    return deteccion.enrich_candidate_collection(raw, ctx.settings, pair, variante)
