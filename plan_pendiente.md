# Plan de implementación para evaluar la detección por rangos de pendiente

**Estado:** implementado. Pasos 1–3 en `resultados/experimentos/pendiente_por_rango.md` (por punto y ponderado por área), paso 4 en `resultados/experimentos/pendiente_reglas.md` (se mantiene el umbral de 17°) y tabla consultable en la app web (Resultados → Rendimiento → «Desempeño de B2 por rango de pendiente»). Queda pendiente repetir la evaluación con la muestra de confirmación cuando tenga etiquetas. Este plan recoge los seis rangos solicitados por la profesora.

## Pregunta

¿En qué rangos de pendiente B2 detecta más deslizamientos y en cuáles concentra falsas alarmas u omisiones? La primera evaluación describe cómo rinde el detector congelado en cada rango. Una segunda etapa podría comparar reglas que modifiquen los umbrales, si el número de etiquetas lo permite.

## Rangos y datos

| Rango solicitado | Regla de asignación |
|---|---|
| 15–20° | 15° ≤ pendiente < 20° |
| 20–25° | 20° ≤ pendiente < 25° |
| 25–30° | 25° ≤ pendiente < 30° |
| 30–35° | 30° ≤ pendiente < 35° |
| 35–40° | 35° ≤ pendiente < 40° |
| 40–45° | 40° ≤ pendiente ≤ 45° |

Separar `<15°`, `>45°` y `sin dato` para reconciliar todos los puntos. En la tabla principal usar `slope`, la pendiente en el punto calculada con Copernicus DEM de 30 m. Registrar también `slope_p90_30m` y entregar una tabla de sensibilidad con esa variable porque corresponde al filtro de B2. Usar las predicciones de B2 guardadas para cada ID y las etiquetas de la muestra original. Ampliar la evaluación con la muestra de confirmación cuando tenga etiquetas suficientes.

## Implementación futura

1. **Unir por ID.** Cargar la muestra y las predicciones del mismo par, comprobar unicidad y marcar datos faltantes. Mantener el cálculo separado por variante y partición. Los puntos inciertos se cuentan, pero quedan fuera de la matriz de clasificación.
2. **Describir el rendimiento por rango.** Exportar el total revisado, los inciertos, los positivos de referencia, los aciertos, las falsas alarmas y las omisiones. Añadir precisión, sensibilidad y F1 cuando exista un denominador válido. Mostrar los conteos de soporte junto a cada métrica.
3. **Estimar métricas por área si se requieren.** Calcular en Earth Engine el área con evidencia para cada cruce `estrato de muestreo × rango de pendiente` y ponderar con esos pesos. Las métricas por punto se pueden publicar primero con su unidad explícita. Marcar los cruces sin etiquetas como no estimables.
4. **Comparar cambios de regla en calibración.** Si se decide ajustar el detector, definir las alternativas antes de ejecutarlas, mantener NDVI y lluvia fijos durante la comparación de pendiente y registrar cuántos aciertos se pierden por cada falsa alarma evitada. Evaluar la alternativa elegida con etiquetas independientes. La búsqueda conjunta de valores de pendiente, NDVI y lluvia puede hacerse después con un protocolo separado.
5. **Publicar resultados.** Guardar en `resultados/experimentos/` el CSV por rango y un informe con el par, el campo de pendiente, la versión y los tamaños de muestra. Incorporar la tabla a la app si se requiere consultarla durante la validación.

## Verificación y estimación

- Comprobar los límites exactos de 15°, 20°, 25°, 30°, 35°, 40° y 45° y que cada punto se asigne una sola vez.
- Reconciliar los totales con la evaluación original y conservar como indeterminadas las métricas con denominador cero.
- Estimación inicial de **1–2 horas** para la tabla con los CSV existentes y **3–5 horas en total** si se incorpora a la app. El cálculo ponderado por área y las consultas a Earth Engine requieren una estimación aparte.
