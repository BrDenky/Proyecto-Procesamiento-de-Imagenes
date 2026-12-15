# Deslizamientos Cotacachi — avance de aplicación

Aplicación para **detectar, priorizar y validar candidatos a deslizamientos de tierra** en el
cantón Cotacachi (Imbabura, Ecuador) con Sentinel-2, Sentinel-1 y el Copernicus DEM sobre Google
Earth Engine. Implementa el diseño experimental propuesto en la revisión de literatura del
proyecto (`Literature Review (1).pdf`, sección 6; `Presentation (1).pptx`, diapositivas 13–15).

> **¿Primera vez?** Lea **[GUIA_DE_USO.md](GUIA_DE_USO.md)** (lenguaje sencillo para geólogos e intérpretes).
> Para iniciar la nueva aplicación web (FastAPI + React/MapLibre 3D): `deslizamientos-web` (o `DESLIZAMIENTOS_DEMO=1 deslizamientos-web` sin credenciales de GEE).
> Durante la transición previa al cierre de la campaña `zonas_b2_b2z`, la interfaz anterior en Streamlit sigue disponible con `streamlit run app.py` o `iniciar_app.bat`.

| Archivo | Qué es |
|---|---|
| `GUIA_DE_USO.md` | Guía práctica para geólogos: Explorar 3D, selección de área, validación ciega por teclado, Resultados y Datos |
| `src/deslizamientos/servicios/` | Capa de servicios compartida sin dependencia de Streamlit (caché en memoria + disco) |
| `src/deslizamientos/api/` | Backend FastAPI (52 endpoints REST + SSE, proxy de teselas GEE con caché en disco, modo demo) |
| `web/` | Frontend TypeScript + React 19 + MapLibre GL JS 5 (3D) + deck.gl 9 + Terra Draw + ECharts 5 |
| `deteccion_deslizamientos_cotacachi_v3.ipynb` | Avance histórico (v3): auditoría, variantes A/B, factores de confusión, diseño de la validación |
| `data/validacion/` | Muestras de validación (CSV para etiquetar, KML para Google Earth Pro, JSON de trazabilidad) |
| `resultados/` | Tablas, inventarios, auditorías, `openapi.json` y precálculo |

## Aplicación web 3D (FastAPI + React + MapLibre + deck.gl)

Se implementó la arquitectura web completa descrita en `plan_aplicacion_web.md` manteniendo congelado el método científico (`v2.1.0`, `config.toml`, `domain/`, `gee/`, `imagery/`, `store.py`) y reutilizando el 100 % del precálculo existente en `resultados/precalculo/`.

- **4 secciones de primer nivel:**
  1. **Explorar (`/explorar`)**: mapa 3D con terreno real (Copernicus DEM GLO-30 vía proxy Terrarium), 4 grupos de capas, línea de tiempo interactiva con indicadores de calidad por par, filtros instantáneos del lado del cliente (< 100 ms), selección de área (polígono, rectángulo, radio, parroquia, zona o GeoJSON/KML/ZIP), análisis local en el área seleccionada (≤ 150 km²), perfil topográfico, modo comparar antes/después, búsqueda global (`Ctrl+K`) en WGS84 y UTM 17N, inspector lateral y exportación directa a **GeoPackage (`.gpkg` multicapa para QGIS)**, GeoJSON, KML, CSV y Google Drive.
  2. **Validar (`/validar`)**: 4 campañas descubiertas automáticamente (`zonas_b2_b2z`, `muestra_confirmacion_v2_2019_2020`, `muestra_2019_2020`, `muestra_episodio_20240102`), ceguera garantizada en backend y frontend (sin exponer estrato, zona ni predicción), escritura atómica con bloqueo de archivo (`filelock`) y control optimista de versión (`409`), precarga anticipada de los 2 puntos siguientes, atajos de teclado (`D`/`N`/`I`, `1`–`9`, `←`/`→`, `Z` deshacer, `Espacio` pantalla completa, `G` Google Earth), segunda revisión ciega y kappa de Cohen.
  3. **Resultados (`/resultados`)**: resumen ejecutivo, métricas ponderadas (Olofsson + IC95 % bootstrap), calibración de umbrales, IoU contra polígonos de referencia, contraste SNGR (prueba exacta de Fisher), comparación B2 vs B2Z, serie temporal 2019–2025 y zonificación altitudinal.
  4. **Datos y método (`/datos`)**: cobertura Sentinel-2 y auditoría por escena, precipitación (CHIRPS / IMERG / ERA5-Land), zonificación (4 zonas), catálogo de 16 fuentes, metodología con ecuaciones congeladas y registro de eventos conocidos.
