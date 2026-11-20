"""Barra lateral: parámetros del análisis dentro de un formulario.

Se usa ``st.form`` para que el análisis se recalcule solo al pulsar "Aplicar", no con cada
movimiento de un deslizador (cada recálculo implica peticiones a Earth Engine).
"""

from __future__ import annotations

import streamlit as st

from deslizamientos.config import (
    S2_FIRST_YEAR,
    ConfigError,
    DetectionConfig,
    GeeConfig,
    PeriodConfig,
    QualityConfig,
    Sentinel1Config,
    Sentinel2Config,
    Settings,
)

_APPLIED_KEY = "applied_settings"


def applied_settings(defaults: Settings) -> Settings:
    return st.session_state.get(_APPLIED_KEY, defaults)


def render_settings_form(defaults: Settings) -> Settings:
    """Dibuja el formulario y devuelve la configuración aplicada vigente."""
    current = applied_settings(defaults)
    with st.sidebar.form("parametros"):
        st.subheader("Conexión")
        project = st.text_input(
            "Proyecto de Google Earth Engine",
            value=current.gee.project,
            help="Proyecto de Google Cloud con la API de Earth Engine habilitada.",
        )

        st.subheader("Periodo")
        max_year = max(defaults.periodo.year_end, current.periodo.year_end)
        year_start, year_end = st.slider(
            "Años analizados",
            min_value=S2_FIRST_YEAR,
            max_value=max_year,
            value=(current.periodo.year_start, current.periodo.year_end),
        )

        with st.expander("Detección (Sentinel-2 + DEM)", expanded=True):
            d = current.deteccion
            threshold_mode = st.radio(
                "Umbral de ΔNDVI",
                ["adaptativo", "fijo"],
                index=0 if d.threshold_mode == "adaptativo" else 1,
                format_func=lambda v: "Adaptativo por pendiente" if v == "adaptativo" else "Fijo",
                horizontal=True,
                help="Adaptativo: k desviaciones del ruido de ΔNDVI de la vegetación estable en "
                "cada clase de pendiente (las laderas tienen menos ruido y caídas más pequeñas).",
            )
            adaptive_k = st.slider(
                "k (desviaciones, modo adaptativo)", 2.0, 6.0, float(d.adaptive_k), 0.1
            )
            adaptive_min = st.slider(
                "Caída mínima (modo adaptativo)", -0.30, -0.03, float(d.adaptive_min_drop), 0.01
            )
            ndvi_drop = st.slider(
                "Caída de NDVI (modo fijo, ΔNDVI <)", -0.8, -0.05, d.ndvi_drop, 0.01
            )
            slope_min = st.slider("Pendiente mínima (°)", 0, 45, int(d.slope_min_deg))
            ndvi_pre_min = st.slider(
                "NDVI previo mínimo",
                0.0,
                0.9,
                d.ndvi_pre_min,
                0.05,
                help="Exige vegetación antes del cambio; evita roca, suelo o páramo ya desnudos.",
            )
            bsi_min = st.slider(
                "Aumento mínimo de BSI",
                0.0,
                0.3,
                d.bsi_increase_min,
                0.01,
                help="Un deslizamiento expone suelo: el índice de suelo desnudo debe subir.",
            )
            max_recovery = st.slider(
                "Recuperación máxima para 'persistente'",
                0.1,
                1.0,
                d.max_recovery,
                0.05,
                help="Fracción del NDVI perdido que se recupera al año siguiente.",
            )
            min_patch = st.number_input(
                "Unidad mínima (píxeles de 10 m conectados)", 0, 200, d.min_patch_pixels
            )
            exclude_water = st.checkbox("Excluir agua", d.exclude_water)
            exclude_builtup = st.checkbox("Excluir zonas urbanas", d.exclude_builtup)
            exclude_cropland = st.checkbox(
                "Excluir cultivos (WorldCover)",
                d.exclude_cropland,
                help="Reduce falsos positivos por cosechas, pero oculta deslizamientos sobre cultivos.",
            )
            exclude_burned = st.checkbox(
                "Excluir áreas quemadas (MODIS)",
                d.exclude_burned,
                help="Variante B: descarta píxeles con quema MODIS (500 m) en el periodo del par. "
                "Útil en páramo, donde las quemas imitan cicatrices.",
            )
            stats_scale = st.select_slider(
                "Escala de estadísticas (m)", options=[10, 20, 30, 60, 100], value=d.stats_scale
            )

        with st.expander("Calidad de datos"):
            q = current.calidad
            min_obs = st.number_input("Observaciones limpias mínimas por píxel", 1, 20, q.min_obs)
            min_scenes = st.number_input("Escenas mínimas para 'confiable'", 1, 100, q.min_scenes)
            reliable = st.slider("Cobertura para 'confiable'", 0.0, 1.0, q.reliable_coverage, 0.05)
            caution = st.slider(
                "Cobertura mínima (por debajo: excluido)", 0.0, 1.0, q.caution_coverage, 0.05
            )

        with st.expander("Nubes (Sentinel-2)"):
            s2 = current.sentinel2
            scene_cloud = st.slider(
                "% máximo de nubes por escena", 10, 100, int(s2.scene_cloud_max)
            )
            cloud_mask = st.radio(
                "Máscara de nubes",
                ["cloudscore_plus", "s2cloudless"],
                index=0 if s2.cloud_mask == "cloudscore_plus" else 1,
                format_func=lambda v: "Cloud Score+" if v == "cloudscore_plus" else "s2cloudless",
                horizontal=True,
            )
            cs_threshold = st.slider(
                "Umbral Cloud Score+ (cs_cdf ≥)", 0.30, 0.90, float(s2.cs_threshold), 0.05
            )
            cloud_prob = st.slider(
                "Umbral de probabilidad de nube (s2cloudless)", 10, 90, int(s2.cloud_prob_thresh)
            )
            mask_shadows = st.checkbox("Enmascarar sombras y cirros (SCL)", s2.mask_shadows)

        with st.expander("Radar (Sentinel-1)"):
            s1 = current.sentinel1
            orbit = st.radio(
                "Órbita",
                ["DESCENDING", "ASCENDING"],
                index=0 if s1.orbit_pass == "DESCENDING" else 1,
                horizontal=True,
            )
            change_db = st.slider("Umbral |ΔVH| (dB)", 1.0, 8.0, s1.change_db, 0.5)

        submitted = st.form_submit_button("Aplicar", type="primary", width="stretch")

    if submitted:
        try:
            st.session_state[_APPLIED_KEY] = Settings(
                gee=GeeConfig(project=project.strip()),
                aoi=current.aoi,
                periodo=PeriodConfig(year_start, year_end),
                sentinel2=Sentinel2Config(
                    scene_cloud_max=scene_cloud,
                    cloud_prob_thresh=cloud_prob,
                    mask_shadows=mask_shadows,
                    cloud_mask=cloud_mask,
                    cs_threshold=cs_threshold,
                ),
                calidad=QualityConfig(int(min_obs), int(min_scenes), reliable, caution),
                deteccion=DetectionConfig(
                    ndvi_drop=ndvi_drop,
                    slope_min_deg=slope_min,
                    ndvi_pre_min=ndvi_pre_min,
                    bsi_increase_min=bsi_min,
                    max_recovery=max_recovery,
                    min_patch_pixels=int(min_patch),
                    exclude_water=exclude_water,
                    exclude_builtup=exclude_builtup,
                    exclude_cropland=exclude_cropland,
                    exclude_burned=exclude_burned,
                    stats_scale=int(stats_scale),
                    threshold_mode=threshold_mode,
                    adaptive_k=float(adaptive_k),
                    adaptive_min_drop=float(adaptive_min),
                ),
                sentinel1=Sentinel1Config(orbit, change_db, current.sentinel1.speckle_radius_m),
                eventos=current.eventos,
            )
        except ConfigError as exc:
            st.sidebar.error(f"Parámetro inválido: {exc}")
    return applied_settings(defaults)
