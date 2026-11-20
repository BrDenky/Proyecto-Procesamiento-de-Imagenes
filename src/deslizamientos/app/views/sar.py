"""Pestaña: cambio de retrodispersión Sentinel-1 para cubrir los huecos ópticos."""

from __future__ import annotations

from datetime import date, timedelta

import streamlit as st
from streamlit_folium import st_folium

from .. import maps, services
from ..context import AppContext

_REQUEST_KEY = "sar_request"
S1_FIRST_DATE = date(2014, 10, 3)


def render(ctx: AppContext) -> None:
    st.markdown(
        "El radar atraviesa las nubes: útil donde la pestaña *Cobertura* muestra huecos "
        "persistentes (p. ej. Intag). Se compara la **mediana de VH (dB)** entre dos periodos "
        "de una misma órbita y se marcan cambios |ΔVH| sobre el umbral en pendientes."
    )
    st.caption(
        "Limitaciones: sin corrección radiométrica del relieve; en laderas con *layover* o "
        "sombra radar el cambio no es interpretable. Úselo como indicio complementario."
    )

    pair = ctx.selected_pair
    default_pre = (
        (date(pair.year_from, 1, 1), date(pair.year_from, 12, 31))
        if pair
        else (date(2020, 1, 1), date(2020, 12, 31))
    )
    default_post = (
        (date(pair.year_to, 1, 1), date(pair.year_to, 12, 31))
        if pair
        else (date(2024, 1, 1), date(2024, 12, 31))
    )

    c1, c2 = st.columns(2)
    pre = c1.date_input(
        "Periodo previo",
        value=default_pre,
        min_value=S1_FIRST_DATE,
        max_value=date.today(),
        key="sar_pre",
    )
    post = c2.date_input(
        "Periodo posterior",
        value=default_post,
        min_value=S1_FIRST_DATE,
        max_value=date.today(),
        key="sar_post",
    )
    if not (
        isinstance(pre, tuple) and len(pre) == 2 and isinstance(post, tuple) and len(post) == 2
    ):
        st.info("Elija fecha inicial y final en ambos periodos.")
        return
    if pre[1] >= post[0]:
        st.error("El periodo previo debe terminar antes de que empiece el posterior.")
        return
    # Fin exclusivo en Earth Engine: se suma un día para incluir la fecha elegida.
    pre_range = (pre[0], pre[1] + timedelta(days=1))
    post_range = (post[0], post[1] + timedelta(days=1))
    use_gaps = st.checkbox(
        f"Resaltar solo huecos ópticos del par {pair.label}" if pair else "Resaltar huecos ópticos",
        value=pair is not None,
        disabled=pair is None,
    )
    optical_pair = pair if use_gaps else None

    request = (pre_range, post_range, optical_pair, ctx.settings.sentinel1)
    if st.button("Calcular cambio radar", type="primary"):
        st.session_state[_REQUEST_KEY] = request
    if st.session_state.get(_REQUEST_KEY) != request:
        return

    result = services.sar_analysis(ctx.settings, ctx.aoi_key, pre_range, post_range, optical_pair)
    n_pre, n_post = result["sar_counts"]
    st.caption(
        f"Órbita {ctx.settings.sentinel1.orbit_pass}: {n_pre} escenas previas, {n_post} posteriores."
    )
    if not result["layers"]:
        st.warning(
            "No hay escenas en alguno de los periodos para esta órbita. Cambie la órbita en la barra lateral."
        )
        return
    st.markdown(
        maps.legend_html(
            [
                ("ΔVH negativo (pérdida de retrodispersión)", "#2166ac"),
                ("ΔVH positivo", "#b2182b"),
                ("Candidato radar", "#00e5ff"),
                ("Sin evidencia óptica", "#7f7f7f"),
            ]
        ),
        unsafe_allow_html=True,
    )
    st_folium(
        maps.build_map(ctx.center, result["layers"], ctx.aoi.geojson),
        height=600,
        use_container_width=True,
        returned_objects=[],
        key="sar_map",
    )
