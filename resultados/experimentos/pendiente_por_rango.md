# Detección de B2 por rangos de pendiente

- **Par:** 2019→2020 · **detector:** B2 congelado (máscara `b2_mask_b`) · **versión:** deslizamientos 2.1.0, commit `68ca336`.
- **Muestra:** `data/validacion/muestra_2019_2020.csv`, 160 puntos: 122 no_deslizamiento, 24 incierto, 14 deslizamiento. Evaluados (etiqueta decisiva): 80 en calibración y 56 en prueba.
- **Predicciones:** `resultados/experimentos/b2_muestra_2019_2020.json`, unidas por ID (IDs únicos, sin predicciones faltantes ni sobrantes).
- **Rangos:** 15–20° (15° ≤ p < 20°), 20–25° (20° ≤ p < 25°), 25–30° (25° ≤ p < 30°), 30–35° (30° ≤ p < 35°), 35–40° (35° ≤ p < 40°), 40–45° (40° ≤ p ≤ 45°). `<15°`, `>45°` y `sin dato` completan la asignación.
- **Unidad:** conteos de puntos en las tablas principales; la sección «Métricas por área» pondera por el área de cada cruce `estrato × rango`.

La precisión y la sensibilidad muestran su denominador entre paréntesis. Un guion indica una métrica indeterminada (denominador cero). Los inciertos se cuentan pero no entran en la matriz de clasificación.

## Tabla principal: `slope`, todas las particiones

| Rango | Puntos | Inciertos | Evaluados | Deslizamientos ref. | VP | FP | FN | VN | Precisión (VP+FP) | Sensibilidad (VP+FN) | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| <15° | 56 | 10 | 46 | 3 | 2 | 2 | 1 | 41 | 0.50 (4) | 0.67 (3) | 0.57 |
| 15–20° | 23 | 6 | 17 | 3 | 3 | 3 | 0 | 11 | 0.50 (6) | 1.00 (3) | 0.67 |
| 20–25° | 21 | 2 | 19 | 0 | 0 | 4 | 0 | 15 | 0.00 (4) | — (0) | 0.00 |
| 25–30° | 16 | 2 | 14 | 2 | 2 | 3 | 0 | 9 | 0.40 (5) | 1.00 (2) | 0.57 |
| 30–35° | 17 | 1 | 16 | 2 | 2 | 2 | 0 | 12 | 0.50 (4) | 1.00 (2) | 0.67 |
| 35–40° | 15 | 2 | 13 | 2 | 2 | 0 | 0 | 11 | 1.00 (2) | 1.00 (2) | 1.00 |
| 40–45° | 7 | 1 | 6 | 2 | 0 | 0 | 2 | 4 | — (0) | 0.00 (2) | 0.00 |
| >45° | 5 | 0 | 5 | 0 | 0 | 0 | 0 | 5 | — (0) | — (0) | — |
| **Total** | 160 | 24 | 136 | 14 | 11 | 14 | 3 | 108 | | | |

Dónde se concentran los resultados de B2 (`slope`, todas las particiones):

- **Aciertos (11):** <15°: 2; 15–20°: 3; 25–30°: 2; 30–35°: 2; 35–40°: 2.
- **Falsas alarmas (14):** <15°: 2; 15–20°: 3; 20–25°: 4; 25–30°: 3; 30–35°: 2.
- **Omisiones (3):** <15°: 1; 40–45°: 2.

### Por partición

Calibración:

| Rango | Puntos | Inciertos | Evaluados | Deslizamientos ref. | VP | FP | FN | VN | Precisión (VP+FP) | Sensibilidad (VP+FN) | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| <15° | 29 | 3 | 26 | 2 | 1 | 0 | 1 | 24 | 1.00 (1) | 0.50 (2) | 0.67 |
| 15–20° | 11 | 1 | 10 | 3 | 3 | 2 | 0 | 5 | 0.60 (5) | 1.00 (3) | 0.75 |
| 20–25° | 13 | 1 | 12 | 0 | 0 | 1 | 0 | 11 | 0.00 (1) | — (0) | 0.00 |
| 25–30° | 7 | 0 | 7 | 1 | 1 | 2 | 0 | 4 | 0.33 (3) | 1.00 (1) | 0.50 |
| 30–35° | 9 | 0 | 9 | 1 | 1 | 1 | 0 | 7 | 0.50 (2) | 1.00 (1) | 0.67 |
| 35–40° | 9 | 1 | 8 | 1 | 1 | 0 | 0 | 7 | 1.00 (1) | 1.00 (1) | 1.00 |
| 40–45° | 5 | 1 | 4 | 1 | 0 | 0 | 1 | 3 | — (0) | 0.00 (1) | 0.00 |
| >45° | 4 | 0 | 4 | 0 | 0 | 0 | 0 | 4 | — (0) | — (0) | — |
| **Total** | 87 | 7 | 80 | 9 | 7 | 6 | 2 | 65 | | | |

Prueba:

