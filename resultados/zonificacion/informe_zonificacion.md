# Informe de zonificación — Cotacachi

<!-- comparacion:inicio -->

## 1. Comparación de métodos de zonificación (Z4–Z7)

*Generado el 2026-12-10 21:36 UTC con `deslizamientos zonas seleccionar`.*

### 1.1 Protocolo y datos

- Protocolo activo: versión 2, SHA-256 `5d4b96fbbfa20f24…` (base `8ae69644ae6128bd…`).
- Motivo del cambio de protocolo: Benchmark previo a la comparación sobre la malla real de 1 941 celdas (1 937 activas): pygeoda.maxp_tabu (iterations=99) superó 60 s por semilla, mientras pygeoda.maxp_greedy tarda ~1,8–15 s por semilla (iterations=10). Se adopta solver='greedy' e iterations=5 en M6 manteniendo 4 min_area_km2, 3 conjuntos F1/F2/F3 y 20 semillas, sin cambiar criterios, filtros, pesos ni pares.
- Pares de entrenamiento: 2019→2020, 2020→2021; validación: 2021→2022, 2022→2023; reserva (no usados aquí): 2023→2024, 2024→2025.
- Año 2018 excluido por cobertura (coverage_min_obs=0.030 < 0.50).
- Combinaciones evaluadas: 378 (1803 corridas con semillas).
- No se usó ninguna etiqueta ni la muestra de 160 puntos (regla de independencia).

### 1.2 Filtros eliminatorios (§10.1)

Pasan los filtros **54** de 377 combinaciones (sin contar R1, la línea base). Motivos de descarte (una combinación puede tener varios):

- estabilidad (ARI) < 0,70: 266
- zona < 100 km² o K fuera de 3–6: 100
- más del 25 % de celdas reasignadas en el posprocesamiento: 25
- no mejora a R1 en la transferencia de σ: 3

### 1.3 Resumen por método

R1 (sin zonas, umbral solo por pendiente): error de log σ en validación = 0.3941; CV de la tasa de excedencia por celda = 1.404. Para cada método se muestra su mejor combinación (la de mejor puntaje si alguna pasa; si no, la de menor error).

| Método | Comb. | Pasan | Mejor corrida | K | Variables | Mejora vs R1 (%) | CV excedencia | Estabilidad | R² | Compacidad | Zona mín. (km²) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| R1 | 1 | 0 | R1_72cfd43e | 1 | F1 | 0.000 | 1.404 | 1.000 | 0.000 | 0.152 | 1853.065 |
| R0 | 1 | 1 | R0_31a27924 | 4 | F1 | 2.100 | 1.317 | 0.988 | 0.598 | 0.183 | 149.893 |
| M3 | 84 | 14 | M3_d779b4f6 | 3 | F1 | 2.560 | 1.311 | 0.721 | 0.709 | 0.186 | 222.409 |
| M1 | 21 | 9 | M1_e9dede4d | 4 | F1 | 3.040 | 1.299 | 0.707 | 0.762 | 0.250 | 222.409 |
| M2 | 42 | 10 | M2_61ad8b99 | 4 | F1 | 3.160 | 1.303 | 0.821 | 0.756 | 0.275 | 222.409 |
| M4 | 63 | 4 | M4_ffe00561 | 4 | F1 | 2.880 | 1.306 | 0.752 | 0.744 | 0.308 | 222.409 |
| M5 | 126 | 12 | M5_ece66d6e | 4 | F1 | 3.370 | 1.298 | 0.643 | 0.747 | 0.269 | 222.409 |
| M7 | 28 | 4 | M7_d42b9d22 | 3 | F2 | 1.880 | 1.323 | 0.970 | 0.542 | 0.242 | 194.967 |
| M6 | 12 | 0 | M6_e7e122c3 | 4 | F3 | 5.900 | 1.329 | 0.537 | 0.461 | 0.083 | 404.288 |

Motivos de descarte por método:

- **R1**: —
- **R0**: —
- **M3**: estabilidad<0.70: 57; tamano_o_k: 16
- **M1**: reasignacion>25%: 9; tamano_o_k: 6; estabilidad<0.70: 4
- **M2**: estabilidad<0.70: 26; reasignacion>25%: 16; tamano_o_k: 12
- **M4**: estabilidad<0.70: 53; tamano_o_k: 21
- **M5**: estabilidad<0.70: 97; tamano_o_k: 32; no_mejora_R1: 1
- **M7**: estabilidad<0.70: 17; tamano_o_k: 7
- **M6**: estabilidad<0.70: 12; tamano_o_k: 6; no_mejora_R1: 2

