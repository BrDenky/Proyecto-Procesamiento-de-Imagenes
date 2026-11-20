"""Pestaña: diagnóstico de cobertura de datos válidos (Fase 2.5)."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from deslizamientos.domain.quality import Quality

from .. import charts, maps, services
from ..context import AppContext

QUALITY_ICON = {Quality.RELIABLE: "🟢", Quality.CAUTION: "🟡", Quality.EXCLUDED: "🔴"}


def render(ctx: AppContext) -> None:
    q = ctx.settings.calidad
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
        f"≥ {q.min_obs} obs. · Excluido: < {q.caution_coverage:.0%}. Ajustable en *Calidad de datos*."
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
            "cambios reales; los excluidos se omiten por defecto de la serie (barra lateral)."
        )

    _audit_section(ctx)

    st.subheader("Mapa de observaciones limpias")
    years = [c.year for c in ctx.coverages]
    default = weak[0] if weak else years[0]
    year = st.selectbox("Año", years, index=years.index(default), key="coverage_year")
    layers = services.year_layers(ctx.settings, ctx.aoi_key, year)
    st_folium(
        maps.build_map(ctx.center, layers, ctx.aoi.geojson, zoom=10),
        height=520,
        use_container_width=True,
        returned_objects=[],
        key=f"cov_map_{year}",
    )
    st.caption("Rojo: pocas observaciones limpias en el año (mediana poco robusta). Azul: ≥ 30.")


def _audit_section(ctx: AppContext) -> None:
    with st.expander("Auditoría de escenas Sentinel-2 (identificadores, fechas y nubosidad)"):
        st.caption(
            "Registro de todas las escenas que tocan el área en el año: las aceptadas (con la "
            "fracción del AOI que quedó limpia) y las descartadas con su motivo. Es el primer "
            "producto esperado del proyecto según la revisión de literatura (sección 6.4)."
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
