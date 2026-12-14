# Viabilidad de añadir precipitación satelital — Cotacachi (2026-12-09)

Pregunta: ¿vale la pena incorporar datos satelitales de lluvia al proyecto, y para qué?
Respuesta corta: **sí, es viable y barato, pero como variable de contexto temporal y para elegir
ventanas de análisis, no como filtro espacial de los candidatos.** Es la tarea T28 de
`revision.md` (P2, esfuerzo bajo); la prueba de abajo justifica subirla a P1.

## 1. Productos disponibles (todos en Earth Engine, gratuitos)

| Producto | ID en Earth Engine | Resolución | Periodo / latencia | Comentario para Cotacachi |
|---|---|---|---|---|
| **CHIRPS diario** | `UCSB-CHG/CHIRPS/DAILY` | 0,05° (~5,5 km), diario | 1981– ; ~1 mes de retraso | Mejor resolución; mezcla estaciones (INAMHI vía GTS). Subestima picos convectivos; muchos días en 0 |
| **GPM IMERG V07 (Final)** | `NASA/GPM_L3/IMERG_V07` | 0,1° (~11 km), 30 min | 2000– ; ~3,5 meses (Final) | Resolución temporal fina (hora del evento). Problemas conocidos en relieve andino abrupto |
| **ERA5-Land diario** | `ECMWF/ERA5_LAND/DAILY_AGGR` | 0,1° (~11 km), diario | 1950– ; ~1 semana | Reanálisis (modelo), no observación directa; suave pero consistente |
| GSMaP v8 | `JAXA/GPM_L3/GSMaP/v8/operational` | 0,1°, horario | 1998– ; casi tiempo real | Alternativa a IMERG; no probado aquí |
| TerraClimate | `IDAHO_EPSCOR/TERRACLIMATE` | ~4 km, mensual | 1958– | Solo climatología mensual |

**Escala**: un píxel de CHIRPS (~31 km²) contiene ~310 000 píxeles de Sentinel-2. El cantón
(1865 km²) tiene ~60 píxeles CHIRPS y ~15 de IMERG/ERA5. La lluvia satelital **no puede
distinguir un candidato de otro a 500 m**; sí distingue Intag (vertiente occidental húmeda) de la
zona andina seca, y sí distingue **cuándo** llovió.

**Ya integrable**: el proyecto usa Earth Engine (`galapagossafe`), así que añadir una
`gee/precipitation.py` sigue el mismo patrón que `gee/confounders.py`. No requiere descargas.

## 2. Prueba con datos reales: ¿la lluvia satelital "ve" los eventos SNGR?

Script: `analisis_lluvia_eventos.py` · datos: `lluvia_antecedente_eventos_sngr.csv`.

- 93 movimientos en masa SNGR 2011–2023 (91 con causa "Lluvias").
- Para cada evento, lluvia acumulada en su punto en 1, 3, 5, 10 y 30 días hasta la fecha del
  reporte (incluida), con CHIRPS y ERA5-Land.
- Controles: 10 fechas al azar en el **mismo punto** (2011–2023, a más de 15 días de cualquier evento).

| Ventana | CHIRPS evento / control (mediana, mm) | AUC | AUC solo controles dic–may | ERA5-Land evento / control | AUC | AUC dic–may |
|---|---|---|---|---|---|---|
| 1 día | 0 / 0 | 0,66 | — | 14 / 6 | 0,79 | — |
| 3 días | 29 / 0 | 0,77 | 0,72 | 44 / 22 | 0,83 | 0,75 |
| **5 días** | **45 / 6** | **0,81** | **0,74** | **74 / 37** | **0,83** | **0,75** |
| 10 días | 74 / 20 | 0,82 | 0,73 | 140 / 81 | 0,83 | 0,74 |
| 30 días | 166 / 76 | 0,80 | 0,66 | 370 / 249 | 0,78 | 0,65 |

Todas las diferencias tienen p < 10⁻¹⁸ (Mann-Whitney). El 73–77 % de los eventos supera el
percentil 80 de la lluvia de 5 días de su propio punto.

**Lectura**

