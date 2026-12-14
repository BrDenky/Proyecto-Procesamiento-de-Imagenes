"""Endpoints de precipitación satelital (anual, episodios, climatología y en eventos)."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pandas as pd
from fastapi import APIRouter, Query

from deslizamientos.api import demo
from deslizamientos.domain import sngr
from deslizamientos.servicios import deteccion, lluvia
from deslizamientos.servicios import sngr as sngr_svc
from deslizamientos.servicios.contexto import get_contexto

router = APIRouter(tags=["lluvia"])


@router.get("/lluvia/anual")
def get_lluvia_anual(producto: str | None = Query(default=None)) -> dict[str, Any]:
    ctx = get_contexto()
    pc = ctx.settings.precipitacion
    years = ctx.settings.periodo.years
    records = sngr_svc.load_sngr_records(ctx.settings)
    ev_counts = Counter(
        r.date.year for r in sngr.select(records, sngr.MASS_MOVEMENT, min(years), max(years))
    )

    if ctx.demo_mode:
        rows = demo.demo_rain_annual()
    else:
        try:
            df = lluvia.rain_annual(pc, ctx.aoi_key, years, product=producto)
            rows = df.where(pd.notna(df), None).to_dict(orient="records")
        except Exception:
            rows = []

    for r in rows:
        yr = int(r.get("anio") or 0)
        r["eventos_sngr"] = ev_counts.get(yr, 0)
    return {
        "producto": producto or pc.producto_principal,
        "ventana_episodio_dias": pc.ventana_episodio_dias,
        "filas": rows,
    }


@router.get("/lluvia/episodios")
def get_lluvia_episodios(
    desde: int = Query(default=2017, ge=2001, le=2030),
    producto: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    ctx = get_contexto()
    if ctx.demo_mode:
        return demo.demo_rain_episodes()
    try:
        eps = lluvia.rain_episodes(ctx.settings.precipitacion, ctx.aoi_key, product=producto, start_year=desde)
    except Exception:
        return []
    return [
        {
            "episodio_id": ep.episode_id,
            "inicio": ep.start_date.isoformat(),
            "fin": ep.end_date.isoformat(),
            "pico_fecha": ep.peak_date.isoformat(),
            "pico_mm": round(ep.peak_mm, 1),
            "pico_percentil": round(ep.peak_percentile, 1),
            "n_pixeles_max": ep.max_pixels,
            "area_km2": round(ep.area_km2, 1),
            "centroide_lat": round(ep.centroid_lat, 5),
            "centroide_lon": round(ep.centroid_lon, 5),
        }
        for ep in reversed(eps)
    ]


@router.get("/lluvia/climatologia")
def get_lluvia_climatologia() -> dict[str, Any]:
    ctx = get_contexto()
    if ctx.demo_mode:
        return demo.demo_rain_climatology()
    try:
        return lluvia.rain_climatology_summary(
            ctx.settings.precipitacion, ctx.aoi_key, ctx.settings.periodo.years
        )
    except Exception as exc:
        return {
            "producto_principal": ctx.settings.precipitacion.producto_principal,
            "producto_control": ctx.settings.precipitacion.producto_control or None,
            "base": [ctx.settings.precipitacion.base_inicio, ctx.settings.precipitacion.base_fin],
            "mensual": [],
            "acuerdo": None,
            "aviso": str(exc),
        }


@router.get("/lluvia/en-eventos")
def get_lluvia_en_eventos(par: str | None = Query(default=None)) -> list[dict[str, Any]]:
    ctx = get_contexto()
    records = sngr_svc.load_sngr_records(ctx.settings)
    y0, y1 = 2017, 2100
    if par:
        y0, y1 = deteccion.parse_pair_id(par)
    events = tuple(sngr.select(records, sngr.MASS_MOVEMENT, y0, y1))
    if not events:
        return []
    if ctx.demo_mode:
        return [
            {
                "sngr_id": e.id,
                "fecha": e.date.isoformat(),
                "tipo": e.type,
                "parroquia": e.parish,
                "lat": e.lat,
                "lon": e.lon,
                "chirps_3d_mm": 64.2,
                "chirps_5d_mm": 118.5,
                "chirps_5d_pct": 89.4,
                "chirps_10d_mm": 176.0,
            }
            for e in events
        ]
    try:
        return lluvia.rain_at_events(ctx.settings.precipitacion, ctx.aoi_key, events)
    except Exception:
        return []
