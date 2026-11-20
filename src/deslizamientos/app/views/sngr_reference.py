"""Paso 4 de la validación: el registro de la SNGR como fuente de verdad.

Dos comparaciones complementarias:

- **Por evento** (exhaustividad): ¿cuántos deslizamientos registrados por la SNGR en el
  periodo del par marcan las variantes A y B a ≤ ``buffer_m`` del punto reportado?
- **Cruce 1:1** con los puntos de la muestra: evento SNGR más cercano a cada punto.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from deslizamientos.domain import sngr
from deslizamientos.domain.quality import YearPair
from deslizamientos.domain.validation import ValidationSample

from .. import maps, services
from ..context import AppContext


@st.cache_data(show_spinner=False)
def _records(path: str, mtime: float) -> list[sngr.SngrRecord]:
    return sngr.load_extract_file(Path(path))


def render(ctx: AppContext, pair: YearPair, samples: list[ValidationSample]) -> None:
    cfg = ctx.settings.sngr
    path = cfg.extract_path()
    if not path.exists():
        st.warning(
            f"No existe `{cfg.extract}`. Genérelo desde la base nacional con:\n\n"
            "`deslizamientos sngr-extraer --base ruta/Base_Eventos_2010_2023.csv`"
        )
        return
    records = _records(str(path), path.stat().st_mtime)
    events = sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from, pair.year_to)

    st.markdown(
        f"Fuente de verdad: **registro de eventos de la SNGR 2010–2023** filtrado a "
        f"{cfg.canton} ({len(records)} registros; "
        f"{len(sngr.select(records))} movimientos en masa). Para el par **{pair.label}** hay "
        f"**{len(events)}** deslizamientos/aluviones/hundimientos registrados entre "
        f"{pair.year_from} y {pair.year_to}."
    )
    st.caption(
        f"Radio de tolerancia: {cfg.buffer_m:.0f} m (la SNGR reporta el sector de la vía, no el "
        "polígono). La SNGR solo registra eventos con afectación: sirve para medir cuántos "
        "eventos reales se detectan, pero **la falta de registro no prueba que no hubo "
        "deslizamiento**, así que no produce etiquetas negativas."
    )
    if not events:
        st.info("No hay eventos SNGR en el periodo del par (la base termina en 2023).")
    else:
        _by_event(ctx, pair, events)
    if samples:
        _one_to_one(ctx, pair, samples, records)


def _by_event(ctx: AppContext, pair: YearPair, events: list[sngr.SngrRecord]) -> None:
    st.subheader("Eventos SNGR detectados por cada variante")
    done = f"sngr_hits_done_{pair.label}"
    if st.button("Calcular detección en los eventos SNGR", key=f"sngr_hits_{pair.label}"):
        st.session_state[done] = True
    if not st.session_state.get(done):
        return
    hits = services.sngr_event_hits(
        ctx.settings, ctx.aoi_key, pair, tuple(events), ctx.settings.sngr.buffer_m
    )
    rec = sngr.event_recall(hits)

    def pct(v: float | None) -> str:
        return "n/d" if v is None else f"{v:.0%}"

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Eventos SNGR", rec.n_events)
    c2.metric("Con datos válidos", rec.n_evaluable)
    c3.metric("Detectados por A", f"{rec.hits_a} ({pct(rec.recall_a)})")
    c4.metric("Detectados por B", f"{rec.hits_b} ({pct(rec.recall_b)})")
    if rec.n_evaluable < 20:
        st.caption(
            "Con tan pocos eventos la exhaustividad es muy incierta: cada evento mueve la cifra "
            f"en {100 / max(rec.n_evaluable, 1):.0f} puntos porcentuales."
        )
    df = pd.DataFrame(hits)
    st.dataframe(df.drop(columns=["lat", "lon"]), hide_index=True, width="stretch")
    st.download_button(
        "Descargar tabla (CSV)",
        sngr.rows_to_csv(hits),
        file_name=f"sngr_eventos_detectados_{pair.year_from}_{pair.year_to}.csv",
        mime="text/csv",
    )
    m = maps.build_map(
        ctx.center,
        services.pair_layers(ctx.settings, ctx.aoi_key, pair),
        ctx.aoi.geojson,
        zoom=11,
        markers=[
            (
                h["lat"],
                h["lon"],
                f"SNGR {h['sngr_id']} · {h['fecha']} · A={'sí' if h['detectado_A'] else 'no'} "
                f"B={'sí' if h['detectado_B'] else 'no'}",
            )
            for h in hits
        ],
        circles=[(h["lat"], h["lon"], ctx.settings.sngr.buffer_m) for h in hits],
    )
    st_folium(
        m, height=450, use_container_width=True, returned_objects=[], key=f"sngr_map_{pair.label}"
    )
    _baseline(ctx, pair, events, hits)


def _baseline(
    ctx: AppContext,
    pair: YearPair,
    events: list[sngr.SngrRecord],
    hits: list[dict[str, object]],
) -> None:
    st.subheader("¿Más que el azar?")
    st.markdown(
        "Un círculo de "
        f"{ctx.settings.sngr.buffer_m:.0f} m puesto en cualquier lugar también puede contener "
        "píxeles candidatos. Se compara la tasa de detección en los eventos con la de círculos de "
        "control del mismo tamaño: **al azar en todo el cantón** y **en un anillo de 1–3 km "
        "alrededor de cada evento** (mismo entorno de laderas y vías, sin evento registrado). "
        "*p* es el test exacto de Fisher unilateral."
    )
    c1, c2 = st.columns(2)
    n_azar = c1.number_input("Círculos al azar en el cantón", 100, 3000, 1000, 100)
    n_anillo = c2.number_input("Círculos por evento en el anillo", 5, 50, 20, 5)
    done = f"sngr_base_done_{pair.label}"
    if st.button("Calcular línea base", key=f"sngr_base_{pair.label}"):
        st.session_state[done] = True
    if not st.session_state.get(done):
        return
    path = ctx.settings.sngr.extract_path()
    records = _records(str(path), path.stat().st_mtime)
    nearby = tuple(sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from - 1, pair.year_to + 1))
    controls = services.sngr_controls(
        ctx.settings,
        ctx.aoi_key,
        pair,
        tuple(events),
        nearby,
        int(n_azar),
        int(n_anillo),
        ctx.settings.sngr.buffer_m,
    )
    rows = [r.as_dict() for r in sngr.compare_with_baseline(hits, controls)]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(
        "veces_sobre_azar = tasa en eventos / tasa en controles. Con p ≥ 0,05 no se puede "
        "afirmar que el método detecte los eventos registrados mejor que un círculo cualquiera."
    )
    st.download_button(
        "Descargar línea base (CSV)",
        sngr.rows_to_csv(rows),
        file_name=f"sngr_linea_base_{pair.year_from}_{pair.year_to}.csv",
        mime="text/csv",
    )


def _one_to_one(
    ctx: AppContext,
    pair: YearPair,
    samples: list[ValidationSample],
    records: list[sngr.SngrRecord],
) -> None:
    st.subheader("Cruce 1:1 con los puntos de la muestra")
    cfg = ctx.settings.sngr
    rows = sngr.match_samples(
        samples, records, pair.year_from, pair.year_to, cfg.buffer_m, cfg.fire_buffer_m
    )
    df = pd.DataFrame(rows, columns=sngr.MATCH_COLUMNS)
    counts = df["referencia_sngr"].value_counts()
    c1, c2, c3 = st.columns(3)
    c1.metric("Con deslizamiento SNGR cerca", int(counts.get("deslizamiento", 0)))
    c2.metric("Con incendio forestal SNGR cerca", int(counts.get("incendio", 0)))
    c3.metric("Sin registro SNGR", int(counts.get("sin_registro", 0)))
    st.markdown("**Referencia SNGR por estrato** (0 = ninguna, 1 = solo A, 2 = A y B)")
    st.dataframe(pd.crosstab(df["estrato"], df["referencia_sngr"]), width="stretch")
    st.caption(
        "Los puntos se sortearon al azar en todo el cantón, por eso casi ninguno cae junto a un "
        "evento registrado. Los incendios cercanos ayudan a explicar falsos positivos (causa "
        "'quema')."
    )
    only = st.checkbox("Mostrar solo puntos con algún registro SNGR", value=True)
    view = df[df["referencia_sngr"] != "sin_registro"] if only else df
    st.dataframe(view, hide_index=True, width="stretch")
    st.download_button(
        "Descargar cruce 1:1 (CSV)",
        sngr.rows_to_csv(rows, sngr.MATCH_COLUMNS),
        file_name=f"sngr_vs_muestra_{pair.year_from}_{pair.year_to}.csv",
        mime="text/csv",
    )
