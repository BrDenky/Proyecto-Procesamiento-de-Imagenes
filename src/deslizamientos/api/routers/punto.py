"""Endpoints de punto (serie NDVI, contexto) e imágenes (Wayback y miniaturas Sentinel-2)."""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Query, Response

from deslizamientos.api import demo
from deslizamientos.api.esquemas import ApiError
from deslizamientos.servicios import deteccion, imagenes, series
from deslizamientos.servicios.contexto import get_contexto

router = APIRouter(tags=["punto"])


def _resolve_pair(par: str):
    ctx = get_contexto()
    covs = demo.demo_coverages() if ctx.demo_mode else deteccion.coverages(ctx.settings, ctx.aoi_key)
    try:
        return deteccion.resolve_pair(ctx.settings, covs, par)
    except ValueError as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc


@router.get("/punto/serie")
def get_punto_serie(
    lat: float = Query(ge=-90.0, le=90.0),
    lon: float = Query(ge=-180.0, le=180.0),
) -> dict[str, Any]:
    ctx = get_contexto()
    raw = (
        demo.demo_point_series(lat, lon)
        if ctx.demo_mode
        else series.point_series(ctx.settings, ctx.aoi_key, lat, lon)
    )
    return {
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "altitud_m": raw.get("elevation"),
        "pendiente_deg": raw.get("slope"),
        "anual": [{"anio": int(y), "ndvi": round(float(v), 4)} for y, v in sorted(raw.get("annual", {}).items())],
        "observaciones": [{"fecha": d, "ndvi": round(float(v), 4)} for d, v in raw.get("observations", [])],
    }


@router.get("/punto/contexto")
def get_punto_contexto(
    lat: float = Query(ge=-90.0, le=90.0),
    lon: float = Query(ge=-180.0, le=180.0),
    par: str = Query(default="2019-2020"),
) -> dict[str, Any]:
    ctx = get_contexto()
    pair = _resolve_pair(par)
    if ctx.demo_mode:
        return demo.demo_point_context(ctx.settings, lat, lon, pair)
    return series.point_context(ctx.settings, ctx.aoi_key, lat, lon, pair)


@router.get("/imagenes/wayback")
def get_wayback_captures(
    lat: float = Query(ge=-90.0, le=90.0),
    lon: float = Query(ge=-180.0, le=180.0),
    desde: int = Query(default=2016, ge=2014, le=2030),
    hasta: int = Query(default=date.today().year, ge=2014, le=2035),
) -> dict[str, Any]:
    ctx = get_contexto()
    rlat, rlon = round(lat, 6), round(lon, 6)
    if ctx.demo_mode:
        caps = demo.demo_wayback_captures(rlat, rlon)
        return {
            "lat": rlat,
            "lon": rlon,
            "capturas": [
                {
                    **c,
                    "recorte_url": f"/api/imagenes/wayback/recorte?url={quote(c['tile_url'], safe='')}&lat={rlat}&lon={rlon}",
                }
                for c in caps
            ],
        }

    from deslizamientos.imagery import wayback

    try:
        raw_caps = [
            c
            for c in imagenes.wayback_captures(rlat, rlon, desde, hasta)
            if c.resolution_m <= 1.2
        ]
    except wayback.WaybackError:
        raw_caps = []
    return {
        "lat": rlat,
        "lon": rlon,
        "capturas": [
            {
                "fecha": c.date.isoformat(),
                "resolucion_m": c.resolution_m,
                "proveedor": c.provider,
                "release_fecha": c.release.date.isoformat(),
                "tile_url": c.release.tile_url,
                "recorte_url": f"/api/imagenes/wayback/recorte?url={quote(c.release.tile_url, safe='')}&lat={rlat}&lon={rlon}",
            }
            for c in raw_caps
        ],
    }


@router.get("/imagenes/wayback/recorte")
def get_wayback_recorte(
    url: str = Query(min_length=4),
    lat: float = Query(ge=-90.0, le=90.0),
    lon: float = Query(ge=-180.0, le=180.0),
) -> Response:
    ctx = get_contexto()
    if ctx.demo_mode or url.startswith("demo://"):
        label = url.rsplit("/", 1)[-1]
        data = demo.demo_snapshot_image(f"Wayback {label}", lat, lon, as_jpeg=True)
        return Response(
            content=data,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=604800, immutable"},
        )
    if not (url.startswith("https://wayback.maptiles.arcgis.com/") or url.startswith("https://server.arcgisonline.com/")):
        raise ApiError("entrada_invalida", "URL de tesela Wayback no permitida.", status_code=400)
    data = imagenes.wayback_snapshot_jpeg(url, lat, lon)
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=604800, immutable"},
    )


@router.get("/imagenes/sentinel2")
def get_sentinel2_thumbs_meta(
    lat: float = Query(ge=-90.0, le=90.0),
    lon: float = Query(ge=-180.0, le=180.0),
    par: str = Query(default="2019-2020"),
) -> dict[str, Any]:
    pair = _resolve_pair(par)
    rlat, rlon = round(lat, 6), round(lon, 6)
    par_id = f"{pair.year_from}-{pair.year_to}"
    return {
        "par": par_id,
        "anio_inicio": pair.year_from,
        "anio_fin": pair.year_to,
        "antes_url": f"/api/imagenes/sentinel2/antes?lat={rlat}&lon={rlon}&par={par_id}",
        "despues_url": f"/api/imagenes/sentinel2/despues?lat={rlat}&lon={rlon}&par={par_id}",
    }


@router.get("/imagenes/sentinel2/{lado}")
def get_sentinel2_thumb_image(
    lado: str,
    lat: float = Query(ge=-90.0, le=90.0),
    lon: float = Query(ge=-180.0, le=180.0),
    par: str = Query(default="2019-2020"),
) -> Response:
    if lado not in ("antes", "despues"):
        raise ApiError("entrada_invalida", "El lado debe ser 'antes' o 'despues'.", status_code=400)
    ctx = get_contexto()
    pair = _resolve_pair(par)
    if ctx.demo_mode:
        yr = pair.year_from if lado == "antes" else pair.year_to
        png = demo.demo_snapshot_image(f"S2 {yr} {lado}", lat, lon, as_jpeg=False)
        return Response(
            content=png,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=604800, immutable"},
        )
    pre_png, post_png = imagenes.thumbnail_images(ctx.settings, ctx.aoi_key, pair, lat, lon)
    return Response(
        content=pre_png if lado == "antes" else post_png,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=604800, immutable"},
    )
