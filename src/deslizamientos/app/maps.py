"""Mapas folium con capas de Earth Engine y estilos de visualización."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import ee
import folium
from folium import plugins

from deslizamientos.domain.geometry import GeoJSON, outside_mask
from deslizamientos.domain.geometry import bounds as geo_bounds
from deslizamientos.domain.results import CONFIDENCE_PALETTE, Confidence

# Reflectancia de superficie (0–1) tras aplicar el factor de escala 0,0001.
VIS_RGB = {"bands": ["B4", "B3", "B2"], "min": 0, "max": 0.3, "gamma": 1.2}
VIS_NDVI = {
    "bands": ["NDVI"],
    "min": -0.2,
    "max": 0.9,
    "palette": ["#8c510a", "#f6e8c3", "#1a9850"],
}
VIS_DNDVI = {
    "min": -0.5,
    "max": 0.5,
    "palette": ["#a50026", "#f46d43", "#ffffbf", "#a6d96a", "#006837"],
}
VIS_SLOPE = {"min": 0, "max": 45, "palette": ["#ffffff", "#fdae61", "#d7191c"]}
VIS_HILLSHADE = {"min": 0, "max": 255}
VIS_SCORE = {"min": 1, "max": 3, "palette": CONFIDENCE_PALETTE}
VIS_NO_EVIDENCE = {"palette": ["#7f7f7f"]}
VIS_NOBS = {"bands": ["n_obs"], "min": 0, "max": 30, "palette": ["#d7191c", "#ffffbf", "#2b83ba"]}
VIS_RECURRENCE = {"min": 1, "max": 4, "palette": ["#fee5d9", "#fcae91", "#fb6a4a", "#cb181d"]}
VIS_DVH = {"min": -6, "max": 6, "palette": ["#2166ac", "#f7f7f7", "#b2182b"]}
VIS_SAR_CANDIDATE = {"palette": ["#00e5ff"]}
VIS_VARIANT_A = {"palette": ["#b15dff"]}  # morado: solo cambio espectral
VIS_BURNED = {"palette": ["#000000"]}

AOI_PADDING_DEG = 0.05  # margen alrededor del cantón (≈ 5 km)
AOI_MIN_ZOOM = 10

FIRST_YEAR_PALETTE = ["#440154", "#3b528b", "#21918c", "#5ec962", "#fde725"]


def vis_first_year(year_min: int, year_max: int) -> dict[str, Any]:
    return {"min": year_min, "max": year_max, "palette": FIRST_YEAR_PALETTE}


@dataclass(frozen=True)
class TileLayerSpec:
    """Capa ya publicada en Earth Engine (solo strings: serializable y cacheable)."""

    name: str
    url: str
    shown: bool = True
    opacity: float = 1.0


def ee_layer(
    image: ee.Image, vis: dict[str, Any], name: str, shown: bool = True, opacity: float = 1.0
) -> TileLayerSpec:
    """Publica ``image`` con ``vis`` y devuelve la URL de teselas (una petición al servidor)."""
    map_id = ee.Image(image).getMapId(vis)
    return TileLayerSpec(name, map_id["tile_fetcher"].url_format, shown, opacity)


def build_map(
    center: tuple[float, float],
    layers: Sequence[TileLayerSpec],
    aoi_geojson: GeoJSON | None = None,
    zoom: int = 11,
    markers: Sequence[tuple[float, float, str]] = (),
    circles: Sequence[tuple[float, float, float]] = (),
    vector_layers: Sequence[folium.map.Layer] = (),
) -> folium.Map:
    """Mapa base con imágenes satelitales, topografía y las capas de Earth Engine.

    ``vector_layers`` (p. ej. ``folium.GeoJson``) se agregan aquí y no después: el control
    de capas debe crearse al final, o su JavaScript referencia capas aún no definidas.
    """
    # Con AOI, el mapa queda acotado al cantón: no se puede desplazar ni alejar más allá de su
    # entorno, solo se descargan teselas de esa zona y lo de fuera se oscurece.
    limits: dict = {}
    tile_bounds = None
    if aoi_geojson is not None:
        w, s, e, n = geo_bounds(aoi_geojson)
        pad = AOI_PADDING_DEG
        limits = {
            "max_bounds": True,
            "min_lat": s - pad,
            "max_lat": n + pad,
            "min_lon": w - pad,
            "max_lon": e + pad,
            "max_bounds_viscosity": 1.0,
        }
        tile_bounds = [[s - pad, w - pad], [n + pad, e + pad]]
    m = folium.Map(location=center, zoom_start=zoom, tiles=None, control_scale=True, **limits)
    if limits:
        m.options["min_zoom"] = AOI_MIN_ZOOM  # sin capa base por defecto, folium no lo aplica
    extra = {"bounds": tile_bounds} if tile_bounds else {}
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri World Imagery",
        name="Satélite (Esri)",
        **extra,
    ).add_to(m)
    # Leaflet dibuja encima la última capa base añadida: las alternativas van ocultas.
    folium.TileLayer("OpenTopoMap", name="Topográfico (OpenTopoMap)", show=False, **extra).add_to(m)
    folium.TileLayer("OpenStreetMap", name="Calles (OSM)", show=False, **extra).add_to(m)

    for layer in layers:
        folium.TileLayer(
            tiles=layer.url,
            attr="Google Earth Engine",
            name=layer.name,
            overlay=True,
            control=True,
            show=layer.shown,
            opacity=layer.opacity,
        ).add_to(m)

    if aoi_geojson is not None:
        folium.GeoJson(
            outside_mask(aoi_geojson),
            name="Fuera del cantón",
            control=False,
            interactive=False,
            style_function=lambda _: {"stroke": False, "fillColor": "#000000", "fillOpacity": 0.6},
        ).add_to(m)
        folium.GeoJson(
            aoi_geojson,
            name="Límite AOI",
            style_function=lambda _: {"color": "#ff2d2d", "weight": 2, "fillOpacity": 0},
        ).add_to(m)

    for lat, lon, radius_m in circles:
        folium.Circle((lat, lon), radius=radius_m, color="#00e5ff", weight=2, fill=False).add_to(m)
    for lat, lon, tooltip in markers:
        folium.Marker(
            (lat, lon), tooltip=tooltip, icon=folium.Icon(color="red", icon="info-sign")
        ).add_to(m)
    for vector in vector_layers:
        vector.add_to(m)

    plugins.Fullscreen().add_to(m)
    plugins.MeasureControl(primary_length_unit="meters", primary_area_unit="hectares").add_to(m)
    folium.LayerControl(collapsed=True).add_to(m)
    return m


def legend_html(items: Sequence[tuple[str, str]]) -> str:
    chips = "".join(
        f'<span style="display:inline-flex;align-items:center;margin-right:14px;">'
        f'<span style="width:14px;height:14px;background:{color};border:1px solid #555;'
        f'display:inline-block;margin-right:6px;"></span>{label}</span>'
        for label, color in items
    )
    return f'<div style="font-size:0.9rem;line-height:1.8;">{chips}</div>'


CONFIDENCE_LEGEND = [(f"Confianza {c.label}", c.color) for c in Confidence]


def wayback_map(lat: float, lon: float, tile_url: str, caption: str, zoom: int = 17) -> folium.Map:
    """Mapa con una versión fija de Esri World Imagery Wayback y el punto marcado."""
    m = folium.Map(location=(lat, lon), zoom_start=zoom, tiles=None, control_scale=True)
    folium.TileLayer(
        tiles=tile_url, attr=f"Esri World Imagery Wayback · {caption}", max_zoom=19
    ).add_to(m)
    folium.CircleMarker((lat, lon), radius=6, color="#ff2d2d", weight=2, fill=False).add_to(m)
    folium.Circle(
        (lat, lon), radius=50, color="#ffff00", weight=1, fill=False, dash_array="4"
    ).add_to(m)
    plugins.MeasureControl(primary_length_unit="meters", primary_area_unit="sqmeters").add_to(m)
    return m