| Rango | Puntos | Inciertos | Evaluados | Deslizamientos ref. | VP | FP | FN | VN | Precisión (VP+FP) | Sensibilidad (VP+FN) | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| <15° | 27 | 7 | 20 | 1 | 1 | 2 | 0 | 17 | 0.33 (3) | 1.00 (1) | 0.50 |
| 15–20° | 12 | 5 | 7 | 0 | 0 | 1 | 0 | 6 | 0.00 (1) | — (0) | 0.00 |
| 20–25° | 8 | 1 | 7 | 0 | 0 | 3 | 0 | 4 | 0.00 (3) | — (0) | 0.00 |
| 25–30° | 9 | 2 | 7 | 1 | 1 | 1 | 0 | 5 | 0.50 (2) | 1.00 (1) | 0.67 |
| 30–35° | 8 | 1 | 7 | 1 | 1 | 1 | 0 | 5 | 0.50 (2) | 1.00 (1) | 0.67 |
| 35–40° | 6 | 1 | 5 | 1 | 1 | 0 | 0 | 4 | 1.00 (1) | 1.00 (1) | 1.00 |
| 40–45° | 2 | 0 | 2 | 1 | 0 | 0 | 1 | 1 | — (0) | 0.00 (1) | 0.00 |
| >45° | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 1 | — (0) | — (0) | — |
| **Total** | 73 | 17 | 56 | 5 | 4 | 8 | 1 | 43 | | | |

## Sensibilidad: `slope_p90_30m`

B2 exige `slope_p90_30m` > 17°, así que esta variable describe el filtro tal como se aplica. Un punto con p90 por debajo de 17° no puede ser detectado por B2: sus deslizamientos de referencia aparecen siempre como omisiones.

| Rango | Puntos | Inciertos | Evaluados | Deslizamientos ref. | VP | FP | FN | VN | Precisión (VP+FP) | Sensibilidad (VP+FN) | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| <15° | 34 | 5 | 29 | 1 | 0 | 0 | 1 | 28 | — (0) | 0.00 (1) | 0.00 |
| 15–20° | 18 | 6 | 12 | 1 | 1 | 0 | 0 | 11 | 1.00 (1) | 1.00 (1) | 1.00 |
| 20–25° | 32 | 6 | 26 | 3 | 3 | 4 | 0 | 19 | 0.43 (7) | 1.00 (3) | 0.60 |
| 25–30° | 20 | 0 | 20 | 2 | 2 | 7 | 0 | 11 | 0.22 (9) | 1.00 (2) | 0.36 |
| 30–35° | 18 | 3 | 15 | 2 | 2 | 2 | 0 | 11 | 0.50 (4) | 1.00 (2) | 0.67 |
| 35–40° | 19 | 2 | 17 | 2 | 2 | 1 | 0 | 14 | 0.67 (3) | 1.00 (2) | 0.80 |
| 40–45° | 9 | 1 | 8 | 2 | 0 | 0 | 2 | 6 | — (0) | 0.00 (2) | 0.00 |
| >45° | 10 | 1 | 9 | 1 | 1 | 0 | 0 | 8 | 1.00 (1) | 1.00 (1) | 1.00 |
| **Total** | 160 | 24 | 136 | 14 | 11 | 14 | 3 | 108 | | | |

- **Aciertos (11):** 15–20°: 1; 20–25°: 3; 25–30°: 2; 30–35°: 2; 35–40°: 2; >45°: 1.
- **Falsas alarmas (14):** 20–25°: 4; 25–30°: 7; 30–35°: 2; 35–40°: 1.
- **Omisiones (3):** <15°: 1; 40–45°: 2.

## Métricas por área

El área con evidencia de cada cruce `estrato de muestreo × rango de pendiente` se calculó en Earth Engine con la grilla de muestreo de 10 m (UTM 17N) y los estratos de la variante B v1. Cada punto evaluado del cruce representa el área del cruce dividida por el número de puntos evaluados en él. Un cruce con área y sin puntos evaluados es **no estimable**: su área queda fuera de la estimación y el rango se marca como incompleto. Las métricas parciales se refieren al área cubierta por cruces con etiquetas.

La ponderación usa las áreas directas de la grilla de muestreo. Los totales originales del diseño se calcularon a 30 m y se conservan como referencia en el JSON. VP, FP y FN están en km².

`slope`, todas las particiones:

| Rango | Área (km²) | Área estimable | Estratos no estimables | VP (km²) | FP (km²) | FN (km²) | Precisión | Sensibilidad | F1 |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| <15° | 539.46 | 100.00 % | — | 0.233 | 0.233 | 33.50 | 0.50 | 0.01 | 0.01 |
| 15–20° | 239.57 | 99.94 % (parcial) | solo A | 0.568 | 0.568 | 0.00 | 0.50 | 1.00 | 0.67 |
| 20–25° | 251.46 | 100.00 % | — | 0.000 | 0.774 | 0.00 | 0.00 | — | 0.00 |
| 25–30° | 238.63 | 100.00 % | — | 0.438 | 0.657 | 0.00 | 0.40 | 1.00 | 0.57 |
| 30–35° | 193.33 | 99.98 % (parcial) | solo A | 0.302 | 0.302 | 0.00 | 0.50 | 1.00 | 0.67 |
| 35–40° | 122.55 | 99.98 % (parcial) | solo A | 0.234 | 0.000 | 0.00 | 1.00 | 1.00 | 1.00 |
| 40–45° | 52.21 | 99.98 % (parcial) | solo A | 0.000 | 0.000 | 17.40 | — | 0.00 | 0.00 |
| >45° | 26.73 | 99.98 % (parcial) | solo A | 0.000 | 0.000 | 0.00 | — | — | — |

