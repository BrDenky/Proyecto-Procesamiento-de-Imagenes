"""Servicios de eventos conocidos, episodios de lluvia y análisis óptico + radar Sentinel-1."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from deslizamientos.config import PROJECT_ROOT, S2_FIRST_YEAR, Settings
from deslizamientos.domain import sngr
from deslizamientos.domain.events import (
    KnownEvent,
    bracketing_pair,
    event_windows,
    events_to_csv,
    parse_events_csv,
)
from deslizamientos.domain.precipitation import episode_to_event, rain_at
from deslizamientos.domain.quality import YearPair
from deslizamientos.gee import stats

from . import TILE_TTL_S, gee_slot, memo
from .capas import (
    REGISTRY,
    VIS_DNDVI,
    VIS_DVH,
    VIS_NO_EVIDENCE,
    VIS_RGB,
    VIS_SAR_CANDIDATE,
    VIS_SCORE,
    RegisteredLayer,
    TileLayerSpec,
    ee_layer,
    stable_layer_id,
)
from .contexto import get_analysis, only_sections
from .lluvia import rain_climatology, rain_episodes, rain_grid
from .sngr import load_sngr_records
from .zonas import point_zone

EVENTS_FILE = PROJECT_ROOT / "data" / "eventos_conocidos.csv"
_EVENT_SECTIONS = ("sentinel2", "deteccion", "sentinel1", "eventos")
_PAIR_SECTIONS = ("sentinel2", "calidad", "deteccion")


def load_known_events(events_file: Path = EVENTS_FILE) -> list[KnownEvent]:
    if not events_file.exists():
        return []
    return parse_events_csv(events_file.read_text(encoding="utf-8-sig"))


def add_known_event(event: KnownEvent, events_file: Path = EVENTS_FILE) -> list[KnownEvent]:
    events = load_known_events(events_file)
    events.append(event)
    events_file.parent.mkdir(parents=True, exist_ok=True)
    events_file.write_text(events_to_csv(events), encoding="utf-8")
    return events


def unified_events_catalog(
    settings: Settings,
    aoi_key: str,
    *,
    include_rain_episodes: bool = True,
    events_file: Path = EVENTS_FILE,
) -> list[dict[str, Any]]:
    """Unifica eventos conocidos, SNGR y episodios extremos de lluvia con ID estable."""
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # 1. Eventos conocidos
    for idx, ev in enumerate(load_known_events(events_file), start=1):
        eid = f"ev-{idx:03d}"
        zid, zname = point_zone(settings.zonificacion, ev.lat, ev.lon)
        items.append(
            {
                "id": eid,
                "origen": "conocido",
                "nombre": ev.name,
                "fecha": ev.date.isoformat(),
                "lat": ev.lat,
                "lon": ev.lon,
                "radio_km": ev.radius_km or settings.eventos.radius_km,
                "fuente": ev.source,
                "zona": zid,
                "zona_nombre": zname,
            }
        )
        seen_ids.add(eid)

    # 2. Eventos SNGR (movimientos en masa)
    for rec in sngr.select(load_sngr_records(settings), sngr.MASS_MOVEMENT, 2017, 2100):
        eid = f"sngr-{rec.id}"
        if eid in seen_ids:
            continue
        zid, zname = point_zone(settings.zonificacion, rec.lat, rec.lon)
        items.append(
            {
                "id": eid,
                "origen": "sngr",
                "nombre": f"SNGR {rec.id} · {rec.type.capitalize()} · {rec.sector or rec.parish}",
                "fecha": rec.date.isoformat(),
                "lat": rec.lat,
                "lon": rec.lon,
                "radio_km": settings.eventos.radius_km,
                "fuente": f"SNGR ID {rec.id}",
                "parroquia": rec.parish,
                "sector": rec.sector,
                "metros_via": rec.road_m,
                "zona": zid,
                "zona_nombre": zname,
            }
        )
        seen_ids.add(eid)

    # 3. Episodios de lluvia extrema (si la caché local está disponible)
    if include_rain_episodes:
        try:
            eps = rain_episodes(settings.precipitacion, aoi_key, start_year=S2_FIRST_YEAR)
            for ep in reversed(eps):
                ev = episode_to_event(ep)
                eid = f"lluvia-{ep.episode_id}"
                zid, zname = point_zone(settings.zonificacion, ev.lat, ev.lon)
                items.append(
                    {
                        "id": eid,
                        "origen": "episodio_lluvia",
                        "nombre": ev.name,
                        "fecha": ev.date.isoformat(),
                        "lat": ev.lat,
                        "lon": ev.lon,
                        "radio_km": ev.radius_km or settings.eventos.radius_km,
                        "fuente": ev.source,
                        "pico_mm": round(ep.peak_mm, 1),
                        "pico_percentil": round(ep.peak_percentile, 1),
                        "zona": zid,
                        "zona_nombre": zname,
                    }
                )
        except Exception:
            pass

    items.sort(key=lambda r: r["fecha"], reverse=True)
    return items


@memo(ttl=TILE_TTL_S, maxsize=32)
def _event_analysis(settings: Settings, aoi_key: str, event: KnownEvent) -> dict[str, Any]:
    analysis = get_analysis(settings, aoi_key)
    windows = event_windows(event, settings.eventos)
    region = analysis.event_region(event)
    pre, post = analysis.event_composites(event, windows)
    change = analysis.event_change(event, windows)
    sar = analysis.event_sar_change(event, windows)
    with gee_slot():
        n_pre, n_post = stats.sar_scene_counts(sar.n_pre, sar.n_post)

    layers = [
        ee_layer(pre, VIS_RGB, "RGB pre-evento", shown=False),
        ee_layer(post, VIS_RGB, "RGB post-evento", shown=False),
        ee_layer(change.d_ndvi.clip(region), VIS_DNDVI, "ΔNDVI pre/post", shown=False, opacity=0.8),
        ee_layer(
            change.no_evidence.clip(region), VIS_NO_EVIDENCE, "Sin evidencia óptica", opacity=0.5
        ),
        ee_layer(change.score.clip(region), VIS_SCORE, "Candidatos ópticos"),
    ]
    if n_pre and n_post:
        layers += [
            ee_layer(sar.d_vh, VIS_DVH, "ΔVH Sentinel-1 (dB)", shown=False, opacity=0.8),
            ee_layer(sar.candidates, VIS_SAR_CANDIDATE, "Candidatos radar (|ΔVH|)"),
        ]
    with gee_slot():
        optical = stats.change_stats(change, region, 10, event.name)
        pre_sum = stats.composite_summary(pre, region)
        post_sum = stats.composite_summary(post, region)

    return {
        "windows": windows,
        "optical": optical,
        "pre": pre_sum,
        "post": post_sum,
        "sar_counts": (n_pre, n_post),
        "layers": layers,
    }


def event_analysis(settings: Settings, aoi_key: str, event: KnownEvent) -> dict[str, Any]:
    return _event_analysis(only_sections(settings, *_EVENT_SECTIONS), aoi_key, event)


def event_rain_context(
    settings: Settings, aoi_key: str, event: KnownEvent
) -> dict[str, Any] | None:
    """Lluvia antecedente en 1/3/7/30 días (+ ventanas configuradas) con percentil y serie diaria."""
    pc = settings.precipitacion
    try:
        y0 = max(pc.base_inicio, event.date.year - 1)
        y1 = min(date.today().year, event.date.year + 1)
        grid = rain_grid(pc, aoi_key, pc.producto_principal, y0, y1)
        clim = rain_climatology(pc, aoi_key, pc.producto_principal)
        windows_all = tuple(sorted({1, 3, 7, 30, *pc.ventanas_dias}))
        # rain_at usa ventanas presentes en climatología para percentiles; calculamos extras directamente
        pr = rain_at(
            grid,
            clim,
            event.lat,
            event.lon,
            event.date,
            pc.ventanas_dias,
            tolerance_days=pc.tolerancia_evento_dias,
        )
        if pr.pixel is None:
            return None
        iy, ix = pr.pixel
        dates_py = pd.to_datetime(grid.dates)
        # Ventanas 1/3/7/30 d acumuladas exactas
        end_idx = int((dates_py.date <= pr.used_date).sum()) - 1
        ventanas_out: list[dict[str, Any]] = []
        for w in windows_all:
            if w in pr.acc_mm:
                mm = pr.acc_mm[w]
                pct = pr.percentile.get(w)
            else:
                start_idx = max(0, end_idx - w + 1)
                mm = float(grid.values[start_idx : end_idx + 1, iy, ix].sum()) if end_idx >= 0 else float("nan")
                pct = None
            ventanas_out.append(
                {
                    "dias": w,
                    "mm": None if mm != mm else round(float(mm), 1),
                    "percentil": None if (pct is None or pct != pct) else round(float(pct), 1),
                }
            )

        d0 = event.date - timedelta(days=30)
        d1 = event.date + timedelta(days=10)
        mask = (dates_py.date >= d0) & (dates_py.date <= d1)
        serie = [
            {"fecha": dt.date().isoformat(), "mm": round(float(val), 2)}
            for dt, val in zip(dates_py[mask], grid.values[mask, iy, ix], strict=True)
        ]
        return {
            "producto": pr.product.upper(),
            "fecha_usada": pr.used_date.isoformat(),
            "ventanas": ventanas_out,
            "serie_diaria": serie,
        }
    except Exception:
        return None


def run_event_analysis_job(
    settings: Settings,
    aoi_key: str,
    event_id: str,
    event: KnownEvent,
    *,
    pre_days: int | None = None,
    post_days: int | None = None,
    radius_km: float | None = None,
    orbit_pass: str | None = None,
    qualities: list[int] | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    """Ejecuta análisis completo de evento (óptico + radar + lluvia) y registra capas proxificadas."""
    if progress_cb:
        progress_cb(0.1, "Preparando ventanas pre/post del evento…")
    ev = replace(event, radius_km=radius_km or event.radius_km or settings.eventos.radius_km)
    s = settings
    if pre_days is not None or post_days is not None:
        s = replace(
            s,
            eventos=replace(
                s.eventos,
                pre_days=int(pre_days or s.eventos.pre_days),
                post_days=int(post_days or s.eventos.post_days),
            ),
        )
    if orbit_pass in ("ASCENDING", "DESCENDING"):
        s = replace(s, sentinel1=replace(s.sentinel1, orbit_pass=orbit_pass))

    if progress_cb:
        progress_cb(0.35, "Consultando Sentinel-2 (óptico) y Sentinel-1 (radar) en Earth Engine…")
    res = event_analysis(s, aoi_key, ev)

    if progress_cb:
        progress_cb(0.75, "Registrando capas proxificadas y calculando lluvia antecedente…")
    proxied_layers = []
    for layer in res["layers"]:
        lid = stable_layer_id(event_id, layer.name, {"url": layer.url[:40]}, "evento")
        entry = RegisteredLayer(
            id=lid,
            clave=layer.name.lower().replace(" ", "_"),
            nombre=layer.name,
            grupo="evento",
            par=event_id,
            vis={},
            opacidad=layer.opacity,
            visible=layer.shown,
            leyenda={"tipo": "evento", "items": []},
            url_format=layer.url,
        )
        REGISTRY.register(entry)
        proxied_layers.append(
            {
                "id": lid,
                "nombre": layer.name,
                "tiles": f"/api/teselas/{lid}/{{z}}/{{x}}/{{y}}.png",
                "opacidad": layer.opacity,
                "visible": layer.shown,
            }
        )

    lluvia = event_rain_context(s, aoi_key, ev)
    bracket = bracketing_pair(ev.date, qualities or list(s.periodo.years))
    if progress_cb:
        progress_cb(1.0, "Análisis del evento completado.")

    w = res["windows"]
    opt = res["optical"]
    n_pre, n_post = res["sar_counts"]
    return {
        "evento_id": event_id,
        "nombre": ev.name,
        "fecha": ev.date.isoformat(),
        "lat": ev.lat,
        "lon": ev.lon,
        "radio_km": ev.radius_km,
        "ventanas": {
            "pre_inicio": w.pre_start.isoformat(),
            "pre_fin": w.pre_end.isoformat(),
            "post_inicio": w.post_start.isoformat(),
            "post_fin": w.post_end.isoformat(),
        },
        "par_sugerido": f"{bracket[0]}-{bracket[1]}" if bracket else None,
        "optico": {
            "escenas_pre": res["pre"]["n_scenes"],
            "escenas_post": res["post"]["n_scenes"],
            "cobertura_pre": round(res["pre"]["coverage"], 3),
            "cobertura_post": round(res["post"]["coverage"], 3),
            "candidatos_ha": round(opt.total_km2 * 100, 2),
            "variante_a_ha": round(opt.variant_a_km2 * 100, 2),
            "sin_evidencia_ha": round(opt.no_evidence_km2 * 100, 2),
        },
        "radar": {
            "orbita": s.sentinel1.orbit_pass,
            "escenas_pre": n_pre,
            "escenas_post": n_post,
            "umbral_db": s.sentinel1.change_db,
        },
        "lluvia": lluvia,
        "capas": proxied_layers,
    }


@memo(ttl=TILE_TTL_S, maxsize=16)
def _sar_analysis(
    settings: Settings,
    aoi_key: str,
    pre: tuple[date, date],
    post: tuple[date, date],
    optical_pair: YearPair | None,
) -> dict[str, Any]:
    analysis = get_analysis(settings, aoi_key)
    sar = analysis.sar_change(pre, post)
    with gee_slot():
        n_pre, n_post = stats.sar_scene_counts(sar.n_pre, sar.n_post)
    if not (n_pre and n_post):
        return {"sar_counts": (n_pre, n_post), "layers": []}

    layers: list[TileLayerSpec] = [ee_layer(sar.d_vh, VIS_DVH, "ΔVH (dB)", opacity=0.8)]
    if optical_pair is not None:
        gaps = analysis.pair_change(optical_pair).no_evidence
        layers.append(
            ee_layer(
                gaps,
                VIS_NO_EVIDENCE,
                f"Sin evidencia óptica {optical_pair.label}",
                opacity=0.4,
            )
        )
        layers.append(
            ee_layer(
                sar.candidates.updateMask(gaps),
                VIS_SAR_CANDIDATE,
                "Candidatos radar en huecos ópticos",
            )
        )
    layers.append(
        ee_layer(
            sar.candidates,
            VIS_SAR_CANDIDATE,
            "Candidatos radar (todos)",
            shown=optical_pair is None,
        )
    )
    return {"sar_counts": (n_pre, n_post), "layers": layers}


def sar_analysis(
    settings: Settings,
    aoi_key: str,
    pre: tuple[date, date],
    post: tuple[date, date],
    optical_pair: YearPair | None,
) -> dict[str, Any]:
    sections = ("sentinel1", *_PAIR_SECTIONS)
    return _sar_analysis(only_sections(settings, *sections), aoi_key, pre, post, optical_pair)
