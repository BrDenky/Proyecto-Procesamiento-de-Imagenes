"""Pestaña 2: detección por par de años, mapa de candidatos e inventario exportable."""

from __future__ import annotations

import json

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from deslizamientos.domain import ml
from deslizamientos.domain.quality import Quality
from deslizamientos.domain.results import Confidence, features_to_rows
from deslizamientos.gee.export import MAX_DIRECT_FEATURES, VECTOR_FORMATS

from .. import charts, maps, services
from ..context import AppContext

_CLICK_KEY = "det_last_click"
DEFAULT_SCALE = 10
DEFAULT_MIN_AREA_M2 = 500.0
DEFAULT_LIMIT = 2000


def render(ctx: AppContext) -> None:
    pair = ctx.selected_pair
    if pair is None:
        st.info("Seleccione un par de años en la barra lateral.")
        return

    st.markdown(
        f"**¿Dónde están los candidatos del par {pair.label}?** "
        "La variante **A** marca toda caída abrupta de NDVI; **B** (y **B2**) aplican filtros "
        "de contexto (pendiente, vegetación previa, coberturas) y asignan confianza (*baja*, *media*, *alta*)."
    )
    _pair_summary(ctx)
    _series_summary(ctx)

    st.divider()
    st.subheader(f"Inventario y mapa de candidatos — {pair.label}")

    has_zones = ctx.settings.zonificacion.path().exists()
    variant_options = ["B", "A"]
    if ctx.settings.deteccion.variant_mode == "B2":
        variant_options = ["B2", "B", "A"]
    elif ctx.settings.deteccion.variant_mode == "B2Z":
        variant_options = ["B2Z", "B2", "B", "A"]
    elif ctx.advanced_mode:
        variant_options = ["B2Z", "B2", "B", "A"] if has_zones else ["B2", "B", "A"]
    default_var = ctx.settings.deteccion.variant_mode if ctx.settings.deteccion.variant_mode in variant_options else "B"

    c_var, c_ras = st.columns([2, 2])
    variant = c_var.radio(
        "Variante a mostrar",
        variant_options,
        index=variant_options.index(default_var),
        horizontal=True,
        format_func=lambda v: {
            "B2Z": "B2Z · umbral por zona × pendiente",
            "B2": "B2 · método mejorado (v2)",
            "B": "B · cambio + contexto (v1)",
            "A": "A · solo cambio espectral",
        }[v],
        key="det_variant",
    )
    show_rasters = c_ras.checkbox(
        "Cargar capas ráster de Earth Engine (RGB, ΔNDVI, pendiente, recurrencia)",
        value=False,
        key="det_load_rasters",
        help="Actívelo para inspeccionar teselas ópticas en vivo y consultar series de NDVI al hacer clic.",
    )
    show_zones = (
        c_ras.checkbox("Mostrar zonas", value=False, key="det_show_zones") if has_zones else False
    )

    scale, min_area, limit = DEFAULT_SCALE, DEFAULT_MIN_AREA_M2, DEFAULT_LIMIT
    if ctx.advanced_mode:
        with st.expander("Opciones de vectorización (avanzado)", expanded=False):
            o1, o2, o3 = st.columns(3)
            scale = int(o1.select_slider("Escala (m)", options=[10, 20, 30], value=DEFAULT_SCALE, key="det_scale"))
            min_area = float(
                o2.number_input("Área mínima (m²)", 0, 100_000, int(DEFAULT_MIN_AREA_M2), step=100, key="det_min_area")
            )
            limit = int(
                o3.number_input("Máximo de polígonos", 10, MAX_DIRECT_FEATURES, DEFAULT_LIMIT, step=100, key="det_limit")
            )

    _show_inventory_and_map(
        ctx, pair, scale, min_area, limit, variant, show_rasters, show_zones=show_zones
    )

    if ctx.advanced_mode:
        st.divider()
        _drive_export(ctx, scale, min_area)


def _pair_summary(ctx: AppContext) -> None:
    pair = ctx.selected_pair
    assert pair is not None
    if pair.quality is not Quality.RELIABLE:
        st.warning(
            f"El par {pair.label} tiene calidad **{pair.quality.value}**: interprete los "
            "candidatos con cautela y revise la capa *Sin evidencia*."
        )
    if pair.persistence_year is None:
        st.info(
            "No hay un año posterior disponible: la **persistencia no se verifica** y la "
            "confianza máxima posible es *media*."
        )

    with st.spinner(f"Cargando estadísticas del par {pair.label}…"):
        result = services.pair_stats(ctx.settings, ctx.aoi_key, pair)
    removed = result.filtered_fraction
    top = st.columns(3)
    top[0].metric("Variante A · solo cambio espectral", f"{result.variant_a_km2:.2f} km²")
    active_label = {
        "B2Z": "Variante B2Z · zonas × pendiente",
        "B2": "Variante B2 · contexto v2",
    }.get(ctx.settings.deteccion.variant_mode, "Variante B · cambio + contexto")
    top[1].metric(
        active_label,
        f"{result.total_km2:.2f} km²",
        delta=None if removed is None else f"−{removed:.0%} por los filtros",
        delta_color="off",
    )
    top[2].metric("Sin evidencia (sin datos válidos)", f"{result.no_evidence_km2:.1f} km²")
    cols = st.columns(3)
    for col, (level, area) in zip(cols, result.area_km2_by_confidence.items(), strict=True):
        col.metric(f"Confianza {level.label}", f"{area:.2f} km²")
    persistence = (
        f"persistencia con {pair.persistence_year}" if pair.persistence_year else "sin persistencia"
    )
    st.caption(f"Par {pair.label} · {persistence} · escala {ctx.settings.deteccion.stats_scale} m")


