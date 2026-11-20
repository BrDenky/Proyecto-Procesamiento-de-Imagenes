"""Punto de entrada de la app Streamlit."""

from __future__ import annotations

import json
import logging

import streamlit as st

from deslizamientos import __version__
from deslizamientos.config import Settings, load_settings
from deslizamientos.domain.quality import (
    Quality,
    YearPair,
    classify_years,
    consecutive_pairs,
    custom_pair,
    usable_years,
)
from deslizamientos.gee.aoi import AoiSource, from_geojson
from deslizamientos.gee.session import GeeAuthError

from . import services
from .context import AppContext
from .sidebar import render_settings_form
from .views import comparison, coverage, events, inventory, methodology, pairs, sar, validation

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

CUSTOM_PAIR = "Personalizado…"


def _connect(settings: Settings) -> None:
    try:
        services.connect(settings.gee.project)
    except GeeAuthError as exc:
        st.error("No se pudo conectar con Google Earth Engine.")
        st.markdown(str(exc))
        st.info(
            "Corrija el proyecto en la barra lateral y pulse **Aplicar**, o autentíquese en una "
            "terminal con `earthengine authenticate` y recargue la página."
        )
        st.stop()


def _resolve_aoi(settings: Settings) -> AoiSource:
    st.sidebar.subheader("Área de interés")
    upload = st.sidebar.file_uploader(
        "Otra área (GeoJSON en EPSG:4326, opcional)",
        type=["geojson", "json"],
        help="Por ejemplo, una parroquia o microcuenca para un análisis más detallado.",
    )
    if upload is not None:
        try:
            aoi = from_geojson(json.loads(upload.getvalue()), upload.name)
        except (ValueError, json.JSONDecodeError) as exc:
            st.sidebar.error(f"GeoJSON inválido: {exc}")
        else:
            st.sidebar.caption(aoi.description)
            return aoi
    try:
        aoi = services.default_aoi(settings.aoi, settings.gee.project)
    except Exception as exc:  # error del servidor o del shapefile: se informa y se detiene
        st.error(f"No se pudo cargar el área de interés: {exc}")
        st.stop()
    st.sidebar.caption(aoi.description)
    return aoi


def _select_pairs(qualities: dict[int, Quality]) -> tuple[tuple[YearPair, ...], YearPair | None]:
    st.sidebar.subheader("Serie y par en revisión")
    all_years = sorted(qualities)
    default_years = usable_years(qualities, include_caution=True)
    chosen = st.sidebar.multiselect(
        "Años incluidos en la serie",
        all_years,
        default=default_years,
        format_func=lambda y: f"{y} ({qualities[y].value})",
        help="Por defecto se omiten los años 'excluidos' por baja cobertura. Puede forzar su "
        "inclusión o exclusión tras revisarlos.",
    )
    overrides = {y: y in chosen for y in all_years}
    series = tuple(consecutive_pairs(qualities, overrides=overrides))

    options = [p.label for p in series] + [CUSTOM_PAIR]
    choice = st.sidebar.selectbox("Par de años", options, index=0 if series else len(options) - 1)
    if choice != CUSTOM_PAIR:
        return series, next(p for p in series if p.label == choice)

    col_a, col_b = st.sidebar.columns(2)
    y0 = col_a.selectbox("Desde", all_years, index=0)
    later = [y for y in all_years if y > y0]
    if not later:
        st.sidebar.warning("Elija un año inicial con años posteriores.")
        return series, None
    y1 = col_b.selectbox("Hasta", later, index=len(later) - 1)
    return series, custom_pair(y0, y1, qualities, chosen)


def main() -> None:
    st.set_page_config(page_title="Deslizamientos Cotacachi", page_icon="⛰️", layout="wide")
    settings = render_settings_form(load_settings())
    _connect(settings)
    aoi = _resolve_aoi(settings)
    services.register_aoi(aoi)

    try:
        covs = tuple(services.coverages(settings, aoi.key))
    except Exception as exc:
        st.error(f"Error al calcular la cobertura de datos: {exc}")
        st.stop()
    qualities = classify_years(covs, settings.calidad)
    series, selected = _select_pairs(qualities)

    ctx = AppContext(settings, aoi, covs, qualities, series, selected)

    st.title("Detección de deslizamientos de tierra — Cotacachi")
    st.caption(
        f"Sentinel-2 · Sentinel-1 · Copernicus DEM · Google Earth Engine "
        f"(proyecto `{settings.gee.project}`) · v{__version__}"
    )

    tab_names = [
        "Cobertura de datos",
        "Detección por pares",
        "Inventario y exportación",
        "Validación (A vs B)",
        "Eventos conocidos",
        "Radar Sentinel-1",
        "Metodología",
        "Modelo vs SNGR",
    ]
    tabs = st.tabs(tab_names)
    views = (coverage, pairs, inventory, validation, events, sar, methodology, comparison)
    for tab, view in zip(tabs, views, strict=True):
        with tab:
            try:
                view.render(ctx)
            except Exception as exc:  # una vista con error no debe tumbar las demás
                logging.getLogger(__name__).exception("Error en la vista %s", view.__name__)
                st.error(f"Error en esta sección: {exc}")
