"""Pestaña: candidatos del modelo frente a los eventos registrados por la SNGR, en un mismo mapa.

Sirve para ver, antes de etiquetar, *qué* está detectando el modelo: si los polígonos caen
sobre los deslizamientos reportados, cerca de vías, en zonas de quemas o en lugares sin ningún
registro. Los polígonos se dibujan como vectores para que se vean a cualquier escala.
"""

from __future__ import annotations

from pathlib import Path

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from deslizamientos.domain import sngr
from deslizamientos.domain.quality import YearPair
from deslizamientos.domain.results import Confidence, features_to_rows

from .. import maps, services
from ..context import AppContext

SNGR_LAST_YEAR = 2023
MIN_AREA_M2 = 500.0  # 5 píxeles de 10 m: la unidad mínima del método
MAX_POLYGONS = 2000

ONLY_A_COLOR = "#b15dff"
STATUS = {
    "B": ("Detectado por B (y A)", "#1a9850"),
    "A": ("Detectado solo por A", "#fdae61"),
    "no": ("No detectado", "#d7191c"),
    "sin_dato": ("Sin datos válidos (nubes)", "#7f7f7f"),
}
FIRE_COLOR = "#000000"


@st.cache_data(show_spinner=False)
def _records(path: str, mtime: float) -> list[sngr.SngrRecord]:
    return sngr.load_extract_file(Path(path))


def _status(hit: dict[str, object]) -> str:
    if not hit.get("evaluable"):
        return "sin_dato"
    if hit.get("detectado_B"):
        return "B"
    if hit.get("detectado_A"):
        return "A"
    return "no"


def _polygon_style(feature: dict) -> dict:
    score = (feature.get("properties") or {}).get("score_max")
    if score in (1, 2, 3):
        color = Confidence(int(score)).color
        return {"color": color, "weight": 2, "fillColor": color, "fillOpacity": 0.55}
    return {"color": ONLY_A_COLOR, "weight": 1.5, "fillColor": ONLY_A_COLOR, "fillOpacity": 0.35}


def render(ctx: AppContext) -> None:
    st.markdown(
        "Polígonos candidatos del modelo y deslizamientos registrados por la **SNGR** en el mismo "
        "mapa. Cada evento se colorea según lo que el modelo marcó a ≤ "
        f"{ctx.settings.sngr.buffer_m:.0f} m del punto reportado (círculo)."
    )
    path = ctx.settings.sngr.extract_path()
    if not path.exists():
        st.warning(
            f"No existe `{ctx.settings.sngr.extract}`: ejecute `deslizamientos sngr-extraer`."
        )
        return
    pairs = [p for p in ctx.pairs if p.year_from <= SNGR_LAST_YEAR]
    if not pairs:
        st.info(f"La base SNGR termina en {SNGR_LAST_YEAR}: no hay pares comparables en la serie.")
        return

    labels = [p.label for p in pairs]
    default = (
        labels.index(ctx.selected_pair.label)
        if ctx.selected_pair and ctx.selected_pair.label in labels
        else len(labels) - 1
    )
    c1, c2, c3 = st.columns([2, 1, 1])
    pair = pairs[
        c1.radio(
            "Par de años",
            range(len(pairs)),
            default,
            format_func=labels.__getitem__,
            horizontal=True,
            key="cmp_pair",
        )
    ]
    show_a = c2.checkbox("Mostrar polígonos solo de A", value=True, key="cmp_show_a")
    show_fires = c3.checkbox("Incendios forestales SNGR", value=False, key="cmp_fires")

    records = _records(str(path), path.stat().st_mtime)
    events = sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from, pair.year_to)
    fires = sngr.select(records, (sngr.FOREST_FIRE,), pair.year_from, pair.year_to)

    done = f"cmp_done_{pair.label}"
    if st.button("Dibujar mapa de comparación", type="primary", key=f"cmp_btn_{pair.label}"):
        st.session_state[done] = True
    if not st.session_state.get(done):
        st.caption(
            f"{len(events)} eventos SNGR de movimientos en masa entre {pair.year_from} y "
            f"{pair.year_to}. El cálculo tarda 1–2 minutos la primera vez."
        )
        return

    with st.spinner("Vectorizando candidatos (A y B) y evaluando cada evento SNGR…"):
        feats_a = services.candidate_features(
            ctx.settings, ctx.aoi_key, pair, 10, MIN_AREA_M2, MAX_POLYGONS, "A"
        ).get("features", [])
        feats_b = services.candidate_features(
            ctx.settings, ctx.aoi_key, pair, 10, MIN_AREA_M2, MAX_POLYGONS, "B"
        ).get("features", [])
        hits = services.sngr_event_hits(
            ctx.settings, ctx.aoi_key, pair, tuple(events), ctx.settings.sngr.buffer_m
        )
    rows = features_to_rows(feats_a)
    rows_b = features_to_rows(feats_b)
    for name, feats in (("A", feats_a), ("B", feats_b)):
        if len(feats) >= MAX_POLYGONS:
            st.warning(
                f"Variante {name}: se usan los {MAX_POLYGONS} polígonos de mayor área (hay más); "
                "los conteos de polígonos de esa variante son un mínimo."
            )
    # En el mapa: polígonos de B con su confianza y, debajo, los de A que no tocan B.
    only_a = [f for f in feats_a if (f.get("properties") or {}).get("score_max") not in (1, 2, 3)]

    _summary(ctx, events, hits, rows, rows_b)
    _map(
        ctx,
        pair,
        (only_a if show_a else []) + feats_b,
        events,
        hits,
        fires if show_fires else [],
        show_a,
    )
    _events_table(events, hits, rows, rows_b)