- **Modo investigador:** activable desde el candado 🔒 del método en la barra superior para probar escenarios en memoria (*«Escenario no oficial»*) sin alterar `config.toml` ni las muestras congeladas.
- **Proxy de teselas y precálculo de teselas:** ninguna URL o token de Earth Engine se envía al navegador; las teselas se sirven desde `/api/teselas/{id}/{z}/{x}/{y}.png` con caché en disco en `resultados/precalculo/teselas/` y recorte estricto al AOI + 0,05° (`204 No Content` fuera). Para precalcular el bloque inicial:

```bash
deslizamientos teselas precalcular --zoom 9-14
```

## Estado actual v2.0 (metodología revisada y evaluada)

Tras etiquetar la muestra `data/validacion/muestra_2019_2020.csv` (160 puntos, 14 deslizamientos confirmados, 24 inciertos) y ejecutar experimentos con control estricto de fuga de datos (Fases 0–3 en `resultados/experimentos/registro.csv`, sin ajustar parámetros con `prueba`):

- **Interfaz simplificada (Fase 0b):** modo normal en 5 pestañas (`Resumen`, `Detección`, `Validación`, `Contraste SNGR`, `Datos y método`), ficha metodológica de solo lectura con candado 🔒/⚠️ y herramientas avanzadas opcionales (`+ Eventos conocidos`, `Radar Sentinel-1`).
- **Variante contextual `B2` (`[variante_b2]` en `config.toml`):** compuesto `mediana`, Cloud Score+ ≥ 0,70 (`min_obs = 3`), pendiente P90 30 m > 17°, NDVI previo > 0,55, exclusión de agua JRC (margen 20 m), cultivos Dynamic World ≤ 0,30, quemas MODIS + `dNBR > 0,15` (≥ 2 600 m), unidad mínima de 8 píxeles y `ΔBSI ≥ 0,15`. En `config.toml` se conserva `variant_mode = "B"` como defecto reproducible de v1 (cambiando a `"B2"` o usando `--variante B2` en CLI se activa `B2`).
- **Desempeño medido en la partición independiente `prueba` (`56` etiquetados, `5` deslizamientos):**
  - Línea base `V1-B`: `4 TP`, `15 FP`, precisión ponderada **P = 0,2105**, F1 = **0,3364**.
  - Variante `B2` congelada (`FINAL-B2-prueba`): `4 TP`, `8 FP`, **P = 0,3333** (`IC95 % [0,081, 0,613]`), **F1 = 0,4690** (`+0,1327` vs v1), retención **4/4 (100 %)**. En los 136 puntos etiquetados (`todas`): `11 TP`, `14 FP`, **P = 0,4385** (McNemar vs `V1-B`: `p = 4,18 × 10⁻⁷`).
  - Serie 2019–2025, con áreas a 10 m (la escala de las máscaras validadas): frente a `B v1`, `B2` cambia el área candidata entre **−50,8 % y +10,8 %** y la reduce en 4 de 6 pares (`4,989 km²` frente a `8,888 km²` en 2019→2020, −43,9 %). Calculada a 30 m, la reducción parecía de 29,3 % a 78,7 %, porque a esa escala la unidad mínima cartografiable se cuenta en píxeles de 30 m ([`variantes_B_vs_B2_por_par.csv`](resultados/variantes_B_vs_B2_por_par.csv)). Razón de detección SNGR sobre el cantón de **×2,13 a ×3,10** (`p ≤ 0,068`).
