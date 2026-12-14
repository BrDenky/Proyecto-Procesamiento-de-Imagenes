# Umbral de pendiente de B2: comparación en calibración

- **Par:** 2019→2020 · **versión:** deslizamientos 2.1.0, commit `3563325` · máscaras en `pendiente_reglas_muestra.json`.
- **Alternativas (fijadas antes de ejecutar):** umbral mínimo de `slope_p90_30m` en 15°, 17°, 20°, 25°, 30°. 17° es el vigente.
- **Qué queda fijo:** todo lo demás de B2 (umbral adaptativo de ΔNDVI, NDVI previo > 0,55, agua, cultivos, quemas, unidad mínima de mapeo). B2 no usa lluvia.
- **Cálculo:** cada alternativa se recalculó completa en Earth Engine y se muestreó en los puntos. El umbral vigente reproduce las 160 predicciones B2 congeladas sin diferencias.
- **Regla de elección:** entre las alternativas sin aciertos perdidos en calibración, la de mayor precisión ponderada; los empates favorecen al vigente.

VP, FP, FN y VN son conteos de puntos. Las métricas están ponderadas por el área de los estratos del diseño. «Perdidos por FA evitada» divide los aciertos perdidos entre las falsas alarmas evitadas; un guion indica que no se evitó ninguna.

## Calibración

| Umbral p90 | VP | FP | FN | VN | Precisión pond. | Sensibilidad pond. | F1 pond. | Aciertos perdidos | Aciertos ganados | FA evitadas | FA añadidas | Perdidos por FA evitada |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| > 15° | 7 | 7 | 2 | 64 | 0.5000 | 0.0093 | 0.0183 | 0 | 0 | 0 | 1 | — |
| > 17° (vigente) | 7 | 6 | 2 | 65 | 0.5343 | 0.0093 | 0.0183 | 0 | 0 | 0 | 0 | — |
| > 20° | 6 | 6 | 3 | 65 | 0.4952 | 0.0080 | 0.0157 | 1 | 0 | 0 | 0 | — |
| > 25° | 4 | 5 | 5 | 66 | 0.4444 | 0.0054 | 0.0107 | 3 | 0 | 1 | 0 | 3.00 |
| > 30° | 3 | 2 | 6 | 69 | 0.6000 | 0.0041 | 0.0081 | 4 | 0 | 4 | 0 | 1.00 |

## Decisión

Ninguna alternativa mejora la precisión ponderada del vigente sin perder aciertos de calibración, así que se **mantiene el umbral de 17°**.

## Evaluación independiente (prueba)

Solo se evalúan el vigente y la alternativa elegida; la partición de prueba no intervino en la elección.

| Umbral p90 | VP | FP | FN | VN | Precisión pond. | Sensibilidad pond. | F1 pond. | Aciertos perdidos | Aciertos ganados | FA evitadas | FA añadidas | Perdidos por FA evitada |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| > 17° (vigente) | 4 | 8 | 1 | 43 | 0.3333 | 0.7910 | 0.4690 | 0 | 0 | 0 | 0 | — |

## Cambios por rango de pendiente (calibración)

`slope_p90_30m` > 15°:

| Rango (`slope`) | Evaluados | VP | FP | FN |
|---|---:|---:|---:|---:|
| <15° | 26 | 1 | 1 | 1 |
| 15–20° | 10 | 3 | 2 | 0 |
| 20–25° | 12 | 0 | 1 | 0 |
| 25–30° | 7 | 1 | 2 | 0 |
| 30–35° | 9 | 1 | 1 | 0 |
| 35–40° | 8 | 1 | 0 | 0 |
| 40–45° | 4 | 0 | 0 | 1 |
| >45° | 4 | 0 | 0 | 0 |

`slope_p90_30m` > 17°:

| Rango (`slope`) | Evaluados | VP | FP | FN |
|---|---:|---:|---:|---:|
| <15° | 26 | 1 | 0 | 1 |
| 15–20° | 10 | 3 | 2 | 0 |
| 20–25° | 12 | 0 | 1 | 0 |
| 25–30° | 7 | 1 | 2 | 0 |
| 30–35° | 9 | 1 | 1 | 0 |
| 35–40° | 8 | 1 | 0 | 0 |
| 40–45° | 4 | 0 | 0 | 1 |
| >45° | 4 | 0 | 0 | 0 |

`slope_p90_30m` > 20°:

| Rango (`slope`) | Evaluados | VP | FP | FN |
|---|---:|---:|---:|---:|
| <15° | 26 | 1 | 0 | 1 |
| 15–20° | 10 | 2 | 2 | 1 |
| 20–25° | 12 | 0 | 1 | 0 |
| 25–30° | 7 | 1 | 2 | 0 |
| 30–35° | 9 | 1 | 1 | 0 |
| 35–40° | 8 | 1 | 0 | 0 |
| 40–45° | 4 | 0 | 0 | 1 |
| >45° | 4 | 0 | 0 | 0 |

`slope_p90_30m` > 25°:

| Rango (`slope`) | Evaluados | VP | FP | FN |
|---|---:|---:|---:|---:|
| <15° | 26 | 0 | 0 | 2 |
| 15–20° | 10 | 1 | 1 | 2 |
| 20–25° | 12 | 0 | 1 | 0 |
| 25–30° | 7 | 1 | 2 | 0 |
| 30–35° | 9 | 1 | 1 | 0 |
| 35–40° | 8 | 1 | 0 | 0 |
| 40–45° | 4 | 0 | 0 | 1 |
| >45° | 4 | 0 | 0 | 0 |

`slope_p90_30m` > 30°:

| Rango (`slope`) | Evaluados | VP | FP | FN |
|---|---:|---:|---:|---:|
| <15° | 26 | 0 | 0 | 2 |
| 15–20° | 10 | 1 | 0 | 2 |
| 20–25° | 12 | 0 | 0 | 0 |
| 25–30° | 7 | 0 | 1 | 1 |
| 30–35° | 9 | 1 | 1 | 0 |
| 35–40° | 8 | 1 | 0 | 0 |
| 40–45° | 4 | 0 | 0 | 1 |
| >45° | 4 | 0 | 0 | 0 |

## Alcance

- Hay 9 deslizamientos de referencia en calibración y 5 en prueba. Un acierto perdido o ganado cambia mucho las métricas; la comparación sirve para descartar cambios claramente perjudiciales, no para afinar el umbral grado a grado.
- La muestra de confirmación v2 aún no tiene etiquetas. Cuando las tenga, debe repetirse la evaluación del umbral elegido con ella.
- La búsqueda conjunta de pendiente, NDVI y lluvia queda para un protocolo separado.

## Archivos

- `pendiente_reglas.csv`: métricas y cambios frente al vigente por umbral y partición.
- `pendiente_reglas_por_rango.csv`: conteos por rango de pendiente de cada umbral.
- `pendiente_reglas_muestra.json`: máscara B2 de cada umbral en cada punto (caché de Earth Engine).
- Filas `E16-pendiente-*` (calibración) y `FINAL-E16-pendiente-prueba` de `registro.csv`.
