"""Pestaña 5: cobertura de datos, auditoría de escenas, metodología y fuentes."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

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
                {"Fuente": "Registro de eventos SNGR 2010–2023", "Uso": "Exhaustividad por evento", "Resolución / Escala": "93 movimientos en masa"},
                {"Fuente": "Susceptibilidad IIGE 2013", "Uso": "Contexto independiente y variable", "Resolución / Escala": "1:1 000 000"},
                {"Fuente": "Esri World Imagery Wayback & Google Earth Pro", "Uso": "Fotointerpretación de referencia", "Resolución / Escala": "≤ 1 m"},
            ]
        ),
        hide_index=True,
        width="stretch",
    )
