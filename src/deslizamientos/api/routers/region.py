"""Endpoints de región (resumen, análisis 10 m en trabajo, perfil) y áreas guardadas."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from shapely.geometry import shape

from deslizamientos.api import demo
from deslizamientos.api.esquemas import (
    ApiError,
    AreaGuardadaRequest,
    RegionAnalisisRequest,
    RegionPerfilRequest,
    RegionResumenRequest,
    TrabajoResponse,
)
from deslizamientos.api.trabajos import JOB_MANAGER
from deslizamientos.servicios import deteccion
from deslizamientos.servicios.contexto import get_contexto

router = APIRouter(tags=["region"])


def _resolve_pair(par: str):
    ctx = get_contexto()
    covs = demo.demo_coverages() if ctx.demo_mode else deteccion.coverages(ctx.settings, ctx.aoi_key)
    try:
        return deteccion.resolve_pair(ctx.settings, covs, par)
    except ValueError as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc


def _validate_polygon(geom: dict[str, Any]) -> None:
    if geom.get("type") not in ("Polygon", "MultiPolygon"):
        raise ApiError(
            "entrada_invalida",
            "La geometría de la región debe ser Polygon o MultiPolygon.",
            status_code=400,
        )
    try:
        s = shape(geom)
        if s.is_empty:
            raise ValueError("Geometría vacía.")
    except Exception as exc:
        raise ApiError("entrada_invalida", f"Geometría inválida: {exc}", status_code=400) from exc


@router.post("/region/resumen")
def post_region_resumen(body: RegionResumenRequest) -> dict[str, Any]:
    _validate_polygon(body.geometria)
    ctx = get_contexto()
    pair = _resolve_pair(body.par)
    if ctx.demo_mode:
        return demo.demo_region_summary(ctx.settings, body.geometria, pair)
    return deteccion.region_summary(ctx.settings, ctx.aoi_key, body.geometria, pair)


@router.post("/region/analisis", response_model=TrabajoResponse)
def post_region_analisis(body: RegionAnalisisRequest) -> TrabajoResponse:
    _validate_polygon(body.geometria)
    ctx = get_contexto()
    pair = _resolve_pair(body.par)
    area_km2 = deteccion.geometry_area_m2(body.geometria) / 1e6
    if area_km2 > deteccion.MAX_REGION_AREA_KM2:
        raise ApiError(
            "region_demasiado_grande",
            f"La región mide {area_km2:.1f} km² y supera el límite de {deteccion.MAX_REGION_AREA_KM2:.0f} km².",
            status_code=422,
            detalle={"area_km2": round(area_km2, 2), "limite_km2": deteccion.MAX_REGION_AREA_KM2},
        )

    def _run(progress, is_cancelled):
        if ctx.demo_mode:
            progress(0.25, "Calculando σ por pendiente en la región…")
            if is_cancelled():
                raise RuntimeError("Cancelado")
            region_poly = shape(body.geometria)
            all_fc = demo.demo_candidates(pair, body.variante)
            inside = [
                f for f in all_fc["features"] if region_poly.intersects(shape(f["geometry"]))
            ]
            progress(0.8, "Vectorizando polígonos a 10 m…")
            st = demo.demo_pair_stats(pair, body.variante)
            progress(1.0, "Análisis de región terminado.")
            return {
                "par": f"{pair.year_from}-{pair.year_to}",
                "variante": body.variante,
                "es_escenario_no_oficial": bool(body.parametros),
                "area_km2": round(area_km2, 3),
                "estadisticas": {
                    "total_km2": round(sum((f["properties"].get("area_m2") or 0) for f in inside) / 1e6, 4),
                    "variante_a_km2": round(st.variant_a_km2 * min(1.0, area_km2 / 100.0), 4),
                    "sin_evidencia_km2": round(st.no_evidence_km2 * min(1.0, area_km2 / 1000.0), 4),
                    "por_confianza_km2": {
                        "baja": round(sum((f["properties"].get("area_m2") or 0) for f in inside if f["properties"].get("score_max") == 1) / 1e6, 4),
                        "media": round(sum((f["properties"].get("area_m2") or 0) for f in inside if f["properties"].get("score_max") == 2) / 1e6, 4),
                        "alta": round(sum((f["properties"].get("area_m2") or 0) for f in inside if f["properties"].get("score_max") == 3) / 1e6, 4),
                    },
                },
                "candidatos": {"type": "FeatureCollection", "features": inside},
            }

        return deteccion.region_analysis(
            ctx.settings,
            ctx.aoi_key,
            body.geometria,
            pair,
            variant=body.variante,
            params_override=body.parametros,
            progress_cb=progress,
            cancel_check=is_cancelled,
        )

    return JOB_MANAGER.submit("region_analisis", _run)


@router.post("/region/perfil")
def post_region_perfil(body: RegionPerfilRequest) -> dict[str, Any]:
    if body.linea.get("type") != "LineString":
        raise ApiError("entrada_invalida", "Se requiere una geometría LineString.", status_code=400)
    ctx = get_contexto()
    pair = _resolve_pair(body.par)
    try:
        if ctx.demo_mode:
            return demo.demo_region_profile(body.linea, pair, n=body.n)
        return deteccion.region_profile(ctx.settings, ctx.aoi_key, body.linea, pair, n=body.n)
    except ValueError as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc


@router.get("/areas")
def get_areas() -> list[dict[str, Any]]:
    ctx = get_contexto()
    folder = demo.demo_areas_dir() if ctx.demo_mode else deteccion.AREAS_DIR
    return deteccion.list_saved_areas(folder)


@router.post("/areas")
def post_area(body: AreaGuardadaRequest) -> dict[str, Any]:
    _validate_polygon(body.geometria)
    ctx = get_contexto()
    folder = demo.demo_areas_dir() if ctx.demo_mode else deteccion.AREAS_DIR
    return deteccion.save_area(body.nombre, body.geometria, folder)


@router.delete("/areas/{area_id}")
def delete_area(area_id: str) -> dict[str, Any]:
    ctx = get_contexto()
    folder = demo.demo_areas_dir() if ctx.demo_mode else deteccion.AREAS_DIR
    if not deteccion.delete_area(area_id, folder):
        raise ApiError("no_encontrado", f"Área {area_id} no encontrada.", status_code=404)
    return {"eliminada": True, "id": area_id}