- **Modelo probabilístico ML (`resultados/modelo_probabilidad.pkl`):** `HistGradientBoosting` sobre 24 variables (espectro, terreno, contexto, IIGE y métricas geométricas de forma en `domain/shapes.py`). Logró `AP = 0,4794` (`P@10 = 0,600`) en validación cruzada espacial sobre `calibracion`, pero su corte binario fijo (`0,546`) no generalizó en bloques no vistos (`0 TP, 0 FP` en `prueba`); por ello `B2` es el detector binario vigente y `prob_deslizamiento` se muestra como puntaje continuo experimental para ordenamiento en `Detección` y `Contraste SNGR`.
- **Reporte completo y trazabilidad:** ver [`resultados/experimentos/reporte_v1_vs_v2.md`](resultados/experimentos/reporte_v1_vs_v2.md), [`resultados/experimentos/resumen_fase3.md`](resultados/experimentos/resumen_fase3.md) y [`resultados/experimentos/registro.csv`](resultados/experimentos/registro.csv).

## Precipitación satelital (v2.1)

Incorpora lluvia diaria satelital para el cantón como **contexto temporal, contraste con eventos SNGR y disparo de análisis por episodio** (sin filtrar espacialmente candidatos de 10 m, debido a la resolución gruesa de 5,5–11 km; ver [`plan_precipitacion.md`](plan_precipitacion.md)).

### Productos y roles (`[precipitacion]` en `config.toml`, base `2001–2025`)

| Producto | Colección Earth Engine | Resolución | Rol y convención |
|---|---|---|---|
| **CHIRPS diario** | `UCSB-CHG/CHIRPS/DAILY` | 0,05° (~5,5 km) | **Principal**: acumulados 3/5/10 d, percentiles por píxel, episodios (`≥ P95`) y contexto anual (`~06:00–06:00 UTC`). |
| **GPM IMERG V07** | `NASA/GPM_L3/IMERG_V07` | 0,1° (~11 km) | **Control de robustez**: suma de pasos semihorarios al día local de Ecuador (`UTC−5`: `[D 05:00 UTC, D+1 05:00 UTC)`). Posterior a `2025-09-30` marcado como provisional y excluido de la base climatológica. |
| **ERA5-Land diario** | `ECMWF/ERA5_LAND/DAILY_AGGR` | 0,1° (~11 km) | **Solo percentiles y anomalías** (`total_precipitation_sum × 1000`); excluido en totales absolutos por sesgo húmedo en los Andes (~3 600–4 300 mm/año vs ~1 500–2 200 mm/año). |

### Comandos CLI y salidas

```bash
deslizamientos lluvia descargar --desde 2001 --hasta 2026
deslizamientos lluvia resumen
deslizamientos lluvia episodios --desde 2017
deslizamientos lluvia eventos
deslizamientos lluvia muestra --muestra data/validacion/muestra_2019_2020.csv --desde 2019 --hasta 2020
```

- `deslizamientos precalcular` ahora incluye la descarga y climatología de lluvia (`--sin-lluvia` la omite); los años cerrados se guardan en `resultados/precalculo/lluvia_grilla/` y el año en curso no se cachea en disco.
- Todas las salidas tabulares quedan en [`resultados/lluvia/`](resultados/lluvia/LEEME.md) acompañadas de un archivo `.json` de trazabilidad (`version_paquete: 2.1.0`).

### Resultados verificados y decisiones

