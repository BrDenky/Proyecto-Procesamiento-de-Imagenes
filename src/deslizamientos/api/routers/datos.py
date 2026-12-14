"""Endpoints de datos y método: auditoría de escenas, fuentes externas y metodología."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from deslizamientos.api import demo
from deslizamientos.servicios import deteccion
from deslizamientos.servicios.contexto import get_contexto

router = APIRouter(tags=["datos"])

EXTERNAL_SOURCES = [
    {
        "fuente": "Límite cantonal CONALI 2018 (DPA INEC 1003)",
        "uso": "Área de interés (AOI)",
        "resolucion": "Oficial (simplificado a 5 m)",
        "categoria": "cartografia",
    },
    {
        "fuente": "Sentinel-2 L2A (COPERNICUS/S2_SR_HARMONIZED)",
        "uso": "Detección óptica e índices espectrales",
        "resolucion": "10–20 m",
        "categoria": "satelital",
    },
    {
        "fuente": "Cloud Score+ (GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED)",
        "uso": "Máscara de nubes y sombras",
        "resolucion": "10 m",
        "categoria": "satelital",
    },
    {
        "fuente": "Sentinel-1 GRD (COPERNICUS/S1_GRD)",
        "uso": "Cambio de retrodispersión VH en eventos y huecos ópticos",
        "resolucion": "10 m",
        "categoria": "satelital",
    },
    {
        "fuente": "Copernicus DEM GLO-30 (COPERNICUS/DEM/GLO30_2024_1)",
        "uso": "Relieve 3D, pendiente, elevación, curvatura, TPI",
        "resolucion": "30 m",
        "categoria": "relieve",
    },
    {
        "fuente": "ESA WorldCover 2021 (ESA/WorldCover/v200)",
        "uso": "Exclusión de agua y urbano; contexto de cobertura",
        "resolucion": "10 m",
        "categoria": "cobertura",
    },
    {
        "fuente": "MERIT Hydro (MERIT/Hydro/v1_0_1)",
        "uso": "Altura sobre drenaje (HAND)",
        "resolucion": "90 m",
        "categoria": "relieve",
    },
    {
        "fuente": "JRC Global Surface Water (JRC/GSW1_4/GlobalSurfaceWater)",
        "uso": "Ocurrencia de agua superficial y margen fluvial",
        "resolucion": "30 m",
        "categoria": "cobertura",
    },
    {
        "fuente": "Google Dynamic World v1 (GOOGLE/DYNAMICWORLD/V1)",
        "uso": "Probabilidad de cultivos agrícolas",
        "resolucion": "10 m",
        "categoria": "cobertura",
    },
    {
        "fuente": "MODIS MCD64A1 y Hansen GFC v1.13",
        "uso": "Quemas (páramo) y pérdida de dosel",
        "resolucion": "500 m / 30 m",
        "categoria": "confusores",
    },
    {
        "fuente": "CHIRPS diario (UCSB-CHG/CHIRPS/DAILY)",
        "uso": "Lluvia satelital principal (contexto y episodios)",
        "resolucion": "0,05° (~5,5 km), diario",
        "categoria": "clima",
    },
    {
        "fuente": "GPM IMERG V07 (NASA/GPM_L3/IMERG_V07)",
        "uso": "Control de robustez de lluvia en día local UTC−5",
        "resolucion": "0,1° (~11 km), 30 min",
        "categoria": "clima",
    },
    {
        "fuente": "ERA5-Land diario (ECMWF/ERA5_LAND/DAILY_AGGR)",
        "uso": "Referencia relativa en percentiles (sesgo húmedo ×2,4)",
        "resolucion": "0,1° (~11 km), diario",
        "categoria": "clima",
    },
    {
        "fuente": "Registro de eventos SNGR 2010–2023",
        "uso": "Exhaustividad por evento y contraste frente al azar",
        "resolucion": "93 movimientos en masa",
        "categoria": "oficial",
    },
    {
        "fuente": "Susceptibilidad IIGE 2013",
        "uso": "Contexto independiente de susceptibilidad a movimientos en masa",
        "resolucion": "1:1 000 000",
        "categoria": "oficial",
    },
    {
        "fuente": "Esri World Imagery Wayback & Google Earth Pro",
        "uso": "Fotointerpretación de referencia en campañas de validación",
        "resolucion": "≤ 1 m",
        "categoria": "validacion",
    },
]


@router.get("/datos/auditoria")
def get_auditoria_escenas(
    inicio: str = Query(default="2020-01-01"),
    fin: str = Query(default="2021-01-01"),
) -> dict[str, Any]:
    ctx = get_contexto()
    rows = (
        demo.demo_scene_audit(inicio, fin)
        if ctx.demo_mode
        else deteccion.scene_audit(ctx.settings, ctx.aoi_key, inicio, fin)
    )
    accepted = [r for r in rows if r.get("aceptada")]
    best_date = (
        max(accepted, key=lambda r: float(r.get("fraccion_limpia_aoi") or 0.0)).get("fecha")
        if accepted
        else None
    )
    return {
        "inicio": inicio,
        "fin": fin,
        "total": len(rows),
        "aceptadas": len(accepted),
        "descartadas": len(rows) - len(accepted),
        "mejor_fecha": best_date,
        "escenas": rows,
    }


@router.get("/datos/fuentes")
def get_fuentes_externas() -> list[dict[str, Any]]:
    return EXTERNAL_SOURCES


@router.get("/datos/metodologia")
def get_metodologia() -> dict[str, Any]:
    ctx = get_contexto()
    d = ctx.settings.deteccion
    b2 = ctx.settings.variante_b2
    q = ctx.settings.calidad
    s2 = ctx.settings.sentinel2
    return {
        "resumen": (
            "La revisión de literatura (657 registros de Scopus, 30 estudios seleccionados) concluye "
            "que no existe un sensor universalmente superior y que debe comprobarse el desempeño local "
            "en Cotacachi frente a nubosidad persistente, sombras topográficas y coberturas heterogéneas."
        ),
        "formulas": [
            {
                "nombre": "NDVI (vegetación)",
                "ecuacion": r"\mathrm{NDVI} = \frac{B_8 - B_4}{B_8 + B_4}",
                "nota": "Cambio anual ΔNDVI = NDVI_t1 − NDVI_t0.",
            },
            {
                "nombre": "BSI (índice de suelo desnudo)",
                "ecuacion": r"\mathrm{BSI} = \frac{(B_{11} + B_4) - (B_8 + B_2)}{(B_{11} + B_4) + (B_8 + B_2)}",
                "nota": "Una cicatriz de deslizamiento expone suelo o roca (ΔBSI positivo).",
            },
            {
                "nombre": "Umbral adaptativo por pendiente (y zona en B2Z)",
                "ecuacion": r"\tau_c = \min\!\left(\tau_{\min},\; -k \cdot \sigma_c\right), \quad \sigma_c = \frac{\mathrm{IQR}(\Delta\mathrm{NDVI}_{\text{estable}})}{1{,}349}",
                "nota": f"Con k = {b2.adaptive_k} y piso τ_min = {b2.adaptive_min_drop}.",
            },
            {
                "nombre": "Estimación ponderada por área (Olofsson et al., 2014)",
                "ecuacion": r"\hat{p}_{ij} = \sum_{h} W_h \frac{n_{hij}}{n_h}, \quad W_h = \frac{A_h}{A_{\text{total}}}",
                "nota": "Corrige el sobremuestreo de los estratos detectados.",
            },
        ],
        "flujo": [
            f"1. AOI — cantón Cotacachi ({ctx.aoi.description}).",
            f"2. Sentinel-2 L2A (reflectancia × 0,0001) con máscara Cloud Score+ (cs_cdf ≥ {s2.cs_threshold:.2f}; {b2.cs_threshold:.2f} en B2).",
            f"3. Compuesto anual ({b2.composite}) con NDVI, NDMI, MSAVI, BSI y conteo n_obs.",
            f"4. Diagnóstico de calidad: confiable si ≥ {q.min_scenes} escenas y ≥ {q.reliable_coverage:.0%} del AOI con ≥ {q.min_obs} obs.; excluido si < {q.caution_coverage:.0%}.",
            f"5. Detección B2: ΔNDVI < τ_c, pendiente {b2.slope_mode} > {b2.slope_min_deg:.0f}°, NDVI previo > {b2.ndvi_pre_min:.2f}, unidad mínima ≥ {b2.min_patch_pixels} píxeles (10 m), exclusión de agua JRC (margen {b2.jrc_water_margin_m:.0f} m), cultivos Dynamic World (> {b2.dw_crops_max:.2f}) y quemas MODIS/dNBR.",
            f"6. Confianza aditiva (1–3): +1 si ΔBSI > {b2.bsi_increase_min:.2f} (suelo expuesto) y +1 si la recuperación del año siguiente es < {b2.max_recovery:.0%}.",
            "7. Validación independiente: muestra estratificada con bloques espaciales de calibración/prueba, etiquetado ciego, kappa de Cohen y contraste SNGR con prueba exacta de Fisher.",
        ],
        "interpretacion": [
            "Sin evidencia ≠ sin cambio: las zonas con trama gris no tienen observaciones limpias suficientes.",
            "Recurrencia alta (candidato en varios pares) suele indicar cultivos rotativos o nubes recurrentes.",
            "Confianza alta (3) combina caída de NDVI, exposición de suelo y persistencia; todo candidato requiere verificación.",
            "Detectar un cambio espectral no confirma por sí solo su causa geomorfológica.",
        ],
        "limitaciones": [
            f"Resolución de 10 m: cicatrices menores a ~{max(d.min_patch_pixels, b2.min_patch_pixels) * 100} m² no se detectan.",
            "Composites anuales no fechan el evento dentro del año; utilice la serie NDVI del inspector o el análisis por evento.",
            "La pendiente GLO-30 (30 m) puede subestimar escarpes locales pequeños.",
            "Tala, quemas de páramo o apertura de vías producen caídas de NDVI en ladera.",
            "Sentinel-1 carece de corrección radiométrica del relieve (posible layover o sombra radar).",
            "ESA WorldCover corresponde a 2021; cambios posteriores de uso de suelo pueden no reflejarse.",
        ],
    }
