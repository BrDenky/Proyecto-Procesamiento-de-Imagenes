"""Endpoints de validación: campañas, puntos ciegos, escritura atómica, deshacer, importar, kappa e IoU."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Query, Response, UploadFile

from deslizamientos.api import demo
from deslizamientos.api.esquemas import (
    ApiError,
    CrearCampanaRequest,
    DeshacerEtiquetaRequest,
    GuardarEtiquetaRequest,
    IouRequest,
    TrabajoResponse,
)
from deslizamientos.api.trabajos import JOB_MANAGER
from deslizamientos.domain.validation import ValidationError
from deslizamientos.servicios import deteccion, validacion
from deslizamientos.servicios.contexto import get_contexto

router = APIRouter(tags=["validacion"])


def _val_dir() -> Path:
    ctx = get_contexto()
    return demo.demo_validation_dir() if ctx.demo_mode else validacion.VALIDATION_DIR


@router.get("/validacion/campanas")
def get_campanas() -> list[dict[str, Any]]:
    ctx = get_contexto()
    return validacion.list_campaigns(ctx.settings, validation_dir=_val_dir())


@router.post("/validacion/campanas", response_model=TrabajoResponse)
def post_crear_campana(body: CrearCampanaRequest) -> TrabajoResponse:
    ctx = get_contexto()
    covs = demo.demo_coverages() if ctx.demo_mode else deteccion.coverages(ctx.settings, ctx.aoi_key)
    try:
        pair = deteccion.resolve_pair(ctx.settings, covs, body.par)
    except ValueError as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc

    vdir = _val_dir()

    def _run(progress, is_cancelled):
        progress(0.2, "Calculando áreas por estrato…")
        if is_cancelled():
            raise RuntimeError("Cancelado")
        if ctx.demo_mode:
            from deslizamientos.domain.validation import Stratum, ValidationSample, samples_to_csv

            samples = [
                ValidationSample(
                    id=f"{body.prefijo}-{i:03d}",
                    lat=round(0.28 + i * 0.01, 6),
                    lon=round(-78.7 + i * 0.01, 6),
                    stratum=Stratum.BOTH if i % 3 == 0 else (Stratum.A_ONLY if i % 3 == 1 else Stratum.NONE),
                    split="prueba" if i % 2 == 0 else "calibracion",
                    attrs={"slope": 25.0 + i, "elevation": 1800.0 + i * 20, "landcover": 10},
                )
                for i in range(1, min(15, body.n_ambas + body.n_solo_a + body.n_ninguna) + 1)
            ]
            stem = f"{body.prefijo}_{pair.year_from}_{pair.year_to}"
            (vdir / f"{stem}.csv").write_text(samples_to_csv(samples), encoding="utf-8")
            progress(1.0, "Campaña creada en modo demostración.")
            return {"id": stem, "total": len(samples)}

        progress(0.4, "Sorteando puntos estratificados en Earth Engine…")
        res = validacion.create_campaign(
            ctx.settings,
            ctx.aoi_key,
            pair,
            prefijo=body.prefijo,
            n_both=body.n_ambas,
            n_a=body.n_solo_a,
            n_none=body.n_ninguna,
            seed=body.semilla,
            block_km=body.bloque_km,
            test_fraction=body.fraccion_prueba,
            validation_dir=vdir,
        )
        progress(1.0, "Campaña generada y guardada.")
        return res

    return JOB_MANAGER.submit("nueva_campana", _run)


@router.get("/validacion/pendiente")
def get_rendimiento_pendiente(
    variante: str = Query(default="B2", pattern="^(B2|A2)$"),
) -> dict[str, Any]:
    """Desempeño de B2 por rangos de pendiente (tablas de ``resultados/experimentos``)."""
    return validacion.slope_range_results(variante)


@router.get("/validacion/{campana}/puntos")
def get_puntos_ciegos(
    campana: str,
    pendientes: int = Query(default=1, ge=0, le=1),
) -> dict[str, Any]:
    try:
        return validacion.get_blind_points(
            campana, only_pending=bool(pendientes), validation_dir=_val_dir()
        )
    except validacion.CampaignNotFoundError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc


@router.put("/validacion/{campana}/puntos/{point_id}")
def put_etiqueta_punto(
    campana: str,
    point_id: str,
    body: GuardarEtiquetaRequest,
) -> dict[str, Any]:
    try:
        return validacion.save_label(
            campana,
            point_id,
            etiqueta=body.etiqueta,
            causa=body.causa,
            interprete=body.interprete,
            notas=body.notas,
            version=body.version,
            validation_dir=_val_dir(),
        )
    except validacion.CampaignNotFoundError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc
    except KeyError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc
    except validacion.LabelConflictError as exc:
        raise ApiError(
            "conflicto_etiqueta",
            str(exc),
            status_code=409,
            detalle={"punto_id": exc.point_id, "esperada": exc.expected, "actual": exc.actual},
        ) from exc
    except ValueError as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc


@router.post("/validacion/{campana}/deshacer")
def post_deshacer(campana: str, body: DeshacerEtiquetaRequest) -> dict[str, Any]:
    try:
        return validacion.undo_last_label(
            campana, interprete=body.interprete, validation_dir=_val_dir()
        )
    except validacion.CampaignNotFoundError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc
    except ValueError as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc


@router.post("/validacion/{campana}/importar")
async def post_importar_csv(campana: str, archivo: Annotated[UploadFile, File(...)]) -> dict[str, Any]:
    raw = await archivo.read()
    try:
        text = raw.decode("utf-8-sig")
        return validacion.import_labels_csv(campana, text, validation_dir=_val_dir())
    except validacion.CampaignNotFoundError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc
    except (ValidationError, UnicodeDecodeError) as exc:
        raise ApiError("entrada_invalida", f"CSV inválido: {exc}", status_code=400) from exc


@router.get("/validacion/{campana}/resultados")
def get_resultados_campana(
    campana: str,
    particion: str = Query(default="prueba"),
    ponderado: bool = Query(default=True),
    indice: str = Query(default="dNDVI"),
    con_contexto: bool = Query(default=True),
) -> dict[str, Any]:
    ctx = get_contexto()
    try:
        return validacion.campaign_results(
            campana,
            ctx.settings,
            particion=particion,
            ponderado=ponderado,
            indice_calibracion=indice,
            con_contexto=con_contexto,
            validation_dir=_val_dir(),
        )
    except validacion.CampaignNotFoundError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc


@router.get("/validacion/{campana}/kappa")
def get_kappa(campana: str) -> dict[str, Any]:
    try:
        return validacion.campaign_kappa(campana, validation_dir=_val_dir())
    except validacion.CampaignNotFoundError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc


@router.post("/validacion/{campana}/kappa")
async def post_kappa_revision2(campana: str, archivo: Annotated[UploadFile, File(...)]) -> dict[str, Any]:
    raw = await archivo.read()
    try:
        text = raw.decode("utf-8-sig")
        return validacion.save_second_review_csv(campana, text, validation_dir=_val_dir())
    except validacion.CampaignNotFoundError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc
    except (ValidationError, UnicodeDecodeError) as exc:
        raise ApiError("entrada_invalida", f"Archivo de segunda revisión inválido: {exc}", status_code=400) from exc


@router.get("/validacion/{campana}/revision2")
def get_descargar_revision2(campana: str, formato: str = Query(default="csv")) -> Response:
    if formato not in ("csv", "kml"):
        raise ApiError("entrada_invalida", "Formato debe ser 'csv' o 'kml'.", status_code=400)
    try:
        content, media, filename = validacion.blind_second_review_export(
            campana, fmt=formato, validation_dir=_val_dir()
        )
    except validacion.CampaignNotFoundError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/validacion/{campana}/iou")
def get_iou_info(campana: str) -> dict[str, Any]:
    try:
        validacion._campaign_files(campana, _val_dir())
    except validacion.CampaignNotFoundError as exc:
        raise ApiError("no_encontrado", str(exc), status_code=404) from exc
    return {
        "campana": campana,
        "descripcion": "Envíe un GeoJSON (EPSG:4326) de polígonos de referencia vía POST para calcular IoU.",
    }


@router.post("/validacion/{campana}/iou")
def post_iou(campana: str, body: IouRequest) -> dict[str, Any]:
    ctx = get_contexto()
    covs = demo.demo_coverages() if ctx.demo_mode else deteccion.coverages(ctx.settings, ctx.aoi_key)
    try:
        pair = deteccion.resolve_pair(ctx.settings, covs, body.par)
    except ValueError as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc
    if ctx.demo_mode:
        return {
            "campana": campana,
            "par": body.par,
            "variantes": {
                "A": {"iou": 0.24, "area_referencia_ha": 4.2, "area_detectada_ha": 9.8, "area_comun_ha": 2.7},
                "B": {"iou": 0.41, "area_referencia_ha": 4.2, "area_detectada_ha": 5.1, "area_comun_ha": 2.7},
            },
        }
    res = validacion.reference_iou(ctx.settings, ctx.aoi_key, pair, body.referencia)
    return {"campana": campana, "par": body.par, "variantes": res}