def _summary(ctx, events, hits, rows, rows_b) -> None:
    by_status = {k: sum(1 for h in hits if _status(h) == k) for k in STATUS}
    radius = ctx.settings.sngr.buffer_m
    c = st.columns(5)
    c[0].metric("Eventos SNGR", len(events))
    c[1].metric("Detectados por B", by_status["B"])
    c[2].metric("Solo por A", by_status["A"])
    c[3].metric("No detectados", by_status["no"])
    c[4].metric("Sin datos (nubes)", by_status["sin_dato"])
    near_a = sngr.candidates_near_events(rows, events, radius)
    near_b = sngr.candidates_near_events(rows_b, events, radius)
    st.caption(
        f"Polígonos del modelo: **{len(rows)}** de la variante A y **{len(rows_b)}** de la B. "
        f"Solo {near_a} de A ({100 * near_a / max(len(rows), 1):.1f} %) y {near_b} de B "
        f"({100 * near_b / max(len(rows_b), 1):.1f} %) tienen su centro a ≤ {radius:.0f} m de un "
        "evento registrado. El resto no tiene registro SNGR: pueden ser deslizamientos sin "
        "afectación (la SNGR no los reporta) o falsas alarmas; eso es lo que decide el etiquetado."
    )


def _map(ctx, pair: YearPair, features, events, hits, fires, show_a: bool) -> None:
    hit_by_id = {h["sngr_id"]: h for h in hits}
    shown = list(features)
    layers = []
    if shown:
        layers.append(
            folium.GeoJson(
                {"type": "FeatureCollection", "features": shown},
                name=f"Candidatos del modelo {pair.label}",
                style_function=_polygon_style,
                tooltip=folium.GeoJsonTooltip(
                    fields=["score_max", "area_m2"],
                    aliases=["Confianza (0 = solo A)", "Área (m²)"],
                    localize=True,
                ),
            )
        )
    group = folium.FeatureGroup(name="Eventos SNGR (movimientos en masa)")
    radius = ctx.settings.sngr.buffer_m
    for e in events:
        h = hit_by_id.get(e.id, {})
        label, color = STATUS[_status(h)]
        popup = (
            f"<b>SNGR {e.id}</b> · {e.date.isoformat()}<br>{e.type.capitalize()} · {e.sector or e.parish}"
            f"<br>Vía afectada: {e.road_m or '—'} m<br><b>{label}</b>"
            f"<br>Área A / B en el círculo: {h.get('area_A_m2', '—')} / {h.get('area_B_m2', '—')} m²"
        )
        folium.Circle((e.lat, e.lon), radius=radius, color=color, weight=2, fill=False).add_to(
            group
        )
        folium.CircleMarker(
            (e.lat, e.lon),
            radius=7,
            color="#ffffff",
            weight=1.5,
            fill=True,
            fill_color=color,
            fill_opacity=1,
            tooltip=f"SNGR {e.id} · {e.date.isoformat()} · {label}",
            popup=folium.Popup(popup, max_width=320),
        ).add_to(group)
    layers.append(group)
    if fires:
        fire_group = folium.FeatureGroup(name="Incendios forestales SNGR")
        for f in fires:
            folium.CircleMarker(
                (f.lat, f.lon),
                radius=4,
                color=FIRE_COLOR,
                fill=True,
                fill_opacity=0.8,
                tooltip=f"Incendio forestal SNGR {f.id} · {f.date.isoformat()}",
            ).add_to(fire_group)
        layers.append(fire_group)

    m = maps.build_map(
        ctx.center,
        services.pair_layers(ctx.settings, ctx.aoi_key, pair),
        ctx.aoi.geojson,
        zoom=11,
        vector_layers=layers,
    )
    st_folium(
        m, height=620, use_container_width=True, returned_objects=[], key=f"cmp_map_{pair.label}"
    )
    st.markdown(
        maps.legend_html(
            [(label, color) for label, color in STATUS.values()]
            + [("Polígono solo A", ONLY_A_COLOR)]
            + maps.CONFIDENCE_LEGEND
            + ([("Incendio forestal SNGR", FIRE_COLOR)] if fires else [])
        ),
        unsafe_allow_html=True,
    )
    st.caption(
        "Puntos: eventos SNGR (clic para ver el detalle). Polígonos: candidatos del modelo, "
        "coloreados por confianza de B; en morado los que solo marca A. En el control de capas "
        "(arriba a la derecha) hay RGB, ΔNDVI, pendiente y quemas MODIS del par."
    )