def _series_summary(ctx: AppContext) -> None:
    with st.expander("Área de candidatos en toda la serie (gráfico y tabla)", expanded=False):
        if not ctx.pairs:
            st.info("La serie no tiene pares consecutivos.")
            return
        rows = [services.pair_stats(ctx.settings, ctx.aoi_key, p) for p in ctx.pairs]
        df = pd.DataFrame([r.as_row() for r in rows])
        df.insert(1, "Calidad", [p.quality.value for p in ctx.pairs])
        st.plotly_chart(charts.pair_stats_chart(rows), width="stretch")
        st.dataframe(df, hide_index=True, width="stretch")
        st.download_button(
            "Descargar resumen de serie (CSV)",
            df.to_csv(index=False).encode("utf-8"),
            "resumen_pares.csv",
            "text/csv",
        )


def _prob_color(prob: float | None) -> str:
    if prob is None:
        return "#8a8985"
    if prob >= 0.75:
        return "#d7191c"
    if prob >= 0.50:
        return "#ff8c1a"
    if prob >= 0.25:
        return "#ffd34d"
    return "#2b83ba"


def _show_inventory_and_map(
    ctx: AppContext,
    pair,
    scale: int,
    min_area: float,
    limit: int,
    variant: str,
    show_rasters: bool,
    *,
    show_zones: bool = False,
) -> None:
    geojson = services.candidate_features(
        ctx.settings, ctx.aoi_key, pair, scale, min_area, limit, variant
    )
    features = geojson.get("features", [])
    if not features:
        st.info("No hay candidatos que cumplan los criterios en este par.")
        return

    model_bundle = ml.load_probability_model()
    if model_bundle is not None:
        features = ml.score_polygon_features(features, model_bundle=model_bundle)
        geojson = {**geojson, "features": features}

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
            f"Se alcanzó el máximo de {limit} polígonos (los de mayor área). Active el modo avanzado "
            "para exportar el total a Google Drive."
        )

    has_prob = "prob_deslizamiento" in df.columns and df["prob_deslizamiento"].notna().any()
    color_mode = "Confianza (1-3)"
    if has_prob:
        color_mode = st.radio(
            "Colorear polígonos por",
            ["Probabilidad ML", "Confianza (1-3)"],
            horizontal=True,
            key="det_color_mode",
        )

    colors = {c.value: c.color for c in Confidence}
    tooltip_fields = ["id", "area_m2", "score_max", "dNDVI", "slope"]
    tooltip_aliases = ["ID", "Área (m²)", "Confianza (1-3)", "ΔNDVI", "Pendiente (°)"]
    if has_prob:
        tooltip_fields.append("prob_deslizamiento")
        tooltip_aliases.append("Prob. ML")

    def _style(f):
        props = f.get("properties") or {}
        if color_mode == "Probabilidad ML" and has_prob:
            c = _prob_color(props.get("prob_deslizamiento"))
        else:
            c = colors.get(int(props.get("score_max") or 1), "#b15dff")
        return {"color": c, "weight": 2, "fillColor": c, "fillOpacity": 0.45}

    polygons = folium.GeoJson(
        geojson,
        name=f"Candidatos ({variant})",
        style_function=_style,
        tooltip=folium.GeoJsonTooltip(
            fields=tooltip_fields,
            aliases=tooltip_aliases,
            localize=True,
        ),
    )

    raster_layers = []
    if show_rasters:
        raster_layers = services.pair_layers(ctx.settings, ctx.aoi_key, pair)
        raster_layers += services.series_layers(ctx.settings, ctx.aoi_key, ctx.pairs)

    vector_layers: list[folium.map.Layer] = [polygons]
    if show_zones:
        zone_gj = services.zone_geojson(ctx.settings.zonificacion)
        if zone_gj is not None:
            z_field = ctx.settings.zonificacion.campo_zona
            s_props = (zone_gj.get("features") or [{}])[0].get("properties") or {}
            z_fields = [k for k in (z_field, "nombre") if k in s_props]
            vector_layers.append(
                folium.GeoJson(
                    zone_gj,
                    name="Zonas",
                    style_function=lambda _f: {
                        "color": "#1f2937",
                        "weight": 2.0,
                        "fillOpacity": 0.0,
                    },
                    tooltip=folium.GeoJsonTooltip(fields=z_fields) if z_fields else None,
                )
            )

    legend_items = (
        [
            ("Prob. ≥ 0,75", "#d7191c"),
            ("Prob. 0,50–0,75", "#ff8c1a"),
            ("Prob. 0,25–0,50", "#ffd34d"),
            ("Prob. < 0,25", "#2b83ba"),
        ]
        if (color_mode == "Probabilidad ML" and has_prob)
        else [*maps.CONFIDENCE_LEGEND, ("Variante A (capa opcional)", "#b15dff")]
    )
    legend_items.append(("Sin evidencia (sin dato válido)", "#7f7f7f"))
    st.markdown(maps.legend_html(legend_items), unsafe_allow_html=True)
    result = st_folium(
        maps.build_map(
            ctx.center, raster_layers, ctx.aoi.geojson, zoom=11, vector_layers=vector_layers
        ),
        height=560,
        use_container_width=True,
        returned_objects=["last_clicked"] if show_rasters else [],
        key=f"det_map_{pair.label}_{variant}_{show_rasters}_{show_zones}_{color_mode}",
    )

    if show_rasters:
        clicked = (result or {}).get("last_clicked")
        if clicked:
            st.session_state[_CLICK_KEY] = (clicked["lat"], clicked["lng"])
        if _CLICK_KEY in st.session_state:
            _point_panel(ctx, *st.session_state[_CLICK_KEY])

    if variant == "B2Z":
        with st.expander("Umbral σ por zona × pendiente", expanded=False):
            sig_rows = services.pair_zone_sigmas_table(ctx.settings, ctx.aoi_key, pair)
            if sig_rows:
                st.dataframe(pd.DataFrame(sig_rows), hide_index=True, width="stretch")
            else:
                st.info("No hay tabla σ por zona disponible para este par.")

    priority = df["confianza"].map({"alta": 0, "media": 1, "baja": 2, "solo variante A": 3})
    sort_cols = ["_p", "area_ha"]
    sort_asc = [True, False]
    if "prob_deslizamiento" in df.columns and df["prob_deslizamiento"].notna().any():
        sort_cols = ["prob_deslizamiento", "_p", "area_ha"]
        sort_asc = [False, True, False]
    df = df.assign(_p=priority).sort_values(sort_cols, ascending=sort_asc).drop(columns="_p")
    st.dataframe(df, hide_index=True, width="stretch", height=320)

    d1, d2 = st.columns(2)
    name = f"candidatos_{variant}_{pair.year_from}_{pair.year_to}"
    d1.download_button(
        "Descargar GeoJSON",
        json.dumps(geojson).encode("utf-8"),
        f"{name}.geojson",
        "application/geo+json",
    )
    d2.download_button(
        "Descargar CSV", df.to_csv(index=False).encode("utf-8"), f"{name}.csv", "text/csv"
    )