1. **Hay señal clara y no es solo estacionalidad.** Si se comparan solo con controles de la época
   lluviosa (diciembre–mayo, donde caen 89 de 93 eventos), la lluvia de 3–10 días sigue
   discriminando (AUC ≈ 0,74). La de 30 días pierde fuerza: refleja sobre todo la estación.
2. **La ventana útil es de 3 a 10 días**, coherente con la literatura de umbrales
   intensidad-duración en los Andes.
3. **CHIRPS falla en el día exacto**: 54 % de los eventos tienen 0 mm el mismo día. Causas: la
   fecha SNGR es la del reporte (puede ir 1–2 días después), el día CHIRPS va de 6 a 6 UTC, y
   CHIRPS subestima tormentas cortas. Usar acumulados de ≥ 3 días, nunca el valor diario.
4. **CHIRPS y ERA5-Land se parecen poco día a día** (r = 0,42 en 5 días; 0,65 en 30 días) pero
   discriminan igual. Conviene usar CHIRPS como principal (por resolución) e IMERG como control
   de robustez (coincide mejor con CHIRPS, ver §2b); ERA5-Land solo en términos relativos.
5. **Sesgo de la referencia**: los eventos SNGR son los que afectan vías y viviendas, reportados
   casi siempre tras lluvias fuertes. La prueba confirma que la lluvia satelital es coherente con
   el registro, no que todos los deslizamientos del cantón ocurran así.

## 3. Usos viables en el proyecto, por prioridad

| # | Uso | Viabilidad | Valor esperado |
|---|---|---|---|
| 1 | **Elegir pares/ventanas por evento de lluvia (T27)**: buscar episodios con lluvia de 5 días > P95 y hacer la detección con imágenes de semanas antes/después en vez de medianas anuales | Alta | **Alto**: es el escenario donde la literatura reporta precisiones de 45–69 % (Notti et al., 2023); diciembre de 2023 en Intag (31 eventos SNGR) es el candidato obvio |
| 2 | **Contexto por año/par en la app**: lluvia anual y nº de días > P95 en cada par 2018–2025 junto a la auditoría de escenas | Alta | Medio: explica por qué un par tiene más candidatos o más eventos SNGR (2017, 2021–2023 tienen muchos más eventos) |
| 3 | **Ficha del evento SNGR / Eventos conocidos**: mostrar lluvia de 3, 5 y 10 días antes del evento | Alta | Medio: valida el registro y ayuda a fechar |
| 4 | **Variable del modelo ML (T29)**: lluvia máxima de 5 días del año del par en el polígono | Media | **Bajo-incierto**: con píxeles de 5–11 km, todos los candidatos de una misma zona reciben casi el mismo valor; actuaría como proxy de "Intag vs. Andes", que ya captan elevación y NDVI previo. Con 14 positivos, añadir variables aumenta el riesgo de sobreajuste. Probar solo con validación cruzada espacial y conservar si mejora AP |
| 5 | **Fechar candidatos con series densas (T26) + lluvia** | Media | Medio: requiere CCDC/LandTrendr antes; la nubosidad de Intag limita la precisión de la fecha |
| 6 | Filtro duro ("descartar candidatos sin lluvia fuerte") | **No recomendado** | La resolución no lo permite y eliminaría deslizamientos no lluviosos o mal estimados |

## 4. Limitaciones

- Resolución gruesa frente a la unidad cartográfica (10 m); el relieve de Cotacachi (≈ 200 a
  4 900 m) genera gradientes de lluvia de escala menor al píxel.
- Productos satelitales en los Andes ecuatorianos: subestimación de lluvia orográfica y
  convectiva, sobre todo en la vertiente occidental; IMERG tiene más error en terreno abrupto.
- No hay validación local con estaciones INAMHI en esta prueba (posible siguiente paso:
  estaciones de Apuela/García Moreno si INAMHI las provee).
- **ERA5-Land sobrestima mucho la lluvia** del cantón (ver §2b): usarlo solo en términos relativos
  (percentiles, anomalías), nunca en milímetros absolutos.

## 2b. Serie diaria media del cantón 2011–2023

Datos: `lluvia_diaria_cotacachi.csv` (media espacial diaria en el cantón).

