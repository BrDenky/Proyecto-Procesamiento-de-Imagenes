# NDVI en periodos secos y lluviosos

## Comparación temporal

Se compararon **46 grupos** en **42 de 160 puntos**. La mediana por punto de la diferencia (lluvioso menos seco) fue **+0.0089 unidades de NDVI** (cuartiles -0.0157 y +0.0310).

Se recuperaron 3659 observaciones Sentinel-2 de 2019–2020 con Cloud Score+ ≥ 0.7, antes de agrupar por fecha. Cada cambio se calculó entre observaciones despejadas consecutivas con 5–20 días de separación. La clasificación usa CHIRPS acumulado durante los cinco días completos previos a la segunda captura. Seco significa ≤ 1 mm y lluvioso, ≥ 25 mm. Son valores exploratorios.

Se comparan medianas del mismo punto, año-mes de cierre y grupo de duración. Los días sin datos y los acumulados intermedios quedan fuera. El resultado describe los puntos con observaciones en ambas condiciones. Comparte píxeles de lluvia entre sitios cercanos y no estima un efecto causal ni el desempeño de detección de deslizamientos.

## Sensibilidad sobre B2 en calibración

Se mantienen el filtro de pendiente y las demás reglas de B2. Se aplican cortes adicionales al ΔNDVI de B2 y al percentil del máximo acumulado CHIRPS de cinco días en el par anual. La primera fila es B2 sin cortes adicionales. Esta medida anual de lluvia es distinta de la ventana ligada a cada captura de la sección anterior. Los cortes P99.1 y P99.3 exploran el intervalo de percentiles observado en los candidatos de calibración.

| Caída mínima adicional | Percentil mínimo de lluvia | VP | FP | FN | Precisión | Sensibilidad | F1 |
|---|---|---:|---:|---:|---:|---:|---:|
| — | — | 7 | 6 | 2 | 0.5343 | 0.0093 | 0.0183 |
| — | P99.1 | 4 | 3 | 5 | 0.5714 | 0.0054 | 0.0107 |
| — | P99.3 | 1 | 1 | 8 | 0.5000 | 0.0014 | 0.0027 |
| 0.20 | — | 5 | 2 | 4 | 0.7095 | 0.0066 | 0.0131 |
| 0.20 | P99.1 | 3 | 1 | 6 | 0.7500 | 0.0041 | 0.0081 |
| 0.20 | P99.3 | 1 | 0 | 8 | 1.0000 | 0.0014 | 0.0027 |
| 0.25 | — | 4 | 0 | 5 | 1.0000 | 0.0053 | 0.0105 |
| 0.25 | P99.1 | 2 | 0 | 7 | 1.0000 | 0.0027 | 0.0054 |
| 0.25 | P99.3 | 0 | 0 | 9 | — | 0.0000 | 0.0000 |
| 0.30 | — | 2 | 0 | 7 | 1.0000 | 0.0026 | 0.0051 |
| 0.30 | P99.1 | 1 | 0 | 8 | 1.0000 | 0.0014 | 0.0027 |
| 0.30 | P99.3 | 0 | 0 | 9 | — | 0.0000 | 0.0000 |

Entre las reglas que conservaron los **7 aciertos** de B2, la mayor precisión ponderada fue **0.5343**, con **6 falsas alarmas** frente a 6 en B2. Los resultados son exploratorios y se calcularon únicamente con etiquetas de calibración.

VP, FP y FN son conteos de puntos. Las métricas están ponderadas por el área de los estratos de la muestra. El estrato sin detección abarca casi todo el cantón, por lo que las omisiones en ese estrato tienen mucho peso en la sensibilidad estimada.

La tabla `sensibilidad_ndvi_lluvia.csv` conserva las métricas completas. Cada fila de `comparacion_ndvi_lluvia.csv` corresponde a un grupo con datos en ambas condiciones.