def _point_panel(ctx: AppContext, lat: float, lon: float) -> None:
    st.subheader(f"Serie temporal de NDVI en ({lat:.5f}, {lon:.5f})")
    data = services.point_series(ctx.settings, ctx.aoi_key, lat, lon)
    if not data["observations"] and not data["annual"]:
        st.info("Sin observaciones válidas en este punto.")
        return
    slope = data.get("slope")
    elevation = data.get("elevation")
    st.caption(
        f"Pendiente: {slope:.1f}° · Elevación: {elevation:.0f} m"
        if slope is not None and elevation is not None
        else "Sin datos de terreno en el punto."
    )
    st.plotly_chart(
        charts.ndvi_series_chart(data["observations"], data["annual"], "NDVI en el punto"),
        width="stretch",
    )


def _drive_export(ctx: AppContext, scale: int, min_area: float) -> None:
    pair = ctx.selected_pair
    assert pair is not None
    st.subheader("Exportar a Google Drive (avanzado)")
    st.caption("Las tareas corren en Earth Engine; el resultado queda en su Google Drive.")
    c1, c2 = st.columns(2)
    folder = c1.text_input("Carpeta de Drive", "deslizamientos_cotacachi", key="det_drive_folder")
    file_format = c2.selectbox("Formato vectorial", VECTOR_FORMATS, key="det_drive_fmt")
    b1, b2, b3 = st.columns(3)
    if b1.button("Exportar polígonos", key="det_exp_vec"):
        task = services.start_vector_export(
            ctx.settings, ctx.aoi_key, pair, scale, min_area, folder, file_format
        )
        st.success(f"Tarea iniciada: {task.description} ({task.id})")
    if b2.button("Exportar ráster de confianza (GeoTIFF)", key="det_exp_ras"):
        task = services.start_raster_export(ctx.settings, ctx.aoi_key, pair, folder)
        st.success(f"Tarea iniciada: {task.description} ({task.id}). Bandas: score y dNDVI.")
    if b3.button("Ver estado de tareas", key="det_exp_tasks"):
        st.dataframe(pd.DataFrame(services.tasks()), hide_index=True, width="stretch")
