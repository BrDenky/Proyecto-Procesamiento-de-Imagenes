"""Pestaña 5: cobertura de datos, auditoría de escenas, metodología y fuentes."""

from __future__ import annotations

from collections import Counter

import folium
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from streamlit_folium import st_folium

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain import sngr
from deslizamientos.domain.precipitation import (
    monthly_climatology_table,
    pixel_mask_for_aoi,
    product_agreement,
)
from deslizamientos.domain.quality import Quality

from .. import charts, maps, services
from ..context import AppContext
from . import methodology

QUALITY_ICON = {Quality.RELIABLE: "🟢", Quality.CAUTION: "🟡", Quality.EXCLUDED: "🔴"}


def render(ctx: AppContext) -> None:
    q = ctx.settings.calidad
    st.subheader("Cobertura de datos válidos (Sentinel-2)")
    st.markdown(
        "Lo que importa para detectar cambios no es cuántas escenas entraron al composite, "
        f"sino **qué fracción del AOI tiene al menos {q.min_obs} observaciones limpias**: eso "
        "distingue *sin cambio* de *sin evidencia*."
    )

    table = pd.DataFrame(
        [
            {
                "Año": c.year,
                "Escenas": c.n_scenes,
                "% con ≥1 obs.": round(c.coverage_any * 100, 1),
                f"% con ≥{q.min_obs} obs.": round(c.coverage_min_obs * 100, 1),
                "Mediana obs./píxel": c.median_obs,
                "Calidad": f"{QUALITY_ICON[ctx.qualities[c.year]]} {ctx.qualities[c.year].value}",
            }
            for c in ctx.coverages
        ]
    )
    col_table, col_chart = st.columns([2, 3])
    col_table.dataframe(table, hide_index=True, width="stretch")
    col_table.caption(
        f"Confiable: ≥ {q.min_scenes} escenas y ≥ {q.reliable_coverage:.0%} del AOI con "
        f"≥ {q.min_obs} obs. · Excluido: < {q.caution_coverage:.0%}."
    )
    col_chart.plotly_chart(
        charts.coverage_chart(ctx.coverages, q.min_obs, q.reliable_coverage, q.caution_coverage),
        width="stretch",
    )

    weak = [y for y, qual in ctx.qualities.items() if qual is not Quality.RELIABLE]
    if weak:
        st.warning(
            "Años no confiables: "
            + ", ".join(f"**{y}** ({ctx.qualities[y].value})" for y in weak)
            + ". Los pares que los involucren pueden mostrar huecos de nubes en lugar de "
            "cambios reales; los excluidos se omiten por defecto de la serie."
        )

    _audit_section(ctx)
    _coverage_map_section(ctx, weak)

    st.divider()
    _precipitation_section(ctx)

    st.divider()
    _zoning_section(ctx)

    st.divider()
    methodology.render(ctx)

    st.divider()
    _sources_section()


def _audit_section(ctx: AppContext) -> None:
    with st.expander("Auditoría de escenas Sentinel-2 (identificadores, fechas y nubosidad)"):
        st.caption(
            "Registro de todas las escenas que tocan el área en el año: las aceptadas (con la "
            "fracción del AOI que quedó limpia) y las descartadas con su motivo."
        )
        years = [c.year for c in ctx.coverages]
        year = st.selectbox("Año a auditar", years, index=len(years) - 1, key="audit_year")
        if (
            not st.button("Auditar escenas", key="audit_btn")
            and st.session_state.get("audit_done") != year
        ):
            return
        st.session_state["audit_done"] = year
        rows = services.scene_audit(ctx.settings, ctx.aoi_key, f"{year}-01-01", f"{year + 1}-01-01")
        df = pd.DataFrame(rows)
        if df.empty:
            st.info("No hay escenas para ese año.")
            return
        accepted = df[df["aceptada"]]
        c1, c2, c3 = st.columns(3)
        c1.metric("Escenas que tocan el AOI", len(df))
        c2.metric("Aceptadas", len(accepted))
        c3.metric(
            "Fecha con más área limpia",
            accepted.sort_values("fraccion_limpia_aoi").iloc[-1]["fecha"] if len(accepted) else "—",
        )
        st.dataframe(df, hide_index=True, width="stretch", height=300)
        st.download_button(
            "Descargar auditoría (CSV)",
            df.to_csv(index=False).encode("utf-8"),
            f"auditoria_escenas_{year}.csv",
            "text/csv",
        )


