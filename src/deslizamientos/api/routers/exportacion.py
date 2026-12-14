"""Endpoints de exportación directa (GPKG, GeoJSON, KML, CSV) y tareas a Google Drive."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response
from shapely.geometry import shape

from deslizamientos.api import demo
from deslizamientos.api.esquemas import (
    ApiError,
    ExportarDriveRequest,
    ExportarRequest,
    TrabajoResponse,
)
from deslizamientos.api.trabajos import JOB_MANAGER
from deslizamientos.servicios import deteccion, exportacion, validacion
from deslizamientos.servicios import sngr as sngr_svc
from deslizamientos.servicios.contexto import get_contexto

router = APIRouter(tags=["exportacion"])


def _filter_features(features: list[dict[str, Any]], filtros: dict[str, Any], geom: dict[str, Any] | None) -> list[dict[str, Any]]:
    out = features
    if geom is not None:
        poly = shape(geom)
        out = [f for f in out if f.get("geometry") and poly.intersects(shape(f["geometry"]))]
    min_area = filtros.get("area_min_m2")
    if min_area is not None:
        out = [f for f in out if (f.get("properties") or {}).get("area_m2", 0) >= float(min_area)]
    min_slope = filtros.get("pendiente_min")
    if min_slope is not None:
        out = [f for f in out if (f.get("properties") or {}).get("slope", 0) >= float(min_slope)]
    confs = filtros.get("confianzas")
    if confs:
        allowed = {int(c) for c in confs}
        out = [f for f in out if int((f.get("properties") or {}).get("score_max") or 0) in allowed]
    zonas = filtros.get("zonas")
    if zonas:
        zset = {int(z) for z in zonas}
        out = [f for f in out if (f.get("properties") or {}).get("zona") in zset]
    return out


@router.post("/exportar")
def post_exportar(body: ExportarRequest) -> Response:
    ctx = get_contexto()
    par_id = body.par or "2019-2020"
    covs = demo.demo_coverages() if ctx.demo_mode else deteccion.coverages(ctx.settings, ctx.aoi_key)
    pair = deteccion.resolve_pair(ctx.settings, covs, par_id)

    metadata = exportacion.build_export_metadata(
        ctx.settings,
        objeto=body.objeto,
        par=par_id,
        variante=body.variante,
        filtros=body.filtros,
    )

    sngr_events_inside: list[dict[str, Any]] | None = None
    is_candidates = True

    if body.objeto == "validacion":
        if not body.campana:
            raise ApiError("entrada_invalida", "Indique 'campana' para exportar validación.", status_code=400)
        vdir = demo.demo_validation_dir() if ctx.demo_mode else validacion.VALIDATION_DIR
        try:
            pts_resp = validacion.get_blind_points(body.campana, only_pending=False, validation_dir=vdir)
        except validacion.CampaignNotFoundError as exc:
            raise ApiError("no_encontrado", str(exc), status_code=404) from exc
        features = [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [p["lon"], p["lat"]]},
                "properties": p,
            }
            for p in pts_resp["puntos"]
        ]
        is_candidates = False
        stem = f"validacion_{body.campana}"
    else:
        if body.candidatos is not None:
            features = body.candidatos
        elif ctx.demo_mode:
            features = demo.demo_candidates(pair, body.variante)["features"]
        else:
            raw = deteccion.candidate_features(
                ctx.settings, ctx.aoi_key, pair, 10, 500.0, 2000, body.variante
            )
            features = deteccion.enrich_candidate_collection(raw, ctx.settings, pair, body.variante)["features"]

        features = _filter_features(features, body.filtros, body.geometria)
        stem = f"{body.objeto}_{body.variante}_{par_id.replace('-', '_')}"

        if body.geometria is not None:
            area_poly = shape(body.geometria)
            sngr_gj = sngr_svc.sngr_events_geojson(ctx.settings, pair)
            sngr_events_inside = [
                f for f in sngr_gj["features"] if area_poly.intersects(shape(f["geometry"]))
            ]

    if body.formato == "gpkg":
        data = exportacion.export_to_gpkg(
            features, metadata, area_geometry=body.geometria, sngr_events=sngr_events_inside
        )
        media = "application/geopackage+sqlite3"
        ext = "gpkg"
    elif body.formato == "geojson":
        data = exportacion.export_to_geojson(features, metadata)
        media = "application/geo+json"
        ext = "geojson"
    elif body.formato == "kml":
        data = exportacion.export_to_kml(features, metadata, name=stem)
        media = "application/vnd.google-earth.kml+xml"
        ext = "kml"
    else:
        data = exportacion.export_to_csv(features, metadata, is_candidates=is_candidates)
        media = "text/csv; charset=utf-8"
        ext = "csv"

    return Response(
        content=data,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{stem}.{ext}"'},
    )


@router.post("/exportar/drive", response_model=TrabajoResponse)
def post_exportar_drive(body: ExportarDriveRequest) -> TrabajoResponse:
    ctx = get_contexto()
    covs = demo.demo_coverages() if ctx.demo_mode else deteccion.coverages(ctx.settings, ctx.aoi_key)
    pair = deteccion.resolve_pair(ctx.settings, covs, body.par)

    def _run(progress, is_cancelled):
        if is_cancelled():
            raise RuntimeError("Cancelado")
        progress(0.3, "Enviando tarea de exportación a Google Earth Engine…")
        if ctx.demo_mode:
            progress(1.0, "Tarea simulada en modo demostración.")
            return {
                "task_id": "DEMO-DRIVE-001",
                "descripcion": f"deslizamientos_{body.tipo}_{body.variante}_{body.par}",
                "carpeta": body.carpeta,
                "estado": "READY",
            }
        if body.tipo == "raster":
            t = exportacion.start_raster_export(ctx.settings, ctx.aoi_key, pair, body.carpeta)
        else:
            t = exportacion.start_vector_export(
                ctx.settings,
                ctx.aoi_key,
                pair,
                body.escala,
                body.area_minima_m2,
                body.carpeta,
                body.formato,
            )
        progress(1.0, f"Tarea iniciada: {t.description}")
        return {"task_id": t.id, "descripcion": t.description, "carpeta": body.carpeta, "estado": "READY"}

    return JOB_MANAGER.submit("exportar_drive", _run)


@router.get("/exportar/drive")
def get_exportar_drive_tasks() -> list[dict[str, Any]]:
    ctx = get_contexto()
    if ctx.demo_mode:
        return [
            {
                "descripción": "deslizamientos_candidatos_B2_2019_2020",
                "estado": "COMPLETED",
                "tipo": "EXPORT_FEATURES",
                "error": "",
            }
        ]
    try:
        return exportacion.tasks(10)
    except Exception:
        return []
