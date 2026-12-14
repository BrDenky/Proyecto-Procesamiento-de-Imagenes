"""Exportación directa a formatos SIG (GeoPackage, GeoJSON, KML, CSV) y a Google Drive."""

from __future__ import annotations

import csv
import io
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import geopandas as gpd
from shapely.geometry import Point, shape

from deslizamientos import __version__
from deslizamientos.config import Settings
from deslizamientos.domain.quality import YearPair
from deslizamientos.domain.results import features_to_rows
from deslizamientos.gee import export

from . import gee_slot
from .contexto import get_analysis, method_fingerprint, pair_settings
from .deteccion import _polygons


def build_export_metadata(
    settings: Settings,
    *,
    objeto: str,
    par: str | None = None,
    variante: str | None = None,
    filtros: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "proyecto": "Detección de deslizamientos — cantón Cotacachi",
        "version_metodo": __version__,
        "huella_metodo": method_fingerprint(settings),
        "objeto": objeto,
        "par": par or "",
        "variante": variante or settings.deteccion.variant_mode,
        "filtros": filtros or {},
        "fecha_exportacion_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def _features_to_gdf(features: list[dict[str, Any]]) -> gpd.GeoDataFrame:
    if not features:
        return gpd.GeoDataFrame({"id": []}, geometry=[], crs="EPSG:4326")
    geoms = []
    rows = []
    for f in features:
        geom = f.get("geometry")
        if geom is None:
            props = f.get("properties") or {}
            if "lon" in props and "lat" in props:
                geoms.append(Point(float(props["lon"]), float(props["lat"])))
            else:
                continue
        else:
            geoms.append(shape(geom))
        props = {}
        for k, v in (f.get("properties") or {}).items():
            if isinstance(v, dict | list):
                props[k] = json.dumps(v, ensure_ascii=False)
            else:
                props[k] = v
        rows.append(props)
    return gpd.GeoDataFrame(rows, geometry=geoms, crs="EPSG:4326")


def export_to_gpkg(
    candidates: list[dict[str, Any]],
    metadata: dict[str, Any],
    *,
    area_geometry: dict[str, Any] | None = None,
    sngr_events: list[dict[str, Any]] | None = None,
) -> bytes:
    """Genera un archivo GeoPackage (.gpkg) multi-capa compatible con QGIS."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_path = Path(tmpdir) / "export.gpkg"

        cand_gdf = _features_to_gdf(candidates)
        cand_gdf.to_file(out_path, layer="candidatos", driver="GPKG", engine="pyogrio")

        if area_geometry is not None:
            area_gdf = gpd.GeoDataFrame(
                [
                    {
                        "nombre": "Área seleccionada",
                        "par": metadata.get("par", ""),
                        "version_metodo": metadata.get("version_metodo", ""),
                    }
                ],
                geometry=[shape(area_geometry)],
                crs="EPSG:4326",
            )
            area_gdf.to_file(out_path, layer="area_seleccionada", driver="GPKG", engine="pyogrio")

        if sngr_events:
            sngr_gdf = _features_to_gdf(sngr_events)
            sngr_gdf.to_file(out_path, layer="eventos_sngr", driver="GPKG", engine="pyogrio")

        # Capa/tabla de metadatos para trazabilidad en QGIS
        meta_geom = shape(area_geometry).centroid if area_geometry else Point(-78.5, 0.35)
        meta_gdf = gpd.GeoDataFrame(
            [
                {
                    "version_metodo": metadata["version_metodo"],
                    "huella_metodo": metadata["huella_metodo"],
                    "par": metadata["par"],
                    "variante": metadata["variante"],
                    "filtros_json": json.dumps(metadata["filtros"], ensure_ascii=False),
                    "fecha_exportacion_utc": metadata["fecha_exportacion_utc"],
                }
            ],
            geometry=[meta_geom],
            crs="EPSG:4326",
        )
        meta_gdf.to_file(out_path, layer="metadatos", driver="GPKG", engine="pyogrio")
        return out_path.read_bytes()


def export_to_geojson(
    features: list[dict[str, Any]], metadata: dict[str, Any]
) -> bytes:
    payload = {
        "type": "FeatureCollection",
        "metadata": metadata,
        "features": features,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def _ring_to_kml(ring: list[list[float]]) -> str:
    return " ".join(f"{pt[0]:.6f},{pt[1]:.6f},0" for pt in ring)


def _geom_to_kml(geom: dict[str, Any]) -> str:
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    if gtype == "Point":
        return f"<Point><coordinates>{coords[0]:.6f},{coords[1]:.6f},0</coordinates></Point>"
    if gtype == "Polygon" and coords:
        outer = _ring_to_kml(coords[0])
        return f"<Polygon><outerBoundaryIs><LinearRing><coordinates>{outer}</coordinates></LinearRing></outerBoundaryIs></Polygon>"
    if gtype == "MultiPolygon" and coords:
        polys = "".join(
            f"<Polygon><outerBoundaryIs><LinearRing><coordinates>{_ring_to_kml(poly[0])}</coordinates></LinearRing></outerBoundaryIs></Polygon>"
            for poly in coords
            if poly
        )
        return f"<MultiGeometry>{polys}</MultiGeometry>"
    return ""


def export_to_kml(
    features: list[dict[str, Any]], metadata: dict[str, Any], name: str = "Deslizamientos Cotacachi"
) -> bytes:
    desc = escape(json.dumps(metadata, ensure_ascii=False))
    placemarks = []
    for i, f in enumerate(features, start=1):
        props = f.get("properties") or {}
        pname = escape(str(props.get("id") or f"entidad-{i}"))
        pdesc = escape(
            " · ".join(f"{k}: {v}" for k, v in props.items() if v is not None and k != "id")
        )
        gxml = _geom_to_kml(f.get("geometry") or {})
        placemarks.append(
            f"<Placemark><name>{pname}</name><description>{pdesc}</description>{gxml}</Placemark>"
        )
    kml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2">\n'
        f"<Document><name>{escape(name)}</name><description>{desc}</description>\n"
        + "\n".join(placemarks)
        + "\n</Document></kml>\n"
    )
    return kml.encode("utf-8")


def export_to_csv(
    features: list[dict[str, Any]], metadata: dict[str, Any], *, is_candidates: bool = True
) -> bytes:
    buf = io.StringIO()
    buf.write(
        f"# version_metodo={metadata['version_metodo']} par={metadata['par']} "
        f"variante={metadata['variante']} fecha_utc={metadata['fecha_exportacion_utc']}\n"
    )
    if is_candidates:
        rows = features_to_rows(features)
    else:
        rows = [dict(f.get("properties") or {}) for f in features]
    if not rows:
        return buf.getvalue().encode("utf-8")
    fieldnames: list[str] = []
    for r in rows:
        for k in r:
            if k not in fieldnames:
                fieldnames.append(k)
    writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


# --- Exportación a Google Drive (modo investigador) -------------------------------------------


def start_vector_export(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    scale: int,
    min_area_m2: float,
    folder: str,
    file_format: str,
) -> export.StartedTask:
    variant = (
        settings.deteccion.variant_mode
        if settings.deteccion.variant_mode in ("B2", "B2Z")
        else "B"
    )
    analysis = get_analysis(pair_settings(settings), aoi_key)
    fc = _polygons(analysis, pair, scale, min_area_m2, variant)
    with gee_slot():
        return export.export_vectors_to_drive(
            fc,
            f"deslizamientos_candidatos_{variant}_{pair.year_from}_{pair.year_to}",
            folder,
            file_format,
        )


def start_raster_export(
    settings: Settings, aoi_key: str, pair: YearPair, folder: str
) -> export.StartedTask:
    import ee

    analysis = get_analysis(pair_settings(settings), aoi_key)
    change = analysis.pair_change(pair)
    image = ee.Image.cat(change.score.unmask(0), change.mask_a.unmask(0), change.d_ndvi).toFloat()
    with gee_slot():
        return export.export_raster_to_drive(
            image, analysis.aoi, f"deslizamientos_confianza_{pair.year_from}_{pair.year_to}", folder
        )


def tasks(limit: int = 10) -> list[dict[str, Any]]:
    with gee_slot():
        return export.recent_tasks(limit)