def _coverage_map_section(ctx: AppContext, weak: list[int]) -> None:
    with st.expander("Mapa de observaciones limpias por año (consulta teselas en vivo)"):
        years = [c.year for c in ctx.coverages]
        default = weak[0] if weak else years[0]
        year = st.selectbox("Año", years, index=years.index(default), key="coverage_year")
        if st.checkbox("Cargar mapa de observaciones limpias", value=False, key="cov_map_show"):
            layers = services.year_layers(ctx.settings, ctx.aoi_key, year)
            st_folium(
                maps.build_map(ctx.center, layers, ctx.aoi.geojson, zoom=10),
                height=520,
                use_container_width=True,
                returned_objects=[],
                key=f"cov_map_{year}",
            )
            st.caption("Rojo: pocas observaciones limpias en el año. Azul: ≥ 30.")


def _sources_section() -> None:
    st.subheader("Fuentes de datos externas y oficiales")
    st.dataframe(
        pd.DataFrame(
            [
                {"Fuente": "Límite cantonal CONALI 2018 (DPA INEC 1003)", "Uso": "Área de interés (AOI)", "Resolución / Escala": "Oficial (simplificado a 5 m)"},
                {"Fuente": "Sentinel-2 L2A (COPERNICUS/S2_SR_HARMONIZED)", "Uso": "Detección óptica e índices", "Resolución / Escala": "10–20 m"},
                {"Fuente": "Cloud Score+ (GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED)", "Uso": "Máscara de nubes y sombras", "Resolución / Escala": "10 m"},
                {"Fuente": "Copernicus DEM GLO-30", "Uso": "Pendiente, elevación, curvatura, TPI", "Resolución / Escala": "30 m"},
                {"Fuente": "ESA WorldCover 2021", "Uso": "Exclusión de agua y urbano", "Resolución / Escala": "10 m"},
                {"Fuente": "MERIT Hydro (hnd)", "Uso": "Altura sobre drenaje (HAND)", "Resolución / Escala": "90 m"},
                {"Fuente": "JRC Global Surface Water", "Uso": "Ocurrencia de agua superficial", "Resolución / Escala": "30 m"},
                {"Fuente": "Google Dynamic World v1", "Uso": "Probabilidad de cultivos", "Resolución / Escala": "10 m"},
                {"Fuente": "MODIS MCD64A1 y Hansen GFC v1.13", "Uso": "Quemas y pérdida de dosel", "Resolución / Escala": "500 m / 30 m"},
                {"Fuente": "CHIRPS diario (UCSB-CHG/CHIRPS/DAILY)", "Uso": "Lluvia satelital principal (contexto y episodios)", "Resolución / Escala": "0,05° (~5,5 km), diario"},
                {"Fuente": "GPM IMERG V07 (NASA/GPM_L3/IMERG_V07)", "Uso": "Control de robustez en día local UTC−5", "Resolución / Escala": "0,1° (~11 km), 30 min"},
                {"Fuente": "ERA5-Land diario (ECMWF/ERA5_LAND/DAILY_AGGR)", "Uso": "Referencia relativa en percentiles (sesgo húmedo ×2,4)", "Resolución / Escala": "0,1° (~11 km), diario"},
                {"Fuente": "Registro de eventos SNGR 2010–2023", "Uso": "Exhaustividad por evento", "Resolución / Escala": "93 movimientos en masa"},
                {"Fuente": "Susceptibilidad IIGE 2013", "Uso": "Contexto independiente y variable", "Resolución / Escala": "1:1 000 000"},
                {"Fuente": "Esri World Imagery Wayback & Google Earth Pro", "Uso": "Fotointerpretación de referencia", "Resolución / Escala": "≤ 1 m"},
            ]
        ),
        hide_index=True,
        width="stretch",
    )


