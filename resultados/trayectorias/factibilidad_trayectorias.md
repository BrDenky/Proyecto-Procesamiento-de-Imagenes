# Factibilidad: segmentación de trayectorias de NDVI

- **Muestra:** `data/validacion/muestra_2019_2020.csv` (160 puntos, 136 con etiqueta decisiva, 14 deslizamientos) · **par:** 2019→2020.
- **Método:** CCDC de Earth Engine sobre NDVI de Sentinel-2, 2016–2025, Cloud Score+ ≥ 0.7. Parámetros fijados antes de ejecutar: minObservations=6, chiSquareProbability=0.99, minNumOfYearsScaler=1.33, dateFormat=1, lambda=0.002, maxIterations=25000.
- **Ventana del par:** quiebre con fecha en [2019, 2021).
- **Versión:** deslizamientos 2.1.0, commit `5bc4712`.

## 1. Densidad de observaciones

| Fuente | Obs./punto/año (mediana) 2019 | 2020 | 2021–2025 | Obs. antes de 2019 (mediana) | Puntos con < 6 obs. antes de 2019 | Hueco máx. (mediana, días) |
|---|---:|---:|---:|---:|---:|---:|
| SR | 13 | 11 | 9.6 | 1 | 160 de 160 | 260 |
| TOA | 12 | 10 | 13.2 | 31 | 3 de 160 | 215 |

## 2. Quiebres en la ventana del par por grupo

| Grupo | n | Quiebre SR | Quiebre TOA | Quiebres totales TOA (mediana) | Caída simple TOA (mediana) |
|---|---:|---:|---:|---:|---:|
| deslizamiento | 14 | 9 (64 %) | 11 (79 %) | 1 | -0.34 |
| sin cambio visible | 70 | 17 (24 %) | 21 (30 %) | 0 | -0.13 |
| cultivo o pasto | 23 | 6 (26 %) | 4 (17 %) | 0 | -0.27 |
| quema | 10 | 3 (30 %) | 6 (60 %) | 1 | -0.28 |
| río o erosión fluvial | 9 | 0 (0 %) | 0 (0 %) | 0 | -0.07 |
| vía o construcción | 6 | 1 (17 %) | 3 (50 %) | 1 | -0.36 |
| tala o desbroce | 3 | 1 (33 %) | 2 (67 %) | 1 | -0.27 |
| otro | 1 | 0 (0 %) | 1 (100 %) | 1 | -0.33 |

## 3. Forma de la trayectoria en los quiebres de la ventana (TOA)

| Grupo | Quiebres en ventana | Magnitud (mediana) | Pendiente después, NDVI/año (mediana) |
|---|---:|---:|---:|
| deslizamiento | 11 | -0.34 | 0.032 |
| sin cambio visible | 21 | -0.34 | 0.028 |
| cultivo o pasto | 4 | -0.36 | 0.090 |
| quema | 6 | -0.28 | 0.030 |
| vía o construcción | 3 | 0.17 | -0.003 |
| tala o desbroce | 2 | -0.32 | 0.020 |
| otro | 1 | -0.29 | 0.004 |

## 4. Regla «B2 y quiebre CCDC en la ventana»

Regla fijada antes de ejecutar. Se decide con calibración; la prueba se muestra una sola vez como control. Conteos de puntos.

| Fuente | Partición | Regla | VP | FP | FN | Precisión | Sensibilidad (en la muestra) |
|---|---|---|---:|---:|---:|---:|---:|
| SR | calibracion | B2 | 7 | 6 | 2 | 0.54 | 0.78 |
| SR | calibracion | B2 ∧ quiebre | 4 | 2 | 5 | 0.67 | 0.44 |
| SR | prueba | B2 | 4 | 8 | 1 | 0.33 | 0.80 |
| SR | prueba | B2 ∧ quiebre | 4 | 4 | 1 | 0.50 | 0.80 |
| TOA | calibracion | B2 | 7 | 6 | 2 | 0.54 | 0.78 |
| TOA | calibracion | B2 ∧ quiebre | 6 | 5 | 3 | 0.55 | 0.67 |
| TOA | prueba | B2 | 4 | 8 | 1 | 0.33 | 0.80 |
| TOA | prueba | B2 ∧ quiebre | 4 | 4 | 1 | 0.50 | 0.80 |

## 5. Costo

- CCDC SR en los 160 puntos: 86 s en una petición interactiva.
- CCDC TOA en los 160 puntos: 33 s en una petición interactiva.
- Para todo el cantón (≈ 1 664 km² con evidencia, ≈ 17 millones de píxeles de 10 m) CCDC no cabe en una petición interactiva: habría que exportarlo como tarea por lotes de Earth Engine. No se midió ese tiempo.

## 6. Diagnóstico

- **Quiebres en puntos «sin cambio visible» según el estrato de muestreo:** ninguna variante: 1 de 40; solo A: 5 de 7; A y B: 15 de 23. CCDC casi no marca quiebres donde ninguna variante vio cambio, y sí donde A o B detectaron una caída de NDVI que el intérprete no confirmó. Es la misma señal espectral que usa B2, no información independiente sobre la causa.
- **Deslizamientos sin quiebre en la ventana:** 3 (2019_2020-0013, 2019_2020-0023, 2019_2020-0101); su caída simple de NDVI es -0.02, -0.09, -0.16. No hay caída que segmentar: ningún método basado solo en NDVI los detectaría.
- **Deslizamientos con quiebre que B2 no detectó:** 1 (2019_2020-0135).
- **Fechado:** los 11 quiebres de deslizamientos caen entre 2019-09 y 2020-08 (mediana 2020.51). El hueco máximo entre observaciones despejadas (mediana 205 días) puede dejar la fecha incierta en varios meses cuando el cambio cae en un periodo nublado.

## 7. Conclusión

- **Datos:** con Sentinel-2 SR no es viable para cambios de 2019–2020, porque en Cotacachi apenas hay observaciones antes de 2019 y CCDC no tiene historia previa que modelar. Con Sentinel-2 L1C (TOA) sí: la serie empieza en 2016 y casi todos los puntos tienen más de 6 observaciones previas. Para pares posteriores (2021 en adelante) SR también tendría historia suficiente.
- **Detección:** CCDC encuentra la caída en la mayoría de los deslizamientos, pero también en muchos puntos donde B2 ya veía un cambio sin causa visible. Con solo NDVI, ni la magnitud ni la recuperación posterior separan deslizamientos de las demás causas en esta muestra.
- **Como filtro de B2:** la regla fijada no se adopta, porque en calibración pierde aciertos. La mejora que aparece en prueba no puede usarse para decidir; habría que comprobarla con la muestra de confirmación cuando tenga etiquetas.
- **Lo que sí aporta:** fecha cada cambio dentro del par, lo que permite cruzar cada candidato con la lluvia de los días previos, y señala deslizamientos que los filtros de B2 descartan.
- **Siguiente paso razonable:** CCDC con varias bandas (rojo, NIR, SWIR o BSI), que es como suele usarse, para ver si el suelo desnudo separa mejor las causas; y usar la fecha del quiebre como atributo de los candidatos.

Con 14 deslizamientos de referencia, todas las proporciones son descriptivas.
