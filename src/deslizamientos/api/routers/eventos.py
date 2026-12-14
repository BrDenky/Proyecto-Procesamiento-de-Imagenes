"""Endpoints de eventos (unificados: conocidos + SNGR + lluvia) y análisis óptico+radar."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter

from deslizamientos.api import demo
from deslizamientos.api.esquemas import (
    ApiError,
    EventoAnalisisRequest,
    NuevoEventoRequest,
    TrabajoResponse,
)
from deslizamientos.api.trabajos import JOB_MANAGER
from deslizamientos.domain.events import EventError, KnownEvent
from deslizamientos.servicios import deteccion, eventos
from deslizamientos.servicios.contexto import get_contexto

router = APIRouter(tags=["eventos"])


def _catalog() -> list[dict[str, Any]]:
    ctx = get_contexto()
    items = eventos.unified_events_catalog(
        ctx.settings,
        ctx.aoi_key,
        include_rain_episodes=not ctx.demo_mode,
    )
    if ctx.demo_mode:
        for ep in demo.demo_rain_episodes():
            items.append(
                {
                    "id": f"lluvia-{ep['episodio_id']}",
                    "origen": "episodio_lluvia",
                    "nombre": f"Episodio lluvia {ep['pico_fecha']} ({ep['pico_mm']} mm · P{ep['pico_percentil']})",
                    "fecha": ep["pico_fecha"],
                    "lat": ep["centroide_lat"],
                    "lon": ep["centroide_lon"],
                    "radio_km": 6.0,
                    "fuente": "CHIRPS diario",
                    "pico_mm": ep["pico_mm"],
                    "pico_percentil": ep["pico_percentil"],
                    "zona": 2,
                    "zona_nombre": "Intag medio-alto",
                }
            )
        items.sort(key=lambda r: r["fecha"], reverse=True)
    return items


@router.get("/eventos")
def get_eventos() -> list[dict[str, Any]]:
    return _catalog()


@router.post("/eventos")
def post_evento(body: NuevoEventoRequest) -> dict[str, Any]:
    try:
        ev = KnownEvent(
            name=body.nombre,
            date=date.fromisoformat(body.fecha),
            lat=body.lat,
            lon=body.lon,
            radius_km=body.radio_km,
            source=body.fuente,
        )
    except (ValueError, EventError) as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc

    ctx = get_contexto()
    if not ctx.demo_mode:
        eventos.add_known_event(ev)
    return {
        "creado": True,
        "evento": {
            "nombre": ev.name,
            "fecha": ev.date.isoformat(),
            "lat": ev.lat,
            "lon": ev.lon,
            "radio_km": ev.radius_km,
            "fuente": ev.source,
        },
    }


@router.post("/eventos/{event_id}/analisis", response_model=TrabajoResponse)
def post_evento_analisis(event_id: str, body: EventoAnalisisRequest) -> TrabajoResponse:
    items = _catalog()
    item = next((e for e in items if e["id"] == event_id), None)
    if item is None:
        raise ApiError("no_encontrado", f"Evento {event_id} no encontrado.", status_code=404)

    ctx = get_contexto()

    def _run(progress, is_cancelled):
        if is_cancelled():
            raise RuntimeError("Cancelado")
        if ctx.demo_mode:
            progress(0.3, "Consultando Sentinel-2 y Sentinel-1 (modo demo)…")
            res = demo.demo_event_analysis(event_id, item)
            progress(1.0, "Análisis del evento listo.")
            return res

        ev = KnownEvent(
            name=item["nombre"],
            date=date.fromisoformat(item["fecha"]),
            lat=float(item["lat"]),
            lon=float(item["lon"]),
            radius_km=float(body.radio_km or item.get("radio_km") or ctx.settings.eventos.radius_km),
            source=str(item.get("fuente") or ""),
        )
        covs = deteccion.coverages(ctx.settings, ctx.aoi_key)
        qualities, _ = deteccion.pairs_series(ctx.settings, covs)
        return eventos.run_event_analysis_job(
            ctx.settings,
            ctx.aoi_key,
            event_id,
            ev,
            pre_days=body.pre_dias,
            post_days=body.post_dias,
            radius_km=body.radio_km,
            orbit_pass=body.orbita,
            qualities=list(qualities),
            progress_cb=progress,
        )

    return JOB_MANAGER.submit("evento_analisis", _run)
