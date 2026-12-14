# Revisión técnica y plan de mejora de la detección de deslizamientos — Cotacachi

**Versión del documento:** 1.0 · **Fecha:** 25 de noviembre de 2026 · **Base:** app v0.7 (commit `85d391c`)
y etiquetado completo de la muestra 2019→2020 (160 puntos, un intérprete).

Este documento es el **plan de implementación, pruebas y mejoras** del método de detección.
Reúne, en un solo lugar:

- lo que ya existe y cuánto rinde (línea base v1);
- un diagnóstico de los errores basado en las etiquetas;
- todas las técnicas y variaciones de parámetros que vale la pena probar, con su respaldo en la
  literatura;
- cómo medir y comparar los resultados sin engañarse;
- las fuentes de datos y bibliografía consultadas;
- el orden de trabajo (fases), incluida la simplificación de la interfaz, y los criterios para decidir.

Convenciones: **A** = variante de solo cambio espectral; **B** = A + filtros de contexto
(pendiente, vegetación previa y cobertura). "Precisión" = fracción de candidatos que son
deslizamientos; "exhaustividad" (*recall*) = fracción de deslizamientos que el método encuentra.
(†) = dato tomado solo del resumen del artículo, por confirmar.

---

## Índice

1. [Estado actual: línea base v1](#1-estado-actual-línea-base-v1)
2. [Diagnóstico de errores con las etiquetas](#2-diagnóstico-de-errores-con-las-etiquetas)
3. [Reglas para experimentar sin engañarse](#3-reglas-para-experimentar-sin-engañarse)
4. [Catálogo de técnicas](#4-catálogo-de-técnicas)
5. [Variación de parámetros](#5-variación-de-parámetros)
6. [Cómo analizar las métricas](#6-cómo-analizar-las-métricas)
7. [Comparación con la literatura](#7-comparación-con-la-literatura)
8. [Fuentes consultadas](#8-fuentes-consultadas)
9. [Plan de implementación por fases](#9-plan-de-implementación-por-fases)
10. [Plan de pruebas (testing)](#10-plan-de-pruebas-testing)
11. [Riesgos y limitaciones](#11-riesgos-y-limitaciones)
12. [Criterios de decisión final](#12-criterios-de-decisión-final)
13. [Referencias](#13-referencias)

---

## 1. Estado actual: línea base v1

### 1.1 Método congelado (v0.6–v0.7)

| Componente | Configuración actual | Archivo |
|---|---|---|
| Área de estudio | Límite oficial CONALI 2018 (DPA INEC 1003), 1864,9 km², simplificado a 5 m | `data/aoi/Cotacachi.shp`, `gee/aoi.py` |
| Imágenes | Sentinel-2 L2A armonizado (`COPERNICUS/S2_SR_HARMONIZED`), reflectancia × 0,0001 | `gee/sentinel2.py` |
| Nubes | Cloud Score+ `cs_cdf ≥ 0,60`; preselección de escenas < 70 % de nubes; sin SCL | `config.toml [sentinel2]` |
| Compuesto | **Mediana del año calendario** | `gee/sentinel2.py` |
| Calidad | ≥ 3 observaciones limpias por píxel; año "confiable" si ≥ 80 % del AOI las tiene | `config.toml [calidad]` |
| Índices | NDVI, NDMI, MSAVI, BSI | `gee/sentinel2.py` |
| Umbral de cambio | **Adaptativo por pendiente**: ΔNDVI < min(−0,15; −5,5·σ_clase), σ = IQR/1,349 del ΔNDVI en vegetación estable (NDVI previo > 0,6) por clase de pendiente (0–5–15–25–35–45–90°) | `gee/detection.py` |
| Variante A | ΔNDVI bajo el umbral, con datos válidos, unidad mínima de 5 píxeles conectados | `gee/detection.py` |
| Variante B | A + pendiente > 15° (DEM Copernicus 30 m) + NDVI previo > 0,40 + sin agua ni zona urbana (WorldCover 2021) | `gee/detection.py`, `gee/landcover.py` |
| Confianza (1–3) | Base + ΔBSI > 0,05 + persistencia (recuperación < 50 % al año siguiente) | `gee/detection.py` |
| Factores de confusión | Quemas MODIS MCD64A1 (500 m) y pérdida de bosque Hansen (solo descriptivos) | `gee/confounders.py` |

### 1.2 Validación disponible

- **Muestra estratificada 2019→2020**: 160 puntos (60 A∩B, 40 solo A, 60 ninguna), partición
  espacial en bloques de 5 km (84 de calibración, 76 de prueba), etiquetado ciego con imágenes
  Wayback y Google Earth Pro. Resultado: **14 deslizamientos, 122 no deslizamientos, 24 inciertos**.
- **Registro SNGR 2010–2023**: 93 movimientos en masa en Cotacachi (cruce 1:1 y exhaustividad
  por evento con línea base al azar).
- **Susceptibilidad IIGE 2013** (1:1 000 000) como contexto independiente.

### 1.3 Resultados v1

**Fotointerpretación, ponderada por área del estrato (los 160 puntos):**

| Variante | Precisión | IC95 % (bootstrap) | Exhaustividad | F1 |
|---|---|---|---|---|
| A | 0,15 | 0,07–0,22 | 0,02 | 0,03 |
| B | 0,19 | 0,10–0,31 | 0,02 | 0,03 |

La exhaustividad de 0,02 depende de **dos** deslizamientos hallados en el estrato "ninguna
variante" (0013 y 0023). Ese estrato representa el 99,5 % del cantón, así que cada uno pesa como
~28 km² de deslizamientos no detectados. Es la cifra más frágil del proyecto (ver §6.6).

**Exhaustividad sobre eventos SNGR (círculo de 200 m):**

| Par | Eventos con datos | A | B | B vs azar en el cantón | B vs anillo 1–3 km |
|---|---|---|---|---|---|
| 2019→2020 | 10 | 40 % | 30 % | ×1,8 (p 0,22) | ×1,1 (p 0,54) |
| 2020→2021 | 16 | 44 % | 38 % | ×2,0 (p 0,07) | ×2,1 (p 0,06) |
| 2021→2022 | 22 | 68 % | 50 % | ×3,0 (p < 0,001) | ×1,5 (p 0,07) |
| 2022→2023 | 39 | 67 % | 46 % | ×2,5 (p < 0,001) | ×1,2 (p 0,23) |

**Susceptibilidad IIGE:** los eventos SNGR caen 82 % en clases Alta y Muy alta (×1,22 sobre el
área); los candidatos B, 70 % (×1,04); los de A, 55 % (×0,81).

---

## 2. Diagnóstico de errores con las etiquetas

### 2.1 Causas del cambio entre los candidatos del modelo (100 puntos de A)

| Causa | Solo A | A y B | Comentario |
|---|---|---|---|
| Deslizamiento | 2 | 9 | Más 1 punto etiquetado como deslizamiento con causa "quema" (0135) |
| Sin cambio visible | 14 | **31** | La mayor fuente de error de B |
| Cultivo o pasto | **13** | 5 | B elimina la mayoría |
| Quema | 0 | **9** | B no las elimina; MODIS no detectó ninguna |
| Río o erosión fluvial | **7** | 1 | B elimina casi todos |
| Vía o construcción | 4 | 1 | |
| Tala o desbroce | 0 | 3 | |
| Otro | 0 | 1 | |

### 2.2 Tu observación: ríos y cultivos en zonas planas

**Confirmada.** Atributos de los candidatos por causa (mediana):

| Causa | n | Pendiente | < 15° | NDVI previo | Elevación | Cobertura WorldCover más común |
|---|---|---|---|---|---|---|
| Cultivo o pasto | 18 | **7°** | 13/18 | 0,69 | 2103 m | Árboles (10) |
| Río | 8 | 14° | 4/8 | **0,22** | **199 m** | Agua (80) |
| Vía o construcción | 5 | **5°** | 4/5 | 0,62 | 539 m | Árboles (10) |
| Quema | 9 | 30° | 0/9 | 0,79 | **2809 m** | Árboles (10) |
| Sin cambio visible | 45 | 24° | 14/45 | 0,79 | 2116 m | Árboles (10) |
| **Deslizamiento** | 11 | **26°** | **2/11** | **0,82** | **1788 m** | Árboles (10) |

Consecuencias para el diseño:

1. **Cultivos, vías y ríos están en terreno plano o bajo**, y por eso B ya elimina la mayoría.
   Los que quedan en A los marcan precisamente porque A no tiene filtro de pendiente.
2. **No basta con subir el umbral de pendiente.** Dos deslizamientos reales están a 12–13° (el DEM
   de 30 m suaviza las laderas cortas); con 20° se pierden 5 de 12. La pendiente debe combinarse con
   otras señales (NDVI previo, elevación, posición en el valle, forma del polígono).
3. **WorldCover 2021 no reconoce los cultivos**: los clasifica como árboles. Activar
   `exclude_cropland` con WorldCover casi no tendría efecto. Hace falta otra fuente
   (Dynamic World, recurrencia, forma del lote).
4. **Los ríos tienen NDVI previo muy bajo (0,22) y están a ~200 m de altitud**: el filtro de NDVI
   previo y un filtro de fondo de valle (HAND) los eliminan sin tocar laderas.
5. **Las quemas están en páramo (~2800 m) y MODIS (500 m) no las ve**: hacen falta un índice de
   quema de Sentinel-2 (dNBR) y la elevación.
6. **"Sin cambio visible" (31 de 60 en B)** tiene atributos parecidos a los deslizamientos. Es
   probable que sean artefactos del compuesto (nubes o sombras residuales, estacionalidad,
   variación de iluminación) o cambios no visibles en la fecha de la imagen de referencia. Es el
   mayor problema y el más difícil (técnicas §4.1 y §4.6).

### 2.3 Otras señales medidas en los candidatos B

| Señal | Resultado | Implicación |
|---|---|---|
| Caída de NDVI fuerte (ΔNDVI ≤ −0,25) | 6/17 deslizamientos (35 %) | Mayor magnitud = más precisión |
| Caída leve (−0,25 < ΔNDVI ≤ −0,15) | 4/35 (11 %) | La zona relajada del umbral adaptativo trae sobre todo errores, pero también 4 de 10 aciertos |
| Quema MODIS = 1 | 0/6 deslizamientos | Excluir quemas MODIS no pierde aciertos (precisión 19 % → 22 %) |
| Confianza 3 vs 2 | 22 % vs 18 % | La confianza actual casi no discrimina |
| ΔBSI > 0,05 | 52/52 candidatos | No discrimina nada: hay que redefinirlo o quitarlo |

### 2.4 Exploración de filtros con atributos ya guardados (hipótesis, no resultados)

Calculado sobre los 85 candidatos de A etiquetados (sin inciertos; 12 deslizamientos), sin
ponderar. **Usa todas las etiquetas, así que solo sirve para formular hipótesis** (ver §3). Script:
`resultados/experimentos/exploracion_filtros_v1.py`.

| Regla | Candidatos | Deslizamientos que conserva | Precisión |
|---|---|---|---|
| A (todo) | 85 | 12/12 | 14 % |
| B (v1) | 52 | 10/12 | 19 % |
| A y pendiente ≥ 20° | 45 | 7/12 | 16 % |
| A y NDVI previo ≥ 0,6 | 69 | 12/12 | 17 % |
| A y elevación < 2600 m | 58 | 11/12 | 19 % |
| A y pendiente ≥ 15° y NDVI previo ≥ 0,6 | 48 | 10/12 | 21 % |
| **A y pendiente ≥ 15° y NDVI previo ≥ 0,6 y elevación < 2600 m** | **30** | **9/12** | **30 %** |
| … + ΔNDVI ≤ −0,20 | 15 | 6/12 | 40 % |
| … + ΔNDVI ≤ −0,25 | 9 | 5/12 | 56 % |

Lectura: combinar filtros de contexto duplica la precisión de A (14 % → 30 %) conservando 3 de
cada 4 deslizamientos. Endurecer la caída de NDVI sube más la precisión, pero a costa de la
exhaustividad. Este es el equilibrio que hay que calibrar.

---

## 3. Reglas para experimentar sin engañarse

Con solo 14 deslizamientos etiquetados, es muy fácil "mejorar" el método ajustándolo a esas mismas
etiquetas. Reglas obligatorias:

1. **Calibración y prueba separadas.** Elegir parámetros solo con la partición de **calibración**
   (84 puntos). Evaluar una sola vez, al final, en la de **prueba** (76 puntos).
2. **Fuga ya ocurrida.** La exploración de §2.3–2.4 usó todas las etiquetas. Para que la
   evaluación final sea limpia, **etiquetar una muestra de confirmación nueva** (≥ 80 puntos,
   misma estratificación, sorteada después de congelar el método v2) y reportar ahí el resultado
   final. Alternativa mínima: declararlo como limitación.
3. **Hipótesis antes que datos.** Cada experimento se registra antes de correrlo: qué cambia, qué
   se espera y qué métrica decide.
4. **Un cambio a la vez**, luego combinaciones. Siempre comparar contra la línea base v1.
5. **Misma muestra para todas las variantes.** El estimador de la app pondera cada punto por el
   área de su estrato original (estimador de Stehman, 2014). Por eso cualquier variante nueva puede
   evaluarse con las mismas 160 etiquetas, siempre que se obtenga su predicción en esos puntos.
6. **Registro de experimentos** en `resultados/experimentos/registro.csv`, con un renglón por
   corrida: id, fecha, commit, cambio, partición, n, TP/FP/FN/TN, P, R, F1, MCC, IC95 % y nota.
7. **Método congelado por versión.** Cuando se adopta una variante, se sube la versión, se
   regenera el precálculo y la muestra de confirmación, y se etiqueta el commit (`git tag v2.0`).
8. **Cambio de diseño, no solo de umbral.** Si un experimento cambia la definición de los
   estratos (por ejemplo, un nuevo B), las áreas por estrato de la muestra v1 siguen siendo válidas
   para estimar (Stehman, 2014), pero la muestra de confirmación debe estratificarse con el método nuevo.

---

## 4. Catálogo de técnicas

Cada técnica indica: **qué es**, **por qué** (evidencia del proyecto o de la literatura),
**cómo implementarla aquí**, **cómo probarla** y su **prioridad** (P1 alta → P3 baja) y
**esfuerzo** (bajo, medio, alto).

### 4.1 Preprocesamiento y compuestos

**T1 · Compuesto de máximo verdor (*greenest pixel*)** · P1 · esfuerzo bajo
- *Qué*: en vez de la mediana anual, tomar el píxel con mayor NDVI del periodo (o el percentil
  75–90 del NDVI).
- *Por qué*: nubes, sombras y neblina residuales **bajan** el NDVI; el máximo los ignora. Reduce
  el ruido de cultivos y nubes (Lindsay et al., 2022) y es la base de HazMapper (Scheip y Wegmann,
  2021). Es el principal candidato contra el 45 % de "sin cambio visible".
- *Cómo*: `ImageCollection.qualityMosaic('NDVI')` o `reduce(ee.Reducer.percentile([75]))` en
  `gee/sentinel2.py`, con un parámetro `composite = "mediana" | "max_ndvi" | "p75"`.
- *Prueba*: ΔNDVI con cada compuesto en los 160 puntos; ruido σ por clase de pendiente;
  precisión y exhaustividad (calibración); proporción de "sin cambio visible" entre los candidatos.

**T2 · Compuestos estacionales en lugar de año calendario** · P2 · medio
- *Qué*: comparar la misma estación seca de cada año (por ejemplo, junio–septiembre en la sierra).
- *Por qué*: elimina la variación fenológica de cultivos y pastos. Riesgo: menos escenas limpias
  en Intag (Aufaristama et al., 2024).
- *Cómo*: ventana configurable `[periodo] meses = [6, 9]`; el diagnóstico de cobertura indica
  si alcanza.
- *Prueba*: cobertura válida por año y precisión con cada ventana.

**T3 · Sensibilidad de la máscara de nubes** · P2 · bajo
- `cs_cdf` 0,50 / 0,60 / 0,65 / 0,70 (Barbera et al., 2025 usan 0,60); dilatación de la máscara
  de 1–2 píxeles alrededor de nubes; `min_obs` 2 / 3 / 5.
- *Prueba*: fracción del AOI válida, candidatos "sin cambio visible", precisión.

**T4 · Corrección de iluminación topográfica** · P3 · medio
- Corrección C o SCS+C con el DEM. NDVI y otros cocientes son poco sensibles a la iluminación,
  pero BSI y las bandas sí. Útil si se vuelven a usar índices no normalizados.

### 4.2 Índices espectrales

**T5 · ΔNDVI relativo (rdNDVI)** · P1 · bajo
- `rdNDVI = (NDVI_post − NDVI_pre) / sqrt(NDVI_pre + NDVI_post)` (HazMapper). Normaliza por la
  cantidad de vegetación: un bosque denso y un pastizal pierden NDVI en escalas distintas.
- Umbrales de referencia: rdNDVI < −0,1 (Valkaniotis et al., 2022).

**T6 · MSAVI y NDMI como alternativa o complemento** · P2 · bajo
- MSAVI separó algo mejor que el NDVI en Corea (Lee et al., 2025). Ya se calcula: comparar con
  `threshold_sweep` (existe en `domain/validation.py`).

**T7 · Índice de quema dNBR** · P1 · bajo
- `NBR = (B8 − B12) / (B8 + B12)`; `dNBR = NBR_pre − NBR_post`. Las quemas dan dNBR alto y un
  aumento de SWIR; los deslizamientos exponen suelo húmedo o roca. Reemplaza a MODIS (500 m), que
  no detectó ninguna de las 9 quemas etiquetadas.
- *Cómo*: añadir B12 a `BANDS` en `gee/sentinel2.py`; atributo `dNBR` en la muestra y en los
  polígonos; regla de exclusión o variable del modelo.

**T8 · Redefinir o quitar ΔBSI** · P1 · bajo
- Hoy ΔBSI > 0,05 lo cumplen todos los candidatos. Probar el umbral en el rango 0,10–0,20, usarlo
  como variable continua del modelo, o eliminarlo del puntaje de confianza.

**T9 · Bandas de borde rojo (B5–B7, NDRE)** · P3 · bajo
- Sensibles al estrés de la vegetación. Exploratorio, como variables del modelo (§4.7).

### 4.3 Umbrales

**T10 · Umbral de ΔNDVI calibrado con etiquetas** · P1 · bajo
- Barrido de la caída mínima (−0,15 a −0,35) y de k (4,5–7) con el piso adaptativo, solo con la
  partición de calibración, maximizando F1 o F2 (F2 si se prioriza no perder deslizamientos).
- La exploración sugiere que ΔNDVI ≤ −0,20 a −0,25 sube mucho la precisión.

**T11 · Umbral estadístico por par** · P2 · bajo
- μ − 2σ del ΔNDVI por par (Ramos-Bernal et al., 2018; Zeng et al., 2024), o anomalía
  estandarizada por píxel (RST: Satriano et al., 2023), comparado con el adaptativo actual.

**T12 · Umbral por cobertura o por unidad de ladera** · P3 · medio
- σ por clase de cobertura además de por pendiente; umbrales por unidad de ladera (Alvioli et
  al., 2018 †).

### 4.4 Filtros de contexto (ataca ríos, cultivos y vías en zonas planas)

**T13 · NDVI previo más exigente** · P1 · bajo
- 0,40 → 0,55 / 0,60 / 0,65 (Putra et al., 2026 usan 0,5). En la exploración, 0,6 no perdió
  ningún deslizamiento (todos tienen NDVI previo de 0,76–0,85) y quitó ríos y parte de cultivos.

**T14 · Pendiente del polígono en vez de la del píxel** · P1 · medio
- Usar el percentil 90 o el máximo de la pendiente dentro del polígono, o la pendiente en un radio
  de 30–60 m, en lugar del valor del píxel. Notti et al. (2023) exigen una pendiente mediana del
  polígono ≥ 17–20°. Recupera deslizamientos al pie de laderas cortas (los de 12–13°) y descarta
  lotes planos enteros.
- *Cómo*: `reduceRegions` sobre los polígonos con `ee.Reducer.percentile([90])`; o
  `slope.focalMax(30, 'circle', 'meters')` como capa.

**T15 · Altura sobre el drenaje más cercano (HAND)** · P1 · bajo
- `MERIT/Hydro/v1_0_1`, banda `hnd`. Los fondos de valle y llanuras de inundación tienen
  HAND < 5–10 m. Excluir HAND bajo elimina ríos, terrazas cultivadas y vías de fondo de valle sin
  tocar las laderas.
- Alternativa: zona de amortiguamiento alrededor de cauces (Notti et al., 2023), con la red de
  drenaje de MERIT Hydro, HydroSHEDS u OpenStreetMap.

**T16 · Agua superficial dinámica** · P2 · bajo
- `JRC/GSW1_4/GlobalSurfaceWater` (ocurrencia y extensión máxima): excluir píxeles con ocurrencia
  de agua > 0 y un margen de 20–30 m. WorldCover 2021 solo marca el agua de un año.

**T17 · Cultivos con Dynamic World** · P1 · bajo
- `GOOGLE/DYNAMICWORLD/V1`: probabilidad de `crops`, `grass`, `bare` por escena a 10 m. Calcular
  la probabilidad media de "crops" del año previo y del par. WorldCover no los detecta (los marca
  como árboles).
- *Prueba*: proporción de cultivos etiquetados eliminados frente a deslizamientos perdidos.

**T18 · Recurrencia y fenología (cultivos)** · P2 · medio
- Un lote cultivado cambia muchas veces; un deslizamiento una sola vez. La app ya calcula la
  **recurrencia** (número de pares en que el píxel fue candidato). Probar recurrencia ≥ 2 como
  exclusión o variable, y la amplitud armónica de la serie NDVI (CCDC) como indicador de cultivo.

**T19 · Elevación y páramo** · P1 · bajo
- Las quemas etiquetadas están a ~2800 m y los deslizamientos a ~1800 m. La elevación no se usa
  como exclusión dura (hay deslizamientos en la cordillera), sino como variable del modelo o en
  combinación con dNBR (quema probable = dNBR alto y elevación > 2600 m).

**T20 · Vías: atributo, no exclusión** · P2 · bajo
- Muchos deslizamientos SNGR ocurren en taludes de vía, así que no se excluyen las vías. Usar la
  distancia a vías de OpenStreetMap como **variable** (y para separar "vía nueva" de "deslizamiento
  sobre la vía" por la forma: las vías son lineales y continuas).

**T21 · Quemas: Sentinel-2 y FIRMS en vez de MODIS** · P1 · bajo
- Activar `exclude_burned` (MODIS) es seguro (0/6 deslizamientos quemados), pero insuficiente.
  Combinar con dNBR (T7) y con focos de calor activos VIIRS/MODIS (FIRMS; verificar la colección
  disponible en Earth Engine).

### 4.5 Forma y posición del polígono (nivel objeto)

**T22 · Métricas de forma** · P2 · medio
- Elongación (eje mayor / eje menor), compacidad, rectangularidad (los lotes agrícolas son
  rectangulares; las cicatrices, alargadas y de bordes irregulares), área.
- **Alineación con la pendiente**: diferencia entre la orientación del eje mayor y la orientación
  (*aspect*) de la ladera. Los deslizamientos se alargan pendiente abajo.
- *Cómo*: calcular en Python sobre los polígonos precalculados (shapely: rectángulo mínimo
  rotado) y unir por id; variables del modelo.

**T23 · Posición topográfica** · P2 · bajo
- Curvatura, índice de posición topográfica (TPI), rugosidad. Las cicatrices nacen en zonas
  cóncavas o de cabecera; los cultivos están en zonas planas o convexas.

**T24 · Unidad mínima cartografiable** · P2 · bajo
- 3 / 5 / 8 / 10 píxeles (Putra et al., 2026 usan 4; Ramos-Bernal et al., 2018 usan 2).
  Más grande = menos ruido, pero se pierden deslizamientos pequeños (el umbral de detección de
  Sentinel-2 ronda 100–500 m²; Notti et al., 2023).

### 4.6 Dimensión temporal

**T25 · Persistencia más estricta** · P1 · bajo
- `max_recovery` 0,3 / 0,5 / 0,7 y exigirla como filtro, no solo como punto de confianza.
  Persistencia de dos años en pares antiguos (Putra et al., 2026; Zeng et al., 2024). Los
  artefactos de nubes y las cosechas se recuperan al año siguiente; las cicatrices no.

**T26 · Series temporales densas (LandTrendr, CCDC, BFAST)** · P2 · alto
- Detectan una ruptura abrupta frente a la estacionalidad y fechan el evento (Putra et al., 2026;
  Aufaristama et al., 2024; Fu et al., 2023; Deijns et al., 2020). CCDC está disponible en Earth
  Engine (`ee.Algorithms.TemporalSegmentation.Ccdc`).
- Valor añadido: fecha del cambio para relacionarla con lluvias y eventos SNGR.

**T27 · Análisis por evento (diseño de Notti et al., 2023)** · P1 · medio · **[Implementada (exploratoria, v2.1)]**
- Ventanas de semanas antes y después de lluvias registradas (p. ej., `EP-20240102-chirps`, `2023-12-19` a `2024-01-09` en Cotacachi). En v2.1 la pestaña *Eventos conocidos* incorpora el selector *Episodios de lluvia* y [`resultados/lluvia/analizar_episodios.py`](resultados/lluvia/analizar_episodios.py) evalúa 5 episodios prioritarios en [`resultados/lluvia/analisis_episodios.md`](resultados/lluvia/analisis_episodios.md), sorteando la muestra independiente de 30 puntos [`data/validacion/muestra_episodio_20240102.csv`](data/validacion/muestra_episodio_20240102.csv) (pendiente de fotointerpretación ciega).
- *Por qué*: la precisión depende de cuán frecuentes son los deslizamientos respecto de otros
  cambios. Tras una tormenta hay muchos deslizamientos frescos en poco tiempo y menos cosechas en
  la ventana. Es el escenario donde la literatura reporta precisiones de 45–69 %.

**T28 · Lluvia como desencadenante** · P2 · bajo · **[Implementada en v2.1]**
- Implementada en `domain/precipitation.py` y `gee/precipitation.py` siguiendo [`plan_precipitacion.md`](plan_precipitacion.md): CHIRPS diario (`UCSB-CHG/CHIRPS/DAILY`, principal), GPM IMERG V07 (`NASA/GPM_L3/IMERG_V07`, control en día local UTC−5) y ERA5-Land (`ECMWF/ERA5_LAND/DAILY_AGGR`, solo percentiles/anomalías); CLI `deslizamientos lluvia descargar|resumen|episodios|eventos|muestra`; tablas en [`resultados/lluvia/`](resultados/lluvia/LEEME.md) y contexto en *Datos y método*, *Contraste SNGR* y *Eventos conocidos*. El experimento P8 (`resultados/experimentos/fase4_lluvia.py`) descartó añadir lluvia al modelo ML en `calibracion`.

### 4.7 Aprendizaje automático

**T29 · Random Forest o Gradient Boosting sobre los candidatos** · P1 · medio
- Variables: ΔNDVI, rdNDVI, ΔMSAVI, ΔNDMI, ΔBSI, dNBR, NDVI previo, pendiente (píxel y P90 del
  polígono), HAND, elevación, curvatura y TPI, probabilidad de cultivo (Dynamic World), recurrencia,
  persistencia, forma y alineación, susceptibilidad IIGE, quema MODIS y Hansen.
- *Entrenamiento*: partición de calibración; validación cruzada **espacial por bloques**;
  `class_weight` para el desbalance; reportar importancia de variables.
- *Salida*: probabilidad por polígono para ordenar candidatos (§6.4).
- *Límite*: con 14 positivos el modelo debe ser simple (pocos árboles poco profundos o regresión
  logística regularizada); ampliar positivos con los eventos SNGR (puntos dentro de polígonos A)
  como datos auxiliares, sin usarlos para evaluar.
- Referencia regional: F1 0,883 con Random Forest y Sentinel-1/2 en los Andes de Chile
  (Gajardo et al., 2026 †).

**T30 · Aprendizaje profundo (U-Net)** · P3 · alto
- Solo superó al umbral de NDVI con imágenes de 2 m (Berti et al., 2026 †). Con Sentinel-2 y
  pocas etiquetas no se justifica ahora. Opción futura: transferencia desde un conjunto de
  entrenamiento global de deslizamientos (por ejemplo, Landslide4Sense; verificar).

### 4.8 Radar

**T31 · Cambio de retrodispersión Sentinel-1** · P2 · medio
- Mapas de densidad de deslizamientos con Sentinel-1 en Earth Engine (Handwerger et al., 2022);
  visibilidad del 43 % en Jølster (Lindsay et al., 2022). La app ya tiene la pestaña *Radar
  Sentinel-1* (ΔVH, órbita descendente). Falta: corrección de relieve, combinar ascendente y
  descendente, y usar ΔVH como variable del modelo donde no hay datos ópticos.

**T32 · Coherencia InSAR** · P3 · alto
- ASF HyP3 (gratuito, fuera de Earth Engine): la pérdida de coherencia marca cambios del suelo.
  Útil en pares con poca cobertura óptica. Ecuador tiene un antecedente con Sentinel-1 en el río
  Coca (Graw et al., 2022).

**T33 · NISAR (banda L)** · P3 · medio
- Datos públicos desde junio de 2026 (ASF). Penetra mejor la vegetación. Sirve para monitoreo
  futuro, no para la serie 2019–2025.

### 4.9 Integración de fuentes externas

**T34 · Susceptibilidad IIGE como variable o prior** · P2 · bajo
- Los eventos reales se concentran en "Muy alta" (46 % frente al 20,5 % del área). Usar la clase
  como variable del modelo y reportar la precisión por clase.

**T35 · Inventario IIGE (si se obtiene)** · P1 si se consigue
- Solicitarlo formalmente. Serviría como segunda verdad de referencia independiente.

---

## 5. Variación de parámetros

Rangos de prueba de cada parámetro del método. "Decide" indica la métrica principal para elegir
(siempre en la partición de calibración).

| Parámetro | Actual | Rango de prueba | Hipótesis | Evidencia | Decide |
|---|---|---|---|---|---|
| `composite` (nuevo) | mediana | mediana, max NDVI, p75, p90 | max NDVI reduce "sin cambio visible" | Lindsay et al., 2022; Scheip y Wegmann, 2021 | Precisión B, σ |
| `cs_threshold` | 0,60 | 0,50; 0,60; 0,65; 0,70 | Más alto = menos residuos, menos cobertura | Barbera et al., 2025 | Precisión, % AOI válido |
| `min_obs` | 3 | 2; 3; 5 | Más obs. = compuesto más estable | — | Precisión, % AOI válido |
| `threshold_mode` | adaptativo | fijo; adaptativo; μ−2σ; rdNDVI | — | Satriano et al., 2023; Ni et al., 2019 | F1 / F2 |
| `adaptive_k` | 5,5 | 4,5–7,0 (paso 0,5) | k alto = más precisión | Exploración §2.4 | F1 / F2 |
| `adaptive_min_drop` | −0,15 | −0,15; −0,20; −0,25 | −0,20 sube la precisión ~2× | §2.3 | F1 / F2 |
| `ndvi_drop` (modo fijo) | −0,25 | −0,15 a −0,35 (paso 0,025) | — | Notti et al., 2023 (óptimo −0,15/−0,20) | F1 |
| Índice de cambio | ΔNDVI | ΔNDVI, rdNDVI, ΔMSAVI, ΔNDMI | MSAVI separa algo mejor | Lee et al., 2025 | F1 |
| `slope_min_deg` | 15° (píxel) | 10, 12, 15, 17, 20° | 20° pierde 5/12 deslizamientos | §2.2; Valkaniotis et al., 2022 | Exhaustividad |
| Pendiente del polígono (nuevo) | — | P90 o máx. ≥ 15, 17, 20° | Mejor que el píxel | Notti et al., 2023 | F1 |
| `ndvi_pre_min` | 0,40 | 0,40; 0,50; 0,55; 0,60; 0,65 | 0,60 elimina ríos y cultivos sin perder deslizamientos | §2.4; Putra et al., 2026 | Precisión |
| HAND mínimo (nuevo) | — | 0, 3, 5, 10, 15 m | Elimina fondos de valle | Notti et al., 2023 (cauces) | Precisión |
| Agua JRC (nuevo) | — | ocurrencia > 0 con margen de 0, 20, 30 m | Elimina ríos | — | Precisión |
| Cultivo Dynamic World (nuevo) | — | probabilidad media > 0,3; 0,4; 0,5 | Elimina cultivos | — | Precisión |
| Elevación (nuevo) | — | sin límite; < 2600; < 2800 m (con dNBR) | Separa quemas de páramo | §2.2 | Precisión |
| dNBR (nuevo) | — | > 0,10; 0,15; 0,27 (combinado con elevación) | Elimina quemas | Escala FIREMON (Key y Benson, 2006) | Precisión |
| `exclude_burned` (MODIS) | no | sí | +3 puntos de precisión sin pérdidas | §2.3 | Precisión |
| `exclude_cropland` (WorldCover) | no | sí | Casi sin efecto (WorldCover no ve los cultivos) | §2.2 | — |
| `bsi_increase_min` | 0,05 | 0,05; 0,10; 0,15; 0,20; quitar | Hoy no discrimina | §2.3 | Precisión |
| `max_recovery` | 0,50 (solo confianza) | 0,3; 0,5; 0,7 y como filtro | Filtra artefactos y cosechas | Zeng et al., 2024; Putra et al., 2026 | Precisión |
| `min_patch_pixels` | 5 | 3, 5, 8, 10 | — | Putra et al., 2026; Ramos-Bernal et al., 2018 | F1 |
| Recurrencia (nuevo) | — | excluir ≥ 2; ≥ 3 pares | Cultivos rotativos | — | Precisión |
| Ventana del compuesto | año calendario | año; estación seca; ±3 meses de un evento | — | Fu et al., 2023; Notti et al., 2023 | F1, cobertura |
| `buffer_m` SNGR | 200 m | 100, 200, 300 m | Sensibilidad de la exhaustividad SNGR | — | Estabilidad |

Cómo barrer sin explotar combinaciones:
1. **Barridos univariados** sobre la línea base (una fila a la vez).
2. Fijar los 3–4 parámetros más influyentes y hacer una **rejilla pequeña** entre ellos.
3. Confirmar la mejor combinación en la partición de prueba y, al final, en la muestra de
   confirmación (§3).

---

## 6. Cómo analizar las métricas

### 6.1 Métricas principales
- **Precisión, exhaustividad, F1 y MCC ponderados por área** (Olofsson et al., 2014). Con estratos
  distintos de las clases del mapa evaluado, usar el estimador de Stehman (2014), que es el que ya
  aplica `evaluate()`.
- **F2** cuando el objetivo sea no perder deslizamientos (cribado para gestión de riesgos).
- **Exactitud global** solo como referencia: en este problema casi todo es "no deslizamiento".

### 6.2 Incertidumbre
- **Intervalos de confianza bootstrap** (ya implementados: `bootstrap_intervals`), siempre junto
  al valor puntual.
- **Comparación entre variantes sobre los mismos puntos**: bootstrap pareado de la diferencia de
  F1, o prueba de McNemar sobre las predicciones discordantes. "Mejora" solo si el IC de la
  diferencia no incluye 0.
- Reportar **n de positivos**: con 14, cualquier cifra es inestable.

### 6.3 Desagregación
- Por **estrato** (A∩B, solo A, ninguna).
- Por **clase de pendiente**, **elevación**, **cobertura** y **susceptibilidad IIGE**.
- Por **causa del error** (matriz de causas, §2.1): es lo que dice qué filtro hacer.
- Por **par de años** cuando haya etiquetas de más pares.

### 6.4 Métricas de ranking (si el modelo da probabilidad)
- Curva **precisión-exhaustividad** y su área (AP), más útil que la ROC con clases desbalanceadas.
- **Precisión en los N primeros** (*precision@k*): "de los 50 candidatos más probables, X % son
  deslizamientos". Es la métrica más útil para un técnico de la SNGR o del GAD.

### 6.5 Exhaustividad con fuentes independientes
- **Eventos SNGR**: tasa de detección en círculos de 200 m frente a controles al azar en el cantón
  y en anillos de 1–3 km (test exacto de Fisher, ya implementado). Reportar los dos controles: el
  anillo es el que mide si el método distingue el evento de su entorno.
- **Fotointerpretación**: exhaustividad ponderada por área.
- Explicar por qué difieren: la SNGR registra deslizamientos pequeños sobre vías; la
  fotointerpretación ve cicatrices de cualquier tamaño, pero con muy pocos positivos.

### 6.6 Fragilidad de la exhaustividad ponderada
El estrato "ninguna variante" pesa el 99,5 % del área. Con 2 positivos en 54 etiquetados, la
estimación es muy inestable. Opciones (de más a menos recomendable):
1. Ampliar la muestra de ese estrato (≥ 150 puntos más; son rápidos de etiquetar: casi todos son
   "sin cambio").
2. Subestratificar "ninguna" por cercanía al umbral (por ejemplo, ΔNDVI entre el umbral y −0,10),
   donde se esconden los deslizamientos no detectados.
3. Reportarla con su IC y la advertencia, y apoyarse en la exhaustividad SNGR.

### 6.7 Acuerdo entre intérpretes
- **Kappa de Cohen** (tres clases y binario) con la segunda revisión de 32 puntos; interpretación
  de Landis y Koch (1977). Mientras no exista: "intérprete único" como limitación.

### 6.8 Delimitación (IoU)
- Digitalizar 10–20 deslizamientos claros en Wayback y cargarlos en la app (ya soportado).
  Reportar IoU por polígono y el sesgo de área (detectada / real).

### 6.9 Plantilla de reporte por experimento

| Campo | Ejemplo |
|---|---|
| id | E05 |
| hipótesis | "NDVI previo ≥ 0,6 elimina ríos y cultivos sin perder deslizamientos" |
| cambio | `ndvi_pre_min` 0,40 → 0,60 |
| partición | calibración |
| n / positivos | 70 / 9 |
| TP, FP, FN, TN | … |
| P, R, F1, MCC (IC95 %) | … |
| Δ F1 vs v1 (IC95 % pareado) | … |
| causas eliminadas / aciertos perdidos | 6 cultivos, 3 ríos / 0 |
| decisión | adoptar / descartar / combinar |

---

## 7. Comparación con la literatura

### 7.1 Desempeño publicado frente al del proyecto

| Estudio | Diseño | Desempeño reportado | Comparación con Cotacachi v1 |
|---|---|---|---|
| Notti et al. (2023) | Par S2 antes/después de tormenta, ΔNDVI −0,15 a −0,20, pendiente > 15° y mediana del polígono ≥ 17–20° | F1 0,53–0,62; precisión 45–69 %; 30–50 % falsos positivos (cauces, cultivos) | **Gemelo metodológico.** Mismas causas de error; precisión menor aquí por diseño anual sin evento |
| Scheip y Wegmann (2021), HazMapper | rdNDVI con compuestos de máximo verdor | Herramienta; no apta para zonas sin vegetación | Producto parecido; fuente de T1 y T5 |
| Valkaniotis et al. (2022) | rdNDVI, HazMapper, ALDI | Métodos por umbral recuperan ~52 % | Similar a la exhaustividad SNGR (40–68 % en A) |
| Putra et al. (2026) | LandTrendr anual, pérdida > 0,30, NDVI previo > 0,5 | Detección 26 % (Lombok) y 76 % (Pasaman) | Diseño anual comparable; variabilidad igual de amplia |
| Zeng et al. (2024) | Residuo NDVI < μ − 2σ, persistencia | 79 de 144 eventos (55 %) | Comparable con la exhaustividad SNGR |
| Chrysafi et al. (2024) | ΔNDVI + NDMI + BSI, Jenks, pendiente > 15° | F1 0,65–0,72; el filtro de pendiente sube el F1 de 0,653 a 0,673 | Respalda la combinación de índices y filtros |
| Aufaristama et al. (2024) | CCDC, pendiente > 10° | F1 0,75 (Nepal); nubes eliminaron deslizamientos | Nubosidad comparable a Intag |
| Milledge et al. (2022) | ALDI calibrado | Superó al mapeo manual en 10 de 14 inventarios; los inventarios manuales coinciden solo 8–30 % | Relativiza la "verdad de referencia" |
| Lee et al. (2025) | Compuestos estacionales de mediana | ΔNDVI medio en deslizamientos −0,08 | Explica por qué el umbral fijo −0,25 era muy exigente |
| Gajardo et al. (2026) † | Random Forest S1+S2, Andes de Chile | F1 0,883 | Meta de la fase de modelo (§4.7) |
| Handwerger et al. (2022) | Retrodispersión S1, mapas de densidad | Detección rápida en ≤ 2 semanas | Alternativa radar para Intag |

### 7.2 Por qué la precisión del proyecto es menor
1. **Prevalencia**: en un año sin evento, los deslizamientos son raros frente a cosechas, quemas y
   tala. Con el mismo método, la precisión baja cuando lo buscado es raro.
2. **Compuesto anual**: diluye la señal de deslizamientos pequeños o revegetados (Lee et al., 2025;
   Fu et al., 2023).
3. **Validación más exigente**: muestra aleatoria ponderada por área, no comparación de densidad con
   un inventario.
4. **Contexto tropical andino**: nubosidad persistente, revegetación rápida y mosaico agrícola en
   ladera (ver §5 de la revisión de literatura).

### 7.3 Aportes propios del proyecto frente a la literatura
- Diagnóstico explícito de datos válidos ("sin dato" frente a "sin cambio"), no reportado en el
  núcleo revisado.
- Umbral adaptativo por pendiente con justificación cuantitativa (ruido 40 % menor en laderas).
- Validación con tres fuentes: fotointerpretación ponderada, registro SNGR con línea base al azar
  y coherencia con la susceptibilidad oficial.
- Cuantificación de las causas de error en un contexto andino tropical.

---

## 8. Fuentes consultadas

### 8.1 Datos en uso

| Fuente | Uso | Estado |
|---|---|---|
| Sentinel-2 L2A (`COPERNICUS/S2_SR_HARMONIZED`) | Detección | En uso |
| Cloud Score+ (`GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED`) | Nubes | En uso |
| Copernicus DEM GLO-30 (`COPERNICUS/DEM/GLO30_2024_1`) | Pendiente, elevación | En uso |
| ESA WorldCover 2021 (`ESA/WorldCover/v200`) | Agua y zona urbana | En uso; no detecta cultivos |
| MODIS MCD64A1 (`MODIS/061/MCD64A1`) | Quemas | Descriptivo; no detectó las 9 quemas |
| Hansen GFC v1.13 | Pérdida de bosque | Descriptivo |
| Sentinel-1 GRD (`COPERNICUS/S1_GRD`) | ΔVH | Pestaña aparte |
| Límite CONALI 2018 (DPA INEC 1003) | AOI | En uso |
| SNGR Base de eventos 2010–2023 | Exhaustividad por evento | En uso |
| Esri World Imagery Wayback | Fotointerpretación | En uso |
| Google Earth Pro (imágenes históricas) | Fotointerpretación | En uso |
| IIGE Susceptibilidad 2013 (1:1 000 000) | Contexto | Analizado (`resultados/fuentes_externas/`) |
| CHIRPS diario (`UCSB-CHG/CHIRPS/DAILY`) | T27–T28 lluvia principal | En uso (v2.1, `gee/precipitation.py`) |
| GPM IMERG V07 (`NASA/GPM_L3/IMERG_V07`) | T28 control robusto (UTC−5) | En uso (v2.1; provisional desde `2025-09-30`) |
| ERA5-Land diario (`ECMWF/ERA5_LAND/DAILY_AGGR`) | T28 percentiles/anomalías | Soportado en v2.1 (solo relativo por sesgo húmedo) |

### 8.2 Datos propuestos (gratuitos)

| Fuente | Técnica | Acceso |
|---|---|---|
| MERIT Hydro (`MERIT/Hydro/v1_0_1`, banda `hnd`) | T15 HAND | Earth Engine |
| JRC Global Surface Water (`JRC/GSW1_4/GlobalSurfaceWater`) | T16 agua | Earth Engine |
| Dynamic World (`GOOGLE/DYNAMICWORLD/V1`) | T17 cultivos | Earth Engine |
| FIRMS (focos de calor activos) | T21 quemas | Earth Engine (verificar colección) |
| OpenStreetMap (vías, ríos) | T15, T20 | Descarga (Geofabrik, Overpass) |
| ASF HyP3 (coherencia Sentinel-1) | T32 | ASF, gratuito |
| NISAR (banda L, desde junio de 2026) | T33 | ASF Vertex / Earthdata |
| Inventario de movimientos en masa del IIGE | T35 | Solicitud formal al IIGE |

### 8.3 Fuentes revisadas y descartadas

| Fuente | Motivo |
|---|---|
| Planet NICFI | El programa gratuito terminó el 23-01-2025 |
| NASA COOLR / Global Landslide Catalog | 0 registros en el cantón (39 en todo Ecuador) |
| NASA LHASA | Modelo de peligro a 1 km; no detecta eventos |
| Copernicus EMS (EMSR789, 2025) | Posterior a la base SNGR y centrado en inundaciones |
| FAO GAUL 2025 | Reemplazado por el límite oficial (IoU 0,987) |
| ThinkHazard, PDOT, tesis UTN, repositorio Yachay Tech | Solo contexto para la introducción |

### 8.4 Documentos del proyecto
- `../Revision Literatura/Revision_Literatura_v2.md`: 28 estudios del núcleo, PRISMA 2020.
- `../Revision Literatura/Análisis_Viabilidad_Proyecto.md`.
- `resultados/fuentes_externas/informe_fuentes_externas.md`.
- `README.md` (secciones v0.4–v0.7) y `GUIA_DE_USO.md`.

---

## 9. Plan de implementación por fases

Cada fase termina con un **commit etiquetado**, el **registro de experimentos** actualizado y una
nota en el README.

### Fase 0 · Consolidar la línea base v1 (1–2 días)
- [ ] Completar el campo "intérprete" de las 160 etiquetas.
- [ ] Crear `resultados/experimentos/registro.csv` con la línea base v1 (A y B, calibración,
      prueba y todas, con IC).
- [ ] Exportar a la muestra (CSV) los atributos que faltan para los experimentos fuera de línea:
      pendiente P90 en 30 m, HAND, ocurrencia de agua JRC, probabilidad de cultivo Dynamic World,
      dNBR, rdNDVI, recurrencia. Un solo muestreo en Earth Engine sobre los 160 puntos.
- [ ] `git tag v1-linea-base`.

### Fase 0b · Simplificar la interfaz (2–3 días) — P1

**Problema.** La app tiene 8 pestañas y 25 controles en la barra lateral, y varias se solapan:
- "Modelo vs SNGR" y el paso 4 de Validación (Referencia SNGR) muestran casi lo mismo.
- "Detección por pares" e "Inventario y exportación" son el mismo par visto como mapa y como tabla.
- "Eventos conocidos" y "Radar Sentinel-1" no se usan en ningún resultado actual.
- El paso 1 de Validación ("Generar muestra") puede **sobrescribir la muestra etiquetada** con un clic.
- Los controles de parámetros permiten romper el método congelado sin querer.

**Propuesta: 5 pestañas, organizadas por pregunta del proyecto.**

| Pestaña nueva | ¿Qué pregunta responde? | Contenido (de dónde sale) |
|---|---|---|
| **1. Resumen** (nueva) | ¿Qué tan bien funciona el método hoy? | Versión del método y candado 🔒; precisión y exhaustividad de A y B con IC; exhaustividad SNGR frente al azar; avance del etiquetado y de la segunda revisión; enlaces a las demás pestañas |
| **2. Detección** | ¿Dónde están los candidatos? | Fusión de *Detección por pares* + *Inventario*: mapa con polígonos por confianza y capas (RGB, ΔNDVI, pendiente, sin evidencia), tabla del inventario, descarga GeoJSON/CSV, gráfico de área por par |
| **3. Validación** | ¿Cuántos candidatos son deslizamientos? | Etiquetado rápido, resultados (métricas, matriz de causas, calibración, IoU) y segunda revisión con kappa |
| **4. Contraste SNGR** | ¿Encuentra los eventos reales? | Fusión de *Modelo vs SNGR* + paso 4 de Validación: mapa de eventos y polígonos, exhaustividad por evento, línea base al azar (Fisher), cruce 1:1 |
| **5. Datos y método** | ¿Con qué datos y supuestos? | *Cobertura de datos* (diagnóstico y auditoría de escenas en un desplegable) + *Metodología* + fuentes (IIGE, CONALI, SNGR) |

**Modo avanzado (oculto por defecto).** Un interruptor "Herramientas avanzadas" en la barra
lateral, o `[app] modo_avanzado = true` en `config.toml`, muestra:
- *Eventos conocidos* (ventanas pre/post), necesaria para el análisis por evento (E16, T27);
- *Radar Sentinel-1*, necesaria para E18 (T31);
- *Generar muestra* (con confirmación explícita si ya hay etiquetas);
- exportación a Google Drive;
- los parámetros del método en la barra lateral.

**Barra lateral simplificada.** En modo normal: proyecto de Earth Engine, par de años y una
tarjeta de solo lectura con el método vigente (versión, umbral, filtros, 🔒). Los 25 controles
pasan al modo avanzado, con una advertencia: cambiarlos invalida la comparación con la muestra.

**Qué no se pierde.** No se borra código: las vistas avanzadas se ocultan, no se eliminan,
porque las fases 2 y 5 las usan. Todo sigue disponible por línea de comandos
(`deslizamientos sngr`, `muestra`, `exportar`, `auditoria`, `precalcular`).

**Tareas**
- [ ] Crear `views/summary.py` (Resumen) leyendo el registro de experimentos y el precálculo,
      sin consultas nuevas a Earth Engine.
- [ ] Fusionar `pairs.py` + `inventory.py` en `views/detection.py`.
- [ ] Fusionar `comparison.py` + `sngr_reference.py` en `views/sngr.py`.
- [ ] Unir `coverage.py` + `methodology.py` en `views/data_method.py`.
- [ ] Quitar el paso 1 y el paso 4 de `validation.py` (pasan a modo avanzado y a *Contraste SNGR*).
- [ ] Interruptor de modo avanzado y tarjeta del método en `sidebar.py`.
- [ ] Actualizar `GUIA_DE_USO.md` con las 5 pestañas.

**Pruebas**
- [ ] Arnés de Streamlit: modo normal con 5 pestañas y modo avanzado con 7, sin excepciones.
- [ ] Etiquetado rápido (D/N/I, deshacer, causa) sin cambios de comportamiento.
- [ ] El precálculo cubre todo lo que pide el modo normal: ningún archivo nuevo tras la carga
      inicial, y carga inicial ≤ 30 s.
- [ ] "Generar muestra" exige confirmación cuando la muestra tiene etiquetas.

**Criterio de éxito**: una persona que no conoce el proyecto entiende en 5 minutos qué hace la
app, qué tan bien funciona y dónde verificarlo, sin abrir pestañas avanzadas.

### Fase 1 · Filtros de contexto fuera de línea (2–3 días) — P1
Con los atributos de la fase 0, cada regla se evalúa en segundos sin Earth Engine.
- [ ] E01 `ndvi_pre_min` 0,40–0,65 (T13).
- [ ] E02 HAND mínimo 0–15 m (T15).
- [ ] E03 Agua JRC con margen (T16).
- [ ] E04 Cultivo Dynamic World (T17).
- [ ] E05 Pendiente P90 del entorno frente a la del píxel (T14).
- [ ] E06 Quemas: MODIS (`exclude_burned`), dNBR, dNBR + elevación (T7, T19, T21).
- [ ] E07 Caída mínima de NDVI y k (T10).
- [ ] E08 rdNDVI y ΔMSAVI frente a ΔNDVI (T5, T6).
- [ ] E09 Combinación de los mejores (rejilla pequeña).
- **Criterio**: precisión ponderada en calibración ≥ 0,30 conservando ≥ 75 % de los
  deslizamientos de calibración.

### Fase 2 · Cambios que requieren recalcular en Earth Engine (1 semana) — P1/P2
- [ ] E10 Compuesto de máximo verdor y percentiles (T1).
- [ ] E11 Persistencia como filtro (T25).
- [ ] E12 Unidad mínima 3–10 píxeles (T24).
- [ ] E13 Sensibilidad de Cloud Score+ y `min_obs` (T3).
- [ ] Implementar en el código la variante ganadora como **B2** (nueva variante, sin borrar B).
- [ ] Regenerar el precálculo; comparar el área de candidatos por par (B frente a B2).

### Fase 3 · Modelo aprendido (1 semana) — P1
- [ ] E14 Atributos de forma y posición de polígonos (T22, T23).
- [ ] E15 Random Forest o regresión logística con validación cruzada espacial (T29).
- [ ] Curva PR, precision@k, importancia de variables.
- [ ] Probabilidad por polígono en el inventario y en el mapa "Modelo vs SNGR".

### Fase 4 · Evaluación final limpia (3–4 días)
- [x] Congelar el método v2 (`git tag v2.0`).
- [x] Sortear la **muestra de confirmación** estratificada con B2: 40 A∩B + 20 solo A + 120
      "ninguna" = 180 puntos (`data/validacion/muestra_confirmacion_v2_2019_2020.csv`, semilla
      2026), excluyendo todo punto a menos de 100 m de la muestra v1 (§6.6).
- [ ] Etiquetarla en la pestaña Validación (selector "Muestra de confirmación v2").
- [ ] Segunda revisión (32 puntos) y kappa.
- [ ] Reporte final: v1 frente a v2 con IC pareados, exhaustividad SNGR con controles,
      desagregación por pendiente y causa.

### Fase 5 · Extensiones (opcional, según tiempo)
- [ ] E16 Análisis por evento: lluvias de diciembre de 2023 en Intag con ventanas pre/post y
      CHIRPS (T27, T28).
- [ ] E17 Series temporales CCDC para fechar candidatos (T26).
- [ ] E18 Sentinel-1 como variable en zonas nubladas (T31).
- [ ] Pestaña "Evolución 2019–2025" con inventario consolidado.
- [ ] Solicitar el inventario del IIGE (T35).

---

## 10. Plan de pruebas (testing)

### 10.1 Pruebas automáticas (pytest)
- **Unitarias** para cada técnica nueva de lógica pura: dNBR y rdNDVI (valores conocidos), reglas
  de filtro, métricas de forma (rectángulo, elipse alargada), estimador ponderado con estratos
  distintos del mapa, bootstrap pareado, precision@k.
- **Configuración**: validación de rangos de cada parámetro nuevo (como `test_config.py`).
- **Integración con Earth Engine** (marcadas `@pytest.mark.gee`): compuesto de máximo verdor sin
  píxeles enmascarados en zonas válidas; HAND y Dynamic World con valores en rango sobre 5 puntos
  conocidos.
- **No regresión**: un archivo `tests/data/linea_base_v1.json` con las métricas v1; una prueba
  falla si el código cambia las métricas de la línea base sin cambiar de versión.

### 10.2 Pruebas de los experimentos
- Cada experimento (E01–E18) produce una fila del registro, generada por script (sin copiar a mano).
- Revisión visual de 10 candidatos eliminados y 10 conservados por cada filtro nuevo en la pestaña
  "Modelo vs SNGR": ¿se eliminó lo que se esperaba?
- Comprobar que ningún parámetro se eligió mirando la partición de prueba (el registro indica la
  partición de cada corrida).

### 10.3 Pruebas de la app
- Arranque sin errores con el arnés de Streamlit: 5 pestañas en modo normal y 7 en modo avanzado
  (fase 0b); precálculo sin archivos nuevos tras la carga (la caché coincide).
- Etiquetado rápido: flujo D/N/I, deshacer y causa (prueba ya usada en v0.7).
- Candado del método (🔒/⚠️) al cambiar a la variante B2.

---

## 11. Riesgos y limitaciones

| Riesgo | Efecto | Mitigación |
|---|---|---|
| Pocos positivos (14) | IC muy amplios; sobreajuste | Muestra de confirmación; modelos simples; reportar IC |
| Fuga de información (§3) | Métricas optimistas | Muestra de confirmación nueva |
| Intérprete único | Referencia subjetiva | Segunda revisión y kappa |
| Fechas de imágenes de referencia | Cicatrices anteriores o posteriores al par | Registrar las fechas (ya en las notas); regla explícita de atribución temporal |
| Resolución 10 m / DEM 30 m | Se pierden deslizamientos pequeños; pendientes suavizadas | Pendiente del entorno (T14); declarar el tamaño mínimo |
| Nubosidad en Intag | Huecos y artefactos | Diagnóstico de cobertura; máximo verdor; radar |
| Revegetación rápida | Señal que dura 1–2 años | Pares consecutivos; persistencia moderada |
| SNGR sesgado a vías | Exhaustividad parcial | Reportarla como "sobre eventos registrados" |
| Cambios de datos externos | No reproducibilidad | Registrar colecciones y versiones en el JSON de cada corrida (ya se hace) |

---

## 12. Criterios de decisión final

| Resultado de la fase 4 (muestra de confirmación) | Conclusión y producto |
|---|---|
| Precisión B2 ≥ 0,40 y exhaustividad SNGR ≥ 50 % con ventaja significativa frente al anillo | Herramienta de **cribado y priorización** recomendable para la SNGR o el GAD |
| Precisión 0,25–0,40 | Herramienta de **priorización con revisión obligatoria**; reportar precision@k |
| Precisión < 0,25 | Conclusión: el cambio anual de NDVI a 10 m no basta en Cotacachi; se cuantifican las causas y se recomiendan radar, series temporales, análisis por evento e imágenes de mayor resolución |

En los tres casos el proyecto responde su pregunta de investigación: mide el desempeño, explica
las causas y compara variantes con un protocolo reproducible.

---

## 13. Referencias

Referencias de la revisión de literatura del proyecto (detalle y DOI en
`../Revision Literatura/Revision_Literatura_v2.md`): Alvioli et al. (2018); Aufaristama et al.
(2024); Barbera et al. (2025); Berti et al. (2026); Chrysafi et al. (2024); Deijns et al. (2020);
Fu et al. (2023); Gajardo et al. (2026); Graw et al. (2022); Lee et al. (2025); Lindsay et al.
(2022); Milledge et al. (2022); Notti et al. (2023); Notti et al. (2024); Putra et al. (2026);
Ramos-Bernal et al. (2018); Satriano et al. (2023); Scheip y Wegmann (2021); Valkaniotis et al.
(2022); Zeng et al. (2024).

Referencias adicionales de este documento:
- Handwerger, A. L., Huang, M.-H., Jones, S. Y., Amatya, P., Kerner, H. R., Kirschbaum, D. B.
  (2022). Generating landslide density heatmaps for rapid detection using open-access satellite
  radar data in Google Earth Engine. *Natural Hazards and Earth System Sciences*, 22, 753–773.
- Landis, J. R., Koch, G. G. (1977). The measurement of observer agreement for categorical data.
  *Biometrics*, 33(1), 159–174.
- Olofsson, P., Foody, G. M., Herold, M., Stehman, S. V., Woodcock, C. E., Wulder, M. A. (2014).
  Good practices for estimating area and assessing accuracy of land change. *Remote Sensing of
  Environment*, 148, 42–57.
- Stehman, S. V. (2014). Estimating area and map accuracy for stratified random sampling when the
  strata are different from the map classes. *International Journal of Remote Sensing*, 35(13),
  4923–4939.
- Key, C. H., Benson, N. C. (2006). Landscape assessment: ground measure of severity, the
  Composite Burn Index; and remote sensing of severity, the Normalized Burn Ratio. En *FIREMON:
  Fire Effects Monitoring and Inventory System*, USDA Forest Service, RMRS-GTR-164-CD.
- Datos: Copernicus (Sentinel-1/2, DEM GLO-30); Google y Planet (Cloud Score+); ESA WorldCover;
  Google Dynamic World; MERIT Hydro; JRC Global Surface Water; CHIRPS; NASA GPM IMERG; MODIS
  MCD64A1; Hansen GFC; IIGE (susceptibilidad 2013); CONALI (límites 2018); SNGR (base de eventos
  2010–2023); Esri World Imagery Wayback.