def _precipitation_section(ctx: AppContext) -> None:
    st.subheader("Precipitación (contexto)")
    pc = ctx.settings.precipitacion
    st.markdown(
        f"Lluvia diaria satelital con **{pc.producto_principal.upper()}** (grilla nativa de ~5,5 km) "
        + (f"y control **{pc.producto_control.upper()}** (~11 km), " if pc.producto_control else "")
        + "en percentiles locales del periodo base "
        f"{pc.base_inicio}–{pc.base_fin}. Aporta **contexto temporal** (no filtra candidatos de 10 m)."
    )
    try:
        years = tuple(sorted(c.year for c in ctx.coverages) or ctx.settings.periodo.years)
        grid_p = services.rain_grid(
            pc, ctx.aoi_key, pc.producto_principal, min(pc.base_inicio, min(years)), max(years)
        )
        clim_p = services.rain_climatology(pc, ctx.aoi_key, pc.producto_principal)
        mask_p = pixel_mask_for_aoi(grid_p, ctx.aoi.geojson)
        df_ann = services.rain_annual(pc, ctx.aoi_key, years, pc.producto_principal)

        events_per_year: dict[int, int] | None = None
        sngr_path = ctx.settings.sngr.extract_path()
        if sngr_path.exists():
            recs = sngr.select(sngr.load_extract_file(sngr_path), sngr.MASS_MOVEMENT, min(years), max(years))
            counts = Counter(r.date.year for r in recs)
            events_per_year = {y: counts.get(y, 0) for y in years}

        c_ann, c_mon = st.columns(2)
        c_ann.plotly_chart(charts.annual_rain_chart(df_ann, events_per_year), width="stretch")

        mon_frames = [monthly_climatology_table(clim_p, mask_p)]
        grid_c = None
        clim_c = None
        mask_c = None
        if pc.producto_control:
            try:
                grid_c = services.rain_grid(
                    pc, ctx.aoi_key, pc.producto_control, min(pc.base_inicio, min(years)), max(years)
                )
                clim_c = services.rain_climatology(pc, ctx.aoi_key, pc.producto_control)
                mask_c = pixel_mask_for_aoi(grid_c, ctx.aoi.geojson)
                mon_frames.append(monthly_climatology_table(clim_c, mask_c))
            except Exception:
                pass
        c_mon.plotly_chart(charts.monthly_rain_chart(pd.concat(mon_frames, ignore_index=True)), width="stretch")

        if ctx.pairs and not df_ann.empty:
            by_year = {int(r["anio"]): r for _, r in df_ann.iterrows()}
            win_col = f"max_{pc.ventana_episodio_dias}d_mm"
            pair_rows = []
            for p in ctx.pairs:
                r = by_year.get(p.year_to, {})
                prov_tag = " (provisional)" if r.get("provisional") else ""
                pair_rows.append(
                    {
                        "Par": f"{p.label}{prov_tag}",
                        "Año final (mm)": r.get("total_mm"),
                        "Anomalía (%)": r.get("anomalia_pct"),
                        "Días > P95": r.get("dias_sobre_p95"),
                        f"Máx. {pc.ventana_episodio_dias} d (mm)": r.get(win_col),
                    }
                )
            st.dataframe(pd.DataFrame(pair_rows), hide_index=True, width="stretch")

        if grid_c is not None and clim_c is not None:
            with st.expander("Acuerdo entre productos"):
                agree = product_agreement(
                    grid_p,
                    grid_c,
                    mask_p,
                    mask_c,
                    pc.ventana_episodio_dias,
                    clim_a=clim_p,
                    clim_b=clim_c,
                    percentile=pc.percentil_episodio,
                    min_pixels_a=pc.min_pixeles_episodio,
                    min_pixels_b=1,
                    merge_gap_days=pc.separacion_episodios_dias,
                )
                st.dataframe(pd.DataFrame([agree]), hide_index=True, width="stretch")
                st.caption(
                    "Nota: ERA5-Land (~×2,4 sobre CHIRPS en Cotacachi) se interpreta únicamente en "
                    "términos relativos (percentiles y anomalías), nunca en milímetros absolutos."
                )
    except Exception as exc:
        st.info(f"Lluvia no disponible: {exc}")


