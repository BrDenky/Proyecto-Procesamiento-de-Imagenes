"""Pestaña: análisis dirigido por eventos conocidos (prensa, SNGR/SGR, campo)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from deslizamientos.config import PROJECT_ROOT, S2_FIRST_YEAR
from deslizamientos.domain.events import (
    EventError,
    KnownEvent,
    bracketing_pair,
    event_windows,
    events_to_csv,
    parse_events_csv,
)
from deslizamientos.domain.precipitation import episode_to_event, rain_at

from .. import charts, maps, services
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
    source_mode = st.radio(
        "Origen de eventos",
        ["Archivo / SNGR", "Episodios de lluvia"],
        horizontal=True,
        key="events_source_mode",
    )

    if source_mode == "Episodios de lluvia":
        pc = ctx.settings.precipitacion
        try:
            eps = services.rain_episodes(pc, ctx.aoi_key, start_year=S2_FIRST_YEAR)
            events = [episode_to_event(ep) for ep in reversed(eps)]
        except Exception as exc:
            st.info(f"No se pudieron cargar episodios de lluvia: {exc}")
            events = []
    else:
        events = _events()
        _event_inputs(events)

    if not events:
        st.info(
            f"No hay eventos disponibles para mostrar en `{source_mode}`."
        )
        return

    labels = [f"{e.name} ({e.date.isoformat()})" for e in events]
    idx = st.selectbox("Evento", range(len(events)), format_func=lambda i: labels[i])
    event = events[idx]
    cfg = ctx.settings.eventos
    default_pre = 60 if source_mode == "Episodios de lluvia" else cfg.pre_days
    default_post = 60 if source_mode == "Episodios de lluvia" else cfg.post_days

    c1, c2, c3 = st.columns(3)
    pre_days = c1.slider("Días antes", 15, 365, min(365, default_pre), step=15)
    post_days = c2.slider("Días después", 15, 365, min(365, default_post), step=15)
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

    _event_precipitation_block(ctx, event)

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


def _event_precipitation_block(ctx: AppContext, event: KnownEvent) -> None:
    pc = ctx.settings.precipitacion
    try:
        y0 = max(pc.base_inicio, event.date.year - 1)
        y1 = min(date.today().year, event.date.year + 1)
        grid = services.rain_grid(pc, ctx.aoi_key, pc.producto_principal, y0, y1)
        clim = services.rain_climatology(pc, ctx.aoi_key, pc.producto_principal)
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
            return
        cols = st.columns(len(pc.ventanas_dias))
        for col, w in zip(cols, sorted(pc.ventanas_dias), strict=True):
            v = pr.acc_mm[w]
            pct = pr.percentile[w]
            val_txt = "n/d" if v != v else f"{v:.1f} mm"
            pct_txt = None if pct != pct else f"P{pct:.0f}"
            col.metric(f"Lluvia {w} d ({pr.product.upper()})", val_txt, pct_txt)

        iy, ix = pr.pixel
        d0 = event.date - timedelta(days=30)
        d1 = event.date + timedelta(days=10)
        dates_py = pd.to_datetime(grid.dates)
        mask = (dates_py.date >= d0) & (dates_py.date <= d1)
        series = pd.Series(grid.values[mask, iy, ix], index=dates_py[mask])
        p95_daily = float(clim.quantile_for(min(pc.ventanas_dias), 95.0)[iy, ix]) / max(
            1, min(pc.ventanas_dias)
        )
        st.plotly_chart(
            charts.event_rain_chart(series, pr.used_date, p95_daily, pc.ventanas_dias),
            width="stretch",
        )
    except Exception as exc:
        st.info(f"Serie de lluvia no disponible para el evento: {exc}")