- **Climatología base `2001–2025` (CHIRPS):** media anual cantonal de **1 680,4 mm**, régimen bimodal con máximos en marzo–abril (**256,3** y **244,3 mm**) y mínimos en julio–agosto (**48,0** y **43,6 mm**).
- **Acuerdo entre productos (5 días, `9 435` días comunes `2001–2026`):** `r = 0,7351` (Pearson), `ρ = 0,7643` (Spearman), cociente IMERG/CHIRPS `1,039`, fracción de episodios coincidentes `0,435`.
- **Contraste sobre 93 eventos SNGR (`2011–2023`):** en ventana de 5 días con `--tolerancia 0`, mediana **46,61 mm**, **64,8 % > P80** y **AUC = 0,8023** (`0,7247` frente a controles de diciembre–mayo); con tolerancia por defecto (`±1 día`), mediana **49,4 mm** y **69,2 % > P80**.
- **Catálogo de episodios (`2017–2026`):** **102** episodios CHIRPS (`≥ P95`, 19 con eventos SNGR), incluyendo `EP-20240102-chirps` (`2023-12-19` a `2024-01-09`, pico `310,64 mm` / `P99,41`, 11 eventos SNGR).
- **Experimento ML P8 (`resultados/experimentos/fase4_lluvia.py`, [`resumen_fase4.md`](resultados/experimentos/resumen_fase4.md)):** en validación cruzada espacial sobre `calibracion` (53 candidatos), la referencia sin lluvia (`F4-LLUVIA-a-cal`) obtuvo `AP = 0,4794` (`P@10 = 0,600`); tanto el paquete completo de lluvia (`F4-LLUVIA-b-cal`: `AP = 0,4810`, `P@10 = 0,500`, con `rain5_max_pair` redundante `ρ = -0,86` respecto a elevación) como `rain5_pct_max_pair` solo (`F4-LLUVIA-c-cal`: `AP = 0,4763`, `P@10 = 0,500`) quedaron **`descartado`** según la regla prefijada. `modelo_probabilidad.pkl` y `prueba` no se modificaron.
- **Análisis exploratorio por episodio P7 (`resultados/lluvia/analizar_episodios.py`, [`analisis_episodios.md`](resultados/lluvia/analisis_episodios.md)):** evaluó 5 episodios (`EP-20240102-chirps`, `EP-20211211-chirps`, `EP-20230426-chirps` y 2 controles) con ventanas ±60/±90 d frente al par anual y sorteó una muestra independiente de 30 puntos (`data/validacion/muestra_episodio_20240102.csv`), lista para fotointerpretación ciega.

### Limitaciones y referencias

- La escala de grilla (~5,5–11 km) promedia microcuencas y no discrimina cicatrices individuales; los productos satelitales tienden a subestimar tormentas convectivas locales y gradientes orográficos de Intag; IMERG reciente (`> 2025-09-30`) es provisional; y aún no hay series locales de estaciones INAMHI en el repositorio para calibración en tierra.
- **Referencias:** Funk et al. (2015) para CHIRPS; Huffman et al. (NASA) para IMERG V07; Muñoz Sabater et al. (2021) para ERA5-Land; Notti et al. (2023) para el análisis por eventos de lluvia.

### Avance anterior v0.3 (11 de noviembre de 2026)

**Pregunta del proyecto (revisión, sección 6.1):** ¿qué desempeño tienen los métodos de detección
por cambio espectral al identificar y delimitar deslizamientos en Cotacachi bajo nubosidad y
cambios de cobertura?

Implementado en este avance:

- **Auditoría de disponibilidad de imágenes** por año (ids, fechas, nubosidad, área limpia).
- **Variante A** (cambio espectral) y **variante B** (A + pendiente, vegetación previa y
  cobertura), con la misma unidad cartográfica, comparadas en toda la serie.
- **Factor de escala 0,0001** de Sentinel-2 e índices **NDVI, NDMI, MSAVI y BSI**.
- **Factores de confusión**: quemas (MODIS MCD64A1) y pérdida de bosque (Hansen GFC v1.13) en
  cada candidato y punto de validación; exclusión opcional de quemas en B.
- **Validación**: muestra estratificada (A∩B, solo A, ninguna), partición espacial calibración /
  prueba, etiquetado ciego en la app o en Google Earth Pro, métricas P, R, F1, MCC, exactitud,
  omisión, comisión e IoU con **estimadores ponderados por área** (Olofsson et al., 2014) e
  **intervalos de confianza** bootstrap; calibración de umbral por índice.
- **Trazabilidad**: JSON con parámetros, conjuntos de datos y versiones junto a cada producto.

Resultados ya medidos: los filtros de B eliminan entre el **54 % y el 73 %** del área de A en
todos los pares (2019→2020: 3,14 → 1,44 km²), sobre todo cambios en terreno plano y cuerpos de
agua; el 12 % del área candidata de 2019→2020 coincide con quemas MODIS. Muestra de validación de **160 puntos** generada
(60 / 40 / 60 por estrato; 84 de calibración y 76 de prueba), **pendiente de etiquetar**: hasta
entonces los resultados son mapas de candidatos y evaluación de factibilidad, no un desempeño
validado.