| Año | CHIRPS (mm) | IMERG (mm) | ERA5-Land (mm) | Eventos SNGR |
|---|---|---|---|---|
| 2011–2016 (media) | 1 500 | 1 636 | 3 704 | 2,2/año |
| 2017 | 1 622 | **1 962** | 3 923 | 15 |
| 2018 | 1 394 | 1 623 | 3 820 | 2 |
| 2019 | 1 515 | 1 681 | 4 215 | 6 |
| 2020 | 1 581 | 1 494 | 3 632 | 4 |
| 2021 | **1 793** | 1 665 | 4 272 | 12 |
| 2022 | 1 533 | 1 550 | 3 731 | 10 |
| 2023 | **1 960** | **1 893** | 3 829 | **31** |

- **CHIRPS e IMERG coinciden** en magnitud (~1 500–1 900 mm/año) y en el régimen bimodal
  (máximo de enero a mayo, mínimo en julio–agosto, segundo repunte en octubre a diciembre). La
  correlación de la lluvia de 5 días entre ambos es 0,74.
- **ERA5-Land da más del doble** (3 500–4 300 mm/año) y se correlaciona peor (0,49 con CHIRPS):
  es el sesgo húmedo conocido del reanálisis en los Andes.
- **Los años con más eventos SNGR son los más lluviosos en CHIRPS o IMERG**: 2023 (31 eventos)
  es el año más lluvioso en ambos, 2021 el segundo en CHIRPS y 2017 el primero en IMERG antes de
  2023. 2019 es la excepción en ERA5-Land. Es coherente con el uso 2 de la tabla de abajo
  (contexto por par), aunque con 13 años y un registro SNGR con cobertura variable no es una prueba
  estadística.

## 5. Recomendación

1. Implementar `gee/precipitation.py` con CHIRPS (principal) e IMERG (robustez; ERA5-Land solo en percentiles): acumulados
   de 3/5/10 días en puntos y polígonos, y percentiles por píxel 2011–2023. Esfuerzo: bajo (~1 día con pruebas).
2. Usarlo primero para el **análisis por evento (T27)** en diciembre de 2023–2024 en Intag y
   para la ficha de contexto de cada par; reportarlo como contexto, no como validación.
3. Probar la lluvia como variable del modelo solo dentro del protocolo actual (partición
   `calibracion`, sin tocar `prueba`) y registrar el resultado en `experimentos/registro.csv`.

## 6. Reproducción e integración en v2.1

Implementación completa según [`plan_precipitacion.md`](../../plan_precipitacion.md) en `src/deslizamientos/domain/precipitation.py` y `gee/precipitation.py`:

- **Regresión con `deslizamientos lluvia eventos` (93 eventos SNGR 2011–2023):** con `--tolerancia 0`, CHIRPS en 5 días alcanza mediana **46,61 mm**, **64,8 % > P80**, **AUC = 0,8023** global y **AUC = 0,7247** frente a controles de diciembre–mayo; con `--tolerancia 1` (defecto de la app), mediana **49,4 mm** y **69,2 % > P80** (`resultados/lluvia/lluvia_eventos_sngr.csv`).
- **Acuerdo entre productos (`deslizamientos lluvia resumen`, 2001–2026):** en **9 435** días comunes (`5 d`), CHIRPS vs GPM IMERG V07 obtienen `r = 0,7351` (Pearson), `ρ = 0,7643` (Spearman) y cociente `1,039`, con media base `2001–2025` de **1 680,4 mm/año** (`resultados/lluvia/acuerdo_productos.csv` y `resumen_anual.csv`).
- **Experimento ML P8 (`resultados/experimentos/fase4_lluvia.py`):** en validación cruzada espacial sobre `calibracion` (53 candidatos), añadir lluvia resultó **descartado** (`F4-LLUVIA-b-cal`: `AP = 0,4810`, `P@10 = 0,500`; `F4-LLUVIA-c-cal`: `AP = 0,4763`, `P@10 = 0,500`; frente a referencia sin lluvia `AP = 0,4794`, `P@10 = 0,600`), verificando que `rain5_max_pair` actúa como proxy altitudinal (`ρ = -0,86` con `elevation`). El modelo `modelo_probabilidad.pkl` y la partición `prueba` permanecieron intactos.
