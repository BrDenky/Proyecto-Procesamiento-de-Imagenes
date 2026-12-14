"""Endpoints de contraste con el registro oficial SNGR."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from deslizamientos.api import demo
from deslizamientos.api.esquemas import ApiError, SngrControlesRequest, TrabajoResponse, Variant
from deslizamientos.api.trabajos import JOB_MANAGER
from deslizamientos.domain import sngr
from deslizamientos.domain.results import features_to_rows
from deslizamientos.servicios import deteccion, lluvia
from deslizamientos.servicios import sngr as sngr_svc
from deslizamientos.servicios.contexto import get_contexto
from deslizamientos.servicios.zonas import point_zone

router = APIRouter(tags=["sngr"])


def _resolve_pair(par: str | None):
    if not par:
        return None
    ctx = get_contexto()
    covs = demo.demo_coverages() if ctx.demo_mode else deteccion.coverages(ctx.settings, ctx.aoi_key)
    try:
        return deteccion.resolve_pair(ctx.settings, covs, par)
    except ValueError as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc


@router.get("/sngr/eventos")
def get_sngr_eventos(
    par: str | None = Query(default=None),
    incendios: bool = Query(default=False),
) -> dict[str, Any]:
    ctx = get_contexto()
    pair = _resolve_pair(par)
    return sngr_svc.sngr_events_geojson(ctx.settings, pair, include_fires=incendios)


@router.get("/sngr/aciertos")
def get_sngr_aciertos(
    par: str = Query(default="2019-2020"),
    variante: Variant = "B2",
) -> dict[str, Any]:
    ctx = get_contexto()
    pair = _resolve_pair(par)
    assert pair is not None
    records = sngr_svc.load_sngr_records(ctx.settings)
    events = sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from, pair.year_to)
    if not events:
        return {
            "par": par,
            "variante": variante,
            "resumen": {
                "n_eventos": 0,
                "evaluables": 0,
                "detectados_a": 0,
                "detectados_b": 0,
                "exhaustividad_a": None,
                "exhaustividad_b": None,
                "no_detectados": 0,
                "sin_dato": 0,
            },
            "eventos": [],
            "por_zona": [],
        }

    if ctx.demo_mode:
        hits = [
            {
                "sngr_id": e.id,
                "fecha": e.date.isoformat(),
                "tipo": e.type,
                "parroquia": e.parish,
                "sector": e.sector,
                "lat": e.lat,
                "lon": e.lon,
                "metros_via": e.road_m,
                "evidencia_%": 94.0 if idx % 6 != 0 else 12.0,
                "evaluable": idx % 6 != 0,
                "detectado_A": idx % 6 != 0 and idx % 3 != 0,
                "detectado_B": idx % 6 != 0 and idx % 2 == 0,
                "area_A_m2": 650 if idx % 3 != 0 else 0,
                "area_B_m2": 420 if idx % 2 == 0 else 0,
                "dNDVI_min": -0.34 if idx % 2 == 0 else -0.11,
            }
            for idx, e in enumerate(events, start=1)
        ]
        rows_b = features_to_rows(demo.demo_candidates(pair, variante)["features"])
        rows_a = features_to_rows(demo.demo_candidates(pair, "A")["features"])
        rain_by_id: dict[str, dict[str, Any]] = {}
    else:
        hits = sngr_svc.sngr_event_hits(
            ctx.settings, ctx.aoi_key, pair, tuple(events), ctx.settings.sngr.buffer_m, variant=variante
        )
        feats_b = deteccion.candidate_features(
            ctx.settings, ctx.aoi_key, pair, 10, 500.0, 2000, variante
        ).get("features", [])
        feats_a = deteccion.candidate_features(
            ctx.settings, ctx.aoi_key, pair, 10, 500.0, 2000, "A"
        ).get("features", [])
        rows_b = features_to_rows(feats_b)
        rows_a = features_to_rows(feats_a)
        try:
            rain_rows = lluvia.rain_at_events(ctx.settings.precipitacion, ctx.aoi_key, tuple(events))
            rain_by_id = {str(r["sngr_id"]): r for r in rain_rows}
        except Exception:
            rain_by_id = {}

    rec = sngr.event_recall(hits)
    hit_by_id = {str(h["sngr_id"]): h for h in hits}
    near_a = sngr.nearest_candidates(events, rows_a)
    near_b = sngr.nearest_candidates(events, rows_b)
    prod = ctx.settings.precipitacion.producto_principal

    detailed = []
    zone_agg: dict[str, dict[str, int]] = {}
    for e in events:
        h = hit_by_id.get(str(e.id), {})
        st = sngr_svc.event_status(h)
        zid, zname = point_zone(ctx.settings.zonificacion, e.lat, e.lon)
        zlabel = f"{zid} · {zname}" if zid is not None else "Sin zona"
        _, da = near_a.get(e.id, (None, None))
        cb, db = near_b.get(e.id, (None, None))
        rr = rain_by_id.get(str(e.id), {})
        detailed.append(
            {
                "id": e.id,
                "fecha": e.date.isoformat(),
                "tipo": e.type,
                "parroquia": e.parish,
                "sector": e.sector,
                "lat": e.lat,
                "lon": e.lon,
                "metros_via": e.road_m,
                "estado": st,
                "evidencia_pct": h.get("evidencia_%"),
                "detectado_a": bool(h.get("detectado_A")),
                "detectado_b": bool(h.get("detectado_B")),
                "area_a_m2": h.get("area_A_m2"),
                "area_b_m2": h.get("area_B_m2"),
                "dndvi_min": h.get("dNDVI_min"),
                "distancia_a_m": None if da is None else round(da),
                "distancia_b_m": None if db is None else round(db),
                "confianza_b": cb["confianza"] if cb else None,
                "zona": zid,
                "zona_nombre": zlabel,
                "lluvia_5d_mm": rr.get(f"{prod}_5d_mm"),
                "lluvia_5d_pct": rr.get(f"{prod}_5d_pct"),
            }
        )
        zs = zone_agg.setdefault(zlabel, {"eventos": 0, "evaluables": 0, "detectados": 0})
        zs["eventos"] += 1
        if h.get("evaluable"):
            zs["evaluables"] += 1
            if h.get("detectado_B"):
                zs["detectados"] += 1

    por_zona = [
        {
            "zona": k,
            **v,
            "exhaustividad_pct": round(100.0 * v["detectados"] / v["evaluables"], 1) if v["evaluables"] else None,
        }
        for k, v in sorted(zone_agg.items())
    ]

    return {
        "par": par,
        "variante": variante,
        "resumen": {
            "n_eventos": rec.n_events,
            "evaluables": rec.n_evaluable,
            "detectados_a": rec.hits_a,
            "detectados_b": rec.hits_b,
            "exhaustividad_a": None if rec.recall_a is None else round(rec.recall_a, 4),
            "exhaustividad_b": None if rec.recall_b is None else round(rec.recall_b, 4),
            "no_detectados": sum(1 for h in hits if sngr_svc.event_status(h) == "no"),
            "sin_dato": sum(1 for h in hits if sngr_svc.event_status(h) == "sin_dato"),
        },
        "eventos": detailed,
        "por_zona": por_zona,
    }


@router.post("/sngr/controles", response_model=TrabajoResponse)
def post_sngr_controles(body: SngrControlesRequest) -> TrabajoResponse:
    ctx = get_contexto()
    pair = _resolve_pair(body.par)
    assert pair is not None
    records = sngr_svc.load_sngr_records(ctx.settings)
    events = tuple(sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from, pair.year_to))
    nearby = tuple(sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from - 1, pair.year_to + 1))

    def _run(progress, is_cancelled):
        progress(0.2, "Evaluando eventos SNGR del par…")
        if is_cancelled():
            raise RuntimeError("Cancelado")
        if ctx.demo_mode:
            progress(0.7, "Calculando prueba exacta de Fisher frente a controles al azar…")
            rows = [
                {
                    "variante": body.variante,
                    "control": "azar_canton",
                    "eventos_detectados": 11,
                    "eventos_evaluables": 18,
                    "tasa_eventos_%": 61.1,
                    "control_detectados": 42,
                    "control_evaluables": 940,
                    "tasa_azar_%": 4.5,
                    "veces_sobre_azar": 13.7,
                    "p_fisher": 1.2e-9,
                },
                {
                    "variante": body.variante,
                    "control": "anillo_1_3km",
                    "eventos_detectados": 11,
                    "eventos_evaluables": 18,
                    "tasa_eventos_%": 61.1,
                    "control_detectados": 38,
                    "control_evaluables": 340,
                    "tasa_azar_%": 11.2,
                    "veces_sobre_azar": 5.5,
                    "p_fisher": 3.4e-6,
                },
            ]
            progress(1.0, "Prueba exacta de Fisher completada.")
            return {"par": body.par, "variante": body.variante, "filas": rows}

        hits = sngr_svc.sngr_event_hits(
            ctx.settings, ctx.aoi_key, pair, events, ctx.settings.sngr.buffer_m, variant=body.variante
        )
        progress(0.55, "Generando círculos de control (cantón y anillo 1–3 km)…")
        controls = sngr_svc.sngr_controls(
            ctx.settings,
            ctx.aoi_key,
            pair,
            events,
            nearby,
            body.n_azar,
            body.n_anillo,
            ctx.settings.sngr.buffer_m,
            variant=body.variante,
        )
        progress(0.9, "Ejecutando prueba exacta de Fisher…")
        rows = [r.as_dict() for r in sngr.compare_with_baseline(hits, controls)]
        progress(1.0, "Controles SNGR listos.")
        return {"par": body.par, "variante": body.variante, "filas": rows}

    return JOB_MANAGER.submit("sngr_controles", _run)


@router.get("/sngr/resumen")
def get_sngr_resumen() -> dict[str, Any]:
    return sngr_svc.sngr_summary_tables()


@router.get("/sngr/cruce-muestra")
def get_sngr_cruce_muestra(par: str = Query(default="2019-2020")) -> dict[str, Any]:
    ctx = get_contexto()
    pair = _resolve_pair(par)
    assert pair is not None
    res = sngr_svc.sngr_one_to_one_match(ctx.settings, pair)
    if res is None:
        return {"disponible": False, "par": par, "conteos": {}, "tabla_cruzada": {}, "filas": []}
    return {"disponible": True, "par": par, **res}
