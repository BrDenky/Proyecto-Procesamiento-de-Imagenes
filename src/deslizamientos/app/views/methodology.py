"""Pestaña: metodología, supuestos y limitaciones."""

from __future__ import annotations

import streamlit as st

from ..context import AppContext


def render(ctx: AppContext) -> None:
    d = ctx.settings.deteccion
    q = ctx.settings.calidad
    st.markdown(
        f"""
### Relación con la revisión de literatura

La revisión (657 registros de Scopus, 30 estudios seleccionados) concluye que no hay un sensor
universalmente superior y que **falta comprobar el desempeño local** en Cotacachi, con su
nubosidad, sombras y coberturas heterogéneas. Pregunta del proyecto: *¿qué desempeño tienen los
métodos de detección por cambio espectral al identificar y delimitar deslizamientos en Cotacachi?*
La app implementa el diseño mínimo propuesto (sección 6):

| Propuesta de la revisión | Implementación |
|---|---|
| Auditoría de disponibilidad de imágenes | Cobertura por año + auditoría de escenas (ids, fechas, nubosidad) |
| Factor de escala 0,0001 y máscara de nubes y sombras | Reflectancia 0–1, Cloud Score+ (o s2cloudless + SCL) |
| Variante A: cambio espectral | ΔNDVI bajo el umbral ({_threshold_text(d)}) con datos válidos |
| Variante B: A + filtros topográficos y de cobertura | + pendiente, vegetación previa, WorldCover{", quemas MODIS" if d.exclude_burned else ""} |
| Referencia independiente y muestras negativas | Muestra estratificada etiquetada por fotointerpretación, con causa del cambio |
| Calibración y prueba separadas espacialmente | Bloques de grilla asignados a calibración o prueba |
| P, R, F1, IoU, MCC, matriz de confusión | Pestaña *Validación (A vs B)*, con estimadores ponderados por área |
| Registro de ids, fechas y parámetros | JSON de ejecución junto a cada muestra y auditoría |

### Flujo

1. **AOI** — cantón Cotacachi, límite oficial CONALI 2018 (códigos DPA del INEC); FAO GAUL solo si falta el shapefile. Actual: *{ctx.aoi.description}*.
2. **Sentinel-2 L2A** (`COPERNICUS/S2_SR_HARMONIZED`) escalado a reflectancia (× 0,0001) con máscara
   de nubes por píxel ({_cloud_text(ctx.settings.sentinel2)}).
3. **Composite anual** (mediana del año calendario completo) con NDVI, NDMI, MSAVI, BSI y número de
   observaciones limpias por píxel (`n_obs`).
4. **Diagnóstico de calidad** — fracción del AOI con ≥ {q.min_obs} observaciones limpias; cada año
   se clasifica como *confiable*, *precaución* o *excluido*. Los excluidos se saltan en la serie.
5. **Detección de cambio** (misma unidad mínima de {d.min_patch_pixels} píxeles para ambas variantes):
   - **A:** ΔNDVI bajo el umbral ({_threshold_text(d)}) y ≥ {q.min_obs} obs. en ambos años;
   - **B:** A + pendiente > {d.slope_min_deg:.0f}°, NDVI previo > {d.ndvi_pre_min} y cobertura permitida;
   - confianza de B: +1 si ΔBSI > {d.bsi_increase_min} (suelo expuesto), +1 si el año siguiente se
     recupera menos del {d.max_recovery:.0%} del NDVI perdido (persistencia).
6. **Factores de confusión** — quemas (MODIS MCD64A1) y pérdida de bosque (Hansen GFC) como
   atributos de cada candidato y de cada punto de validación.
7. **Validación** — muestra estratificada (A∩B, solo A, ninguna), etiquetado ciego, métricas con
   ponderación por área (Olofsson et al., 2014), calibración de umbrales e IoU con polígonos.
8. **Exportación** — polígonos con atributos (GeoJSON/CSV directo; SHP/KML/GeoJSON/CSV a Drive),
   ráster de confianza y variante A (GeoTIFF, UTM 17N), muestra en CSV/KML.

### Cómo interpretar

- **Sin evidencia ≠ sin cambio.** Las zonas grises no tienen datos válidos suficientes.
- **Recurrencia alta** (candidato en varios pares) suele indicar cultivos rotativos o nubes
  recurrentes, no deslizamientos.
- **Confianza alta** = caída de NDVI + suelo expuesto + sin recuperación: la combinación más
  consistente con una cicatriz de deslizamiento. Aun así, todo candidato requiere verificación
  (imagen de alta resolución, campo o inventarios oficiales).
- **Detectar un cambio no confirma su causa** (revisión, sección 1). Mientras la validación no
  tenga suficientes puntos etiquetados, los resultados son *mapas de candidatos y evaluación de
  factibilidad*, no un desempeño validado.

### Limitaciones conocidas

- Resolución de 10 m: deslizamientos menores a ~{max(d.min_patch_pixels, 1) * 100} m² no se detectan.
- Composites anuales: no fechan el evento dentro del año; use la serie temporal por punto.
- Pendiente del DEM GLO-30 (30 m): subestima pendientes en cicatrices pequeñas y escarpes.
- Cambios por tala, incendios, quemas agrícolas o vías también reducen el NDVI en ladera. En
  páramo (≈ 3 000 m o más) los candidatos grandes pueden ser quemas: verificar antes de reportar.
- Las ventanas pre/post de un evento pueden caer en estaciones distintas; parte del cambio
  puede ser estacional. Compare con el par anual sugerido.
- El límite oficial se simplifica a 5 m al cargarlo; sin el shapefile, el AOI es el de FAO GAUL 2025 (aproximado).
- Sentinel-1 sin corrección del relieve; *layover*/sombra en laderas muy empinadas.
- WorldCover es de 2021: coberturas posteriores pueden estar mal clasificadas.
"""
    )


def _cloud_text(s2) -> str:
    if s2.cloud_mask == "cloudscore_plus":
        text = f"Cloud Score+, cs_cdf ≥ {s2.cs_threshold:.2f}"
    else:
        text = f"s2cloudless, probabilidad < {s2.cloud_prob_thresh:.0f} %"
    return text + (" + sombras/cirros SCL" if s2.mask_shadows else "")


def _threshold_text(d) -> str:
    if d.threshold_mode == "adaptativo":
        return (
            f"adaptativo: ΔNDVI < min({d.adaptive_min_drop}, −{d.adaptive_k}·σ), con σ el ruido "
            "robusto de ΔNDVI en vegetación estable de cada clase de pendiente"
        )
    return f"fijo: ΔNDVI < {d.ndvi_drop}"