### 1.4 Ranking de candidatas (§10.2) y bootstrap

| Rango | Corrida | Método | Variables | K | Mejora vs R1 (%) | CV exc. | Estab. | Puntaje | Gana en bootstrap (%) | DE bootstrap |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | M2_61ad8b99 | M2 | F1 | 4 | 3.165 | 1.303 | 0.821 | 5.059 | 76.000 | 1.662 |
| 2 | M2_13d3858d | M2 | F1 | 4 | 3.417 | 1.300 | 0.776 | 6.412 | 16.000 | 1.104 |
| 3 | M5_ece66d6e | M5 | F1 | 4 | 3.367 | 1.298 | 0.643 | 8.529 | 0.000 | 1.328 |
| 4 | M2_05474b73 | M2 | F3 | 4 | 3.397 | 1.304 | 0.792 | 9.294 | 4.000 | 1.753 |
| 5 | M4_ffe00561 | M4 | F1 | 4 | 2.878 | 1.306 | 0.752 | 9.882 | 0.000 | 2.236 |
| 6 | M1_e9dede4d | M1 | F1 | 4 | 3.036 | 1.299 | 0.707 | 9.941 | 0.000 | 1.883 |
| 7 | M1_24af0703 | M1 | F3 | 5 | 2.704 | 1.315 | 0.876 | 13.647 | 1.000 | 2.011 |
| 8 | M1_b50972df | M1 | F3 | 4 | 3.131 | 1.310 | 0.827 | 10.059 | 2.000 | 1.891 |
| 9 | M1_84437ea1 | M1 | F1 | 4 | 3.129 | 1.312 | 0.750 | 12.000 | 0.000 | 1.901 |
| 10 | M1_87e53f50 | M1 | F1 | 3 | 2.421 | 1.310 | 0.812 | 13.353 | 0.000 | 1.273 |

Puntaje: media ponderada de rangos dentro de las 25 candidatas (1 = mejor; menor es mejor). El bootstrap remuestrea celdas 200 veces para C4.

### 1.5 Selección

- Zonificación **provisional**: **`M2_61ad8b99`** (M2, variables F1, K = 4).

Perfil físico de sus zonas (medias de las variables originales):

| zona | area_km2 | n_celdas | elev_med | pend_media | lluvia_anual | lluvia_estac | frac_limpia | ndvi_med | ndvi_amp | dw_trees | dw_crops | dw_grass | dw_bare | vertiente |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1.00 | 427.44 | 466.00 | 842.64 | 14.28 | 2382.46 | 0.65 | 0.20 | 0.80 | 0.10 | 0.61 | 0.04 | 0.07 | 0.04 | 0.00 |
| 2.00 | 484.05 | 502.00 | 1755.21 | 25.41 | 1819.77 | 0.56 | 0.40 | 0.80 | 0.13 | 0.65 | 0.04 | 0.07 | 0.04 | 0.00 |
| 3.00 | 719.16 | 738.00 | 2717.08 | 23.20 | 1270.73 | 0.44 | 0.49 | 0.73 | 0.11 | 0.46 | 0.05 | 0.17 | 0.04 | 0.02 |
| 4.00 | 222.41 | 235.00 | 3006.72 | 16.61 | 838.50 | 0.40 | 0.48 | 0.58 | 0.17 | 0.24 | 0.14 | 0.18 | 0.06 | 1.00 |

> **Pendiente: interpretabilidad (C5, 15 % del puntaje).** La rúbrica de §9.5 la aplican dos personas sin ver las métricas de ruido. Las fichas están en `fichas_interpretabilidad.csv` y `figuras/fichas_interpretabilidad.png` (códigos anónimos) y la plantilla en `interpretabilidad_plantilla.json`. Tras puntuar, ejecutar `deslizamientos zonas seleccionar --interpretabilidad <json con run_id>` y solo entonces `zonas congelar`.

### 1.6 Figuras

- Mejora frente a R1 y uniformidad por método y K: `figuras/metricas_por_metodo.png`
- Mapas de la mejor combinación de cada método: `figuras/comparacion_metodos.png`
- σ por zona × pendiente de la seleccionada frente a R1: `figuras/sigma_por_zona.png`
- Fichas anónimas para C5: `figuras/fichas_interpretabilidad.png`
- Dendrogramas de Ward contiguo: `figuras/dendrograma_F1_rook.png`, `figuras/dendrograma_F2_rook.png`, `figuras/dendrograma_F3_rook.png`