Verificado con Earth Engine real y pruebas automatizadas (unitarias + integración).

## Precálculo y mapas acotados (v0.7)

```bash
deslizamientos precalcular
```

Guarda en `resultados/precalculo/` (fuera de git) todo lo que la app pide a Earth Engine:
límite del cantón, cobertura y auditoría por año, estadísticas y áreas por estrato de cada par,
polígonos A y B, eventos SNGR y controles al azar, y las fechas Wayback de los puntos de la
muestra. Cada archivo se identifica con una huella SHA-256 de los parámetros que lo generan
(`src/deslizamientos/store.py`): si cambia un parámetro, se recalcula solo lo afectado, y lo
que la app calcula en vivo también se guarda. `DESLIZ_SIN_PRECALCULO=1` desactiva la caché.
Las capas de teselas de Earth Engine siguen siendo en vivo (sus URL caducan).

Los mapas generales quedan acotados al cantón: no se puede salir de su entorno (≈5 km) ni
alejarse más allá del zoom 10, las capas base solo descargan teselas de esa zona y lo de fuera
del límite se oscurece.

## Umbral adaptativo por pendiente (v0.6)

**Problema observado** (revisión en Google Earth y diagnóstico del par 2022→2023): el modelo
detectaba cambios en terreno plano pero casi nada en laderas. Las laderas tienen tantos datos
válidos como lo plano (~80 %), pero el ruido de ΔNDVI de la vegetación estable es ~40 % menor
(σ 0,046 frente a 0,076) y las caídas extremas también (percentil 1: −0,15 frente a −0,30). Un
umbral fijo de −0,25 equivalía a ~3,3σ en terreno plano y a más de 5σ en ladera.

**Solución**: umbral por clase de pendiente (0–5–15–25–35–45–90°) igual a
`min(−0,15, −5,5·σ)`, con σ = IQR/1,349 del ΔNDVI de píxeles con NDVI previo > 0,6, medido en
cada par (`gee/detection.py: adaptive_threshold`). El modo fijo sigue disponible
(`threshold_mode = "fijo"`).

| Par | Umbral | Área A | % en laderas ≥ 15° | Plano < 5° | Eventos SNGR (A) | ×azar anillo (A) | Eventos SNGR (B) |
|---|---|---|---|---|---|---|---|
| 2021→2022 | fijo −0,25 | 6,0 km² | 38 % | 1,84 km² | 64 % | 1,62 (p 0,022) | 36 % |
| 2021→2022 | adaptativo | 4,8 km² | 56 % | 0,46 km² | 68 % | 1,64 (p 0,014) | 50 % |
| 2022→2023 | fijo −0,25 | 6,1 km² | 44 % | 1,55 km² | 54 % | 1,37 (p 0,053) | 33 % |
| 2022→2023 | adaptativo | 7,6 km² | 64 % | 0,65 km² | 67 % | 1,34 (p 0,028) | 46 % |

Se probaron k = 3,3 (piso −0,10), 4,5 y 5,5 (piso −0,15). Con k bajos el área crece 2–6 veces y
los controles al azar también "aciertan", sin ganar discriminación. **Advertencia**: k se eligió
mirando los eventos SNGR, así que la exhaustividad SNGR ya no es una prueba independiente de este
parámetro; la prueba independiente es la fotointerpretación de la muestra (partición de prueba).

## Protocolo de validación (v0.5)

| Pregunta | Referencia | Par | Dónde |
|---|---|---|---|
| ¿Cuánto de lo marcado es deslizamiento? (precisión) | Fotointerpretación ciega de 160 puntos, con 20 % revisado por un 2º intérprete (kappa de Cohen) | 2019→2020 | Validación → pasos 2 y 3 |
| ¿Cuántos eventos reales encuentra? (exhaustividad) | Registro de eventos SNGR, comparado con la línea base al azar | 2019→2023 | Validación → paso 4 |

