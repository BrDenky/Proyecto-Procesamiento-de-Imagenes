"""Pestaña: inventario de candidatos (polígonos) y exportación (Fase 5)."""

from __future__ import annotations

import json

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from deslizamientos.domain.results import Confidence, features_to_rows
from deslizamientos.gee.export import MAX_DIRECT_FEATURES, VECTOR_FORMATS

from .. import maps, services
from ..context import AppContext

_REQUEST_KEY = "inventory_request"


def render(ctx: AppContext) -> None:
    pair = ctx.selected_pair
    if pair is None:
        st.info("Seleccione un par de años en la barra lateral.")
        return

    st.markdown(
        f"Polígonos de candidatos del par **{pair.label}** con atributos para priorizar la "
        "verificación en campo o en QGIS (área, confianza máxima, ΔNDVI, ΔBSI, pendiente y "
        "elevación medias, centroide) y **factores de confusión**: fracción del polígono con "
        "quema MODIS y con pérdida de bosque Hansen en el periodo."
    )
    variant = st.radio(
        "Variante",
        ("B", "A"),
        horizontal=True,
        format_func=lambda v: {
            "B": "B · cambio + filtros (candidatos)",
            "A": "A · solo cambio espectral",
        }[v],
    )
    c1, c2, c3 = st.columns(3)
    scale = c1.select_slider("Escala de vectorización (m)", options=[10, 20, 30], value=10)
    min_area = c2.number_input("Área mínima del polígono (m²)", 0, 100_000, 500, step=100)
    limit = c3.number_input("Máximo de polígonos", 10, MAX_DIRECT_FEATURES, 2000, step=100)

    request = (pair, scale, float(min_area), int(limit), variant)
    if st.button("Generar inventario", type="primary"):
        st.session_state[_REQUEST_KEY] = request
    if st.session_state.get(_REQUEST_KEY) == request:
        _show_inventory(ctx, *request)
    else:
        st.caption("La vectorización se ejecuta en Earth Engine y puede tardar uno o dos minutos.")

    st.divider()
    _drive_export(ctx, scale, float(min_area))


def _show_inventory(
    ctx: AppContext, pair, scale: int, min_area: float, limit: int, variant: str
) -> None:
    geojson = services.candidate_features(
        ctx.settings, ctx.aoi_key, pair, scale, min_area, limit, variant
    )
    features = geojson.get("features", [])
    if not features:
        st.info("No hay candidatos que cumplan los criterios en este par.")
        return

    rows = features_to_rows(features)
    for i, (row, feat) in enumerate(zip(rows, features, strict=True), start=1):
        row["id"] = f"{pair.year_from}{pair.year_to}-{i:04d}"
        feat.setdefault("properties", {})["id"] = row["id"]
    df = pd.DataFrame(rows)

    counts = df["confianza"].value_counts()
    cols = st.columns(4)
    cols[0].metric("Polígonos", len(df))
    for col, level in zip(cols[1:], Confidence, strict=True):
        col.metric(f"Confianza {level.label}", int(counts.get(level.label, 0)))
    if len(features) >= limit:
        st.warning(
            f"Se alcanzó el máximo de {limit} polígonos (los de mayor área). Exporte a Drive para el total."
        )

    priority = df["confianza"].map({"alta": 0, "media": 1, "baja": 2, "solo variante A": 3})
    df = (
        df.assign(_p=priority)
        .sort_values(["_p", "area_ha"], ascending=[True, False])
        .drop(columns="_p")
    )
    st.dataframe(df, hide_index=True, width="stretch", height=320)

    d1, d2 = st.columns(2)
    name = f"candidatos_{pair.year_from}_{pair.year_to}"
    d1.download_button(
        "Descargar GeoJSON",
        json.dumps(geojson).encode("utf-8"),
        f"{name}.geojson",
        "application/geo+json",
    )
    d2.download_button(
        "Descargar CSV", df.to_csv(index=False).encode("utf-8"), f"{name}.csv", "text/csv"
    )

    colors = {c.value: c.color for c in Confidence}
    polygons = folium.GeoJson(
        geojson,
        name="Candidatos",
        style_function=lambda f: {
            "color": colors.get(int(f["properties"].get("score_max") or 1), "#ffd34d"),
            "weight": 2,
            "fillOpacity": 0.35,
        },
        tooltip=folium.GeoJsonTooltip(
            fields=["id", "area_m2", "score_max", "dNDVI", "slope"],
            aliases=["ID", "Área (m²)", "Confianza (1-3)", "ΔNDVI", "Pendiente (°)"],
            localize=True,
        ),
    )
    m = maps.build_map(ctx.center, [], ctx.aoi.geojson, zoom=10, vector_layers=[polygons])
    st_folium(
        m, height=520, use_container_width=True, returned_objects=[], key=f"inv_map_{pair.label}"
    )


def _drive_export(ctx: AppContext, scale: int, min_area: float) -> None:
    pair = ctx.selected_pair
    assert pair is not None
    st.subheader("Exportar a Google Drive")
    st.caption(
        "Para inventarios grandes o rásteres. Las tareas corren en Earth Engine; el resultado queda en su Drive."
    )
    c1, c2 = st.columns(2)
    folder = c1.text_input("Carpeta de Drive", "deslizamientos_cotacachi")
    file_format = c2.selectbox("Formato vectorial", VECTOR_FORMATS)
    b1, b2, b3 = st.columns(3)
    if b1.button("Exportar polígonos"):
        task = services.start_vector_export(
            ctx.settings, ctx.aoi_key, pair, scale, min_area, folder, file_format
        )
        st.success(f"Tarea iniciada: {task.description} ({task.id})")
    if b2.button("Exportar ráster de confianza (GeoTIFF)"):
        task = services.start_raster_export(ctx.settings, ctx.aoi_key, pair, folder)
        st.success(f"Tarea iniciada: {task.description} ({task.id}). Bandas: score (0-3) y dNDVI.")
    if b3.button("Ver estado de tareas"):
        st.dataframe(pd.DataFrame(services.tasks()), hide_index=True, width="stretch")
