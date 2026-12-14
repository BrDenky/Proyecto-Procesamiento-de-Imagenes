# Plan de implementación: fuentes nuevas de Earth Engine y NASA CMR — Cotacachi

**Versión:** 1.0 · **Fecha:** 9 de diciembre de 2026 · **Base:** app v2.1.0 (precipitación,
`plan_precipitacion.md`; zonificación en curso, `plan_zonificacion.md`) · **Origen:** revisión de
los catálogos de opengeos ([Earth-Engine-Catalog](https://github.com/opengeos/Earth-Engine-Catalog)
y [NASA-CMR-STAC](https://github.com/opengeos/NASA-CMR-STAC)) cruzados con el rectángulo del
cantón (lon −78,95 a −78,20; lat 0,15 a 0,55).

Este documento dice qué conjuntos nuevos se incorporan, **para qué rol** (filtro, variable del
modelo, contraste o contexto), cómo se implementa cada uno y con qué regla se decide si se queda.

> **Regla de independencia (obligatoria, igual que en P8 y Z).** Ningún conjunto nuevo se evalúa
> ni se ajusta con la partición `prueba` de `data/validacion/muestra_2019_2020.csv`. Los
> experimentos con etiquetas usan solo `calibracion` en validación cruzada espacial, con la regla
> de decisión fijada **antes** de ejecutarlos (§10). `modelo_probabilidad.pkl`, `MODEL_FEATURES`
> y la variante `B2` congelada **no se modifican** salvo que un experimento cumpla su regla y se
> registre en `resultados/experimentos/registro.csv`.

---

## Índice

0. [Resumen y alcance](#0-resumen-y-alcance)
1. [Inventario verificado de conjuntos](#1-inventario-verificado-de-conjuntos)
2. [Decisiones de diseño](#2-decisiones-de-diseño)
3. [Arquitectura y archivos](#3-arquitectura-y-archivos)
4. [Fase C0 — Configuración y acceso](#4-fase-c0--configuración-y-acceso)
5. [Fase C1 — Terreno: ALOS mTPI, Landforms, CHILI y DEM alternativos](#5-fase-c1--terreno-alos-mtpi-landforms-chili-y-dem-alternativos)
6. [Fase C2 — Cobertura: MapBiomas Ecuador y factores de pérdida de bosque WRI](#6-fase-c2--cobertura-mapbiomas-ecuador-y-factores-de-pérdida-de-bosque-wri)
7. [Fase C3 — Perturbación OPERA DIST (GEE anual + CMR alertas)](#7-fase-c3--perturbación-opera-dist-gee-anual--cmr-alertas)
8. [Fase C4 — Radar: OPERA RTC y coherencia Sentinel-1 2019–2020](#8-fase-c4--radar-opera-rtc-y-coherencia-sentinel-1-20192020)
9. [Fase C5 — Lluvia y humedad: CHIRPS v3, GSMaP y SMAP L4](#9-fase-c5--lluvia-y-humedad-chirps-v3-gsmap-y-smap-l4)
10. [Fase C6 — NASA LHASA: nowcast y susceptibilidad global](#10-fase-c6--nasa-lhasa-nowcast-y-susceptibilidad-global)
11. [Fase C7 — Exposición: Open Buildings](#11-fase-c7--exposición-open-buildings)
12. [Fase C8 — Experimento ML F5 (variables nuevas)](#12-fase-c8--experimento-ml-f5-variables-nuevas)
13. [Fase C9 — Interfaz y línea de comandos](#13-fase-c9--interfaz-y-línea-de-comandos)
14. [Plan de pruebas](#14-plan-de-pruebas)
15. [Trazabilidad y documentación](#15-trazabilidad-y-documentación)
16. [Cronograma y dependencias](#16-cronograma-y-dependencias)
17. [Riesgos y mitigaciones](#17-riesgos-y-mitigaciones)
18. [Criterios de aceptación](#18-criterios-de-aceptación)
19. [Descartados y lista de observación](#19-descartados-y-lista-de-observación)

---

## 0. Resumen y alcance

| Fase | Fuente | Conjunto | Rol en el proyecto | Afecta `B2`/modelo |
|---|---|---|---|---|
| C1 | GEE | ALOS mTPI, Landforms, CHILI; AW3D30, NASADEM | Variables de terreno; sensibilidad al DEM | Solo vía experimento F5 |
| C2 | GEE | MapBiomas Ecuador v1; WRI/GDM drivers 1 km | Filtro de cultivo alternativo (`B2-MB`); explicar falsos positivos | Variante experimental |
| C3 | GEE + CMR | OPERA DIST-ANN-HLS (GEE), DIST-ALERT-HLS (CMR) | Contraste independiente de candidatos 2023–2025 | No |
| C4 | GEE | OPERA RTC S1; Earth Big Data coherencia 2019–2020 | Radar con corrección de terreno; variable de coherencia | Solo vía F5 |
| C5 | GEE + CMR | CHIRPS v3, GSMaP v8, SMAP L4 | Actualizar lluvia; tercer control; humedad antecedente | No |
| C6 | CMR (GES DISC) | LHASA Nowcast v1.1/v2.0, Exposure Maps; CIESIN hazard | Contraste con eventos SNGR; susceptibilidad global vs IIGE | Solo vía F5 |
| C7 | GEE | Open Buildings v3 / Temporal v1 | Priorizar candidatos por exposición | No (solo orden) |

**Fuera de alcance:** cambiar la línea base `V1-B` o la variante `B2` congelada; etiquetar puntos
nuevos (si F5 adopta algo, la confirmación en `prueba` sigue el protocolo de la Fase 3).

---

## 1. Inventario verificado de conjuntos

Verificado el 9 de diciembre de 2026 contra `gee_catalog.tsv` (opengeos) y la API pública de CMR
(`granules.json` con `bounding_box=-78.95,0.15,-78.2,0.55`).

### 1.1 Earth Engine

| ID | Tipo | Cobertura temporal | Resolución | Nota |
|---|---|---|---|---|
| `CSP/ERGo/1_0/Global/ALOS_mTPI` | Image | estático (ALOS 2006–2011) | 270 m nominal (90 m DEM) | Multiescala; complementa `tpi` local |
| `CSP/ERGo/1_0/Global/ALOS_landforms` | Image | estático | 90 m | 15 clases (cresta, ladera alta, valle…) |
| `CSP/ERGo/1_0/Global/ALOS_CHILI` | Image | estático | 90 m | Insolación/humedad relativa de ladera |
| `JAXA/ALOS/AW3D30/V4_1` | ImageCollection | estático | 30 m | DSM alternativo (sensibilidad) |
| `NASA/NASADEM_HGT/001` | Image | 2000 | 30 m | DEM alternativo (sensibilidad) |
| `projects/mapbiomas-public/assets/ecuador/lulc/v1` | ImageCollection | 1985–2024 | 30 m | **Único conjunto específico de Ecuador** |
| `projects/landandcarbon/assets/wri_gdm_drivers_forest_loss_1km/v1_3_2001_2025` | Image | 2001–2025 | 1 km | Causa dominante de pérdida de bosque |
| `OPERA/DIST/L3_DIST-ANN-HLS/V1` | ImageCollection | **2023–2025** | 30 m | Solo pares 2022→2023 en adelante |
| `OPERA/RTC/L2_V1/S1` (+ `_STATIC`) | ImageCollection | 2016-04 → presente | 30 m | γ⁰ con corrección radiométrica de terreno |
| `Earth_Big_Data/GLOBAL_SEASONAL_S1/V2019/COHERENCE` | ImageCollection | **dic 2019 – nov 2020** | ~90 m | Coincide con el par de validación 2019→2020 |
| `UCSB-CHC/CHIRPS/V3/DAILY_RNL` | ImageCollection | 1981 → 2026-10 | 0,05° | Sucesor de `UCSB-CHG/CHIRPS/DAILY` |
| `JAXA/GPM_L3/GSMaP/v8/operational` | ImageCollection | 1998 → presente | 0,1°, horario | Tercer producto de control |
| `NASA/SMAP/SPL4SMGP/008` | ImageCollection | 2015-03 → presente | 9 km, 3 h | Humedad de zona radicular |
| `GOOGLE/Research/open-buildings/v3/polygons` | Table | 2023 | polígonos | Exposición |
| `GOOGLE/Research/open-buildings-temporal/v1` | ImageCollection | 2016–2023 | 4 m (anual) | Cambio de construcciones (falsos positivos por obra) |

**Ya en uso (no se repiten):** Copernicus DEM GLO-30, S1 GRD, S2 SR + Cloud Score+, Dynamic
World, ESA WorldCover v200, Hansen GFC v1.13, JRC GSW, MERIT Hydro, MODIS MCD64A1, CHIRPS v2,
IMERG V07, ERA5-Land.

### 1.2 NASA CMR

| `short_name` (versión) | Centro | Gránulos sobre el AOI | Rango encontrado | Acceso |
|---|---|---:|---|---|
| `Global_Landslide_Nowcast` (2.0.0) | GES DISC | 2 140 | 2015-04-03 → **2021-02-09** | Earthdata Login |
| `Global_Landslide_Nowcast` (1.1) | GES DISC | 7 506 | 2000-06-14 → 2020-12-31 | Earthdata Login |
| `Global_Landslide_Exposure_Maps` (1.0) | GES DISC | 8 | estático | Earthdata Login |
| `CIESIN_CHRR_NDH_LSLIDE_HD` (1.0) | SEDAC | 1 | estático (~2,5′) | Earthdata Login |
| `OPERA_L3_DIST-ALERT-HLS_V1` | LP DAAC | 915 | 2023-01-01 → 2026-12-08 | Earthdata Login |
| `OPERA_L3_DIST-ANN-HLS_V1` | LP DAAC | 6 | 2023 → 2025 | Earthdata Login (igual que GEE) |
| `OPERA_L2_RTC-S1_V1` | ASF | 7 381 | 2016-04 → 2026-12 | Earthdata Login (igual que GEE) |
| `HLSS30` (2.0) | LP DAAC | 1 358 | 2015-12 → 2026-12 | También en GEE |

> **Hallazgo clave:** LHASA Nowcast sobre el AOI **termina en febrero de 2021** en CMR. Solo sirve
> para los eventos SNGR 2015–2020 y para los pares 2018→2019, 2019→2020 y parte de 2020→2021.
> Con cortes así, cualquier comparación debe restringirse a esas fechas (§10).

---

## 2. Decisiones de diseño

1. **GEE primero, CMR solo para lo que no está en GEE.** LHASA, CIESIN y DIST-ALERT se descargan
   de CMR. RTC, HLS y DIST-ANN se leen de GEE aunque también estén en CMR.
2. **Ningún conjunto nuevo entra como filtro de `B2` congelada.** Los filtros candidatos
   (MapBiomas) generan una variante experimental `B2-MB`, comparada en `calibracion` con la regla
   de §6.4.
3. **Resolución gruesa = contexto, no filtro de píxel.** LHASA (1 km), WRI drivers (1 km), SMAP
   (9 km), GSMaP (11 km) y CIESIN (~4,6 km) solo se usan como atributo por candidato o por evento,
   nunca para recortar píxeles de 10 m (mismo criterio que CHIRPS en v2.1).
4. **Fuentes estáticas se cachean una sola vez** en `resultados/precalculo/fuentes/` (GeoTIFF
   recortado al AOI + `.json` de trazabilidad). No se vuelven a consultar en cada sesión.
5. **Earthdata Login lo crea y configura el usuario.** El código usa `earthaccess`, que lee
   `~/.netrc` o las variables `EARTHDATA_USERNAME`/`EARTHDATA_PASSWORD`. Las credenciales nunca se
   escriben en `config.toml` ni en el repositorio.

---

## 3. Arquitectura y archivos

```
src/deslizamientos/
├── gee/
│   ├── terrain.py          # + alos_mtpi(), alos_landforms(), alos_chili(), dem_alternativo()
│   ├── confounders.py      # + mapbiomas_ecuador(), wri_drivers(), open_buildings_*()
│   ├── opera.py            # NUEVO: dist_ann(), rtc_s1(), rtc_static()
│   ├── coherence.py        # NUEVO: ebd_coherence_2019()
│   └── precipitation.py    # + productos "chirps3", "gsmap"; humedad smap_l4()
├── nasa/                   # NUEVO paquete (sin Earth Engine)
│   ├── __init__.py
│   ├── cmr.py              # búsqueda y descarga con earthaccess, recorte al AOI
│   ├── lhasa.py            # lectura de nowcast diario y exposure maps
│   └── opera_alert.py      # DIST-ALERT: lectura de capas VEG-DIST-STATUS / VEG-ANOM-MAX
├── domain/
│   ├── external_hazard.py  # NUEVO: contraste LHASA vs SNGR, AUC, curvas
│   ├── disturbance.py      # NUEVO: acuerdo candidatos B2 vs OPERA DIST
│   └── ml.py               # + EXTRA_FEATURES_F5 (no toca MODEL_FEATURES)
├── fuentes_cli.py          # NUEVO: subcomando `deslizamientos fuentes …`
└── app/views/data_method.py, sngr.py, detection.py  # capas y tablas nuevas
resultados/
├── precalculo/fuentes/     # rasters recortados + .json
├── fuentes/                # tablas de contraste (CSV + JSON de trazabilidad)
└── experimentos/fase5_fuentes.py, resumen_fase5.md
tests/test_fuentes.py, tests/test_nasa_cmr.py
```

`pyproject.toml`: dependencia opcional `[nasa] = ["earthaccess>=0.12", "rioxarray", "h5netcdf"]`.
Sin el extra instalado, la app funciona y oculta las capas NASA.

---

## 4. Fase C0 — Configuración y acceso

### 4.1 `config.toml`: sección nueva

```toml
[fuentes]
# Conjuntos externos (plan_catalogos.md). No modifican B ni B2 congelada.
cache_dir = "resultados/precalculo/fuentes"
dem_alternativos = ["aw3d30", "nasadem"]       # sensibilidad de pendiente (C1)
mapbiomas_anio_max = 2024                       # último año disponible
mapbiomas_clases_cultivo = [18, 19, 21]         # agricultura, cultivo anual, mosaico (verificar leyenda Ecuador)
opera_dist_confianza_min = "alta"               # "baja" | "alta" en DIST-ANN
lhasa_version = "2.0.0"                         # "2.0.0" (2015–2021-02) o "1.1" (2000–2020)
smap_capa = "sm_rootzone"
open_buildings_confianza_min = 0.75
```

### 4.2 `config.py`

`@dataclass(frozen=True) class FuentesConfig` con los campos anteriores y validación (años dentro
del rango verificado en §1, `lhasa_version` en el conjunto permitido). `AppConfig.fuentes`
opcional con valores por defecto, de modo que los `config.toml` antiguos siguen cargando.

### 4.3 Acceso NASA

- `nasa/cmr.py::login()` llama a `earthaccess.login(strategy="environment")` y, si falla,
  `strategy="netrc"`. Si no hay credenciales, lanza `CredencialesNoDisponibles` con un mensaje
  que explica cómo crearlas en <https://urs.earthdata.nasa.gov>. No hay inicio de sesión
  interactivo dentro de la app.
- `GUIA_DE_USO.md`: apartado «Cuenta Earthdata (opcional)».

### 4.4 Pruebas C0

Carga de configuración sin sección `[fuentes]`; valores fuera de rango; `login()` sin
credenciales devuelve el error esperado (con `monkeypatch`, sin red).

---

## 5. Fase C1 — Terreno: ALOS mTPI, Landforms, CHILI y DEM alternativos

**Objetivo:** añadir descriptores de posición en la ladera que el `tpi` local (Copernicus 30 m)
no captura, y medir cuánto depende la pendiente del DEM elegido.

### 5.1 Implementación (`gee/terrain.py`)

```python
ALOS_MTPI = "CSP/ERGo/1_0/Global/ALOS_mTPI"
ALOS_LANDFORMS = "CSP/ERGo/1_0/Global/ALOS_landforms"
ALOS_CHILI = "CSP/ERGo/1_0/Global/ALOS_CHILI"
AW3D30 = "JAXA/ALOS/AW3D30/V4_1"
NASADEM = "NASA/NASADEM_HGT/001"

def alos_mtpi(aoi) -> ee.Image: ...        # banda "mtpi"
def alos_landforms(aoi) -> ee.Image: ...   # banda "landform" (entero 11–42)
def alos_chili(aoi) -> ee.Image: ...       # banda "chili" (0–255)
def dem_alternativo(aoi, nombre) -> ee.Image:  # "aw3d30" (mosaic de banda DSM) | "nasadem"
```

Todas se reproyectan a `WORKING_CRS` con `resample("bilinear")` (continuas) o vecino más cercano
(`landform`).

### 5.2 Análisis de sensibilidad del DEM

`resultados/fuentes/sensibilidad_dem.csv`: para cada DEM, fracción del cantón con pendiente
P90 30 m > 17° y diferencia en número de candidatos B2 del par 2019→2020. Es solo descriptivo:
**no cambia el DEM de `B2`**. Si la diferencia supera el 10 % de candidatos, se reporta como
limitación en `README.md`.

### 5.3 Atributos por candidato

`gee/stats.py` añade `mtpi`, `landform`, `chili` al muestreo de candidatos y puntos de la muestra
(misma función que ya extrae `tpi` y `curvature`). Se guardan en
`resultados/fuentes/terreno_muestra_2019_2020.csv`.

---

## 6. Fase C2 — Cobertura: MapBiomas Ecuador y factores de pérdida de bosque WRI

### 6.1 MapBiomas Ecuador (`gee/confounders.py`)

```python
MAPBIOMAS_EC = "projects/mapbiomas-public/assets/ecuador/lulc/v1"
def mapbiomas_ecuador(anio: int) -> ee.Image:  # banda "classification_{anio}" → "mb_class"
def mapbiomas_cultivo(anio: int, clases) -> ee.Image:  # máscara 0/1
```

- **Verificar primero** la estructura del asset (imagen multibanda por año o colección) y la
  leyenda de la colección Ecuador antes de fijar `mapbiomas_clases_cultivo`. El script de
  verificación se guarda en `resultados/fuentes/verificar_mapbiomas.py`.
- Para el par `t→t+1` se usa el año `t` (cobertura previa). Para pares con `t > 2024` se usa 2024
  y se marca `mb_anio_sustituto = true`.

### 6.2 Variante experimental `B2-MB`

Igual que `B2`, pero sustituye `dw_crops_max ≤ 0,30` por «no es cultivo en MapBiomas año `t`».
Se ejecuta solo en `calibracion` y en la serie 2019–2025 para el contraste SNGR.

### 6.3 WRI/Google DeepMind drivers of forest loss

`wri_drivers(aoi) -> ee.Image` (banda `driver`, 1 km). Se añade como atributo `wri_driver` a cada
candidato y punto. Uso:

- **Diagnóstico de falsos positivos:** tabla cruzada `causa del FP` (columna de `registro.csv`)
  × `wri_driver` en `calibracion`.
- La clase «otras perturbaciones naturales» se compara con los deslizamientos confirmados (se
  espera asociación positiva; si no la hay, se documenta).

### 6.4 Regla de decisión `B2-MB` (fijada antes de ejecutar)

Adoptar `B2-MB` como variante recomendada solo si, en `calibracion`, se cumplen **las tres**
condiciones: (a) mantiene todos los TP de `B2`, (b) reduce FP en ≥ 2, y (c) en la serie SNGR la
razón de detección no baja en más de 10 %. En caso contrario queda como `descartado` en
`registro.csv`. `prueba` solo se usa si se adopta, una única vez, con el protocolo de la Fase 3.

---

## 7. Fase C3 — Perturbación OPERA DIST (GEE anual + CMR alertas)

**Objetivo:** tener una referencia **independiente** (producida por NASA/JPL con HLS, sin
nuestros parámetros) para los años que no tienen muestra etiquetada.

### 7.1 DIST-ANN desde GEE (`gee/opera.py`)

```python
OPERA_DIST_ANN = "OPERA/DIST/L3_DIST-ANN-HLS/V1"
def dist_ann(aoi, anio: int, confianza: str) -> ee.Image:  # "dist" 0/1 + "dist_date"
```

Disponibilidad verificada: 2023, 2024 y 2025. Se usa en los pares 2022→2023, 2023→2024 y
2024→2025.

### 7.2 DIST-ALERT desde CMR (`nasa/opera_alert.py`)

915 gránulos sobre el AOI (2023-01 → 2026-12). Permite fechar la perturbación con precisión de
días. Se descarga solo la capa `VEG-DIST-STATUS` y `VEG-DIST-DATE` de los tiles MGRS que cortan el
cantón (`T17NQA` y vecinos), y se recorta al AOI.

### 7.3 Métricas (`domain/disturbance.py`)

Por par: fracción del área candidata `B2` que coincide con DIST (±1 píxel), fracción de DIST en
pendientes > 17° que `B2` no detecta y, para cada candidato, `dist_dias_desde_evento`. Salida:
`resultados/fuentes/opera_dist_vs_b2.csv`.

**Interpretación prevista:** DIST marca toda pérdida de vegetación (incluye cosechas y quemas),
así que el acuerdo esperado es parcial. Lo útil es (1) candidatos `B2` sin señal DIST (posibles
artefactos) y (2) parches DIST en ladera empinada sin candidato `B2` (posibles omisiones), que se
listan para revisión visual. **No se usan como etiquetas.**

### 7.4 Contraste SNGR

Los eventos SNGR solo llegan a 2023. Para los eventos de 2023 se calcula si DIST-ALERT registra
perturbación a ≤ 300 m y ≤ 60 días. Es un conteo descriptivo (n pequeño).

---

## 8. Fase C4 — Radar: OPERA RTC y coherencia Sentinel-1 2019–2020

### 8.1 OPERA RTC (`gee/opera.py`)

```python
OPERA_RTC = "OPERA/RTC/L2_V1/S1"
OPERA_RTC_STATIC = "OPERA/RTC/L2_V1/S1_STATIC"
def rtc_s1(aoi, inicio, fin, orbita) -> ee.ImageCollection:  # VV, VH en γ⁰ (dB)
def rtc_mascara_layover(aoi) -> ee.Image:  # desde S1_STATIC
```

Uso en la pestaña avanzada «Radar Sentinel-1»: selector `GRD (actual) | OPERA RTC`. La ventaja
esperada es en laderas orientadas al sensor, donde el GRD sin corrección de terreno distorsiona
la retrodispersión. La máscara de *layover/shadow* elimina píxeles no interpretables.

Comparación descriptiva en `resultados/fuentes/rtc_vs_grd.csv`: |ΔVH| en los 14 deslizamientos
confirmados de `calibracion`+`prueba` **solo como estadística descriptiva** (no se ajusta
`change_db` con ellos).

### 8.2 Coherencia Earth Big Data (`gee/coherence.py`)

Coherencia estacional de 12 días (dic 2019 – nov 2020): una caída de coherencia entre estaciones
puede indicar cambio de superficie. Atributo `coh12_min_2020` por candidato **solo para el par
2019→2020**. Entra en el experimento F5 como variable opcional; no se puede generalizar a otros
pares (el producto cubre un solo año).

---

## 9. Fase C5 — Lluvia y humedad: CHIRPS v3, GSMaP y SMAP L4

Extiende `gee/precipitation.py::PRODUCTS` sin cambiar el producto principal por defecto.

| Clave | Colección | Rol |
|---|---|---|
| `chirps3` | `UCSB-CHC/CHIRPS/V3/DAILY_RNL` | Candidato a sustituir CHIRPS v2. Solo se cambia si la regla de §9.1 se cumple |
| `gsmap` | `JAXA/GPM_L3/GSMaP/v8/operational` (`hourlyPrecipRate`, suma al día local UTC−5) | Tercer control de robustez |

### 9.1 Regla para cambiar a CHIRPS v3

Recalcular el contraste de 93 eventos SNGR (ventana 5 d, tolerancia 0). Cambiar
`producto_principal = "chirps3"` solo si AUC v3 ≥ AUC v2 (0,8023) − 0,01 y la correlación diaria
v2–v3 sobre el cantón es ≥ 0,90. Si no, v3 queda como control.

### 9.2 SMAP L4 humedad de zona radicular

`smap_l4(aoi, inicio, fin)`: media cantonal de `sm_rootzone` cada 3 h → diaria. Para cada evento
SNGR ≥ 2015-04 se calcula el percentil de humedad del día del evento frente a la climatología
2015–2025. Salida: `resultados/lluvia/humedad_eventos_sngr.csv` y AUC frente a los mismos
controles diciembre–mayo de P6. Es contexto: con 9 km no discrimina sitios.

---

## 10. Fase C6 — NASA LHASA: nowcast y susceptibilidad global

### 10.1 Descarga (`nasa/lhasa.py`)

- **Nowcast diario** (`Global_Landslide_Nowcast` v2.0.0; v1.1 como respaldo para 2000–2015):
  GeoTIFF/NetCDF global de 1 km. `nasa/cmr.py` busca con `bounding_box` del AOI, descarga, recorta
  al rectángulo con margen de 10 km y guarda un solo NetCDF
  `resultados/precalculo/fuentes/lhasa_nowcast_cotacachi.nc` (dimensiones `time, y, x`). Así
  2 140 archivos globales se reducen a un archivo de unos pocos MB.
- **Estáticos:** `Global_Landslide_Exposure_Maps` (8 gránulos) y
  `CIESIN_CHRR_NDH_LSLIDE_HD` (1 gránulo) se recortan igual.
- Tiempo estimado de la descarga inicial: ~2 140 × ~5 MB ≈ 10 GB de tráfico. Se procesa en
  streaming (descargar → recortar → borrar el original) para no ocupar disco.

### 10.2 Contraste con SNGR (`domain/external_hazard.py`)

Para cada evento SNGR de tipo deslizamiento con fecha entre 2015-04-03 y 2021-02-09:

- `lhasa_max_±1d` en un radio de 1 km del punto reportado;
- los mismos controles aleatorios de P6 (diciembre–mayo, mismo periodo).

Métricas: fracción de eventos con nowcast «moderado» o «alto», AUC evento vs control y
comparación directa con el AUC de CHIRPS 5 d sobre **el mismo subconjunto de eventos**. Salida:
`resultados/fuentes/lhasa_vs_sngr.csv` y `.json`.

**Pregunta que responde:** ¿un producto global de amenaza ya calibrado supera a nuestro umbral
de lluvia local? Si no lo supera, se documenta como evidencia a favor del enfoque local.

### 10.3 Susceptibilidad global vs IIGE

Tabla cruzada entre la susceptibilidad IIGE (`domain/iige.py`) y la clase CIESIN/LHASA en los
puntos SNGR y en los candidatos B2. Salida: `resultados/fuentes/susceptibilidad_global_vs_iige.csv`.
Atributo `lhasa_susc` por candidato para F5.

---

## 11. Fase C7 — Exposición: Open Buildings

- `open_buildings_v3(aoi, conf_min)` → número de edificios a ≤ 100 m y ≤ 500 m de cada candidato.
- `open_buildings_temporal(aoi, anio)` (2016–2023, banda `building_presence`) → aumento de
  presencia de construcciones en el par. Sirve para explicar falsos positivos de tipo «vía o
  construcción» (ya identificados en `registro.csv`).
- En la pestaña *Detección* se añade un orden opcional «por exposición». **No cambia** la
  clasificación binaria ni `prob_deslizamiento`.

---

## 12. Fase C8 — Experimento ML F5 (variables nuevas)

### 12.1 Hipótesis

Las variables de posición en la ladera (`mtpi`, `landform`, `chili`), cobertura previa local
(`mb_class`), causa de pérdida de bosque (`wri_driver`), susceptibilidad global (`lhasa_susc`) y
construcción reciente (`ob_delta`) aportan información que las 24 variables actuales no tienen.

### 12.2 Implementación

`resultados/experimentos/fase5_fuentes.py`, con la misma estructura que `fase4_lluvia.py`:
validación cruzada espacial por bloques sobre `calibracion` (53 candidatos), mismo
`HistGradientBoosting`, misma semilla. Variantes:

| ID | Variables |
|---|---|
| `F5-a-cal` | Referencia: 24 de `MODEL_FEATURES` |
| `F5-terreno-cal` | + `mtpi`, `landform`, `chili` |
| `F5-cobertura-cal` | + `mb_class`, `wri_driver` |
| `F5-lhasa-cal` | + `lhasa_susc` |
| `F5-construccion-cal` | + `ob_delta` |
| `F5-coh-cal` | + `coh12_min_2020` (solo par 2019→2020; aplica a toda la muestra actual) |

`domain/ml.py` añade `F5_FEATURES` (como `RAIN_FEATURES`), sin tocar `MODEL_FEATURES`.

### 12.3 Regla de decisión (fijada antes de ejecutar; idéntica a P8)

Adoptar un grupo solo si `ΔAP ≥ 0,03` frente a `F5-a-cal`, `P@10` no empeora y ninguna variable
nueva tiene `|ρ de Spearman| > 0,70` con una variable existente. Riesgo conocido: `mtpi` frente a
`tpi` y `elevation`, y `mb_class` frente a `dw_crops_pair`. Si un grupo se adopta, el modelo se
reentrena y se evalúa **una sola vez** en `prueba`, y el resultado se registra aunque sea peor.

### 12.4 Registro

Una fila por variante en `registro.csv` (`decision` ∈ {`referencia`, `adoptado`, `descartado`}),
importancias en `importancia_variables_f5.csv` y resumen en `resumen_fase5.md`.

---

## 13. Fase C9 — Interfaz y línea de comandos

### 13.1 CLI (`fuentes_cli.py`, registrado en `cli.py`)

```bash
deslizamientos fuentes verificar                 # disponibilidad GEE + CMR sobre el AOI (tabla de §1)
deslizamientos fuentes terreno                   # C1: atributos y sensibilidad DEM
deslizamientos fuentes cobertura --variante B2-MB
deslizamientos fuentes opera --desde 2023
deslizamientos fuentes lhasa descargar --version 2.0.0
deslizamientos fuentes lhasa contraste
deslizamientos lluvia descargar --producto chirps3   # extiende el comando existente
deslizamientos lluvia humedad                       # SMAP L4
```

`deslizamientos precalcular` gana la opción `--con-fuentes` (desactivada por defecto, porque
LHASA requiere Earthdata).

### 13.2 Streamlit

- **Datos y método:** tabla de fuentes con estado (✅ disponible, ⚠️ parcial, ⛔ sin
  credenciales) y fechas de cobertura reales.
- **Detección:** capas opcionales `mTPI`, `Landforms`, `MapBiomas`, `OPERA DIST`, `Edificios`;
  columnas nuevas en la tabla de candidatos.
- **Contraste SNGR:** pestaña secundaria «Amenaza global (LHASA)» con la comparación LHASA vs
  CHIRPS de §10.2 y humedad SMAP.
- **Radar Sentinel-1** (avanzado): selector GRD / OPERA RTC y máscara de *layover*.
- El candado 🔒 de la ficha metodológica no cambia: las capas nuevas son informativas.

---

## 14. Plan de pruebas

### 14.1 Unitarias sin red (`tests/test_fuentes.py`, `tests/test_nasa_cmr.py`)

- Lectura y recorte de un NetCDF LHASA sintético (3 días × 5 × 5), con un valor conocido en el
  punto de un evento simulado.
- AUC de `external_hazard` con casos triviales (separación perfecta = 1,0; idénticos = 0,5).
- `disturbance`: acuerdo de dos máscaras sintéticas con desplazamiento de 1 píxel.
- `mapbiomas_cultivo` con leyenda de configuración vacía → error claro.
- `cmr.search` con respuesta JSON grabada (`tests/fixtures/cmr_lhasa.json`) y `monkeypatch`.
- `F5_FEATURES` no altera `MODEL_FEATURES` ni la carga de `modelo_probabilidad.pkl`.

### 14.2 Integración Earth Engine (`tests/test_gee_integration.py`, marca `gee`)

Para cada ID de §1.1: `ee.ImageCollection(id).filterBounds(aoi).size().getInfo() > 0` o
`ee.Image(id).reduceRegion(...)` no nulo dentro del cantón, y verificación de los años de
MapBiomas, OPERA DIST y Earth Big Data.

### 14.3 Integración NASA (marca `nasa`, se salta sin credenciales)

Un gránulo LHASA real descargado y recortado; `hits > 0` para cada `short_name` de §1.2.

### 14.4 Regresión

`test_baseline_regression.py` sin cambios: `V1-B` y `B2` deben dar exactamente las mismas cifras
antes y después del plan.

---

## 15. Trazabilidad y documentación

- Cada salida en `resultados/fuentes/` lleva un `.json` con ID del conjunto, versión, fechas
  consultadas, `version_paquete` (2.2.0), commit y parámetros de `[fuentes]`.
- `README.md`: sección «Fuentes externas (v2.2)» con la tabla de §0 y los resultados.
- `resultados/fuentes_externas/informe_fuentes_externas.md`: se añade el inventario verificado.
- Referencias: Stanley & Kirschbaum (2017) y Stanley et al. (2021) para LHASA; Theobald et al.
  (2015) para ERGo/ALOS; Souza et al. (2020) para MapBiomas; Sims et al. (2025) para los drivers
  de pérdida de bosque; OPERA DIST/RTC Product Specifications (JPL); Kellndorfer et al. (2022)
  para la coherencia global de Sentinel-1; Reichle et al. para SMAP L4; Sirko et al. (2021) para
  Open Buildings.

---

## 16. Cronograma y dependencias

| Semana | Fases | Depende de |
|---|---|---|
| 1 | C0, C1, verificación de MapBiomas (§6.1) | — |
| 1–2 | C2 (MapBiomas, WRI), C7 | C0 |
| 2 | C3 (DIST-ANN en GEE), C4 | C0 |
| 2–3 | C6 (descarga LHASA, contraste), C3 DIST-ALERT | C0 + cuenta Earthdata |
| 3 | C5 (CHIRPS v3, GSMaP, SMAP) | C0 |
| 3–4 | C8 experimento F5 | C1, C2, C6, C7 |
| 4 | C9 interfaz, documentación, pruebas finales | todas |

C1, C2, C4, C5 y C7 se pueden hacer en paralelo. C6 es la única fase que bloquea por una
acción del usuario (crear la cuenta Earthdata).

---

## 17. Riesgos y mitigaciones

| Riesgo | Efecto | Mitigación |
|---|---|---|
| LHASA termina en 2021-02 | Contraste con pocos eventos | Restringir a 2015–2021; usar v1.1 para 2000–2015; reportar n |
| OPERA DIST solo desde 2023 | No hay solapamiento con la muestra 2019–2020 | Usarlo solo como referencia independiente para pares 2023+ |
| Coherencia EBD de un solo año | Variable no generalizable | Restringida al par 2019→2020; no entra en producción |
| Leyenda MapBiomas Ecuador distinta a la supuesta | Filtro de cultivo incorrecto | Verificación previa obligatoria (§6.1) |
| `mtpi` redundante con `tpi`/`elevation` | Sobreajuste con 53 candidatos | Umbral de ρ ≤ 0,70 en la regla F5 |
| Descarga LHASA ~10 GB | Tiempo y disco | Recorte en streaming; caché de un solo NetCDF |
| Sin credenciales Earthdata | C3-alert y C6 no ejecutan | Capas ocultas en la app; el resto del plan no depende de ellas |
| Muestra pequeña (14 deslizamientos) | Decisiones inestables | Reglas prefijadas; `prueba` una sola vez |

---

## 18. Criterios de aceptación

1. `deslizamientos fuentes verificar` reproduce la tabla de §1 (conteos dentro de ±5 % para CMR).
2. Todas las salidas de §5–§11 existen con su `.json` de trazabilidad.
3. `V1-B` y `B2` congeladas dan las mismas cifras que antes (regresión verde).
4. `registro.csv` tiene una fila por variante de `B2-MB` y F5 con su decisión según la regla.
5. Sin el extra `[nasa]` ni credenciales, la app inicia sin errores y la suite (sin marcas
   `gee`/`nasa`) pasa.
6. `README.md` y `GUIA_DE_USO.md` describen las fuentes nuevas, sus límites temporales y
   espaciales y lo que **no** cambian.

---

## 19. Descartados y lista de observación

| Conjunto | Motivo | Estado |
|---|---|---|
| `ARIA_S1_GUNW` (CMR) | 0 gránulos sobre el AOI | Descartado |
| `OPERA_L3_DISP-S1_V1` (CMR) | 0 gránulos (solo Norteamérica) | Descartado |
| `OPERA_L2_CSLC-S1_V1` (CMR) | 49 gránulos, solo octubre de 2023 | Descartado |
| `CIESIN_SEDAC_PEND_GDIS` (CMR) | 0 gránulos indexados; nivel administrativo grueso; SNGR es mejor fuente | Descartado |
| HLS v2.0 (`NASA/HLS/HLSS30`, `HLSL30`) | Ya disponible en GEE; útil solo si los años nubosos lo requieren | Observación: evaluar si sube la cobertura limpia de 2018 y 2021 (`auditoria_resumen.csv`) |
| `NASA/NISAR/L3_SME2` | Solo desde 2025-11 | Observación: monitoreo futuro de humedad a 200 m |
| `JAXA/ALOS/PALSAR-2/Level2_2/ScanSAR` | Banda L penetra la vegetación, pero el muestreo temporal sobre el cantón está sin verificar | Observación |