- **Método congelado**: Cloud Score+ (cs_cdf ≥ 0,60) sin SCL, umbral de ΔNDVI adaptativo por pendiente (k = 5,5, piso −0,15), pendiente > 15°,
  NDVI previo > 0,40, unidad mínima de 5 píxeles. Los parámetros quedan en el JSON de la muestra;
  la app (🔒/⚠️) y `deslizamientos validar` avisan si cambian después del sorteo.
- **Por qué 2019→2020 para fotointerpretar**: en 30 puntos al azar, Esri Wayback tiene imagen
  de alta resolución antes y después (≤ 2 años) en 14 puntos para 2019→2020 y solo en 5 para
  2022→2023.
- **Imágenes de referencia**: Esri World Imagery Wayback (fecha real de captura por punto,
  registrada en las notas) y Google Earth Pro. Planet NICFI se descartó: el programa gratuito
  terminó el 23-01-2025.
- **Segunda revisión**: `double_review_ids` elige el 20 % de cada estrato (semilla fija);
  exportación sin estrato ni datos del modelo; `muestra_AAAA_AAAA_revision2.csv` con sus
  etiquetas.

## Fuente de verdad: registro de eventos de la SNGR (v0.4)

`Base_Eventos_2010_2023.csv` (Secretaría de Gestión de Riesgos) se filtra al cantón y se guarda
en `data/sngr/sngr_cotacachi_2010_2023.csv` (509 registros; 93 movimientos en masa:
deslizamiento, aluvión, hundimiento). Los de 2017 en adelante se cargan en
`data/eventos_conocidos.csv` (80 eventos).

```bash
deslizamientos sngr-extraer --base ruta/Base_Eventos_2010_2023.csv
```

La base nacional (46 MB) no se guarda en el proyecto: solo hace falta para regenerar el extracto
(por ejemplo, si llega una versión más reciente). Si solo se tiene el `.xlsx`, expórtelo a CSV
UTF-8 antes de ejecutar el comando.

```bash
deslizamientos sngr --desde 2019 --hasta 2020
```

El segundo comando produce `resultados/sngr_vs_muestra_*.csv` (cruce 1:1: evento SNGR e
incendio forestal más cercanos a cada punto de la muestra) y
`resultados/sngr_eventos_detectados_*.csv` (si A y B marcan candidatos a ≤ 200 m de cada evento).
En la app: pestaña **Validación → 4 · Referencia SNGR**. Resumen en
`resultados/sngr_resumen_pares.csv`.

**Línea base al azar** (`resultados/sngr_linea_base_*.csv`): la tasa de detección en los eventos
se compara con la de círculos de control del mismo radio, al azar en el cantón (1000) y en un
anillo de 1–3 km alrededor de cada evento (20 por evento, mismo entorno de laderas y vías), con
el test exacto de Fisher unilateral. Opciones: `--n-azar`, `--n-anillo`, `--semilla`.

La SNGR registra eventos con afectación (casi todos son deslizamientos de 20–100 m sobre vías):
mide **exhaustividad sobre eventos registrados**, pero la ausencia de registro no prueba que no
hubo deslizamiento, por lo que no reemplaza a la fotointerpretación para medir la precisión.

### Avance anterior (v0.2, 4 de noviembre de 2026)

- 2018 excluido por cobertura, 2021 en precaución; candidatos (B) de 1,0–2,6 km² por par frente a
  2,8–11,2 km² de la v1; inventario 2019→2020 de ~950 polígonos.

## Qué implementa (respecto a los próximos pasos del notebook)

