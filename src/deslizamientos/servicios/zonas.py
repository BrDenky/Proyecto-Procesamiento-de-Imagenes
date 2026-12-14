"""Zonificación física del cantón, ranking, coherencia Z9, σ por zona y parroquias."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pandas as pd
from shapely.geometry import Point, shape

from deslizamientos import store
from deslizamientos.config import PROJECT_ROOT, Settings, ZoningConfig
from deslizamientos.domain import sngr
from deslizamientos.domain.quality import YearPair

from . import CACHE_TTL_S, gee_slot, memo
from .contexto import get_analysis, pair_settings

ZONE_COLORS = {
    1: "#5E8C6A",  # Intag bajo
    2: "#8FA66B",  # Intag medio-alto
    3: "#C4A266",  # Valle interandino
    4: "#8FA0B3",  # Páramo y cumbre
}

ZONE_DESCRIPTIONS = {
    1: "Vertiente occidental cálida y muy húmeda (bosque pie de monte y terrazas bajas).",
    2: "Laderas medias y altas de Intag con bosque nublado, pastizales y alta pluviosidad.",
    3: "Zona interandina seca-templada con matriz agrícola y asentamientos urbanos.",
    4: "Ecosistema altoandino (> 3 000 m), pajonal, roca y laderas volcánicas del Cotacachi.",
}


def zone_geojson(cfg: ZoningConfig) -> dict[str, Any] | None:
    """Lee el GeoJSON de zonas congeladas si existe en disco."""
    path = cfg.path()
    if not path.exists():
        return None
    gj = json.loads(path.read_text(encoding="utf-8"))
    z_field = cfg.campo_zona
    for feat in gj.get("features", []):
        props = feat.setdefault("properties", {})
        zid = int(props.get(z_field, 0) or 0)
        if zid in ZONE_COLORS:
            props.setdefault("color", ZONE_COLORS[zid])
        if zid in ZONE_DESCRIPTIONS:
            props.setdefault("descripcion", ZONE_DESCRIPTIONS[zid])
    return gj


def zone_summary(cfg: ZoningConfig) -> list[dict[str, Any]]:
    """Propiedades de cada zona en ``zonas_v1.geojson`` ordenadas por identificador."""
    gj = zone_geojson(cfg)
    if gj is None:
        return []
    rows = [dict(f.get("properties") or {}) for f in gj.get("features", [])]
    return sorted(rows, key=lambda r: int(r.get(cfg.campo_zona, 0) or 0))


zone_summary_rows = zone_summary


def zone_metadata(cfg: ZoningConfig) -> dict[str, Any] | None:
    meta_path = cfg.path().with_suffix(".json")
    if not meta_path.exists():
        return None
    return json.loads(meta_path.read_text(encoding="utf-8"))


@memo(ttl=CACHE_TTL_S, maxsize=4)
def _compiled_zones(path_str: str, mtime: float, campo_zona: str) -> list[tuple[int, str, Any]]:
    del mtime
    gj = json.loads(Path(path_str).read_text(encoding="utf-8"))
    out: list[tuple[int, str, Any]] = []
    for feat in gj.get("features", []):
        props = feat.get("properties") or {}
        zid = int(props.get(campo_zona, 0) or 0)
        name = str(props.get("nombre") or f"Zona {zid}")
        out.append((zid, name, shape(feat["geometry"])))
    return out


def point_zone(cfg: ZoningConfig, lat: float, lon: float) -> tuple[int | None, str | None]:
    """Devuelve ``(zona_id, nombre)`` para un punto WGS84 usando ``zonas_v1.geojson``."""
    path = cfg.path()
    if not path.exists():
        return None, None
    polys = _compiled_zones(str(path), path.stat().st_mtime, cfg.campo_zona)
    if not polys:
        return None, None
    pt = Point(lon, lat)
    for zid, name, poly in polys:
        if poly.covers(pt):
            return zid, name
    nearest = min(polys, key=lambda item: item[2].distance(pt))
    if nearest[2].distance(pt) < 0.05:
        return nearest[0], nearest[1]
    return None, None


def zone_intersections(cfg: ZoningConfig, geometry: dict[str, Any]) -> list[dict[str, Any]]:
    """Porcentaje de área que una geometría cruza con cada zona física ZE."""
    path = cfg.path()
    if not path.exists():
        return []
    polys = _compiled_zones(str(path), path.stat().st_mtime, cfg.campo_zona)
    geom = shape(geometry)
    if geom.is_empty or geom.area <= 0:
        return []
    total = geom.area
    rows = []
    for zid, name, poly in polys:
        inter = geom.intersection(poly)
        if not inter.is_empty and inter.area > 0:
            pct = 100.0 * inter.area / total
            rows.append(
                {
                    "zona": zid,
                    "nombre": name,
                    "porcentaje": round(pct, 1),
                    "color": ZONE_COLORS.get(zid, "#8FA0B3"),
                }
            )
    return sorted(rows, key=lambda r: r["porcentaje"], reverse=True)


def zone_ranking_rows(folder: Path | None = None) -> pd.DataFrame | None:
    """Ranking de comparación de métodos (``ranking.csv``) si existe."""
    base = folder or (PROJECT_ROOT / "resultados" / "zonificacion")
    path = base / "ranking.csv"
    return pd.read_csv(path) if path.exists() else None


def coherence_rows(folder: Path | None = None) -> pd.DataFrame | None:
    """Resumen de evaluación de coherencia B2 vs B2Z (``evaluacion_coherencia.csv``)."""
    base = folder or (PROJECT_ROOT / "resultados" / "zonificacion")
    path = base / "evaluacion_coherencia.csv"
    return pd.read_csv(path) if path.exists() else None


@memo(ttl=CACHE_TTL_S, maxsize=16)
@store.disk_cached("sigmas_zonas")
def _pair_zone_sigmas(settings: Settings, aoi_key: str, pair: YearPair) -> list[dict[str, Any]]:
    from deslizamientos.gee import detection as gee_det

    analysis = get_analysis(settings, aoi_key)
    zones_img, n_zones = analysis.zone_layer
    with gee_slot():
        return gee_det.pair_zone_sigmas(
            analysis.annual_b2(pair.year_from),
            analysis.annual_b2(pair.year_to),
            analysis.terrain.slope,
            analysis.aoi,
            settings.variante_b2.min_obs,
            zones=zones_img,
            n_zones=n_zones,
            min_pixels=settings.zonificacion.sigma_min_pixeles,
        )


def pair_zone_sigmas_table(settings: Settings, aoi_key: str, pair: YearPair) -> list[dict[str, Any]]:
    """Tabla diagnóstica σ por zona × pendiente (archivo JSON o Earth Engine cacheado)."""
    sig_path = (
        PROJECT_ROOT
        / "resultados"
        / "zonificacion"
        / f"sigmas_{pair.year_from}_{pair.year_to}_B2Z.json"
    )
    if sig_path.exists():
        data = json.loads(sig_path.read_text(encoding="utf-8"))
        rows = data.get("sigmas") if isinstance(data, dict) else data
        if isinstance(rows, list):
            return rows
    if not settings.zonificacion.path().exists():
        return []
    return _pair_zone_sigmas(pair_settings(settings, "B2Z"), aoi_key, pair)


# Parroquias de Cotacachi (centroides de referencia + radio aproximado para "Usar como área" y Ctrl+K)
_COTACACHI_PARISHES = [
    {"id": "sagrario", "nombre": "Sagrario (Cotacachi)", "lat": 0.3010, "lon": -78.2630, "radio_km": 4.0},
    {"id": "san_francisco", "nombre": "San Francisco", "lat": 0.2995, "lon": -78.2760, "radio_km": 3.5},
    {"id": "imantag", "nombre": "Imantag", "lat": 0.3420, "lon": -78.2500, "radio_km": 4.5},
    {"id": "quiroga", "nombre": "Quiroga", "lat": 0.2790, "lon": -78.2950, "radio_km": 4.5},
    {"id": "apuela", "nombre": "Apuela", "lat": 0.3590, "lon": -78.5130, "radio_km": 5.5},
    {"id": "plaza_gutierrez", "nombre": "Plaza Gutiérrez (Calvario)", "lat": 0.3510, "lon": -78.4450, "radio_km": 5.0},
    {"id": "penaherrera", "nombre": "Peñaherrera", "lat": 0.3370, "lon": -78.5670, "radio_km": 5.5},
    {"id": "cuellaje", "nombre": "6 de Julio de Cuellaje", "lat": 0.4150, "lon": -78.5320, "radio_km": 6.0},
    {"id": "vacas_galindo", "nombre": "Vacas Galindo (San Miguel)", "lat": 0.2920, "lon": -78.5450, "radio_km": 5.0},
    {"id": "garcia_moreno", "nombre": "García Moreno (Llurimagua)", "lat": 0.2750, "lon": -78.7150, "radio_km": 7.0},
]


def _circle_polygon(lat: float, lon: float, radius_km: float, steps: int = 36) -> dict[str, Any]:
    coords = []
    d_lat = radius_km / 110.574
    d_lon = radius_km / (111.320 * max(math.cos(math.radians(lat)), 1e-6))
    for i in range(steps + 1):
        ang = 2.0 * math.pi * i / steps
        coords.append([round(lon + d_lon * math.cos(ang), 6), round(lat + d_lat * math.sin(ang), 6)])
    return {"type": "Polygon", "coordinates": [coords]}


def parishes_catalog(settings: Settings) -> list[dict[str, Any]]:
    """Lista de parroquias de Cotacachi enriquecida con conteo de eventos SNGR y geometría buffer."""
    counts: dict[str, int] = {}
    extract_path = settings.sngr.extract_path()
    if extract_path.exists():
        try:
            for r in sngr.load_extract_file(extract_path):
                key = r.parish.strip().lower()
                counts[key] = counts.get(key, 0) + 1
        except Exception:
            pass

    out = []
    for p in _COTACACHI_PARISHES:
        n_sngr = sum(
            v
            for k, v in counts.items()
            if p["nombre"].split("(")[0].strip().lower()[:6] in k
        )
        out.append(
            {
                **p,
                "n_eventos_sngr": n_sngr,
                "geometria": _circle_polygon(p["lat"], p["lon"], p["radio_km"]),
            }
        )
    return out
