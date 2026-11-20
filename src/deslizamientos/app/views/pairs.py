"""Pestaña: detección por pares de años y validación visual (Fases 3 y 4)."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from deslizamientos.domain.quality import Quality

from .. import charts, maps, services
from ..context import AppContext

_SERIES_KEY = "series_stats_requested"
_CLICK_KEY = "pairs_last_click"


def render(ctx: AppContext) -> None:
    pair = ctx.selected_pair
    if pair is None:
        st.info("Seleccione un par de años en la barra lateral.")
        return

    st.markdown(
        "Dos variantes, como propone la revisión de literatura: **A** marca toda caída abrupta "
        "de NDVI; **B** conserva esa señal solo en **pendiente**, con **vegetación previa** y "
        "fuera de coberturas que confunden (agua, urbano, nieve). Cada candidato de B recibe una "
        "confianza: *baja*, *media* (+ suelo expuesto o + persistencia) o *alta* (ambas)."
    )
    _pair_summary(ctx)
    _series_table(ctx)

    st.subheader(f"Validación visual — {pair.label}")
    layers = services.pair_layers(ctx.settings, ctx.aoi_key, pair)
    layers += services.series_layers(ctx.settings, ctx.aoi_key, ctx.pairs)
    st.markdown(
        maps.legend_html(
            [
                *maps.CONFIDENCE_LEGEND,
                ("Variante A (capa opcional)", "#b15dff"),
                ("Sin evidencia (sin dato válido)", "#7f7f7f"),
            ]
        ),
        unsafe_allow_html=True,
    )
    result = st_folium(
        maps.build_map(ctx.center, layers, ctx.aoi.geojson),
        height=600,
        use_container_width=True,
        returned_objects=["last_clicked"],
        key=f"pair_map_{pair.label}",
    )
    st.caption(
        "Use el control de capas (arriba a la derecha) para alternar RGB de cada año, ΔNDVI, "
        "pendiente, sombreado, año de primera detección y recurrencia. **Haga clic** en un "
        "candidato para ver su serie temporal de NDVI. Los candidatos miden decenas de metros: "
        "**acerque el mapa** (escala ≤ 1 km) para verlos; la vista general del cantón está en "
        "la pestaña *Inventario*."
    )
    clicked = (result or {}).get("last_clicked")
    if clicked:
        st.session_state[_CLICK_KEY] = (clicked["lat"], clicked["lng"])
    if _CLICK_KEY in st.session_state:
        _point_panel(ctx, *st.session_state[_CLICK_KEY])


def _pair_summary(ctx: AppContext) -> None:
    pair = ctx.selected_pair
    assert pair is not None
    if pair.quality is not Quality.RELIABLE:
        st.warning(
            f"El par {pair.label} tiene calidad **{pair.quality.value}**: interprete los "
            "candidatos con escepticismo y revise la capa *Sin evidencia*."
        )
    if pair.persistence_year is None:
        st.info(
            "No hay un año posterior disponible: la **persistencia no se verifica** y la "
            "confianza máxima posible es *media*."
        )

    with st.spinner(f"Calculando áreas del par {pair.label}…"):
        result = services.pair_stats(ctx.settings, ctx.aoi_key, pair)
    removed = result.filtered_fraction
    top = st.columns(3)
    top[0].metric("Variante A · solo cambio espectral", f"{result.variant_a_km2:.2f} km²")
    top[1].metric(
        "Variante B · cambio + contexto",
        f"{result.total_km2:.2f} km²",
        delta=None if removed is None else f"−{removed:.0%} por los filtros",
        delta_color="off",
    )
    top[2].metric("Sin evidencia (sin datos válidos)", f"{result.no_evidence_km2:.1f} km²")
    cols = st.columns(3)
    for col, (level, area) in zip(cols, result.area_km2_by_confidence.items(), strict=True):
        col.metric(f"B · confianza {level.label}", f"{area:.2f} km²")
    persistence = (
        f"persistencia con {pair.persistence_year}" if pair.persistence_year else "sin persistencia"
    )
    st.caption(f"Par {pair.label} · {persistence} · escala {ctx.settings.deteccion.stats_scale} m")


def _series_table(ctx: AppContext) -> None:
    with st.expander("Resumen de toda la serie", expanded=st.session_state.get(_SERIES_KEY, False)):
        if not ctx.pairs:
            st.info("La serie no tiene pares (se necesitan al menos dos años incluidos).")
            return
        if st.button(f"Calcular los {len(ctx.pairs)} pares de la serie", key="series_btn"):
            st.session_state[_SERIES_KEY] = True
        if not st.session_state.get(_SERIES_KEY):
            st.caption("Cada par requiere un cálculo en Earth Engine (≈ 10–60 s la primera vez).")
            return
        progress = st.progress(0.0)
        rows = []
        for i, pair in enumerate(ctx.pairs, start=1):
            rows.append(services.pair_stats(ctx.settings, ctx.aoi_key, pair))
            progress.progress(i / len(ctx.pairs), text=f"{pair.label} listo")
        progress.empty()
        df = pd.DataFrame([r.as_row() for r in rows])
        df.insert(1, "Calidad", [p.quality.value for p in ctx.pairs])
        st.dataframe(df, hide_index=True, width="stretch")
        st.plotly_chart(charts.pair_stats_chart(rows), width="stretch")
        st.download_button(
            "Descargar CSV",
            df.to_csv(index=False).encode("utf-8"),
            "resumen_pares.csv",
            "text/csv",
        )


def _point_panel(ctx: AppContext, lat: float, lon: float) -> None:
    st.subheader(f"Serie temporal en ({lat:.5f}, {lon:.5f})")
    data = services.point_series(ctx.settings, ctx.aoi_key, lat, lon)
    if not data["observations"] and not data["annual"]:
        st.info("Sin observaciones válidas en este punto (fuera del AOI o siempre nublado).")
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
    st.caption(
        "Un deslizamiento suele verse como un **escalón** brusco y sostenido en el NDVI; una "
        "caída que se recupera en meses sugiere cosecha, nubes residuales o fenología."
    )
