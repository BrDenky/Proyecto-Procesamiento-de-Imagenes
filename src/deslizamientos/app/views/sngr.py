"""Pestaña 4: contraste con el registro oficial de la SNGR (exhaustividad, mapa y azar)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain import ml, sngr
from deslizamientos.domain.quality import YearPair
from deslizamientos.domain.results import Confidence, features_to_rows
from deslizamientos.domain.validation import samples_from_csv

from .. import maps, services
from ..context import AppContext

SNGR_LAST_YEAR = 2023
MIN_AREA_M2 = 500.0
MAX_POLYGONS = 2000
DEFAULT_N_AZAR = 1000
DEFAULT_N_ANILLO = 20
VALIDATION_DIR = PROJECT_ROOT / "data" / "validacion"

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


def _prob_color(prob: float | None) -> str:
    if prob is None:
        return ONLY_A_COLOR
    if prob >= 0.75:
        return "#d7191c"
    if prob >= 0.50:
        return "#ff8c1a"
    if prob >= 0.25:
        return "#ffd34d"
    return "#2b83ba"


def _polygon_style(feature: dict, color_mode: str = "Confianza (1-3)") -> dict:
    props = feature.get("properties") or {}
    if color_mode == "Probabilidad ML" and props.get("prob_deslizamiento") is not None:
        color = _prob_color(props.get("prob_deslizamiento"))
        return {"color": color, "weight": 2, "fillColor": color, "fillOpacity": 0.55}
    score = props.get("score_max")
    if score in (1, 2, 3):
        color = Confidence(int(score)).color
        return {"color": color, "weight": 2, "fillColor": color, "fillOpacity": 0.55}
    return {"color": ONLY_A_COLOR, "weight": 1.5, "fillColor": ONLY_A_COLOR, "fillOpacity": 0.35}


def render(ctx: AppContext) -> None:
    st.markdown(
        "**¿Encuentra el método los eventos reales?** "
        "Contrasta los candidatos del modelo con los movimientos en masa registrados por la **SNGR** "
        f"(radio de tolerancia: {ctx.settings.sngr.buffer_m:.0f} m)."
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
        else 0
    )
    c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
    pair = pairs[
        c1.radio(
            "Par de años",
            range(len(pairs)),
            default,
            format_func=labels.__getitem__,
            horizontal=True,
            key="sngr_pair",
        )
    ]
    show_a = c2.checkbox("Polígonos solo A", value=True, key="sngr_show_a")
    show_fires = c3.checkbox("Incendios SNGR", value=False, key="sngr_fires")
    show_rasters = c4.checkbox("Capas ráster EE", value=False, key="sngr_rasters")

    records = _records(str(path), path.stat().st_mtime)
    events = sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from, pair.year_to)
    fires = sngr.select(records, (sngr.FOREST_FIRE,), pair.year_from, pair.year_to)
    if not events:
        st.info(f"No hay movimientos en masa SNGR registrados en {pair.label}.")
        return

    active_variant = (
        ctx.settings.deteccion.variant_mode
        if ctx.settings.deteccion.variant_mode in ("B2", "B2Z")
        else "B"
    )
    with st.spinner("Cargando candidatos, eventos SNGR y controles al azar…"):
        feats_a = services.candidate_features(
            ctx.settings, ctx.aoi_key, pair, 10, MIN_AREA_M2, MAX_POLYGONS, "A"
        ).get("features", [])
        feats_b = services.candidate_features(
            ctx.settings, ctx.aoi_key, pair, 10, MIN_AREA_M2, MAX_POLYGONS, active_variant
        ).get("features", [])
        hits = services.sngr_event_hits(
            ctx.settings, ctx.aoi_key, pair, tuple(events), ctx.settings.sngr.buffer_m
        )

    model_bundle = ml.load_probability_model()
    if model_bundle is not None:
        feats_b = ml.score_polygon_features(feats_b, model_bundle=model_bundle)
        feats_a = ml.score_polygon_features(feats_a, model_bundle=model_bundle)

    rows_a = features_to_rows(feats_a)
    rows_b = features_to_rows(feats_b)
    only_a = [f for f in feats_a if (f.get("properties") or {}).get("score_max") not in (1, 2, 3)]

    color_mode = "Confianza (1-3)"
    if any("prob_deslizamiento" in (f.get("properties") or {}) for f in feats_b):
        color_mode = st.radio(
            "Colorear polígonos por",
            ["Probabilidad ML", "Confianza (1-3)"],
            horizontal=True,
            key="sngr_color_mode",
        )

    _summary(ctx, events, hits, rows_a, rows_b, active_variant)
    _map(
        ctx,
        pair,
        (only_a if show_a else []) + feats_b,
        events,
        hits,
        fires if show_fires else [],
        show_rasters,
        color_mode,
    )
    _baseline_section(ctx, pair, records, events, hits)
    _events_table(ctx, events, hits, rows_a, rows_b, pair)
    _one_to_one_section(ctx, pair, records)


def _summary(ctx: AppContext, events, hits, rows_a, rows_b, active_variant: str) -> None:
    rec = sngr.event_recall(hits)
    by_status = {k: sum(1 for h in hits if _status(h) == k) for k in STATUS}
    radius = ctx.settings.sngr.buffer_m

    def pct(v: float | None) -> str:
        return "n/d" if v is None else f"{v:.0%}"

    c = st.columns(5)
    c[0].metric("Eventos SNGR", rec.n_events)
    c[1].metric(f"Detectados por {active_variant}", f"{rec.hits_b} ({pct(rec.recall_b)})")
    c[2].metric("Detectados por A", f"{rec.hits_a} ({pct(rec.recall_a)})")
    c[3].metric("No detectados", by_status["no"])
    c[4].metric("Sin datos (nubes)", by_status["sin_dato"])

    near_a = sngr.candidates_near_events(rows_a, events, radius)
    near_b = sngr.candidates_near_events(rows_b, events, radius)
    st.caption(
        f"Polígonos del modelo: **{len(rows_a)}** de A y **{len(rows_b)}** de {active_variant}. "
        f"El {100 * near_b / max(len(rows_b), 1):.1f} % ({near_b}) de los polígonos de {active_variant} "
        f"y el {100 * near_a / max(len(rows_a), 1):.1f} % ({near_a}) de A están a ≤ {radius:.0f} m "
        "de un evento registrado (la SNGR solo reporta eventos con afectación)."
    )


def _map(
    ctx: AppContext,
    pair: YearPair,
    features,
    events,
    hits,
    fires,
    show_rasters: bool,
    color_mode: str = "Confianza (1-3)",
) -> None:
    hit_by_id = {h["sngr_id"]: h for h in hits}
    layers = []
    if features:
        tooltip_fields = ["score_max", "area_m2"]
        tooltip_aliases = ["Confianza (0 = solo A)", "Área (m²)"]
        if any("prob_deslizamiento" in (f.get("properties") or {}) for f in features):
            tooltip_fields.append("prob_deslizamiento")
            tooltip_aliases.append("Prob. ML")
        layers.append(
            folium.GeoJson(
                {"type": "FeatureCollection", "features": list(features)},
                name=f"Candidatos {pair.label}",
                style_function=lambda f: _polygon_style(f, color_mode),
                tooltip=folium.GeoJsonTooltip(
                    fields=tooltip_fields,
                    aliases=tooltip_aliases,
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
        folium.Circle((e.lat, e.lon), radius=radius, color=color, weight=2, fill=False).add_to(group)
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

    raster_layers = services.pair_layers(ctx.settings, ctx.aoi_key, pair) if show_rasters else []
    m = maps.build_map(
        ctx.center,
        raster_layers,
        ctx.aoi.geojson,
        zoom=11,
        vector_layers=layers,
    )
    st_folium(
        m,
        height=560,
        use_container_width=True,
        returned_objects=[],
        key=f"sngr_cmp_map_{pair.label}_{show_rasters}_{color_mode}",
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


def _baseline_section(ctx: AppContext, pair: YearPair, records, events, hits) -> None:
    st.subheader("¿Más que el azar? (test exacto de Fisher)")
    n_azar, n_anillo = DEFAULT_N_AZAR, DEFAULT_N_ANILLO
    if ctx.advanced_mode:
        with st.expander("Tamaño de controles al azar (avanzado)", expanded=False):
            c1, c2 = st.columns(2)
            n_azar = int(c1.number_input("Círculos al azar en el cantón", 100, 3000, DEFAULT_N_AZAR, 100, key="sngr_n_azar"))
            n_anillo = int(c2.number_input("Círculos por evento en el anillo", 5, 50, DEFAULT_N_ANILLO, 5, key="sngr_n_anillo"))

    nearby = tuple(sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from - 1, pair.year_to + 1))
    controls = services.sngr_controls(
        ctx.settings,
        ctx.aoi_key,
        pair,
        tuple(events),
        nearby,
        n_azar,
        n_anillo,
        ctx.settings.sngr.buffer_m,
    )
    rows = [r.as_dict() for r in sngr.compare_with_baseline(hits, controls)]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(
        "El control en **anillo 1–3 km** comparte el mismo entorno de laderas y vías sin evento "
        "registrado; *p < 0,05* indica ventaja significativa sobre el azar."
    )


def _events_table(ctx: AppContext, events, hits, rows_a, rows_b, pair: YearPair) -> None:
    st.subheader("Detalle por evento SNGR")
    hit_by_id = {h["sngr_id"]: h for h in hits}
    near_a = sngr.nearest_candidates(events, rows_a)
    near_b = sngr.nearest_candidates(events, rows_b)

    pc = ctx.settings.precipitacion
    rain_by_id: dict[str, dict] = {}
    try:
        rain_rows = services.rain_at_events(pc, ctx.aoi_key, tuple(events))
        rain_by_id = {str(r["sngr_id"]): r for r in rain_rows}
    except Exception:
        rain_by_id = {}

    zone_gj = services.zone_geojson(ctx.settings.zonificacion)
    zone_polys: list[tuple[str, Any]] = []
    if zone_gj is not None:
        from shapely.geometry import shape

        z_field = ctx.settings.zonificacion.campo_zona
        for feat in zone_gj.get("features", []):
            props = feat.get("properties") or {}
            z_id = props.get(z_field)
            z_name = props.get("nombre")
            lbl = f"{z_id} · {z_name}" if z_name else str(z_id)
            zone_polys.append((lbl, shape(feat["geometry"])))

    def _event_zone(lat: float, lon: float) -> str | None:
        if not zone_polys:
            return None
        from shapely.geometry import Point

        pt = Point(lon, lat)
        for lbl, poly in zone_polys:
            if poly.covers(pt):
                return lbl
        # Si cae justo en el borde recortado, elegir el polígono más cercano
        return min(zone_polys, key=lambda zp: zp[1].distance(pt))[0]

    prod = pc.producto_principal
    ctrl = pc.producto_control
    table = []
    for e in events:
        h = hit_by_id.get(e.id, {})
        _, da = near_a[e.id]
        cb, db = near_b[e.id]
        row = {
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
        z_lbl = _event_zone(e.lat, e.lon)
        if z_lbl is not None:
            row["Zona"] = z_lbl
        if cb and "prob_deslizamiento" in cb:
            row["Prob. ML más cercano"] = cb["prob_deslizamiento"]
        rr = rain_by_id.get(e.id)
        if rr:
            row["lluvia_3d_mm"] = rr.get(f"{prod}_3d_mm")
            row["lluvia_5d_mm"] = rr.get(f"{prod}_5d_mm")
            row["lluvia_10d_mm"] = rr.get(f"{prod}_10d_mm")
            row["pct_5d"] = rr.get(f"{prod}_5d_pct")
            if ctrl:
                row["pct_5d_control"] = rr.get(f"{ctrl}_5d_pct")
        table.append(row)
    df = pd.DataFrame(table)
    st.dataframe(df, hide_index=True, width="stretch")
    if zone_polys and table:
        zone_stats: dict[str, dict[str, int]] = {}
        for row, e in zip(table, events, strict=True):
            z_lbl = str(row.get("Zona", "Sin zona"))
            h = hit_by_id.get(e.id, {})
            st_dict = zone_stats.setdefault(z_lbl, {"n": 0, "eval": 0, "det": 0})
            st_dict["n"] += 1
            if h.get("evaluable"):
                st_dict["eval"] += 1
                if h.get("detectado_B"):
                    st_dict["det"] += 1
        z_rows = [
            {
                "Zona": k,
                "Eventos": v["n"],
                "Evaluables": v["eval"],
                "Detectados": v["det"],
                "Exhaustividad (%)": round(100.0 * v["det"] / v["eval"], 1) if v["eval"] else None,
            }
            for k, v in sorted(zone_stats.items())
        ]
        st.markdown("**Exhaustividad SNGR por zona (descriptiva)**")
        st.dataframe(pd.DataFrame(z_rows), hide_index=True, width="stretch")
    if "pct_5d" in df.columns:
        valid_pct = df["pct_5d"].dropna()
        if not valid_pct.empty:
            over_p80 = int((valid_pct > 80.0).sum())
            share = 100.0 * over_p80 / len(valid_pct)
            st.caption(
                f"El **{share:.1f} %** de los eventos ({over_p80}/{len(valid_pct)}) supera el P80 "
                f"de la lluvia de 5 días de su lugar ({prod.upper()}, ±{pc.tolerancia_evento_dias} d)."
            )
    st.download_button(
        "Descargar detalle por evento (CSV)",
        df.to_csv(index=False).encode("utf-8"),
        file_name=f"comparacion_sngr_{pair.year_from}_{pair.year_to}.csv",
        mime="text/csv",
    )


def _one_to_one_section(ctx: AppContext, pair: YearPair, records) -> None:
    sample_csv = VALIDATION_DIR / f"muestra_{pair.year_from}_{pair.year_to}.csv"
    if not sample_csv.exists():
        return
    with st.expander(f"Cruce 1:1 con los puntos de la muestra ({pair.label})", expanded=False):
        samples = samples_from_csv(sample_csv.read_text(encoding="utf-8-sig"))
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
        st.dataframe(pd.crosstab(df["estrato"], df["referencia_sngr"]), width="stretch")
        st.download_button(
            "Descargar cruce 1:1 (CSV)",
            sngr.rows_to_csv(rows, sngr.MATCH_COLUMNS),
            file_name=f"sngr_vs_muestra_{pair.year_from}_{pair.year_to}.csv",
            mime="text/csv",
        )