| Paso a futuro del notebook | Implementación |
|---|---|
| Correr la Fase 2.5 y anotar los años con baja cobertura | Pestaña **Cobertura de datos**: escenas, % del AOI con ≥1 y ≥N observaciones limpias, mediana de observaciones por píxel y clasificación automática *confiable / precaución / excluido*. Los años excluidos se saltan en la serie (p. ej. 2018) y se pueden forzar manualmente. |
| Recorrer los pares en el mapa de validación | Pestaña **Detección por pares**: selector de par, capas RGB/ΔNDVI/pendiente/sombreado/sin evidencia, **año de primera detección** y **recurrencia**; clic en el mapa → **serie temporal de NDVI** de cada observación en ese punto. |
| Ajustar `NDVI_DROP_THRESH` y `STEEP_SLOPE_DEG` | Barra lateral con todos los umbrales (se aplican con un botón para no recalcular a cada cambio). |
| Usar fechas de eventos conocidos | Pestaña **Eventos conocidos**: carga CSV o ingreso manual; ventanas pre/post en un radio, con Sentinel-2 y Sentinel-1, y sugerencia del par anual que encierra al evento. |
| Considerar Sentinel-1 donde hay huecos | Pestaña **Radar Sentinel-1**: ΔVH entre periodos de una misma órbita, resaltando los huecos ópticos del par seleccionado. |
| Revisar persistencia caso por caso (nota de la Fase 3) | Verificación **automática** de persistencia con el año siguiente, integrada en el puntaje de confianza. |
| Exportar resultados (Fase 5) | Pestaña **Inventario y exportación**: polígonos con atributos (área, confianza, ΔNDVI, ΔBSI, pendiente, elevación, centroide), descarga directa GeoJSON/CSV y exportación a Drive (SHP/GeoJSON/KML/CSV y GeoTIFF). |

### Mejoras metodológicas

- **Puntaje de confianza 1–3**: criterio base (ΔNDVI + pendiente + vegetación previa) +1 por
  aumento de suelo desnudo (ΔBSI) +1 por persistencia (el NDVI no se recupera al año siguiente).
- **Vegetación previa** (NDVI previo mínimo): evita falsos positivos en roca, páramo o suelo
  ya desnudo.
- **Máscara de coberturas** (ESA WorldCover 2021): excluye agua, nieve y zonas urbanas; los
  cultivos son opcionales.
- **Unidad mínima cartografiable** (píxeles conectados) contra ruido de píxeles aislados.
- **Calidad basada en observaciones por píxel** y no solo en número de escenas.
- Máscara de **sombras de nube y cirros** (SCL) además de s2cloudless.
- Corrección: la fecha final de `filterDate` es exclusiva; el notebook usaba `AAAA-12-31` y
  perdía el 31 de diciembre.

## Estructura

```
config.toml                  parámetros por defecto
app.py                       lanzador de Streamlit
src/deslizamientos/
  config.py                  configuración validada e inmutable
  domain/                    lógica pura, sin Earth Engine (100 % testeable offline)
    quality.py               clasificación de años y selección de pares
    events.py                eventos conocidos, ventanas pre/post, CSV
    results.py               niveles de confianza, conversión de resultados
    geometry.py              utilidades GeoJSON
    validation.py            métricas, ponderación por área, bootstrap, partición espacial
    runlog.py                registro de ejecución (trazabilidad)
  gee/                       construcción de objetos Earth Engine
    sentinel2.py  sentinel1.py  terrain.py  landcover.py
    detection.py             variantes A/B y puntaje de confianza
    confounders.py           quemas (MODIS) y pérdida de bosque (Hansen)
    audit.py                 auditoría de escenas Sentinel-2
    validation.py            estratos, muestra estratificada, IoU, miniaturas
    analysis.py              fachada que arma todo desde la configuración
    stats.py  export.py      únicas funciones que hacen peticiones (getInfo / tareas)
  servicios/                 lógica de aplicación sin Streamlit (caché en memoria + disco)
  api/                       servidor FastAPI (routers REST, SSE de trabajos, proxy teselas, demo)
  app/                       interfaz Streamlit (mantenida en transición; delega en servicios/)
  cli.py                     línea de comandos (incluye `teselas precalcular`)
web/                         aplicación frontend TypeScript + React 19 + MapLibre 3D + deck.gl
tests/                       pytest (unitarias, API/contrato FastAPI e integración opcional GEE)
data/aoi/                    límite oficial CONALI del cantón (Cotacachi.shp + .shx .dbf .prj)
data/eventos_conocidos.csv   plantilla de eventos
data/validacion/             muestras de validación (CSV, KML, JSON)
```

## Instalación

Requiere Python ≥ 3.11 y una cuenta de Earth Engine con un proyecto de Google Cloud.