`slope_p90_30m`, todas las particiones:

| Rango | Área (km²) | Área estimable | Estratos no estimables | VP (km²) | FP (km²) | FN (km²) | Precisión | Sensibilidad | F1 |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| <15° | 326.56 | 100.00 % | — | 0.000 | 0.000 | 29.46 | — | 0.00 | 0.00 |
| 15–20° | 186.62 | 100.00 % | — | 0.214 | 0.000 | 0.00 | 1.00 | 1.00 | 1.00 |
| 20–25° | 238.32 | 100.00 % | — | 0.251 | 0.383 | 0.00 | 0.40 | 1.00 | 0.57 |
| 25–30° | 283.26 | 100.00 % | — | 0.316 | 1.107 | 0.00 | 0.22 | 1.00 | 0.36 |
| 30–35° | 276.79 | 100.00 % | — | 0.682 | 0.682 | 0.00 | 0.50 | 1.00 | 0.67 |
| 35–40° | 202.71 | 99.97 % (parcial) | solo A | 0.257 | 0.128 | 0.00 | 0.67 | 1.00 | 0.80 |
| 40–45° | 96.82 | 100.00 % | — | 0.000 | 0.000 | 24.26 | — | 0.00 | 0.00 |
| >45° | 52.86 | 99.94 % (parcial) | solo A | 0.094 | 0.000 | 0.00 | 1.00 | 1.00 | 1.00 |

- Cruces no estimables con `slope`: solo A × 15–20° (0.145 km²); solo A × 30–35° (0.044 km²); solo A × 35–40° (0.022 km²); solo A × 40–45° (0.012 km²); solo A × >45° (0.006 km²).
- Cruces no estimables con `slope_p90_30m`: solo A × 35–40° (0.066 km²); solo A × >45° (0.031 km²).

El estrato «ninguna» concentra la mayor parte del área con evidencia. Un solo deslizamiento omitido en ese estrato puede pesar decenas de km². Por eso un rango sin omisiones en ese estrato puede mostrar una sensibilidad alta con muy pocos puntos detrás.

## Reconciliación

Cada punto se asigna a un solo rango con ambos campos. La suma de los rangos reproduce la evaluación original de B2 en `registro.csv`:

| Partición | Registro | VP | FP | FN | VN |
|---|---|---:|---:|---:|---:|
| calibracion | `E13-B2-congelado` | 7 | 6 | 2 | 65 |
| prueba | `FINAL-B2-prueba` | 4 | 8 | 1 | 43 |
| todas | `FINAL-B2-todas` | 11 | 14 | 3 | 108 |

## Alcance y pendientes

- **Pocos casos por rango.** Hay 14 deslizamientos de referencia en total, repartidos en varios rangos. Las métricas por rango describen esta muestra y no permiten afirmar diferencias entre rangos. Por eso se muestran siempre con su soporte.
- **Uso de la partición de prueba.** La tabla de prueba es descriptiva: no se ajustó ningún umbral con ella.
- **Muestra de confirmación v2.** Tiene 1 punto(s) con etiqueta decisiva de 180 y no tiene predicciones B2 guardadas por punto, así que no entra en la evaluación. Su reparto por rango sirve para planificar el etiquetado:

| Rango (`slope`) | Puntos | Etiquetados |
|---|---:|---:|
| <15° | 59 | 0 |
| 15–20° | 34 | 1 |
| 20–25° | 31 | 0 |
| 25–30° | 17 | 0 |
| 30–35° | 21 | 0 |
| 35–40° | 12 | 0 |
| 40–45° | 3 | 0 |
| >45° | 3 | 0 |

- **Cambios de regla.** La comparación de umbrales de pendiente (paso 4) está en `pendiente_reglas.md`.

## Archivos

- `pendiente_por_rango.csv`: una fila por variante (B2 y A2), partición, campo de pendiente y rango, con conteos y métricas. A2 es la máscara amplia (variante A) de la configuración B2, que contiene a B2; se incluye como referencia.
- `pendiente_por_rango_area.csv`: métricas ponderadas por área, con el área estimable y los estratos no estimables de cada rango.
- `pendiente_cruces_area.csv`: área, puntos evaluados y estimabilidad de cada cruce `estrato × rango`, por partición y campo.
- `pendiente_areas_cruce.json`: áreas de Earth Engine (caché; `--recalcular-areas` la renueva).
- `pendiente_por_rango_puntos.csv`: rango, etiqueta y predicción de cada punto.
- `pendiente_por_rango.py`: genera estos archivos.