### 1.7 Limitaciones

- C4 mide el ruido de ΔNDVI en píxeles «estables»; puede contener cambios reales no registrados.
- La mejora se mide en solo dos pares de validación; la prueba definitiva es la coherencia en los pares de reserva (Z9).
- Ninguna métrica dice si B2Z detecta mejor los deslizamientos: eso requiere etiquetas (Anexo A del plan).

<!-- comparacion:fin -->

## 2. Zonificación congelada

- Se congeló **`R0_31a27924`** (código ZE en las fichas, zonificación manual vertiente × altitud) en `data/zonas/zonas_v1.*`.
- **Desviación documentada del ranking:** la ganadora del puntaje fue `M2_61ad8b99` (ZA). Aun con la mejor nota posible de interpretabilidad, R0 no gana por puntaje (mejora del error de σ frente a R1: 2,1 % frente a 3,2 %). Se eligió R0 por:
  - criterio experto de la profesora, que la considera la más adecuada como estratos topoclimáticos;
  - el ruido: R0 separa el valle interandino (σ de ΔNDVI alto por la actividad agrícola) del páramo y la cumbre (σ un 20–25 % menor), mientras que M2 divide Intag medio y alto, cuyo σ es casi idéntico;
  - es la más simple y la más estable (ARI 0,99).
- Zonas: 1 Intag bajo (551 km², ~890 m), 2 Intag medio-alto (960 km², ~2330 m), 3 Valle interandino (150 km², ~2690 m), 4 Páramo y cumbre (193 km², ~3690 m).
- Uso previsto, como sugiere la profesora: las zonas son estratos para calibrar el umbral; la pendiente actúa dentro de cada zona (σ por zona × clase de pendiente).

## 3. Evaluación de la coherencia del umbral (Z9, pares de reserva)

Se comparó B2 (umbral por pendiente) con B2Z (umbral por zona × pendiente, transición de 1 km) en los pares de reserva 2023→2024 y 2024→2025, que no se usaron en ninguna fase anterior. Intervalos: bootstrap pareado por bloques de 5 km (1000 réplicas); diferencia = B2Z − B2 [estimación; IC95].

| Par | IQR de k efectivo B2 → B2Z | Diferencia [IC95] | CV de excedencia B2 → B2Z | Diferencia [IC95] | CV entre zonas B2 → B2Z |
|---|---|---|---|---|---|
| 2023→2024 | 3,70 → 3,24 | −0,46 [−0,65; +0,08] | 2,31 → 2,27 | −0,03 [−0,12; +0,06] | 0,48 → 0,33 |
| 2024→2025 | 3,33 → 3,43 | +0,09 [−0,36; +0,23] | 2,25 → 2,28 | +0,04 [−0,08; +0,16] | 0,38 → 0,25 |

**Decisión pre-registrada (§12.6): `no_coherente`.** La regla exige, en cada par, que el IC95 de la diferencia del IQR de k efectivo quede por debajo de 0 y que el CV de excedencia no empeore más de 0,05. No se cumple en ninguno de los dos pares.

Interpretación:

- B2Z **no es demostrablemente más coherente** que B2 a escala de celda. Tampoco es demostrablemente peor: todos los intervalos incluyen 0. En 2023→2024 la tendencia favorece a B2Z; en 2024→2025, a B2.
- Lo que sí cambia de forma consistente es la **uniformidad entre zonas** (CV entre zonas: −31 % y −34 %). Con B2Z, la tasa de excedencia del ruido es más pareja entre Intag, el valle y el páramo, que es lo que busca la estratificación. Pero esa ganancia no se traduce en menor dispersión dentro de las zonas, que domina la métrica de decisión.
- Las métricas que requieren Earth Engine (densidad de candidatos en bordes, área detectada y comprobación con eventos SNGR) no se calcularon: la consulta excedió el tiempo de cómputo de GEE. No pueden cambiar la decisión, porque la regla ya no se cumple sin ellas.

**Consecuencia:** B2 se mantiene como variante principal. B2Z queda disponible como variante experimental («precisión no verificada»). Su efecto sobre la detección solo puede establecerse con el etiquetado del Anexo A.

Figuras: `figuras/k_ef_zonas.png`, `figuras/mapas_coherencia.png`.
