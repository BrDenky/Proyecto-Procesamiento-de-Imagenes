# Plan de implementación: precipitación satelital — Cotacachi

**Versión:** 1.0 · **Fecha:** 9 de diciembre de 2026 · **Base:** app v2.0.0 (`pyproject.toml`)
· **Tareas de `revision.md`:** T28 (lluvia como desencadenante) y T27 (análisis por evento).
**Respaldo:** [`resultados/fuentes_externas/viabilidad_precipitacion.md`](resultados/fuentes_externas/viabilidad_precipitacion.md).

Este documento describe **cómo** implementar la precipitación en el proyecto, archivo por
archivo, con firmas de funciones, configuración, caché, interfaz, pruebas, experimentos,
documentación y criterios de aceptación. No cambia el detector binario vigente (B / B2) ni la
partición `prueba`.

---

## Índice

0. [Resumen y alcance](#0-resumen-y-alcance)
1. [Decisiones de diseño](#1-decisiones-de-diseño)
2. [Datos: productos, unidades y convenciones](#2-datos-productos-unidades-y-convenciones)
3. [Arquitectura y archivos](#3-arquitectura-y-archivos)
4. [Fase P0 — Configuración y compatibilidad de caché](#4-fase-p0--configuración-y-compatibilidad-de-caché)
5. [Fase P1 — Descarga de grillas (`gee/precipitation.py`)](#5-fase-p1--descarga-de-grillas-geeprecipitationpy)
6. [Fase P2 — Lógica fuera de línea (`domain/precipitation.py`)](#6-fase-p2--lógica-fuera-de-línea-domainprecipitationpy)
7. [Fase P3 — Servicios, caché y precálculo](#7-fase-p3--servicios-caché-y-precálculo)
8. [Fase P4 — Línea de comandos](#8-fase-p4--línea-de-comandos)
9. [Fase P5 — Interfaz (Streamlit)](#9-fase-p5--interfaz-streamlit)
10. [Fase P6 — Lluvia en eventos SNGR y en la muestra](#10-fase-p6--lluvia-en-eventos-sngr-y-en-la-muestra)
11. [Fase P7 — Análisis por episodio de lluvia (T27)](#11-fase-p7--análisis-por-episodio-de-lluvia-t27)
12. [Fase P8 — Lluvia como variable del modelo (experimento)](#12-fase-p8--lluvia-como-variable-del-modelo-experimento)
13. [Fase P9 — Validación con estaciones INAMHI (opcional)](#13-fase-p9--validación-con-estaciones-inamhi-opcional)
14. [Plan de pruebas](#14-plan-de-pruebas)
15. [Documentación y trazabilidad](#15-documentación-y-trazabilidad)
16. [Cronograma y dependencias](#16-cronograma-y-dependencias)
17. [Riesgos y mitigaciones](#17-riesgos-y-mitigaciones)
18. [Criterios de aceptación](#18-criterios-de-aceptación)
19. [Lista de verificación final](#19-lista-de-verificación-final)

---

## 0. Resumen y alcance

**Objetivo.** Añadir lluvia satelital diaria al proyecto para:

1. dar **contexto** a cada par de años y a cada evento SNGR (cuánto llovió y qué tan raro fue);
2. **detectar episodios de lluvia extrema** y usarlos para elegir ventanas de detección cortas
   antes y después de cada episodio (T27);
3. **probar** la lluvia como variable del modelo probabilístico (T29), con el protocolo de
   experimentos vigente.

**Fuera de alcance.**

- Usar la lluvia como filtro que descarte candidatos (la resolución de 5–11 km no lo permite).
- Modificar `variant_mode`, los parámetros de B / B2 o el modelo `modelo_probabilidad.pkl`
  vigentes.
- Evaluar cualquier cambio en la partición `prueba` antes de congelarlo.
- Predicción o alerta temprana en tiempo real.

**Productos.** CHIRPS diario (principal), GPM IMERG V07 (control de robustez), ERA5-Land diario
(solo en términos relativos: percentiles y anomalías, por su sesgo húmedo de ×2,4 en el cantón).

**Resultado esperado.** Módulos nuevos `gee/precipitation.py` y `domain/precipitation.py`, una
sección `[precipitacion]` en `config.toml`, un comando `deslizamientos lluvia`, información de
lluvia en las pestañas existentes (sin pestaña nueva en modo normal), atributos de lluvia en los
eventos SNGR y en la muestra, un inventario de episodios de lluvia y un experimento registrado
en `resultados/experimentos/registro.csv`.

---

## 1. Decisiones de diseño

| # | Decisión | Motivo |
|---|---|---|
| D1 | **Descargar la grilla de lluvia una vez y procesarla fuera de línea** (numpy), en lugar de calcular acumulados en Earth Engine para cada consulta | El cantón tiene ~60 píxeles CHIRPS y ~15 IMERG/ERA5. Una grilla de 25 años ocupa ~20 MB sin comprimir. Los acumulados, percentiles y episodios se calculan en milisegundos en local, son deterministas y se prueban sin red |
| D2 | Separar **`gee/precipitation.py`** (solo descarga) de **`domain/precipitation.py`** (lógica pura) | Sigue el patrón del proyecto (`gee/*` vs `domain/*`) y permite pruebas unitarias sin Earth Engine |
| D3 | Trabajar en la **grilla nativa** de cada producto (sin remuestrear) | Remuestrear a 10 m crea una falsa precisión espacial. Cada punto toma el valor del píxel que lo contiene |
| D4 | **Día local de Ecuador (UTC−5)** como unidad diaria cuando el producto lo permita (IMERG); CHIRPS y ERA5-Land se dejan en su día nativo y se documenta el desfase | El SNGR reporta fechas locales. IMERG tiene pasos de 30 min y se puede reagregar; los otros dos ya vienen agregados |
| D5 | **Acumulados de 3, 5 y 10 días**, nunca el valor de un solo día | En la prueba de viabilidad el 54 % de los eventos tenía 0 mm en CHIRPS el mismo día; los acumulados de 3–10 días dan AUC ≈ 0,74 aun dentro de la época lluviosa |
| D6 | **Percentiles por píxel** sobre un periodo base fijo **2001–2025** | Hace comparables zonas húmedas (Intag) y secas (Andes), y ERA5-Land utilizable pese a su sesgo |
| D7 | La sección `[precipitacion]` **no entra en la huella** de los resultados que no la usan | Añadir un campo a `Settings` cambiaría la huella SHA-256 de todos los precálculos (`store._jsonable` recorre todos los campos) y obligaría a recalcular horas de Earth Engine |
| D8 | **Sin pestaña nueva** en modo normal | La Fase 0b fijó 5 pestañas. La lluvia se muestra dentro de *Datos y método*, *Contraste SNGR* y *Eventos conocidos* (avanzado) |
| D9 | Toda salida de lluvia lleva **producto, versión del ID, periodo base y convención de día** | Trazabilidad (como el JSON de la muestra) |

---

## 2. Datos: productos, unidades y convenciones

| Clave interna | ID Earth Engine | Banda | Unidad original | Conversión a mm/día | Resolución nativa | Día |
|---|---|---|---|---|---|---|
| `chirps` | `UCSB-CHG/CHIRPS/DAILY` | `precipitation` | mm/día | ×1 | 0,05° (EPSG:4326) | Día nativo del producto |
| `imerg` | `NASA/GPM_L3/IMERG_V07` | `precipitation` | mm/h en pasos de 30 min | suma de pasos × 0,5 | 0,1° | **Local**: de 05:00 UTC del día D a 05:00 UTC del día D+1 |
| `era5` | `ECMWF/ERA5_LAND/DAILY_AGGR` | `total_precipitation_sum` | m/día | ×1000 | 0,1° | UTC (desfase de 5 h respecto al día local) |

**Comprobaciones previas obligatorias** (anotar el resultado en el docstring del módulo):

1. Leer en el catálogo de Earth Engine la convención horaria del día de CHIRPS y anotarla.
2. Revisar en IMERG V07 las propiedades de la colección para saber si las imágenes recientes
   son *Final*, *Late* o *Early*. Usar solo *Final* para el periodo base, y marcar los días
   posteriores a la última imagen *Final* como `provisional = True`.
3. Verificar la escala nativa con `image.projection().nominalScale()` y la transformación con
   `projection().getInfo()["transform"]`. Esa transformación se usa en la descarga (§5.2).
4. Registrar la fecha de la última imagen disponible de cada producto (en la prueba de
   viabilidad: IMERG hasta el 2026-12-09 y ERA5-Land hasta el 2026-12-01).

**Periodos.**

- Periodo base de percentiles: 2001-01-01 a 2025-12-31 (configurable). IMERG empieza en junio
  de 2000, así que 2001 es el primer año completo común a los tres productos.
- Periodo de análisis: de `periodo.year_start − 1` hasta hoy. El año previo hace falta para los
  acumulados de 10 días que empiezan el 1 de enero.

**Grilla.** Rectángulo envolvente del AOI (`AoiSource.geojson`) ampliado `margen_grilla_km`
(10 km por defecto), alineado a la grilla nativa del producto. Con un margen de 10 km, CHIRPS da
unos 16 × 22 píxeles.

---

## 3. Arquitectura y archivos

```
config.toml                               + sección [precipitacion]
src/deslizamientos/
  config.py                               + PrecipitationConfig; Settings.precipitacion
  store.py                                + excluir "precipitacion" de la huella de Settings
  gee/precipitation.py                    NUEVO: descarga de grillas diarias
  domain/precipitation.py                 NUEVO: RainGrid, acumulados, percentiles, episodios, cruces
  app/services.py                         + rain_grid, rain_climatology, rain_episodes, rain_at_events
  app/charts.py                           + annual_rain_chart, monthly_rain_chart, event_rain_chart
  app/views/data_method.py                + subsección "Precipitación (contexto)"
  app/views/sngr.py                       + columnas de lluvia en "Detalle por evento SNGR"
  app/views/events.py                     + gráfico de lluvia y selector de episodios (avanzado)
  app/views/summary.py                    + una línea de contexto de lluvia por par (opcional)
  cli.py                                  + subcomando "lluvia" (descargar, episodios, eventos, muestra)
  precompute.py                           + paso de lluvia; opción --sin-lluvia
  gee/validation.py                       + atributos de lluvia en enrich_samples (P8)
  domain/validation.py                    + nombres de atributos de lluvia
  domain/ml.py                            + RAIN_FEATURES (fuera de MODEL_FEATURES)
tests/
  test_precipitation.py                   NUEVO: pruebas unitarias sin red
  test_config.py                          + casos de [precipitacion]
  test_store.py                           + huella estable al añadir [precipitacion]
  test_gee_integration.py                 + pruebas de lluvia (marca gee)
  test_app_ui.py                          + las secciones nuevas se dibujan
  data/lluvia_mini.npz                    NUEVO: grilla sintética pequeña para las pruebas
resultados/
  lluvia/                                 NUEVO: salidas legibles (CSV y JSON de trazabilidad)
  experimentos/fase4_lluvia.py            NUEVO: experimento P8
```

Flujo de datos:

```
Earth Engine ──(P1: getRegion por año y producto)──► RainGrid (numpy, mm/día)
      │                                                 │ store.disk_cached("lluvia_grilla")
      ▼                                                 ▼
(nada más se calcula en EE)        domain/precipitation.py (P2)
                                   ├─ acumulados 3/5/10 d
                                   ├─ climatología y percentiles por píxel (periodo base)
                                   ├─ episodios (acumulado ≥ P95, agrupados en espacio y tiempo)
                                   └─ consultas por punto y fecha (eventos SNGR, muestra)
                                                 │
            ┌────────────────────┬───────────────┼─────────────────────┐
            ▼                    ▼               ▼                     ▼
         CLI (P4)            App (P5)       SNGR/muestra (P6)   Episodios → ventanas (P7)
                                                                       │
                                                         analysis.event_change (existente)
```

---

## 4. Fase P0 — Configuración y compatibilidad de caché

### 4.1 `config.toml`: sección nueva

Añadir al final del archivo:

```toml
[precipitacion]
# Lluvia satelital diaria (contexto, episodios y experimento ML). No modifica la detección B/B2.
# Ver plan_precipitacion.md y resultados/fuentes_externas/viabilidad_precipitacion.md.
producto_principal = "chirps"     # "chirps", "imerg" o "era5"
producto_control = "imerg"        # producto de robustez ("" desactiva)
base_inicio = 2001                # periodo base de percentiles (años completos)
base_fin = 2025
ventanas_dias = [3, 5, 10]        # acumulados que se calculan y muestran
margen_grilla_km = 10.0           # ampliación del rectángulo del AOI para la grilla
# Episodios de lluvia extrema (T27)
ventana_episodio_dias = 5         # acumulado que define un episodio
percentil_episodio = 95.0         # el acumulado debe superar este percentil del píxel
min_pixeles_episodio = 2          # píxeles de la grilla principal que deben superarlo el mismo día
separacion_episodios_dias = 3     # días que fusionan dos episodios consecutivos
# Cruce con eventos y muestra
tolerancia_evento_dias = 1        # la fecha SNGR se desplaza hasta ±1 día buscando el máximo
```

### 4.2 `config.py`: dataclass

Después de `SngrConfig`:

```python
PRECIP_PRODUCTS = ("chirps", "imerg", "era5")

@dataclass(frozen=True)
class PrecipitationConfig:
    producto_principal: str = "chirps"
    producto_control: str = "imerg"
    base_inicio: int = 2001
    base_fin: int = 2025
    ventanas_dias: tuple[int, ...] = (3, 5, 10)
    margen_grilla_km: float = 10.0
    ventana_episodio_dias: int = 5
    percentil_episodio: float = 95.0
    min_pixeles_episodio: int = 2
    separacion_episodios_dias: int = 3
    tolerancia_evento_dias: int = 1

    def __post_init__(self) -> None:
        # TOML entrega listas: normalizar a tupla para que sea hashable (st.cache_data y huella).
        object.__setattr__(self, "ventanas_dias", tuple(int(v) for v in self.ventanas_dias))
        _check(self.producto_principal in PRECIP_PRODUCTS, "producto_principal inválido")
        _check(self.producto_control in (*PRECIP_PRODUCTS, ""), "producto_control inválido")
        _check(self.producto_control != self.producto_principal, "control = principal")
        _check(2001 <= self.base_inicio < self.base_fin, "periodo base inválido (desde 2001)")
        _check(self.ventanas_dias and all(1 <= v <= 60 for v in self.ventanas_dias),
               "ventanas_dias entre 1 y 60")
        _check(self.ventana_episodio_dias in self.ventanas_dias,
               "ventana_episodio_dias debe estar en ventanas_dias")
        _check(50 <= self.percentil_episodio < 100, "percentil_episodio en [50, 100)")
        _check(self.min_pixeles_episodio >= 1, "min_pixeles_episodio ≥ 1")
        _check(0 <= self.separacion_episodios_dias <= 30, "separacion_episodios_dias en [0, 30]")
        _check(0 <= self.tolerancia_evento_dias <= 3, "tolerancia_evento_dias en [0, 3]")
        _check(0 <= self.margen_grilla_km <= 50, "margen_grilla_km en [0, 50]")
```

Añadir a `Settings` el campo
`precipitacion: PrecipitationConfig = field(default_factory=PrecipitationConfig)`.
`from_dict` ya valida claves desconocidas, así que no requiere cambios. Comprobar que
`to_dict()` (vía `asdict`) siga produciendo un TOML válido si algún lugar lo reescribe.

Revisar `app/sidebar.py`: si construye `Settings(...)` campo por campo, añadir
`precipitacion=base.precipitacion`. En la barra lateral **no** se exponen controles de lluvia en
modo normal; en modo avanzado se pueden mostrar solo `percentil_episodio` y
`ventana_episodio_dias` dentro de un `st.expander("Lluvia (episodios)")`.

### 4.3 `store.py`: no invalidar la caché existente

En `_jsonable`, dentro del bloque `if dc_name == "Settings":`, junto a `app`:

```python
if f.name in ("app", "precipitacion"):
    continue
```

Así los precálculos existentes (cobertura, estadísticas, polígonos, SNGR...) conservan su
huella. Las funciones de lluvia reciben `PrecipitationConfig` **como argumento explícito**, de
modo que su propia huella sí depende de esos parámetros.

Revisar también `app/services._only(...)`: si algún servicio de lluvia recibe `Settings`, debe
pasar por `_only(settings, "precipitacion")` y la exclusión anterior no debe aplicarse en ese
caso. Para evitar esa ambigüedad, **los servicios de lluvia no reciben `Settings`**: reciben
`(PrecipitationConfig, aoi_key, ...)`.

Revisar el candado 🔒/⚠️ (vista `methodology.py` y comprobación en `cmd_validar`): confirmar
qué secciones compara con el JSON de la muestra; `[precipitacion]` no debe disparar el aviso ⚠️.

### 4.4 Pruebas de P0

- `test_config.py`: valores por defecto; lista TOML → tupla; cada validación lanza `ConfigError`;
  clave desconocida en `[precipitacion]` → error.
- `test_store.py`: `fingerprint("cobertura", Settings())` es igual con y sin una
  `precipitacion` modificada. Además, la huella de un precálculo conocido no cambia respecto a
  la versión previa (fijar el valor esperado en la prueba).

---

## 5. Fase P1 — Descarga de grillas (`gee/precipitation.py`)

### 5.1 Contenido del módulo

```python
"""Descarga de lluvia diaria satelital en la grilla nativa de cada producto.

Solo descarga: los acumulados, percentiles y episodios se calculan fuera de línea en
``domain/precipitation.py``. Convenciones de día: ver plan_precipitacion.md §2.
"""
PRODUCTS: dict[str, ProductSpec]   # id, banda, factor, escala, tipo de día, primer año

@dataclass(frozen=True)
class ProductSpec:
    key: str             # "chirps" | "imerg" | "era5"
    collection: str
    band: str
    factor: float        # a mm por paso
    step: str            # "daily" | "halfhourly"
    first_year: int
    day_convention: str  # texto para la trazabilidad

def grid_region(aoi_geojson: dict, margin_km: float) -> ee.Geometry: ...
def daily_collection(product: str, start: str, end: str) -> ee.ImageCollection: ...
def fetch_year(product: str, region: ee.Geometry, year: int) -> RainGrid: ...
def fetch_range(product: str, region: ee.Geometry, start_year: int, end_year: int,
                on_progress: Callable[[int], None] | None = None) -> RainGrid: ...
def latest_date(product: str) -> date: ...
```

### 5.2 Detalles de implementación

1. **`daily_collection`**
   - `chirps`: `filterDate(start, end).select(band)`; cada imagen ya es un día.
   - `era5`: igual, `.multiply(1000)`, conservando `system:time_start`.
   - `imerg`: generar la lista de días locales con
     `ee.List.sequence(0, n_dias − 1)`. Para cada día D, filtrar
     `[D 05:00 UTC, D+1 05:00 UTC)`, hacer `.sum().multiply(0.5)` y fijar `system:time_start` =
     D 00:00 (fecha local). Añadir la propiedad `n_pasos` (`size()` del filtro) para detectar
     días incompletos (deben ser 48 pasos).
2. **Proyección.** Para cada producto, obtener `crs` y `crsTransform` de la primera imagen y
   pasarlos a la extracción. Así no se remuestrea (D3).
3. **Extracción por año.** Usar `collection.getRegion(region, scale=None, crs=crs,
   crsTransform=transform)`. Para un año de CHIRPS: ~350 píxeles × 365 días ≈ 128 000 filas,
   por debajo del límite de 1 millón. Si `getRegion` falla por tamaño (por ejemplo, con un
   margen grande), dividir el año en semestres; `fetch_year` lo hace sola al recibir
   `ee.EEException` con "too many".
4. **Conversión a `RainGrid`.** De las filas `[id, lon, lat, time, valor]`:
   - ordenar `lats` de norte a sur y `lons` de oeste a este;
   - crear `values` como `float32[t, y, x]` lleno de `nan` y rellenarlo;
   - las fechas salen de `time` (ms) → `datetime64[D]`; para IMERG, de la propiedad fijada en
     el paso 1;
   - verificar que no haya días faltantes; si faltan, dejar `nan` y anotar `missing_days`.
5. **IMERG en días incompletos:** si `n_pasos < 48`, dejar `nan` en ese día (no una suma
   parcial) y marcarlo en `missing_days`.
6. **Valores negativos o de relleno:** forzar `values[values < 0] = nan`. CHIRPS usa −9999
   fuera de tierra firme.
7. **Reintentos:** envolver cada `getInfo` en un reintento exponencial (3 intentos, 2/4/8 s)
   ante `ee.EEException` por cuota o tiempo. Si el proyecto ya tiene ayuda para esto en
   `gee/session.py`, reutilizarla.
8. **Concurrencia:** `fetch_range` descarga años en un `ThreadPoolExecutor(max_workers=4)`,
   como `_precompute_wayback`, y concatena en orden.
9. **`latest_date`:** `collection.filterDate(hoy − 120 días, hoy + 1 día)` y la imagen más
   reciente (no ordenar la colección completa: en la prueba de viabilidad eso agotó los 90 s).

### 5.3 Tiempo y tamaño esperados

| Producto | Años 2001–2026 | Llamadas | Tamaño en memoria (float32) | Comprimido (gzip) |
|---|---|---|---|---|
| CHIRPS | 26 | 26–52 | ~12 MB | ~3 MB |
| IMERG | 26 | 52 (por semestre; la agregación de 30 min es costosa) | ~3 MB | ~1 MB |
| ERA5-Land | 26 | 26 | ~3 MB | ~1 MB |

Estimación: 10–25 min la primera descarga completa; luego todo sale de la caché.

---

## 6. Fase P2 — Lógica fuera de línea (`domain/precipitation.py`)

Todo con numpy y pandas, sin Earth Engine.

### 6.1 Estructura de datos

```python
@dataclass(frozen=True)
class RainGrid:
    product: str
    dates: np.ndarray            # datetime64[D], continuo, sin huecos
    lats: np.ndarray             # centros de píxel, norte → sur
    lons: np.ndarray             # centros de píxel, oeste → este
    values: np.ndarray           # float32 [t, y, x], mm/día, nan = sin dato
    pixel_deg: float
    day_convention: str
    collection_id: str
    missing_days: tuple[str, ...] = ()
    provisional_from: str | None = None   # IMERG: primer día no Final

    def __post_init__(self): ...   # validar formas, orden y tipos
    def slice_dates(self, start: date, end: date) -> RainGrid: ...
    def concat(self, other: RainGrid) -> RainGrid: ...   # por fechas, misma grilla
    def pixel_index(self, lat: float, lon: float) -> tuple[int, int] | None: ...
```

`pixel_index` devuelve el píxel cuyo rectángulo contiene el punto (borde =
centro ± `pixel_deg`/2) o `None` si el punto cae fuera de la grilla.

### 6.2 Acumulados

```python
def rolling_sum(values: np.ndarray, window: int) -> np.ndarray:
    """Acumulado de `window` días que TERMINA en cada día (incluido). nan si falta algún día."""
```

Implementación con suma acumulada sobre el eje temporal (`np.cumsum` con relleno de ceros y
máscara de `nan`). Los primeros `window − 1` días quedan en `nan`. La prueba exige igualdad con
`pandas.Series.rolling(window).sum()` en una serie aleatoria.

### 6.3 Climatología y percentiles

```python
@dataclass(frozen=True)
class RainClimatology:
    product: str
    base: tuple[int, int]
    windows: tuple[int, ...]
    quantiles: np.ndarray        # float32 [n_ventanas, 101, y, x]: percentiles 0..100 por píxel
    annual_mean: np.ndarray      # [y, x] mm/año
    monthly_mean: np.ndarray     # [12, y, x] mm/mes

def climatology(grid: RainGrid, base: tuple[int, int], windows: Sequence[int]) -> RainClimatology
def percentile_of(clim: RainClimatology, window: int, iy: int, ix: int, value: float) -> float
```

- Los percentiles se calculan con **todos los días** del periodo base (no solo los lluviosos).
- `percentile_of` interpola en la tabla de 101 cuantiles con `np.interp`. Con muchos ceros
  (CHIRPS), un valor de 0 mm devuelve el **punto medio** del rango de percentiles empatados en 0,
  no 0 ni el máximo, para no inflar ni subestimar.
- `monthly_mean` divide la suma de cada mes por el número de años del periodo base.

### 6.4 Episodios de lluvia extrema

```python
@dataclass(frozen=True)
class RainEpisode:
    id: str                        # "EP-AAAAMMDD-<producto>"
    start: date                    # primer día que supera el umbral
    end: date                      # último día que lo supera
    peak_date: date
    peak_mm: float                 # máximo acumulado de `window` días en la grilla
    peak_percentile: float
    n_pixels_max: int              # píxeles sobre el umbral en el día pico
    area_km2: float                # área de esos píxeles (en km², corrigiendo por latitud)
    centroid_lat: float            # ponderado por exceso sobre el umbral
    centroid_lon: float
    bbox: tuple[float, float, float, float]
    product: str
    window: int
    percentile: float

def detect_episodes(grid: RainGrid, clim: RainClimatology, window: int, percentile: float,
                    min_pixels: int, merge_gap_days: int,
                    aoi_mask: np.ndarray | None = None) -> list[RainEpisode]
def pixel_mask_for_aoi(grid: RainGrid, aoi_geojson: dict) -> np.ndarray
```

Algoritmo:

1. `acc = rolling_sum(values, window)`; `thr = clim.quantiles[w, percentile]` por píxel.
2. `exceed[t, y, x] = acc > thr` y `aoi_mask[y, x]`. La máscara marca los píxeles cuyo centro
   está dentro del AOI o a menos de medio píxel de él; se calcula una vez con
   `domain/geometry.py` (o `shapely` si ya está instalado: verificarlo en `.venv`).
3. `active[t] = exceed[t].sum() >= min_pixels`.
4. Agrupar días activos separados por ≤ `merge_gap_days` días inactivos → un episodio.
5. Para cada episodio calcular pico, área, centroide y bbox con los píxeles que superan el umbral.
6. Ordenar por `peak_date`.

No se agrupa espacialmente en componentes conectados: con 15–60 píxeles en el cantón no
aporta, y el centroide ponderado basta para situar el episodio (Intag o Andes).

### 6.5 Consultas por punto

```python
@dataclass(frozen=True)
class PointRain:
    lat: float
    lon: float
    date: date
    used_date: date                       # fecha efectiva tras la tolerancia
    product: str
    acc_mm: dict[int, float]              # {3: .., 5: .., 10: ..}
    percentile: dict[int, float]
    pixel: tuple[int, int] | None

def rain_at(grid, clim, lat, lon, when: date, windows, tolerance_days=0) -> PointRain
def rain_at_many(grid, clim, points: Sequence[tuple[str, float, float, date]], windows,
                 tolerance_days=0) -> list[PointRain]
def pair_rain_summary(grid, clim, lat, lon, year_from: int, year_to: int, window: int) -> dict
```

- Con `tolerance_days > 0`, `rain_at` evalúa `when − tol … when + tol` y se queda con el día de
  **mayor acumulado de la ventana más corta**. Así compensa el retraso del reporte SNGR. Guarda
  `used_date` para la trazabilidad.
- `pair_rain_summary` (para la muestra y el modelo) devuelve, para el periodo
  `[1 de enero de year_from, 1 de enero de year_to + 1)`, con el mismo periodo que usa
  `Analysis.pair_period`:
  `max_acc_mm`, `max_percentile`, `days_over_p95`, `total_mm` y `anomaly_pct`
  (total frente a la media del periodo base). Verificar en `gee/analysis.py` el periodo exacto
  y usar el mismo.
- Punto fuera de la grilla → todos los valores `nan` y `pixel = None`. Nunca lanzar excepción.

### 6.6 Resúmenes y entrada/salida

```python
def aoi_daily_mean(grid, aoi_mask) -> pd.Series                 # media diaria del cantón
def annual_summary(grid, clim, aoi_mask, years) -> pd.DataFrame  # mm, anomalía, días > P95
def monthly_climatology_table(clim, aoi_mask) -> pd.DataFrame
def episodes_to_csv(episodes) -> str
def point_rain_to_rows(rows: Sequence[PointRain]) -> list[dict]
def provenance(grid, clim, cfg) -> dict                          # para los JSON de trazabilidad
```

### 6.7 Comparación entre productos

```python
def product_agreement(a: RainGrid, b: RainGrid, aoi_mask_a, aoi_mask_b, window: int) -> dict
```

Correlación de Pearson y de Spearman de la media cantonal del acumulado de `window` días,
cociente de totales anuales y fracción de episodios de A con un episodio de B a ±2 días.
Alimenta la tabla de robustez de la app y del informe.

---

## 7. Fase P3 — Servicios, caché y precálculo

### 7.1 `app/services.py`

```python
@st.cache_data(show_spinner="Descargando lluvia satelital…", ttl=CACHE_TTL_S)
@store.disk_cached("lluvia_grilla")
def _rain_grid_year(product: str, aoi_key_geom: str, margin_km: float, year: int) -> RainGrid

def rain_grid(cfg: PrecipitationConfig, aoi_key: str, product: str | None = None,
              start_year: int | None = None, end_year: int | None = None) -> RainGrid

@st.cache_data(show_spinner=False, ttl=CACHE_TTL_S)
@store.disk_cached("lluvia_climatologia")
def _rain_climatology(product: str, aoi_key: str, margin_km: float,
                      base: tuple[int, int], windows: tuple[int, ...]) -> RainClimatology

def rain_climatology(cfg, aoi_key, product=None) -> RainClimatology
def rain_episodes(cfg, aoi_key, product=None) -> list[RainEpisode]   # sin caché en disco: es instantáneo
def rain_at_events(cfg, aoi_key, records: tuple[SngrRecord, ...]) -> list[dict]
def rain_annual(cfg, aoi_key, years: tuple[int, ...]) -> pd.DataFrame
```

Reglas:

- **Caché por año** (`_rain_grid_year`): cada año completo pasado se descarga una sola vez. El
  año en curso **no** se guarda en disco: tiene una clave distinta que incluye la fecha de hoy,
  para que se actualice a diario sin invalidar los años cerrados.
- La clave usa el AOI: pasar `aoi_key` (que ya identifica el AOI registrado) y obtener la
  geometría con `get_aoi(aoi_key)` dentro de la función, como hacen los demás servicios.
- `rain_grid` concatena los años con `RainGrid.concat`.
- Si un producto falla (sin acceso, colección retirada), `rain_grid` relanza un error claro;
  las vistas lo muestran con `st.warning` y siguen funcionando sin lluvia.

### 7.2 `precompute.py`

Nuevo paso después de los pares y antes de Wayback, con la opción `lluvia: bool = True`:

```python
if lluvia:
    pc = settings.precipitacion
    for prod in filter(None, (pc.producto_principal, pc.producto_control)):
        for year in range(pc.base_inicio, date.today().year):
            _timed(f"lluvia {prod} {year}",
                   lambda p=prod, y=year: services._rain_grid_year(p, aoi.key, pc.margen_grilla_km, y))
        _timed(f"climatología {prod}", lambda p=prod: services.rain_climatology(pc, aoi.key, p))
    _timed("episodios", lambda: services.rain_episodes(pc, aoi.key))
    if records:
        _timed("lluvia en eventos SNGR",
               lambda: services.rain_at_events(pc, aoi.key, tuple(sngr.select(records, sngr.MASS_MOVEMENT, 2010, 2100))))
```

En `cli.py`, en `cmd_precalcular` y en su parser, añadir `--sin-lluvia` y pasar
`lluvia=not args.sin_lluvia` a `precompute.run`.

---

## 8. Fase P4 — Línea de comandos

Subcomando `deslizamientos lluvia` con sub-subcomandos (`add_subparsers` dentro de `lluvia`):

| Comando | Qué hace | Salida |
|---|---|---|
| `lluvia descargar [--producto chirps] [--desde 2001] [--hasta 2026]` | Llena la caché de grillas y muestra la última fecha disponible | Caché en `resultados/precalculo/lluvia_grilla/` |
| `lluvia resumen [--producto ...]` | Totales anuales, anomalías, días > P95 y climatología mensual del cantón; acuerdo entre productos | `resultados/lluvia/resumen_anual.csv`, `climatologia_mensual.csv`, `acuerdo_productos.csv` |
| `lluvia episodios [--percentil 95] [--ventana 5] [--desde 2017]` | Detecta episodios y los cruza con los eventos SNGR (±3 días, ≤ 10 km del centroide o dentro del bbox) | `resultados/lluvia/episodios_<producto>.csv` y `.json` (trazabilidad) |
| `lluvia eventos [--desde 2010] [--hasta 2023]` | Lluvia de 3/5/10 días y percentiles en cada movimiento en masa SNGR, con los dos productos | `resultados/lluvia/lluvia_eventos_sngr.csv` |
| `lluvia muestra --muestra data/validacion/muestra_2019_2020.csv --desde 2019 --hasta 2020` | Añade a la muestra las columnas de lluvia del par (§10.2), sin tocar las etiquetas | Reescribe el CSV, como `enriquecer` |

Detalles:

- Cada CSV va acompañado de un JSON con `provenance(...)`: producto, ID de colección,
  periodo base, ventanas, percentil, convención de día, `provisional_from`, versión del paquete
  y fecha.
- Los mensajes siguen el estilo de los comandos actuales (`print` en español, `log.info` para
  el progreso).
- `lluvia eventos` usa `sngr.load_extract_file(settings.sngr.extract_path())` y
  `sngr.MASS_MOVEMENT`.
- El cruce episodio–SNGR se implementa en `domain/precipitation.py` como
  `match_episodes_events(episodes, records, max_days=3, max_km=10) -> list[dict]`, usando
  `sngr.haversine_m`.

---

## 9. Fase P5 — Interfaz (Streamlit)

### 9.1 `app/charts.py`

```python
def annual_rain_chart(df: pd.DataFrame, events_per_year: dict[int, int] | None) -> go.Figure
    # barras: mm/año por producto principal; línea punteada: media del periodo base;
    # eje secundario: nº de eventos SNGR por año (puntos)
def monthly_rain_chart(df: pd.DataFrame) -> go.Figure
    # barras mensuales (principal) y línea (control); muestra el régimen bimodal
def event_rain_chart(series: pd.Series, event_date: date, p95_daily: float | None,
                     windows: Sequence[int]) -> go.Figure
    # barras diarias de −30 a +10 días; línea vertical en la fecha del evento;
    # área sombreada en las ventanas de 3/5/10 días
```

Usar `_layout(...)` y la paleta existentes. Antes de escribir los gráficos, leer el skill
`dataviz` del entorno para respetar colores y accesibilidad.

### 9.2 Pestaña *Datos y método* (`views/data_method.py`)

Nueva subsección, después de "Cobertura de datos válidos" y antes de "Fuentes de datos
externas":

- `st.subheader("Precipitación (contexto)")`.
- Un párrafo de 2–3 líneas: qué producto se usa, su resolución, y que la lluvia es contexto y
  no filtro.
- `annual_rain_chart` con los años del periodo y los eventos SNGR por año.
- `monthly_rain_chart`.
- Tabla compacta por par de la serie (`ctx.pairs`): mm del año final, anomalía (%), días > P95 y
  máximo acumulado de 5 días. Si el par incluye el año en curso o días provisionales, marcarlo
  con "(provisional)".
- `st.expander("Acuerdo entre productos")`: tabla de `product_agreement`, con la nota de que
  ERA5-Land sobrestima los totales.
- En la tabla "Fuentes de datos externas y oficiales", añadir filas de CHIRPS, IMERG y
  ERA5-Land con el ID, la resolución y el uso.
- Todo dentro de `try/except` local: si la lluvia falla, `st.info("Lluvia no disponible: …")` y
  el resto de la pestaña sigue.

### 9.3 Pestaña *Contraste SNGR* (`views/sngr.py`)

En "Detalle por evento SNGR" (línea ~315), unir a la tabla actual las columnas
`lluvia_3d_mm`, `lluvia_5d_mm`, `lluvia_10d_mm`, `pct_5d` (producto principal) y
`pct_5d_control`. Debajo, una frase calculada: "El X % de los eventos supera el P80 de la lluvia
de 5 días de su lugar". Esa cifra debe coincidir con la que da `lluvia eventos` en la CLI.

### 9.4 Pestaña *Eventos conocidos* (modo avanzado, `views/events.py`)

1. Al elegir un evento, mostrar `event_rain_chart` con la serie del píxel del evento, y la
   lluvia de 3/5/10 días con sus percentiles en `st.metric`.
2. Nuevo origen de eventos: "Episodios de lluvia" junto a los actuales (CSV, SNGR). Cada
   episodio se convierte en `KnownEvent` (§11.2) y pasa al mismo `services.event_analysis`.
3. Un control `st.slider` para `pre_days` / `post_days` de ese análisis (por defecto 60/60 para
   episodios), sin modificar `[eventos]` de `config.toml`.

### 9.5 *Resumen* (`views/summary.py`), opcional

En "3. Comparación de área candidata por par", añadir una columna "Lluvia (anomalía %)" por
par. Solo si no recarga la vista; si `rain_annual` no está en caché, omitir la columna.

### 9.6 Cosas que no cambian

- Las 5 pestañas del modo normal y su orden.
- La ficha metodológica 🔒 (la lluvia no forma parte del método congelado).
- Los mapas: no se añade capa de lluvia en esta versión. Una capa de 5 km sobre polígonos de
  10 m confunde más de lo que aclara; se puede reconsiderar después.

---

## 10. Fase P6 — Lluvia en eventos SNGR y en la muestra

### 10.1 Eventos SNGR

- `rain_at_events` devuelve por evento: `id`, `fecha`, `tipo`, `parroquia`, `lat`, `lon`,
  `used_date`, y para cada producto `{prod}_{w}d_mm` y `{prod}_{w}d_pct` con `w` en
  `ventanas_dias`.
- Usa `tolerancia_evento_dias` (1 por defecto).
- **Prueba de regresión** con la viabilidad: con `tolerancia = 0` y CHIRPS, la mediana de
  `chirps_5d_mm` de los 93 eventos debe quedar en 45 ± 5 mm. Las diferencias aceptables
  vienen del día nativo y del píxel elegido.
- Repetir el análisis de viabilidad (eventos frente a 10 fechas de control por punto, AUC
  global y AUC con controles de diciembre a mayo) como función
  `event_vs_control_auc(grid, clim, records, n_controls=10, seed=42)` en
  `domain/precipitation.py`. Así el resultado queda reproducible dentro del paquete. Usa
  `sklearn.metrics.roc_auc_score` (ya es dependencia).

### 10.2 Muestra de validación

Nuevas columnas de atributos, calculadas en local a partir de la grilla y **sin Earth Engine
por punto**:

| Columna | Definición |
|---|---|
| `rain5_max_pair` | Máximo acumulado de 5 días (mm) en el periodo del par, píxel del punto |
| `rain5_pct_max_pair` | Percentil de ese máximo respecto al periodo base del píxel |
| `rain_days_p95_pair` | Días del periodo del par con acumulado de 5 días > P95 |
| `rain_anom_pair` | Total del año final del par frente a la media base (%) |

Cambios:

- `domain/validation.py`: añadir los nombres a la lista de atributos (la tupla de las líneas
  ~77–98) para que `samples_to_csv` / `samples_from_csv` los conserven.
- `gee/validation.py::enrich_samples`: al final, si la grilla está disponible, calcular estas
  columnas con `pair_rain_summary`. Se activa con un argumento nuevo `rain: RainContext | None =
  None`, por defecto `None`, para no cambiar el comportamiento actual.
- `cmd_lluvia_muestra` (P4) solo añade estas columnas; **no** vuelve a llamar a Earth Engine
  para los demás atributos ni toca `etiqueta`, `particion` ni `notas`.
- Verificar con una prueba que el CSV resultante tiene las mismas filas, las mismas etiquetas y
  el mismo orden.

---

## 11. Fase P7 — Análisis por episodio de lluvia (T27)

### 11.1 Objetivo

Comprobar si detectar con ventanas cortas alrededor de un episodio de lluvia extrema mejora la
precisión frente a las medianas anuales. La literatura reporta precisiones de 45–69 % en ese
escenario (Notti et al., 2023).

### 11.2 Episodio → `KnownEvent`

```python
def episode_to_event(ep: RainEpisode, radius_km: float | None = None) -> KnownEvent:
    # name = f"Lluvia {ep.peak_date:%Y-%m-%d} ({ep.peak_mm:.0f} mm/{ep.window} d, P{ep.peak_percentile:.0f})"
    # date = ep.end (último día sobre el umbral)
    # lat/lon = centroide; radius_km = máx(5, semidiagonal del bbox) limitado a 15 km
    # source = f"Episodio {ep.id}, {ep.product}"
```

Va en `domain/precipitation.py` e importa `KnownEvent` de `domain/events.py`. El radio queda
entre 5 y 15 km, dentro de la validación de `KnownEvent` (≤ 50 km).

### 11.3 Selección de episodios a analizar

1. Episodios de 2018 en adelante (hay Sentinel-2 desde 2017; `S2_FIRST_YEAR` en `events.py`).
2. Ordenar por `peak_percentile` y número de eventos SNGR asociados (§8,
   `match_episodes_events`).
3. **Casos prioritarios:** diciembre de 2023 en Intag (31 eventos SNGR ese año), el episodio
   con más eventos de 2021 y el de 2017 si las imágenes lo permiten. Además, **2 episodios
   fuertes sin eventos SNGR** como control: miden falsos positivos cuando no hubo reportes.

### 11.4 Procedimiento por episodio

1. Ventanas con `event_windows` y `EventsConfig(pre_days=60, post_days=60, gap_days=5)`
   (60 días como punto de partida; probar 90 si hay pocas escenas limpias).
2. Ejecutar `services.event_analysis` (ya hace Sentinel-2 y Sentinel-1). Registrar:
   escenas pre/post, fracción limpia, área candidata en el radio, eventos SNGR del episodio a
   ≤ 200 m de un candidato y controles al azar en el mismo radio
   (`gee/validation.control_hits`, reutilizado).
3. Comparar con el par anual que contiene el episodio (`bracketing_pair`) en la misma zona:
   área candidata, eventos SNGR detectados y razón frente al azar.
4. Fotointerpretación: sortear 30 puntos estratificados (candidato del episodio / no
   candidato) **en una muestra nueva**, `data/validacion/muestra_episodio_<fecha>.csv`, con el
   mismo flujo de etiquetado ciego (`draw_sample`, KML, Wayback). Nunca reutilizar puntos de
   `prueba`.
5. Salida: `resultados/lluvia/episodios_analisis.csv` y una sección en el informe de
   resultados.

### 11.5 Consideración metodológica

Los umbrales de B / B2 se calibraron con **medianas anuales**. En ventanas de 60 días el ruido
de ΔNDVI es distinto, pero el umbral adaptativo por pendiente (σ medido en cada caso) lo
compensa en parte. Los resultados por episodio se reportan como **exploratorios** hasta tener
la muestra propia etiquetada. No se ajusta ningún parámetro mirando eventos SNGR (advertencia
de la v0.6 del README).

---

## 12. Fase P8 — Lluvia como variable del modelo (experimento)

### 12.1 Hipótesis

La lluvia extrema del año del par en el lugar del candidato aumenta la probabilidad de que el
candidato sea un deslizamiento.

### 12.2 Riesgo principal

Con píxeles de 5–11 km, los candidatos de una misma zona comparten el valor. La variable puede
actuar como proxy de "Intag frente a Andes", algo que ya captan la elevación y el NDVI previo.
Con 14 positivos, el riesgo de sobreajuste es alto.

### 12.3 Implementación

- `domain/ml.py`: definir
  `RAIN_FEATURES = ("rain5_max_pair", "rain5_pct_max_pair", "rain_days_p95_pair")`. **No**
  añadirlas a `MODEL_FEATURES`: el modelo vigente y su `.pkl` no cambian. Las funciones ya
  aceptan `features: Sequence[str]`, así que el experimento pasa
  `MODEL_FEATURES + RAIN_FEATURES`.
- `score_polygon_features` usa `model_bundle["features"]`, así que un modelo futuro con lluvia
  necesitará esas propiedades en los polígonos. Si el experimento se adopta, añadir el cálculo
  en `services.candidate_features` (búsqueda local por centroide, sin Earth Engine) y subir
  `STORE_VERSION` solo si cambia el contenido de `poligonos`. Si no se adopta, no tocar los
  polígonos.
- Script `resultados/experimentos/fase4_lluvia.py`, con la misma estructura que
  `fase3_modelo.py`:
  1. cargar la muestra enriquecida (§10.2);
  2. variantes: (a) `MODEL_FEATURES`; (b) `+ RAIN_FEATURES`; (c) solo `rain5_pct_max_pair`
     añadida (la más robusta frente al sesgo de ERA5 y a las diferencias regionales);
  3. validación cruzada **espacial por bloques** sobre `calibracion`, con las mismas semillas y
     bloques que en la fase 3;
  4. métricas: AP, P@10 e importancia por permutación; dependencia parcial de
     `rain5_pct_max_pair`;
  5. control de proxy: correlación de Spearman de cada variable de lluvia con `elevation` y
     `NDVI_pre`; si |ρ| > 0,7, declararla redundante.

### 12.4 Regla de decisión (fijada antes de ejecutar)

- Adoptar solo si AP sube ≥ 0,03 en la validación cruzada espacial **y** no empeora P@10
  **y** la variable no es redundante según §12.3, paso 5.
- Si se adopta: congelar el modelo, evaluarlo **una sola vez** en `prueba` y registrarlo.
- Si no se adopta: registrar el resultado negativo con `decision = descartado`. También es un
  resultado.

### 12.5 Registro

Una fila por variante en `resultados/experimentos/registro.csv`, con las columnas de
`REGISTRY_COLUMNS` y los identificadores `F4-LLUVIA-a-cal`, `F4-LLUVIA-b-cal` y
`F4-LLUVIA-c-cal`. Los campos `commit`, `hipotesis` y `nota` deben indicar el producto y el
periodo base. Añadir `resultados/experimentos/resumen_fase4.md`.

---

## 13. Fase P9 — Validación con estaciones INAMHI (opcional)

Solo si se consiguen datos de estaciones. Candidatas: estaciones de Intag (Apuela, García
Moreno, Peñaherrera) y de la zona andina (Cotacachi, Otavalo).

1. Solicitar al INAMHI las series diarias de 2001 a 2025 de las estaciones dentro del cantón o a
   menos de 15 km. Guardarlas en `data/externas/inamhi/` con un `LEEME.md` de origen y licencia.
2. Función `station_comparison(grid, stations_df) -> pd.DataFrame`: para cada estación y
   producto, sesgo relativo, correlación diaria y de 5 días, POD/FAR de días > P95 y totales
   anuales.
3. Si CHIRPS e IMERG difieren mucho de las estaciones en Intag, documentarlo como limitación y,
   si hay ≥ 3 estaciones, valorar una corrección de sesgo por cociente mensual (fuera de esta
   versión).

---

## 14. Plan de pruebas

### 14.1 Unitarias (`tests/test_precipitation.py`, sin red)

Datos: `tests/data/lluvia_mini.npz`, una grilla sintética de 3 × 4 píxeles y 3 años con
patrones conocidos (días secos, un episodio fijo, un hueco de `nan`).

| Prueba | Comprueba |
|---|---|
| `test_rain_grid_validates_shapes_and_order` | Formas incoherentes, lats no decrecientes o fechas con huecos lanzan `ValueError` |
| `test_pixel_index_inside_edge_outside` | Centro, borde y fuera de la grilla (`None`) |
| `test_rolling_sum_matches_pandas` | Igualdad con `pd.Series.rolling` en datos aleatorios con semilla |
| `test_rolling_sum_propagates_nan` | Un `nan` invalida las `window` sumas que lo incluyen |
| `test_climatology_quantiles_monotonic` | Los cuantiles no decrecen; P0 = mínimo, P100 = máximo |
| `test_percentile_of_zero_with_ties` | 0 mm con 60 % de días secos → percentil ≈ 30 |
| `test_detect_episodes_finds_injected_episode` | El episodio sintético se detecta con sus fechas exactas |
| `test_detect_episodes_merge_gap` | Dos picos separados por 2 días se fusionan con `merge_gap_days = 3` y no con 1 |
| `test_detect_episodes_min_pixels` | Un pico en 1 píxel no cuenta con `min_pixels = 2` |
| `test_rain_at_tolerance_picks_max` | Con tolerancia 1 elige el día de mayor acumulado y fija `used_date` |
| `test_rain_at_outside_grid_returns_nan` | Sin excepción y `pixel = None` |
| `test_pair_rain_summary_period` | Usa el mismo periodo que `Analysis.pair_period` |
| `test_imerg_local_day_aggregation` | Función pura `aggregate_halfhourly(times_utc, values, utc_offset=-5)`: 48 pasos → 1 día local; un día con 47 pasos → `nan` |
| `test_episode_to_event_valid` | El `KnownEvent` resultante pasa sus validaciones y el radio está entre 5 y 15 km |
| `test_match_episodes_events` | Distancia y desfase de días |
| `test_episodes_csv_roundtrip` | Ida y vuelta CSV sin pérdida |
| `test_provenance_fields` | El JSON contiene producto, colección, base, ventanas, percentil y convención de día |
| `test_event_vs_control_auc_deterministic` | Misma semilla, mismo AUC |

Para poder probarla sin Earth Engine, la agregación de IMERG se escribe como función pura en
`domain/precipitation.py`. `gee/precipitation.py` la replica con operaciones de Earth Engine, y
la prueba de integración (§14.3) comprueba que ambas coinciden.

### 14.2 Configuración, caché y CLI

- `test_config.py` y `test_store.py`: ver §4.4.
- CLI: con `monkeypatch` reemplazar `services.rain_grid` por la grilla mini y ejecutar
  `lluvia eventos` y `lluvia episodios` en un `tmp_path`. Comprobar las columnas del CSV y la
  existencia del JSON de trazabilidad.
- `lluvia muestra`: mismas filas, etiquetas y orden; solo se añaden las 4 columnas.

### 14.3 Integración con Earth Engine (`tests/test_gee_integration.py`, marca `gee`)

| Prueba | Comprueba |
|---|---|
| `test_chirps_year_grid_sane` | 2020: sin negativos; total cantonal entre 1000 y 2500 mm; ≤ 2 % de `nan` dentro del AOI |
| `test_imerg_local_day_matches_pure_function` | Un día de un píxel: la suma de Earth Engine coincide con `aggregate_halfhourly` (± 0,01 mm) |
| `test_era5_units_mm` | 2020: total entre 2000 y 6000 mm (confirma ×1000 y deja constancia del sesgo) |
| `test_products_agree_roughly` | Correlación de la media cantonal de 5 días, CHIRPS frente a IMERG, en 2019–2020: > 0,5 |
| `test_latest_date_recent` | `latest_date("imerg")` está a menos de 120 días de hoy |

### 14.4 Regresión con la viabilidad

`test_rain_events_regression` (marca `gee` o con un fixture CSV guardado): la mediana de
`chirps_5d_mm` en los eventos es 45 ± 5 mm y el AUC global de 5 días es ≥ 0,75.

### 14.5 Interfaz (`tests/test_app_ui.py`)

Con `streamlit.testing.v1.AppTest` (si ya se usa) y servicios simulados:

- *Datos y método* muestra el subtítulo "Precipitación (contexto)" y dos gráficos;
- si `rain_grid` lanza una excepción, la pestaña muestra `st.info` y sigue dibujando el resto;
- el modo normal sigue teniendo exactamente 5 pestañas.

### 14.6 Calidad

`ruff check` y `ruff format --check` sin errores, y `pytest` completo en verde (sin `-m gee`).
Las pruebas `gee` se ejecutan con `EE_PROJECT=galapagossafe`.

---

## 15. Documentación y trazabilidad

1. **README.md**: nueva sección "Precipitación satelital (v2.1)" con qué productos se usan y
   para qué, los comandos `deslizamientos lluvia ...`, las salidas y las limitaciones. Subir la
   versión en `pyproject.toml` a `2.1.0`.
2. **GUIA_DE_USO.md**: en lenguaje sencillo, dónde ver la lluvia en la app y cómo leer el
   percentil ("P95 = solo el 5 % de los días llovió más en ese lugar").
3. **revision.md**: marcar T28 como implementada, T27 como en curso o implementada según P7, y
   añadir a la tabla de fuentes las versiones exactas de las colecciones.
4. **`resultados/lluvia/LEEME.md`**: descripción de cada CSV y JSON, columnas y unidades.
5. **`resultados/fuentes_externas/viabilidad_precipitacion.md`**: enlazar este plan y, al
   terminar, los resultados reproducidos con el paquete.
6. **Notebook v3**: celda opcional con la lluvia del par analizado (solo lectura de servicios).
7. **Citas** para el informe: Funk et al. (2015) para CHIRPS; Huffman et al. (IMERG V07,
   documento técnico de la NASA); Muñoz Sabater et al. (2021) para ERA5-Land; Notti et al.
   (2023) para el diseño por evento.

---

## 16. Cronograma y dependencias

| Fase | Contenido | Depende de | Esfuerzo estimado |
|---|---|---|---|
| P0 | Configuración y huella de caché | — | 0,5 día |
| P1 | `gee/precipitation.py` | P0 | 1 día |
| P2 | `domain/precipitation.py` y pruebas unitarias | P0 (se puede hacer en paralelo con P1 usando la grilla mini) | 1,5 días |
| P3 | Servicios y precálculo | P1, P2 | 0,5 día |
| P4 | CLI | P3 | 0,5 día |
| P5 | Interfaz | P3 | 1 día |
| P6 | Eventos SNGR y muestra | P3 | 0,5 día |
| P7 | Análisis por episodio (incluye etiquetar ~30 puntos por episodio) | P4, P6 | 2–3 días (más el tiempo de etiquetado) |
| P8 | Experimento ML | P6 | 1 día |
| P9 | Estaciones INAMHI | Datos del INAMHI | 1 día cuando lleguen |
| Doc | Documentación y cierre | Todas | 0,5 día |

**Ruta mínima útil** (contexto y eventos SNGR): P0 → P1 + P2 → P3 → P4 → P6 → P5, unos 5 días.
P7 y P8 son la parte de investigación y se pueden hacer después sin bloquear lo anterior.

---

## 17. Riesgos y mitigaciones

| Riesgo | Efecto | Mitigación |
|---|---|---|
| Añadir `[precipitacion]` invalida toda la caché | Horas de Earth Engine recalculando | Exclusión en `_jsonable` (§4.3) y prueba de huella estable |
| `getRegion` excede límites | La descarga falla | División automática por semestre; margen de grilla configurable |
| IMERG reciente no es *Final* | Valores provisionales mezclados con definitivos | `provisional_from` en `RainGrid`; marca "(provisional)" en la app; el periodo base solo usa años cerrados |
| Desfase de día (CHIRPS/ERA5 frente a fecha local SNGR) | Acumulados corridos un día | Acumulados ≥ 3 días y tolerancia ±1 día con `used_date` registrado |
| ERA5-Land con sesgo húmedo ×2,4 | Totales absolutos engañosos | Solo percentiles y anomalías; no figura como principal |
| Subestimación de la lluvia orográfica en Intag | Episodios no detectados en la vertiente occidental | Percentiles por píxel (relativos); producto de control; validación INAMHI (P9) |
| Lluvia como proxy regional en el modelo | Sobreajuste o falsa mejora | Regla de decisión previa, control de correlación, validación cruzada espacial, `prueba` intacta |
| Resultados por episodio sin referencia propia | Conclusiones no validadas | Muestra nueva por episodio y etiquetado ciego; se reportan como exploratorios |
| Ajustar parámetros mirando SNGR | Pérdida de independencia | Parámetros de episodio fijados en `config.toml` antes de mirar resultados; la SNGR se usa solo para describir |
| Cambio de versión de una colección (p. ej. IMERG V08) | Huellas antiguas o datos distintos | El ID de colección forma parte de la clave de caché y de la trazabilidad; actualizar con una versión nueva |

---

## 18. Criterios de aceptación

1. `deslizamientos lluvia descargar` completa la descarga 2001–2025 de CHIRPS e IMERG sin
   errores y una segunda ejecución sale toda de la caché (< 10 s).
2. Las huellas de los precálculos existentes no cambian (prueba en verde y la app abre sin
   recalcular).
3. `deslizamientos lluvia eventos` reproduce la viabilidad: mediana de 45 ± 5 mm en 5 días con
   CHIRPS y AUC ≥ 0,75.
4. `deslizamientos lluvia episodios` lista un episodio en diciembre de 2023 con eventos SNGR
   asociados en Intag. Si no lo hace, documentar por qué antes de continuar con P7.
5. La app muestra la lluvia en *Datos y método* y en *Contraste SNGR*, mantiene 5 pestañas en
   modo normal y sigue funcionando si la lluvia falla.
6. La muestra enriquecida conserva filas, etiquetas, particiones y orden.
7. El experimento P8 queda registrado en `registro.csv` con su decisión, sin haber tocado
   `prueba` antes de congelar.
8. `ruff` y `pytest` en verde; pruebas `gee` en verde con `EE_PROJECT`.
9. Toda salida CSV tiene su JSON de trazabilidad.

---

## 19. Lista de verificación final

- [ ] P0 · `PrecipitationConfig` y `[precipitacion]` en `config.toml`
- [ ] P0 · Exclusión de `precipitacion` en `store._jsonable` y prueba de huella estable
- [ ] P0 · Revisados `sidebar.py`, el candado 🔒 y `_only`
- [ ] P1 · `gee/precipitation.py` con los tres productos, grilla nativa, día local de IMERG y reintentos
- [ ] P1 · Convenciones de día y run de IMERG anotadas en el docstring
- [ ] P2 · `RainGrid`, `rolling_sum`, `climatology`, `percentile_of`
- [ ] P2 · `detect_episodes`, `rain_at`, `pair_rain_summary`, `product_agreement`
- [ ] P2 · `aggregate_halfhourly`, `episode_to_event`, `match_episodes_events`, `event_vs_control_auc`
- [ ] P3 · Servicios con caché por año (año en curso sin disco) y paso de precálculo con `--sin-lluvia`
- [ ] P4 · `lluvia descargar | resumen | episodios | eventos | muestra` con JSON de trazabilidad
- [ ] P5 · Gráficos y subsecciones en *Datos y método*, *Contraste SNGR* y *Eventos conocidos*
- [ ] P6 · Lluvia en eventos SNGR (regresión con la viabilidad) y 4 columnas en la muestra
- [ ] P7 · Episodios prioritarios analizados, muestra propia sorteada y etiquetada, resultados exploratorios
- [ ] P8 · `fase4_lluvia.py`, filas en `registro.csv` y `resumen_fase4.md`
- [ ] P9 · (Opcional) Comparación con estaciones INAMHI
- [ ] Pruebas unitarias, de integración, de regresión y de interfaz en verde; `ruff` limpio
- [ ] README, GUIA_DE_USO, revision.md, `resultados/lluvia/LEEME.md` y versión 2.1.0
