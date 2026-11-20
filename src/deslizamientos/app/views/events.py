"""Pestaña: análisis dirigido por eventos conocidos (prensa, SNGR/SGR, campo)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import streamlit as st
from streamlit_folium import st_folium

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain.events import (
    EventError,
    KnownEvent,
    bracketing_pair,
    event_windows,
    events_to_csv,
    parse_events_csv,
)

from .. import maps, services
from ..context import AppContext

EVENTS_FILE = PROJECT_ROOT / "data" / "eventos_conocidos.csv"
_EVENTS_KEY = "known_events"
_REQUEST_KEY = "event_request"


def _events() -> list[KnownEvent]:
    if _EVENTS_KEY not in st.session_state:
        events: list[KnownEvent] = []
        if EVENTS_FILE.exists():
            try:
                events = parse_events_csv(EVENTS_FILE.read_text(encoding="utf-8"))
            except EventError as exc:
                st.error(f"{EVENTS_FILE.name}: {exc}")
        st.session_state[_EVENTS_KEY] = events
    return st.session_state[_EVENTS_KEY]


def render(ctx: AppContext) -> None:
    st.markdown(
        "Si existe una fecha y lugar reportados (prensa, informes de la SNGR/SGR, trabajo de "
        "campo), compare ventanas **antes/después** del evento en un radio alrededor del punto, "
        "con Sentinel-2 (óptico) y Sentinel-1 (radar, no le afectan las nubes)."
    )
    events = _events()
    _event_inputs(events)
    if not events:
        st.info(
            f"No hay eventos cargados. Agregue uno arriba o cree `{EVENTS_FILE.relative_to(PROJECT_ROOT)}` "
            "con columnas `nombre,fecha,lat,lon,radio_km,fuente`."
        )
        return

    labels = [f"{e.name} ({e.date.isoformat()})" for e in events]
    idx = st.selectbox("Evento", range(len(events)), format_func=lambda i: labels[i])
    event = events[idx]
    cfg = ctx.settings.eventos

    c1, c2, c3 = st.columns(3)
    pre_days = c1.number_input("Días antes", 30, 730, cfg.pre_days, step=30)
    post_days = c2.number_input("Días después", 30, 730, cfg.post_days, step=30)
    radius = c3.number_input(
        "Radio (km)", 0.5, 50.0, float(event.radius_km or cfg.radius_km), step=0.5
    )
    settings = replace(
        ctx.settings, eventos=replace(cfg, pre_days=int(pre_days), post_days=int(post_days))
    )
    event = replace(event, radius_km=float(radius))

    try:
        windows = event_windows(event, settings.eventos)
    except EventError as exc:
        st.error(str(exc))
        return
    st.caption(
        f"Pre: {windows.pre_start} → {windows.pre_end} · Post: {windows.post_start} → {windows.post_end}"
        + (f" · Fuente: {event.source}" if event.source else "")
    )
    bracket = bracketing_pair(event.date, list(ctx.qualities))
    if bracket:
        st.caption(
            f"En la serie anual, el par más limpio para este evento es **{bracket[0]}→{bracket[1]}** "
            "(el composite del propio año mezcla escenas previas y posteriores)."
        )

    if st.button("Analizar evento", type="primary"):
        st.session_state[_REQUEST_KEY] = (event, settings.eventos)
    if st.session_state.get(_REQUEST_KEY) != (event, settings.eventos):
        return

    result = services.event_analysis(settings, ctx.aoi_key, event)
    pre, post, optical = result["pre"], result["post"], result["optical"]
    n_pre, n_post = result["sar_counts"]
    cols = st.columns(4)
    cols[0].metric("Escenas S2 pre / post", f"{pre['n_scenes']} / {post['n_scenes']}")
    cols[1].metric("Cobertura óptica pre / post", f"{pre['coverage']:.0%} / {post['coverage']:.0%}")
    cols[2].metric("Candidatos ópticos", f"{optical.total_km2 * 100:.1f} ha")
    cols[3].metric("Escenas S1 pre / post", f"{n_pre} / {n_post}")
    if min(pre["coverage"], post["coverage"]) < 0.5:
        st.warning(
            "Cobertura óptica baja en alguna ventana: apóyese en la capa de radar o amplíe las ventanas."
        )
    if not (n_pre and n_post):
        st.warning(
            f"No hay escenas Sentinel-1 en órbita {settings.sentinel1.orbit_pass} en alguna ventana; pruebe la otra órbita."
        )

    st.markdown(
        maps.legend_html(
            [
                *maps.CONFIDENCE_LEGEND,
                ("Radar |ΔVH|", "#00e5ff"),
                ("Sin evidencia óptica", "#7f7f7f"),
            ]
        ),
        unsafe_allow_html=True,
    )
    st_folium(
        maps.build_map(
            (event.lat, event.lon),
            result["layers"],
            ctx.aoi.geojson,
            zoom=14,
            markers=[(event.lat, event.lon, event.name)],
            circles=[(event.lat, event.lon, radius * 1000)],
        ),
        height=600,
        use_container_width=True,
        returned_objects=[],
        key=f"event_map_{idx}",
    )


def _event_inputs(events: list[KnownEvent]) -> None:
    with st.expander("Agregar o cargar eventos", expanded=not events):
        upload = st.file_uploader("CSV de eventos", type=["csv"], key="events_csv")
        if upload is not None and st.button("Cargar CSV"):
            try:
                loaded = parse_events_csv(upload.getvalue().decode("utf-8"))
            except (EventError, UnicodeDecodeError) as exc:
                st.error(f"CSV inválido: {exc}")
            else:
                events.extend(loaded)
                st.success(f"{len(loaded)} eventos cargados.")

        with st.form("nuevo_evento", clear_on_submit=True):
            c1, c2 = st.columns(2)
            name = c1.text_input("Nombre / descripción")
            when = c2.date_input(
                "Fecha", value=date.today(), min_value=date(2017, 4, 1), max_value=date.today()
            )
            c3, c4, c5 = st.columns(3)
            lat = c3.number_input("Latitud", -90.0, 90.0, 0.30, format="%.5f")
            lon = c4.number_input("Longitud", -180.0, 180.0, -78.50, format="%.5f")
            radius = c5.number_input("Radio (km)", 0.5, 50.0, 3.0, step=0.5)
            source = st.text_input("Fuente (URL o referencia)")
            if st.form_submit_button("Agregar evento"):
                try:
                    events.append(KnownEvent(name, when, lat, lon, radius, source))
                except EventError as exc:
                    st.error(str(exc))
                else:
                    st.success(f"Evento '{name}' agregado.")

        if events:
            st.download_button(
                "Descargar eventos (CSV)",
                events_to_csv(events).encode("utf-8"),
                "eventos_conocidos.csv",
                "text/csv",
            )