```bash
python -m venv .venv
```

```bash
.venv\Scripts\activate
```

```bash
pip install -e ".[shapefile,dev,notebook]"
```

```bash
earthengine authenticate
```

**AOI**: `data/aoi/Cotacachi.shp` es el límite **oficial** del cantón: capa *Organización
Territorial Cantonal* del CONALI (códigos DPA del INEC: cantón 1003, 2019), 1864,9 km². Cita:
*CONALI, Límites territoriales de la organización territorial del Estado interprovinciales e
intercantonales, aprobado el 15 de mayo de 2018.* Al leerlo, el borde se simplifica a 5 m (medio
píxel; el área no cambia) para no enviar 40 000 vértices en cada petición a Earth Engine. Si el
archivo falta, la app usa FAO GAUL 2025 (IoU 0,987 con el oficial; bordes desplazados una mediana
de 50 m y hasta 0,7 km).

**Proyecto de Earth Engine**: se toma de `config.toml`, de la variable `EE_PROJECT` o de la
barra lateral. La cuenta autenticada debe tener el rol *Service Usage Consumer* en el proyecto.

## Uso

### Aplicación web (recomendada)

Producción local (FastAPI sirve el frontend compilado en `web/dist` + `/api/docs`):

```bash
deslizamientos-web
```

Modo demostración sin credenciales de Google Earth Engine (usa fixtures locales y copia aislada de las muestras de validación):

```bash
# PowerShell
$env:DESLIZAMIENTOS_DEMO="1"; deslizamientos-web
```

Desarrollo simultáneo (API en `:8000` + Vite HMR en `:5173`, también configurado en `.claude/launch.json`):

```bash
uvicorn deslizamientos.api.main:create_app --factory --reload --port 8000
cd web && npm run dev
```

Compilación y pruebas del frontend (`web/`):

```bash
cd web
npm run typecheck
npm run lint
npm run test:cov
npm run build
npx playwright test
```

### Interfaz anterior (transición)

```bash
streamlit run app.py
```

### Línea de comandos (corridas reproducibles)

```bash
deslizamientos teselas precalcular --zoom 9-14
```

```bash
deslizamientos cobertura
```

```bash
deslizamientos pares --salida resultados/resumen_pares.csv
```

```bash
deslizamientos exportar --desde 2020 --hasta 2021 --formato SHP
```

```bash
deslizamientos auditoria --anio 2020
```

```bash
deslizamientos muestra --desde 2019 --hasta 2020
```

Generación de muestra de confirmación independiente con `B2` y enriquecimiento de atributos (Fase 4):

```bash
deslizamientos muestra --desde 2019 --hasta 2020 --variante B2 --prefijo muestra_confirmacion_v2 --n-ninguna 160
```

```bash
deslizamientos enriquecer --muestra data/validacion/muestra_2019_2020.csv --desde 2019 --hasta 2020
```

```bash
deslizamientos validar --muestra data/validacion/muestra_2019_2020.csv
```

Pruebas:

```bash
pytest
```

Las pruebas de integración con Earth Engine se ejecutan solo si `EE_PROJECT` está definido.

## Eventos conocidos

`data/eventos_conocidos.csv` (UTF-8):

```
nombre,fecha,lat,lon,radio_km,fuente
Deslizamiento en vía X,2023-03-15,0.30120,-78.50210,2,https://enlace-al-reporte
```

Registre solo eventos con fuente verificable (SNGR/SGR, prensa, campo); el archivo se carga al
abrir la pestaña y también se pueden agregar eventos desde la app y descargarlos.

## Limitaciones

Ver la pestaña **Metodología**. En resumen: resolución de 10 m (cicatrices < ~500 m² no se
detectan), composites anuales que no fechan el evento, DEM de 30 m, confusión posible con
tala/incendios/vías (en especial quemas en páramo sobre ~3 000 m), Sentinel-1 sin corrección
del relieve y WorldCover fijo en 2021. En el mapa por pares los candidatos solo se ven al
acercarse (escala ≤ 1 km); la vista general está en el inventario. Todo candidato requiere
verificación con imagen de alta resolución, campo o inventarios oficiales.