_ZONE_PALETTE = ("#1b9e77", "#d95f02", "#7570b3", "#e7298a", "#66a61e", "#e6ab02")


def _zoning_section(ctx: AppContext) -> None:
    st.subheader("Zonificación del cantón")
    zc = ctx.settings.zonificacion
    gj = services.zone_geojson(zc)
    if gj is None:
        st.info(
            "Aún no hay zonificación congelada (`data/zonas/zonas_v1.geojson`). "
            "Ejecute `deslizamientos zonas ...` para generarla."
        )
        return

    zone_field = zc.campo_zona
    sample_props = (gj.get("features") or [{}])[0].get("properties") or {}
    t_fields = [k for k in (zone_field, "nombre", "area_km2") if k in sample_props]
    alias_map = {zone_field: "Zona", "nombre": "Nombre", "area_km2": "Área (km²)"}
    tooltip = (
        folium.GeoJsonTooltip(
            fields=t_fields,
            aliases=[alias_map[k] for k in t_fields],
            localize=True,
        )
        if t_fields
        else None
    )

    def _zone_style(feat: dict) -> dict:
        z_val = int((feat.get("properties") or {}).get(zone_field, 1) or 1)
        color = _ZONE_PALETTE[(z_val - 1) % len(_ZONE_PALETTE)]
        return {"color": "#1f2937", "weight": 1.8, "fillColor": color, "fillOpacity": 0.45}

    layer = folium.GeoJson(gj, name="Zonas físicas", style_function=_zone_style, tooltip=tooltip)
    c_map, c_tbl = st.columns([3, 2])
    with c_map:
        st_folium(
            maps.build_map(ctx.center, [], ctx.aoi.geojson, zoom=10, vector_layers=[layer]),
            height=420,
            use_container_width=True,
            returned_objects=[],
            key="dm_zones_map",
        )
    rows = services.zone_summary(zc)
    if rows:
        with c_tbl:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    with st.expander("Comparación de métodos y coherencia del umbral (B2 vs B2Z)", expanded=False):
        ranking = services.zone_ranking_rows()
        if ranking is not None and not ranking.empty:
            st.markdown("**Ranking de métodos de zonificación**")
            st.dataframe(ranking.head(10), hide_index=True, width="stretch")
        report_path = PROJECT_ROOT / "resultados" / "zonificacion" / "informe_zonificacion.md"
        if report_path.exists():
            st.caption(f"Informe completo disponible en `{report_path.relative_to(PROJECT_ROOT)}`.")

        coh = services.coherence_rows()
        if coh is not None and not coh.empty:
            st.markdown("**Evaluación de coherencia del umbral en pares de reserva**")
            if "decision" in coh.columns:
                dec = str(coh["decision"].dropna().iloc[0]) if coh["decision"].notna().any() else "—"
                st.markdown(f"Decisión del protocolo: **{dec}**")
            st.dataframe(coh, hide_index=True, width="stretch")
            if {"par", "variante", "iqr_k_ef"}.issubset(coh.columns):
                fig = go.Figure()
                for var_name, grp in coh.groupby("variante"):
                    fig.add_bar(x=grp["par"], y=grp["iqr_k_ef"], name=f"IQR k_ef ({var_name})")
                fig.update_layout(
                    height=280,
                    margin={"l": 40, "r": 20, "t": 35, "b": 35},
                    barmode="group",
                    title="Dispersión de k efectivo por par de reserva (menor = más coherente)",
                )
                st.plotly_chart(fig, width="stretch")
        st.warning(
            "Precisión no verificada con fotointerpretación (evaluación de coherencia sin etiquetas; ver Anexo A)."
        )