def _events_table(events, hits, rows, rows_b) -> None:
    st.subheader("Detalle por evento")
    hit_by_id = {h["sngr_id"]: h for h in hits}
    near_a = sngr.nearest_candidates(events, rows)
    near_b = sngr.nearest_candidates(events, rows_b)
    table = []
    for e in events:
        h = hit_by_id.get(e.id, {})
        _, da = near_a[e.id]
        cb, db = near_b[e.id]
        table.append(
            {
                "SNGR": e.id,
                "Fecha": e.date.isoformat(),
                "Tipo": e.type.capitalize(),
                "Parroquia": e.parish,
                "Sector": e.sector,
                "Vía afectada (m)": e.road_m,
                "Resultado": STATUS[_status(h)][0],
                "Datos válidos (%)": h.get("evidencia_%"),
                "Polígono A más cercano (m)": None if da is None else round(da),
                "Polígono B más cercano (m)": None if db is None else round(db),
                "Confianza B más cercano": cb["confianza"] if cb else None,
                "ΔNDVI mín. en el círculo": h.get("dNDVI_min"),
            }
        )
    df = pd.DataFrame(table)
    st.dataframe(df, hide_index=True, width="stretch")
    st.caption(
        "Distancias al centroide del polígono (en polígonos grandes sobreestiman la separación). "
        "Un ΔNDVI mínimo cercano a 0 en un evento no detectado indica que el cambio no es visible "
        "a 10 m en el composite anual (deslizamiento pequeño, ya revegetado o bajo cobertura)."
    )
    st.download_button(
        "Descargar tabla (CSV)",
        df.to_csv(index=False).encode("utf-8"),
        file_name="comparacion_sngr_por_evento.csv",
        mime="text/csv",
    )
