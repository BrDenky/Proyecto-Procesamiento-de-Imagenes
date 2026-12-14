"""Endpoints de estado, AOI, cobertura anual y pares de la serie."""

from __future__ import annotations

from fastapi import APIRouter

from deslizamientos.api import demo
from deslizamientos.api.esquemas import AoiResponse, CoberturaAnual, EstadoResponse, ParItem
from deslizamientos.domain.geometry import bounds as geo_bounds
from deslizamientos.domain.geometry import center as geo_center
from deslizamientos.domain.geometry import outside_mask
from deslizamientos.domain.quality import classify_years
from deslizamientos.servicios import deteccion
from deslizamientos.servicios.contexto import get_contexto, method_status

router = APIRouter(tags=["estado"])


def _coverages_for_ctx():
    ctx = get_contexto()
    if ctx.demo_mode:
        return demo.demo_coverages()
    return deteccion.coverages(ctx.settings, ctx.aoi_key)


@router.get("/estado", response_model=EstadoResponse)
def get_estado() -> EstadoResponse:
    ctx = get_contexto()
    m = method_status(ctx.settings)
    return EstadoResponse(
        version=m["version"],
        metodo_congelado=m["congelado"],
        huella_metodo=m["huella"],
        diferencias_metodo=m["diferencias"],
        proyecto_gee=ctx.settings.gee.project,
        conexion_gee_ok=ctx.gee_ok,
        gee_error=ctx.gee_error,
        modo_demo=ctx.demo_mode,
        variante_defecto=m["variante_defecto"],
        parametros=m["parametros"],
    )


@router.get("/aoi", response_model=AoiResponse)
def get_aoi() -> AoiResponse:
    ctx = get_contexto()
    aoi = ctx.aoi
    w, s, e, n = geo_bounds(aoi.geojson)
    lat, lon = geo_center(aoi.geojson)
    return AoiResponse(
        descripcion=aoi.description,
        limites=[w, s, e, n],
        centro=[lat, lon],
        geojson=aoi.geojson,
        velo_exterior=outside_mask(aoi.geojson),
    )


@router.get("/cobertura", response_model=list[CoberturaAnual])
def get_cobertura() -> list[CoberturaAnual]:
    ctx = get_contexto()
    covs = _coverages_for_ctx()
    qualities = classify_years(covs, ctx.settings.calidad)
    return [
        CoberturaAnual(
            anio=c.year,
            n_escenas=c.n_scenes,
            cobertura_al_menos_1=round(c.coverage_any, 4),
            cobertura_min_obs=round(c.coverage_min_obs, 4),
            mediana_obs=c.median_obs,
            calidad=qualities[c.year].value,
        )
        for c in covs
    ]


@router.get("/pares", response_model=list[ParItem])
def get_pares() -> list[ParItem]:
    ctx = get_contexto()
    covs = _coverages_for_ctx()
    _, series = deteccion.pairs_series(ctx.settings, covs)
    return [
        ParItem(
            id=f"{p.year_from}-{p.year_to}",
            etiqueta=p.label,
            anio_inicio=p.year_from,
            anio_fin=p.year_to,
            anio_persistencia=p.persistence_year,
            calidad=p.quality.value,
        )
        for p in series
    ]
