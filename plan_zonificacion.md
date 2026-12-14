# Plan de implementación: zonificación del cantón y comparación de métodos — Cotacachi

**Versión:** 1.0 · **Fecha:** 9 de diciembre de 2026 · **Base:** app v2.1.0 (con precipitación,
`plan_precipitacion.md`) · **Relación con `revision.md`:** extiende el umbral adaptativo por
pendiente (v0.6) a un umbral por **zona × pendiente**.

Este documento describe, paso a paso, cómo:

1. dividir el cantón en zonas homogéneas con **varios métodos** (k-means, GMM, Ward con
   contigüidad, SKATER, REDCAP, max-p y superpíxeles SNIC);
2. **compararlos con criterios fijados de antemano** y elegir el que mejor se adapte al proyecto;
3. integrar la zonificación elegida en la detección (variante nueva `B2Z`);
4. verificar, **sin etiquetas**, que el umbral de `B2Z` es **más coherente entre zonas** que el
   de `B2` (mismo significado estadístico en todo el cantón).

> **Alcance de la evaluación (decisión del 9 de diciembre de 2026).** En esta versión **no se
> etiquetan puntos nuevos**. La evaluación de `B2Z` se limita a comprobar la coherencia del
> umbral entre zonas con datos de ruido de ΔNDVI (§12). Con eso **no se puede afirmar** que
> `B2Z` sea más preciso ni más exhaustivo que `B2`; esa validación con fotointerpretación queda
> como trabajo futuro, descrita en el [Anexo A](#anexo-a--trabajo-futuro-validación-con-etiquetas).

> **Regla de independencia (obligatoria).** La muestra `data/validacion/muestra_2019_2020.csv`
> (160 puntos), sus etiquetas, su partición y los experimentos que dependen de ellas
> (`registro.csv`, `modelo_probabilidad.pkl`) **no se usan** en ninguna parte de este plan:
> ni para definir zonas, ni para elegir el método, ni para ajustar parámetros, ni para evaluar.
> Si en el futuro se sortea una muestra nueva (Anexo A), lo único que se hará con la de 160
> puntos es **excluir sus ubicaciones**, para que el intérprete no reconozca sitios ya vistos.

---

## Índice

0. [Resumen y alcance](#0-resumen-y-alcance)
1. [Qué parámetros se ajustan por zona y cuáles no](#1-qué-parámetros-se-ajustan-por-zona-y-cuáles-no)
2. [Diseño general](#2-diseño-general)
3. [Fase Z0 — Preparación: dependencias, configuración y protocolo](#3-fase-z0--preparación-dependencias-configuración-y-protocolo)
4. [Fase Z1 — Unidades base (malla)](#4-fase-z1--unidades-base-malla)
5. [Fase Z2 — Variables por celda](#5-fase-z2--variables-por-celda)
6. [Fase Z3 — Preprocesamiento de variables](#6-fase-z3--preprocesamiento-de-variables)
7. [Fase Z4 — Métodos de zonificación](#7-fase-z4--métodos-de-zonificación)
8. [Fase Z5 — Posprocesamiento común](#8-fase-z5--posprocesamiento-común)
9. [Fase Z6 — Criterios de comparación (sin etiquetas)](#9-fase-z6--criterios-de-comparación-sin-etiquetas)
10. [Fase Z7 — Selección del método y congelamiento](#10-fase-z7--selección-del-método-y-congelamiento)
11. [Fase Z8 — Integración en la detección (variante B2Z)](#11-fase-z8--integración-en-la-detección-variante-b2z)
12. [Fase Z9 — Evaluación de la coherencia del umbral (sin etiquetas)](#12-fase-z9--evaluación-de-la-coherencia-del-umbral-sin-etiquetas)
13. [Fase Z10 — Interfaz y línea de comandos](#13-fase-z10--interfaz-y-línea-de-comandos)
14. [Estructura de código y firmas](#14-estructura-de-código-y-firmas)
15. [Plan de pruebas](#15-plan-de-pruebas)
16. [Salidas, trazabilidad y documentación](#16-salidas-trazabilidad-y-documentación)
17. [Cronograma y dependencias](#17-cronograma-y-dependencias)
18. [Riesgos y mitigaciones](#18-riesgos-y-mitigaciones)
19. [Criterios de aceptación](#19-criterios-de-aceptación)
20. [Lista de verificación final](#20-lista-de-verificación-final)
21. [Referencias](#21-referencias)
- [Anexo A — Trabajo futuro: validación con etiquetas](#anexo-a--trabajo-futuro-validación-con-etiquetas)

---

## 0. Resumen y alcance

**Problema.** Cotacachi (1 865 km²) va desde ~200 m en la zona subtropical de García Moreno
hasta 4 939 m en el volcán, con dos vertientes muy distintas: la occidental (Intag), húmeda y
nublada, y la oriental (hoya interandina), más seca y agrícola. El ruido de ΔNDVI en vegetación
estable ya varía a la mitad entre terreno plano y laderas fuertes (σ de 0,046 a 0,023 en
`resultados/experimentos/sigmas_2019_2020.json`). Es esperable que también varíe entre zonas, y
que un umbral `−k·σ(pendiente)` único para todo el cantón sea demasiado laxo en unas zonas y
demasiado estricto en otras.

**Objetivo.** Encontrar la zonificación que mejor explique esa variación y usarla para que el
umbral se adapte por **zona × pendiente**.

**Fuera de alcance de esta versión.**

- Parámetros distintos por zona que se calibren con etiquetas (pendiente mínima, NDVI previo,
  ΔBSI, `k`, corte del modelo ML). Necesitan positivos confirmados por zona; se reconsideran
  tras la validación con etiquetas (Anexo A).
- **Etiquetar puntos nuevos** (fotointerpretación) y, por tanto, medir precisión,
  exhaustividad o F1 de `B2Z`. Queda como trabajo futuro (Anexo A).
- Cambiar `variant_mode` por defecto. `B` y `B2` siguen exactamente iguales; `B2Z` es opcional
  y se presenta como **umbral más coherente, con precisión aún no verificada**.
- Unidades de ladera (*slope units*) como unidad de mapeo de los candidatos.

---

## 1. Qué parámetros se ajustan por zona y cuáles no

| Parámetro | ¿Por zona? | Cómo se fija | Por qué |
|---|---|---|---|
| σ del ruido de ΔNDVI (umbral adaptativo) | **Sí** | Medido en cada par, con vegetación estable de la zona × clase de pendiente | No necesita etiquetas: es estadística del ruido con millones de píxeles |
| `k` (múltiplo de σ) y `adaptive_min_drop` | No | Se mantienen los de B2 (5,5 y −0,15) | Cambiarlos por zona sería calibrar con etiquetas |
| Pendiente mínima, NDVI previo, ΔBSI, unidad mínima | No | Los de B2 | Ídem |
| `min_obs` (observaciones limpias) | Opcional (experimento Z-E2, §11.6) | Percentil de `n_obs` por zona | Justificable sin etiquetas: depende de la nubosidad de cada zona |
| Filtros contextuales (cultivos, quemas, agua) | No (ya son espaciales por naturaleza) | Los de B2 | Ya se aplican donde corresponde |

---

## 2. Diseño general

```
                ┌──────────────── Z1 Malla de 1 km (y 500 m para sensibilidad) ────────────────┐
                │                                                                              │
Earth Engine ── Z2 Variables por celda: terreno, clima (CHIRPS), nubes, vegetación, cobertura, vertiente
                │
             Z3 Preprocesamiento: recorte de extremos, escalado robusto, pesos por grupo, PCA
                │
             Z4 Métodos (cada uno con su rejilla de parámetros y 20 semillas cuando aplica)
                │   R0 manual (vertiente + altitud) · R1 sin zonas (solo pendiente)
                │   M1 k-means · M2 GMM · M3 Ward+contigüidad · M4 SKATER · M5 REDCAP
                │   M6 max-p · M7 SNIC + Ward
                │
             Z5 Posprocesamiento común: contigüidad, área mínima, fusión de fragmentos
                │
             Z6 Criterios SIN etiquetas: homogeneidad, forma, estabilidad,
                │   UTILIDAD PARA EL RUIDO DE ΔNDVI (criterio principal), interpretabilidad, costo
                │
             Z7 Selección con reglas pre-registradas → zonas_v1.geojson congelado (SHA-256)
                │
             Z8 Detección B2Z: σ por zona × pendiente, con transición suave en los bordes
                │
             Z9 Coherencia del umbral SIN etiquetas, en pares de RESERVA: B2Z vs B2
                (k efectivo por celda, falsas alarmas en píxeles estables, bordes, área, SNGR descriptiva)

  ··· Trabajo futuro (Anexo A): muestra nueva por zona → etiquetado ciego → precisión B2Z vs B2
```

**Partición de los pares de años (para no evaluar con lo mismo que se usó para elegir):**

| Uso | Pares | Dónde se usan |
|---|---|---|
| Entrenamiento | 2018→2019, 2019→2020, 2020→2021 | Estimar σ por zona × pendiente al comparar métodos (§9.4) |
| Validación | 2021→2022, 2022→2023 | Medir la transferencia y la uniformidad para **elegir** el método (§9.4, §10) |
| **Reserva** | 2023→2024, 2024→2025 | **Solo** en la evaluación final de coherencia (§12). No se miran antes de congelar las zonas |

Si algún par no es utilizable por cobertura (`domain/quality.py`), el protocolo (§3.3) lo
documenta y fija el reemplazo **antes** de ejecutar.

Principios:

- **Las zonas se definen solo con variables físicas.** Nada derivado de la detección
  (candidatos, ΔNDVI), de deslizamientos (SNGR, inventarios, susceptibilidad IIGE) ni de
  etiquetas.
- **El método se elige con criterios sin etiquetas, fijados antes de ejecutar** (§3.3).
- **La evaluación final usa datos que no se miraron antes:** los pares de años de reserva
  (2023→2024 y 2024→2025), que solo se leen después de congelar las zonas. No se etiquetan
  puntos (Anexo A).

---

## 3. Fase Z0 — Preparación: dependencias, configuración y protocolo

### 3.1 Dependencias

| Paquete | Uso | Estado |
|---|---|---|
| `scikit-learn` 1.9.1 | k-means, GMM, Ward con contigüidad, PCA, métricas | Ya instalado |
| `scipy` | Matrices dispersas de vecindad, componentes conexos | Ya instalado |
| `geopandas`, `shapely` | Malla, geometrías y exportación GeoJSON | Ya instalados |
| `pygeoda` | SKATER, REDCAP, max-p (y SCHC) con una sola librería | **Nuevo**, opcional |
| `spopt` + `libpysal` | Alternativa para SKATER y max-p si `pygeoda` falla en Windows | **Nuevo**, solo si hace falta |

Pasos:

1. Añadir a `pyproject.toml` un extra opcional; la app no lo necesita:
   ```toml
   [project.optional-dependencies]
   zonas = ["pygeoda>=0.1"]          # fijar la versión exacta tras instalar
   zonas-alt = ["spopt>=0.6", "libpysal>=4.10"]
   ```
2. Instalar con `pip install -e .[zonas]` en `.venv` y comprobar con `help(pygeoda.skater)`,
   `help(pygeoda.redcap)` y `help(pygeoda.maxp_tabu)` los **nombres exactos de los argumentos**
   (número de zonas, pesos, variable de límite, mínimo, semilla, método de enlace). Anotarlos
   en el docstring de `domain/zoning_methods.py`.
3. Si `pygeoda` no instala, usar `spopt` (`Skater` con `floor`, `MaxPHeuristic` con
   `threshold`). REDCAP no está en `spopt`: en ese caso se implementa como SCHC/Ward con
   contigüidad (M3) y se documenta que REDCAP no se pudo comparar.
4. Importar estas librerías **solo dentro** de las funciones que las usan, para que la app y
   las pruebas funcionen sin ellas (`pytest.importorskip`).

### 3.2 Configuración: sección nueva

En `config.toml`:

```toml
[zonificacion]
# Umbral adaptativo por zona × pendiente (variante B2Z). "ninguna" = comportamiento actual.
modo = "ninguna"                          # "ninguna" | "zonas"
archivo = "data/zonas/zonas_v1.geojson"   # zonificación congelada (Z7)
campo_zona = "zona"                       # atributo entero 1..K
sigma_min_pixeles = 2000                  # píxeles estables mínimos por celda zona×pendiente
transicion_m = 1000                       # ancho de la mezcla suave de σ en los bordes (0 = sin mezcla)
```

En `config.py`:

```python
@dataclass(frozen=True)
class ZoningConfig:
    modo: str = "ninguna"
    archivo: str = "data/zonas/zonas_v1.geojson"
    campo_zona: str = "zona"
    sigma_min_pixeles: int = 2000
    transicion_m: float = 1000.0

    def __post_init__(self) -> None:
        _check(self.modo in ("ninguna", "zonas"), "modo inválido")
        _check(self.sigma_min_pixeles >= 100, "sigma_min_pixeles ≥ 100")
        _check(0 <= self.transicion_m <= 5000, "transicion_m en [0, 5000]")

    def path(self) -> Path: ...         # relativo a PROJECT_ROOT, como SngrConfig.extract_path
    def file_sha256(self) -> str | None: ...   # huella del archivo de zonas (None si no existe)
```

Añadir `zonificacion: ZoningConfig = field(default_factory=ZoningConfig)` a `Settings` y
aceptar `variant_mode = "B2Z"` en `DetectionConfig.__post_init__`.

**Huella de caché (`store._jsonable`).** Mismo patrón que `precipitacion`:

- si `zonificacion.modo == "ninguna"` **y** `variant_mode != "B2Z"`, omitir el campo, de modo
  que los precálculos existentes no se invaliden;
- en otro caso, incluir la sección **y** `file_sha256()`: si cambia el archivo de zonas, cambia
  la huella aunque la ruta sea la misma.

Revisar el candado 🔒/⚠️: `[zonificacion]` no debe disparar el aviso de la línea base mientras
`modo = "ninguna"`.

### 3.3 Protocolo pre-registrado

Antes de calcular ninguna zonificación, crear `resultados/zonificacion/protocolo.json` con:

- variables y grupos (§5), preprocesamiento (§6), métodos y rejillas de parámetros (§7);
- criterios, umbrales eliminatorios, pesos del puntaje y regla de desempate (§9 y §10);
- pares de años de entrenamiento, validación y **reserva** (§2);
- métricas, umbrales y regla de decisión de la evaluación de coherencia (§12.5 y §12.6);
- semilla maestra (`20261209`).

Guardar su SHA-256 en `protocolo.sha256` y registrar en el informe la fecha de creación. Si algo
cambia después de ver resultados, se crea `protocolo_v2.json` explicando el motivo; el original
no se edita.

---

## 4. Fase Z1 — Unidades base (malla)

### 4.1 Malla principal

- Malla **cuadrada de 1 km** en `EPSG:32617` (UTM 17N, la `WORKING_CRS` del proyecto), alineada
  a múltiplos de 1 000 m.
- Se conservan las celdas con **≥ 25 % de su área dentro del AOI** (límite CONALI). Se
  recortan al AOI para los cálculos de área, pero la adyacencia usa la celda completa.
- Tamaño esperado: ~1 900–2 000 celdas.
- Atributos: `cell_id` (fila_columna), `area_km2_aoi`, `frac_aoi`, `centroid_lat`, `centroid_lon`.

### 4.2 Malla de sensibilidad

- Malla de **500 m** (~7 500 celdas) para comprobar que el método elegido no depende de la
  resolución (§9.3). No se usa max-p con ella si tarda más de 30 min.

### 4.3 Celdas especiales

- **Agua:** celdas con > 50 % de ocurrencia JRC > 50 % (laguna de Cuicocha, embalses). Se marcan
  `es_agua = True`, se excluyen del agrupamiento y después se asignan a la zona vecina con más
  frontera común. No afectan al umbral, porque B2 ya excluye el agua.
- **Celdas de borde** (25–50 % dentro del AOI): se incluyen, pero sus variables se calculan solo
  con la parte dentro del AOI.

### 4.4 Vecindad

- **Torre** (*rook*: 4 vecinos con lado común) como principal; **reina** (*queen*: 8 vecinos)
  como sensibilidad.
- Matriz dispersa `scipy.sparse.csr_matrix` simétrica; los mismos vecinos alimentan a
  scikit-learn (`connectivity`) y a `pygeoda`/`libpysal` (pesos desde el GeoDataFrame).
- Comprobar que el grafo sea **conexo**. Si hay islas (celdas aisladas por el recorte del
  AOI), unirlas a su celda más cercana por centroide y registrarlo.

### 4.5 Superpíxeles (para M7)

- `ee.Algorithms.Image.Segmentation.SNIC` sobre la pila de variables (§5) remuestreada a 90 m,
  con `size` (separación de semillas) de 10 y 20 píxeles (~0,9 y 1,8 km), `compactness` de 1 y
  `connectivity` de 8.
- Vectorizar los segmentos (`reduceToVectors`), calcular sus variables como en §5 y su
  vecindad por frontera compartida.

---

## 5. Fase Z2 — Variables por celda

### 5.1 Tabla de variables

Todas se calculan en Earth Engine con `reduceRegions` sobre la malla (en lotes de 300
celdas), salvo la lluvia, que viene de la grilla ya descargada.

| Grupo | Variable | Fuente / ID | Agregación por celda | Por qué |
|---|---|---|---|---|
| **Terreno** | `elev_med` | Copernicus DEM GLO-30 (`gee/terrain.py`) | Mediana | Gradiente térmico y de vegetación |
| | `elev_rango` | Ídem | P95 − P5 | Relieve local |
| | `pend_media`, `pend_p90` | Pendiente del DEM | Media, P90 | Control del ruido de ΔNDVI y de la iluminación |
| | `rugosidad` | Desviación estándar de la elevación en 90 m | Media | Terreno quebrado frente a mesetas |
| | `northness`, `eastness` | cos y sen de la orientación, ponderados por pendiente | Media | Iluminación y sombras: afectan al ruido |
| | `tpi_med` | `terrain.tpi` (radio 90 m) | Mediana | Crestas frente a fondos de valle |
| | `hand_med` | `terrain.hand` | Mediana (escala log) | Cercanía al drenaje |
| **Clima** | `lluvia_anual` | CHIRPS, climatología 2001–2025 (`RainClimatology.annual_mean`) | Interpolación bilineal al centroide | Gradiente húmedo-seco |
| | `lluvia_estac` | CHIRPS, `monthly_mean` | Coeficiente de variación de los 12 meses | Régimen estacional |
| | `lluvia_p95_5d` | CHIRPS, percentil 95 de 5 días | Interpolación bilineal | Intensidad de los extremos |
| **Nubosidad** | `frac_limpia` | Sentinel-2 + Cloud Score+ 2018–2025 | Observaciones limpias / observaciones totales | Calidad de imagen; define cuánto ruido queda |
| | `nobs_med` | `n_obs` de los compuestos anuales 2018–2025 | Mediana de los años | Ídem |
| **Vegetación** | `ndvi_med` | NDVI de los compuestos anuales 2018–2025 | Mediana de las medianas anuales | Densidad de vegetación |
| | `ndvi_amp` | NDVI mensual 2018–2025 | Media anual de (P90 − P10) | Fenología: cultivos y pastos varían más |
| **Cobertura** | `dw_trees`, `dw_crops`, `dw_grass`, `dw_bare`, `dw_built` | Dynamic World 2018–2025 | Probabilidad media | Tipo de superficie |
| **Hidrografía** | `vertiente` | Cuencas HydroSHEDS/MERIT (nivel que separe Intag de la cuenca del Ambi/Mira) | Categoría mayoritaria (0/1) | Divisoria climática y ecológica |

**Notas de implementación:**

- **Lluvia:** la grilla CHIRPS (~5,5 km) se interpola de forma **bilineal** al centroide de cada
  celda con `scipy.interpolate.RegularGridInterpolator` sobre `RainGrid.lats/lons`. Sin
  interpolar, las zonas heredarían los bordes cuadrados de los píxeles CHIRPS. Documentarlo
  como suavizado, no como resolución real.
- **`frac_limpia`:** contar por píxel las escenas Sentinel-2 con dato y las limpias
  (`cs_cdf ≥ 0,70`, el umbral de B2) con `cloud_masked_collection` de `gee/sentinel2.py`, sobre
  2018–2025, a 100 m; luego promediar por celda. Es la variable más costosa: hacerla por año y
  sumar.
- **`vertiente`:** antes de usarla, comprobar en un mapa que el nivel de cuenca elegido separa
  bien Intag de la hoya interandina. Si ningún nivel lo hace, digitalizar la divisoria a partir
  del DEM (acumulación de flujo de MERIT Hydro) y guardarla en `data/zonas/vertiente.geojson`.
  En el agrupamiento entra como 0/1 con el peso de su grupo (§6.3). En los métodos con
  contigüidad, además se prueba como **restricción dura** (no unir celdas de distinta
  vertiente), en la rejilla de §7.

### 5.2 Variables excluidas y por qué

| Variable | Motivo de exclusión |
|---|---|
| ΔNDVI, ΔBSI, dNBR, candidatos A/B/B2, recurrencia | Son el resultado de la detección: las zonas se optimizarían para el resultado |
| **σ del ruido de ΔNDVI** | Es el **criterio de evaluación** principal (§9.4); usarlo para agrupar sería circular |
| Eventos SNGR, catálogos de deslizamientos | Fuga de la verdad de referencia |
| Susceptibilidad IIGE 2013 | Se construyó con inventarios de deslizamientos: misma fuga |
| Hansen (pérdida de bosque), quemas MODIS | Son cambios, no condiciones estables |
| Etiquetas y ubicaciones de la muestra de 160 puntos | Regla de independencia |

### 5.3 Salida

`resultados/zonificacion/variables_celdas_1km.csv` (y `_500m.csv`), una fila por celda con las
~23 variables y las columnas de §4.1, más su JSON de trazabilidad (IDs de colección, periodos,
escalas, fecha). Guardar también la tabla en la caché (`store.disk_cached("zonas_variables")`).

### 5.4 Controles de calidad de las variables

- Ninguna variable con más de 2 % de celdas vacías. Si las hay (por ejemplo, `frac_limpia` en el
  borde), imputar con la mediana de las celdas vecinas, nunca con la global.
- Rangos físicos: `elev_med` entre 0 y 5 000 m, `pend_media` entre 0 y 60°, probabilidades
  Dynamic World entre 0 y 1, `frac_limpia` entre 0 y 1, `lluvia_anual` entre 300 y 5 000 mm.
- Mapa de cada variable (`resultados/zonificacion/figuras/variables/*.png`) revisado a ojo
  antes de seguir. Debe verse el contraste Intag/valle y el volcán.
- Matriz de correlación de Spearman entre variables (`correlaciones.csv` y figura).

---

## 6. Fase Z3 — Preprocesamiento de variables

En `domain/zoning.py`, función `prepare_features(df, spec) -> FeatureMatrix`, en este orden:

1. **Transformaciones:** `log1p` a `hand_med`, `lluvia_p95_5d` y `rugosidad` (colas largas);
   `logit` acotado (ε = 0,01) a las fracciones `dw_*` y `frac_limpia`.
2. **Recorte de extremos (*winsorize*)** en P1–P99 de cada variable.
3. **Escalado robusto:** (x − mediana) / IQR. Comparar con *z-score* como sensibilidad.
4. **Pesos por grupo:** cada grupo de §5.1 debe pesar lo mismo en la distancia. Dividir cada
   variable por √(número de variables del grupo). Sin esto, las 5 variables de cobertura
   dominarían sobre las 2 de nubosidad.
5. **PCA:** retener los componentes que expliquen ≥ 90 % de la varianza. Guardar las cargas
   (`pca_cargas.csv`) para interpretar.

**Conjuntos de variables que se comparan** (son parte de la rejilla de §7):

| Conjunto | Grupos | Pregunta que responde |
|---|---|---|
| F1 | Terreno + clima + hidrografía | ¿Basta lo físico permanente? |
| F2 | F1 + vegetación + cobertura | ¿Ayuda saber qué cubre el suelo? |
| F3 | F2 + nubosidad | ¿Ayuda saber cuánta imagen limpia hay? |

`FeatureMatrix` guarda: `X` (numpy), `cell_ids`, nombres de columnas, parámetros del escalado y
del PCA (para aplicar la misma transformación a la malla de 500 m) y `spec` (para la huella).

---

## 7. Fase Z4 — Métodos de zonificación

### 7.1 Referencias

| ID | Método | Para qué |
|---|---|---|
| **R1** | Sin zonas (umbral solo por pendiente, B2 actual) | Línea base: cualquier zonificación debe superarla |
| **R0** | Manual: vertiente × franja de altitud (< 1 500 / 1 500–3 300 / > 3 300 m) fusionada en 4 zonas (subtropical, Intag montano, valle andino, páramo-volcán) | Referencia experta, simple y explicable |

R0 se construye con reglas sobre `vertiente` y `elev_med`, antes de mirar ningún resultado, y se
guarda como un método más.

### 7.2 Métodos candidatos

| ID | Método | Librería | Contigüidad | Parámetros a explorar | Determinista |
|---|---|---|---|---|---|
| **M1** | k-means | `sklearn.cluster.KMeans(n_init=50)` | No (se impone en Z5) | k = 2…8 · F1/F2/F3 | No: 20 semillas |
| **M2** | Mezcla de gaussianas (GMM) | `sklearn.mixture.GaussianMixture` | No (Z5) | k = 2…8 · covarianza `full`/`diag` · F1/F2/F3 | No: 20 semillas |
| **M3** | Ward con contigüidad | `sklearn.cluster.AgglomerativeClustering(linkage="ward", connectivity=W)` | Sí | k = 2…8 · F1/F2/F3 · torre/reina · vertiente dura sí/no | Sí |
| **M4** | SKATER | `pygeoda.skater` (o `spopt.region.Skater`) | Sí | k = 2…8 · área mínima por zona 100/200/300 km² · F1/F2/F3 | Casi (semilla fija) |
| **M5** | REDCAP | `pygeoda.redcap` | Sí | k = 2…8 · enlace `fullorder-wardlinkage` y `fullorder-completelinkage` · área mínima 100/200/300 km² | Sí |
| **M6** | max-p | `pygeoda.maxp_tabu` (o `spopt.region.MaxPHeuristic`) | Sí | Área mínima 100/200/300/400 km² (k sale solo) · F1/F2/F3 | No: 20 semillas |
| **M7** | Superpíxeles SNIC + Ward con contigüidad | Earth Engine + scikit-learn | Sí | Tamaño SNIC 10/20 · k = 2…8 · F2/F3 | Casi (SNIC es determinista con la misma entrada) |

**Notas por método:**

- **M1 y M2:** se agrupan las celdas sin información espacial. Luego, en Z5, cada zona se
  divide en sus componentes conexos y los fragmentos pequeños se fusionan. Registrar **qué
  fracción de celdas cambió de zona en el posprocesamiento**: si es alta, el método por sí solo
  no sirve para regiones.
- **M2:** guardar además las **probabilidades posteriores** de cada celda. Son la base de la
  transición suave alternativa (§11.3). Elegir k también por BIC, solo como información.
- **M3:** como da el árbol completo, se ajusta una sola vez por combinación y se corta en
  k = 2…8. Guardar el dendrograma (`figuras/dendrograma_*.png`).
- **M4, M5, M6:** la restricción de tamaño se impone sobre `area_km2_aoi`. **Nunca** sobre
  conteos de eventos ni de puntos etiquetados (regla de independencia).
- **M6:** el número de zonas que resulte para cada área mínima es en sí un resultado: indica
  cuántas zonas "caben" con ese tamaño.
- **M7:** prueba si unidades que siguen el relieve dan mejores fronteras que una malla cuadrada.

### 7.3 Volumen de corridas

Aproximadamente: M1 (7 k × 3 F × 20 semillas = 420), M2 (840), M3 (7 × 3 × 2 × 2 = 84),
M4 (63), M5 (126), M6 (4 × 3 × 20 = 240), M7 (28). Unas 1 800 corridas en total, todas
locales y de segundos, salvo max-p (minutos). Se ejecutan con
`concurrent.futures.ProcessPoolExecutor` en `resultados/zonificacion/comparar_metodos.py`,
guardando cada resultado (`cell_id → zona`) en `resultados/zonificacion/corridas/*.parquet` o
CSV, con nombre derivado de la huella de sus parámetros.

---

## 8. Fase Z5 — Posprocesamiento común

`postprocess(labels, grid, W, min_area_km2) -> labels`, aplicado a **todos** los métodos con el
mismo `min_area_km2` (el de la rejilla, o 100 km² para los que no lo tienen):

1. **Componentes conexos:** dividir cada zona en sus partes conexas
   (`scipy.sparse.csgraph.connected_components` sobre W restringida a la zona).
2. **Fusión de fragmentos:** toda parte con área < `min_area_km2` se une a la zona vecina con
   la que comparte **más frontera**. En empate, a la de centroide más parecido en el espacio de
   variables. Repetir hasta que no queden fragmentos.
3. **Renumerar** las zonas 1…K por elevación mediana creciente, para que los números sean
   comparables entre métodos (la zona 1 es siempre la más baja).
4. **Celdas de agua:** asignarlas como en §4.3.
5. Registrar: número de zonas antes y después, fracción de celdas reasignadas y número de
   fusiones.

Resultado: zonas contiguas y de tamaño mínimo para todos los métodos, de modo que la comparación
de §9 es justa.

---

## 9. Fase Z6 — Criterios de comparación (sin etiquetas)

Cada criterio se calcula para cada corrida tras Z5. Las corridas con semillas se resumen por
combinación de parámetros (mediana de los criterios y la corrida "medoide", la de mayor ARI
medio con las demás).

### 9.1 C1 · Homogeneidad (espacio de variables)

- **R² de la zonificación:** 1 − (suma de cuadrados dentro de las zonas / suma total), sobre
  la matriz preprocesada (§6).
- **Silueta** media (`sklearn.metrics.silhouette_score`). Los métodos con contigüidad tienen
  siluetas más bajas por construcción: se compara **dentro** del mismo k y se informa con esa
  advertencia.
- **Calinski-Harabasz** y **Davies-Bouldin**, como apoyo.

### 9.2 C2 · Forma espacial

- **Contigüidad:** 1 componente por zona (tras Z5 siempre se cumple; se informa la fracción
  reasignada como penalización).
- **Compacidad:** índice de Polsby-Popper (4π·área / perímetro²) medio por zona, calculado sobre
  la unión de celdas con `shapely`.
- **Equilibrio de tamaños:** área de la zona menor / área de la mayor.

### 9.3 C3 · Estabilidad

- **Entre semillas:** ARI medio entre las 20 corridas (M1, M2, M6).
- **Bootstrap de celdas:** 30 repeticiones con el 80 % de las celdas. Las celdas que quedan
  fuera se asignan a la zona de su vecino más parecido. ARI con la solución completa.
- **Entre conjuntos de variables:** ARI F1 frente a F2 y F2 frente a F3 con el mismo método y k.
- **Entre resoluciones:** se agregan las zonas de 500 m a 1 km por mayoría y se calcula el ARI
  con las de 1 km.
- **Temporal:** se recalculan las variables dinámicas (nubosidad, vegetación, cobertura) con
  2018–2021 y con 2022–2025, se vuelve a zonificar con los mismos parámetros y se calcula el
  ARI entre ambas.

### 9.4 C4 · Utilidad para el umbral de ΔNDVI (criterio principal)

Es el que mide si la zonificación sirve para lo que se quiere: **que el umbral `−k·σ` tenga el
mismo significado en todo el cantón.** Se calcula con datos de detección, pero sin etiquetas.

**Datos.** Para cada par consecutivo de la serie (2018→2019 … 2024→2025), con la configuración de
`B2` (compuesto, Cloud Score+ ≥ 0,70, `min_obs` = 3), se exporta por celda de 1 km:

- `sigma_celda[par, clase_pendiente]`: IQR/1,349 del ΔNDVI de los píxeles **estables**;
- `n_estables[par, clase_pendiente]`;
- histograma de ΔNDVI estable por celda y clase de pendiente (bins de 0,01 entre −0,6 y 0,6), lo
  que permite calcular después tasas de excedencia para cualquier umbral sin volver a Earth
  Engine.

Píxeles **estables** = válidos, NDVI previo > 0,6 (`STABLE_NDVI_PRE`) y **además**: sin pérdida
Hansen en los años del par, sin quema MODIS, fuera de agua JRC y con probabilidad de cultivo
Dynamic World < 0,3. Así se reduce la contaminación por cambios reales.

Exportación: una sola llamada a `reduceRegions` por par con
`ee.Reducer.fixedHistogram(-0.6, 0.6, 120).group(...)` agrupando por clase de pendiente, o con
`Export.table.toDrive` si excede los límites interactivos. Se guarda en
`resultados/zonificacion/ruido/hist_<par>.parquet`. Es costoso (7 pares × ~2 000 celdas), pero se
hace **una sola vez** y sirve para todos los métodos.

**Los histogramas de los pares de reserva** (2023→2024 y 2024→2025) se exportan junto con los
demás, pero se guardan en `ruido/reserva/` y **ninguna función de §9 ni §10 los lee**. La función
`load_noise_histograms(..., include_reserve=False)` los excluye por defecto, y una prueba
(§15.1) lo verifica. Solo `zonas coherencia` (§12) pasa `include_reserve=True`.

**Métricas** (para cada zonificación Z, incluida R1 = sin zonas):

1. **ΔR² del ruido:** se ajusta `log σ_celda ~ pendiente + zona` frente a `log σ_celda ~
   pendiente` (mínimos cuadrados ponderados por `n_estables`) con todos los pares de
   entrenamiento. La ganancia de R² mide cuánto explica la zona más allá de la pendiente.
2. **Transferencia temporal (la más importante):** σ(zona, pendiente) se estima en los pares
   de **entrenamiento** (2018→2019 … 2020→2021) y se usa para predecir σ_celda en los pares de
   **validación** (2021→2022 y 2022→2023). Se informa el error cuadrático medio de `log σ`,
   comparado con R1. Una zonificación que solo describe ruido de un año no generaliza.
3. **Uniformidad de la tasa de falsas alarmas:** con el umbral `min(−0,15, −5,5·σ(zona,
   pendiente))` estimado en entrenamiento, se calcula en los pares de validación la fracción de
   píxeles estables que lo superarían. El objetivo es que esa tasa sea **parecida en todas las
   celdas**. Métricas: coeficiente de variación de la tasa entre zonas y entre celdas, y
   fracción de celdas con una tasa más de 3 veces la mediana. Es la traducción directa de "mejor
   control de parámetros por área".
4. **Robustez del cálculo de σ:** fracción de combinaciones zona × pendiente con menos de
   `sigma_min_pixeles` píxeles estables (que caerían al respaldo). Con muchas zonas pequeñas esa
   fracción crece: penaliza a los k grandes.

### 9.5 C5 · Interpretabilidad

- Ficha por zona: medias de las variables originales (sin escalar), área, parroquias que abarca
  y mapa.
- Puntuación de 1 a 3 con esta rúbrica fija, aplicada por dos personas (estudiante y profesora)
  sin ver C4:
  - 3 = cada zona tiene un nombre físico claro (por ejemplo, "Intag montano húmedo") y sus
    límites siguen rasgos reconocibles (divisoria, curvas de nivel, borde del valle);
  - 2 = la mayoría de las zonas son nombrables, con algún límite arbitrario;
  - 1 = zonas difíciles de explicar o con límites sin sentido físico.
- Concordancia con R0: ARI y tabla cruzada de áreas.

### 9.6 C6 · Viabilidad de una validación futura

No se etiqueta nada en esta versión, pero conviene no elegir una zonificación que luego sea
imposible de validar (Anexo A):

- toda zona debe tener área suficiente para sortear puntos en el futuro (≥ 100 km² es el mínimo
  práctico);
- opcional: fracción de puntos al azar de cada zona con imagen Wayback de alta resolución antes
  y después de 2019→2020 (`services.wayback_captures`, 30 puntos por zona). Solo se consulta la
  disponibilidad de imágenes; no se mira ni se etiqueta su contenido. Una zona sin imágenes de
  referencia no se podrá validar.

### 9.7 C7 · Costo y simplicidad

Tiempo de ejecución, dependencias nuevas, determinismo y número de parámetros. Solo se usa para
desempatar.

---

## 10. Fase Z7 — Selección del método y congelamiento

### 10.1 Filtros eliminatorios (en este orden)

Una combinación de método y parámetros queda descartada si:

1. tiene alguna zona < 100 km² o fuera de 3 ≤ K ≤ 6;
2. reasigna más del 25 % de las celdas en Z5 (aplica sobre todo a M1/M2);
3. su estabilidad (ARI entre semillas o bootstrap) es < 0,70;
4. **no mejora a R1** en la transferencia temporal de C4 (§9.4, métrica 2).

Si **ninguna** combinación pasa el filtro 4, la conclusión es que **zonificar no mejora el
umbral** frente a la pendiente sola. Es un resultado válido: se documenta y no se implementa
`B2Z`.

### 10.2 Puntaje de las que pasan

Cada métrica se convierte en un rango entre las combinaciones (1 = mejor) y se pondera:

| Criterio | Peso |
|---|---|
| C4 · transferencia temporal (error de `log σ` en pares de validación) | 25 % |
| C4 · uniformidad de falsas alarmas (CV entre celdas) | 20 % |
| C3 · estabilidad (media de los ARI de §9.3) | 20 % |
| C1 · R² de la zonificación | 10 % |
| C2 · compacidad | 10 % |
| C5 · interpretabilidad | 15 % |

**Incertidumbre del ranking:** repetir el cálculo de C4 con un bootstrap de celdas (200
repeticiones) y contar en cuántas sale primera cada combinación. Informar ese porcentaje.

### 10.3 Desempate

Si la diferencia de puntaje entre las dos mejores es menor que la variación del bootstrap, gana
la **más simple**, en este orden: R0 < M3 < M1 < M2 < M4 < M5 < M7 < M6. Si R0 queda empatada
con la mejor, se prefiere R0: es explicable y no depende de librerías.

### 10.4 Congelamiento

1. Exportar la zonificación elegida a `data/zonas/zonas_v1.geojson` (EPSG:4326, un polígono por
   zona, con los atributos `zona`, `nombre`, `area_km2` y las medias de las variables).
2. Guardar `data/zonas/zonas_v1.json` con el método, los parámetros, el conjunto de variables,
   el hash del protocolo, el puntaje, la versión del paquete y el SHA-256 del GeoJSON.
3. Guardar también `data/zonas/zonas_v1_celdas.csv` (`cell_id → zona`) para la trazabilidad.
4. Desde este momento **no se modifica**. Cualquier cambio posterior crea `zonas_v2`.

### 10.5 Informe

`resultados/zonificacion/informe_zonificacion.md` con:

- mapa de cada variable y matriz de correlación;
- tabla completa de criterios por método (`metricas_metodos.csv`) y ranking (`ranking.csv`);
- mapas de las mejores combinaciones de cada método, lado a lado, y de R0;
- figuras de σ por zona × pendiente y de tasas de falsas alarmas (R1 frente a la elegida);
- ficha de cada zona de la elegida;
- conclusión y limitaciones.

---

## 11. Fase Z8 — Integración en la detección (variante B2Z)

### 11.1 Módulo `gee/zoning.py`

```python
def zones_feature_collection(cfg: ZoningConfig) -> ee.FeatureCollection
    # lee el GeoJSON local y lo sube como ee.FeatureCollection (geometrías simplificadas a 30 m)
def zone_image(cfg: ZoningConfig, aoi: ee.Geometry) -> ee.Image
    # FeatureCollection.reduceToImage([campo_zona], ee.Reducer.first()) → uint8 "zone",
    # reproyectada a WORKING_CRS y 30 m; los píxeles sin zona toman la del vecino (focalMode)
def zone_weights(zones: ee.Image, n_zones: int, transition_m: float) -> ee.Image
    # bandas w_1..w_K: media focal (círculo de radio transition_m/2) de cada zona en one-hot;
    # suman 1 en cada píxel; con transition_m = 0 equivale al one-hot
```

### 11.2 Ruido por zona × pendiente (`gee/detection.py`)

Generalizar `noise_by_slope` sin cambiar su comportamiento:

```python
def noise_by_group(d_ndvi, ndvi_pre, valid, group: ee.Image, n_groups: int,
                   region, min_pixels: int, fallback: ee.List) -> ee.List
```

- `group = zona * 10 + clase_pendiente` (por ejemplo, 23 = zona 2, clase 3).
- Se reduce con `reducer.group(groupField=1)` como hoy, añadiendo `ee.Reducer.count()`.
- **Respaldo jerárquico:** si una combinación tiene menos de `min_pixels` píxeles estables, usa
  el σ de su clase de pendiente para todo el cantón (el cálculo actual). Si este también falta,
  el σ global.
- `noise_by_slope` queda como `noise_by_group` con `group = clase_pendiente`, de modo que el
  código de B/B2 no cambia de comportamiento (prueba de regresión, §15.3).

### 11.3 Umbral

```python
def adaptive_threshold(d_ndvi, ndvi_pre, valid, slope, region, k, min_drop,
                       zones: ee.Image | None = None, n_zones: int = 0,
                       min_pixels: int = 2000, transition_m: float = 0) -> ee.Image
```

- `zones is None` → exactamente el cálculo actual.
- Con zonas: `σ_z,s` por combinación. Con `transition_m > 0`:
  `σ(píxel) = Σ_z w_z(píxel) · σ_z,s(píxel)`, con los pesos de `zone_weights`, lo que suaviza
  el salto en las fronteras. Después, `umbral = min(min_drop, −k·σ)`, igual que ahora.
- **Alternativa de pesos** (solo si ganó M2/GMM): usar las probabilidades posteriores
  interpoladas desde la malla en lugar de la media focal.
- La elección entre `transicion_m` = 0 / 1 000 / 2 000 m (y, si aplica, posteriores de GMM
  frente a media focal) se hace **sin etiquetas y con los pares de validación**, nunca con los
  de reserva: gana la opción con menor salto del umbral en las fronteras (métrica 4 de §12.3)
  sin empeorar la dispersión del k efectivo (métrica 1). Se fija antes de Z9.

### 11.4 Variante `B2Z`

- `variant_mode = "B2Z"` = toda la configuración de `[variante_b2]` + umbral por zona × pendiente
  con `[zonificacion]`.
- `Analysis.pair_change` / `pair_change_b2` pasan `zones` cuando el modo es `B2Z`. La imagen de
  zonas se cachea en `Analysis` (como `terrain`).
- `services._pair_settings` y la huella incluyen `[zonificacion]` y el SHA-256 del archivo de
  zonas solo para `B2Z` (§3.2).
- `precompute.run(..., b2z: bool = False)`: con `True`, calcula estadísticas, áreas por estrato y
  polígonos `B2Z` para todos los pares, como hoy para B2.

### 11.5 Diagnóstico que se guarda por par

`resultados/zonificacion/sigmas_<par>_B2Z.json`: σ por zona × pendiente, número de píxeles
estables y qué combinaciones usaron el respaldo. Junto a `sigmas_2019_2020.json` permite comparar
con el σ por pendiente.

### 11.6 Experimento opcional Z-E2: `min_obs` por zona

Solo si la zona de mayor nubosidad pierde mucha cobertura con `min_obs = 3`. Proponer `min_obs`
= 2 en esa zona, decidido **solo por cobertura** (fracción del área con dato válido, criterio
sin etiquetas). Se evalúa con las mismas métricas de coherencia de Z9 más la ganancia de
cobertura: debe ganar cobertura sin aumentar la dispersión del k efectivo ni la tasa de falsas
alarmas de esa zona. No se implementa hasta ver los datos de `frac_limpia`.

---

## 12. Fase Z9 — Evaluación de la coherencia del umbral (sin etiquetas)

### 12.1 Qué se quiere demostrar y qué no

**Hipótesis.** Con `B2Z`, el umbral `min(−0,15, −5,5·σ)` tiene el **mismo significado
estadístico en todo el cantón**: en cualquier celda corresponde a unas 5,5 desviaciones típicas
del ruido local de ΔNDVI y deja pasar una fracción parecida de píxeles estables. Con `B2` (σ solo
por pendiente) se espera que ese significado varíe entre zonas.

**Lo que sí se podrá afirmar:** que el umbral es más (o no más) coherente entre zonas, en pares
que no se usaron para construir ni elegir las zonas.

**Lo que no se podrá afirmar:** que `B2Z` detecte más deslizamientos o tenga menos falsos
positivos reales. La tasa de falsas alarmas se mide en píxeles **estables** (un indicador del
ruido), no en candidatos verificados. Esa afirmación necesita etiquetas (Anexo A).

### 12.2 Datos

- Histogramas de ΔNDVI estable por celda × clase de pendiente de los **pares de reserva**
  (2023→2024 y 2024→2025), ya exportados en Z6 (`ruido/reserva/`). Es la primera vez que se
  leen.
- σ por zona × pendiente y σ por pendiente **medidos en el mismo par**, igual que hace la
  detección en operación (B2 y B2Z calculan σ en cada par). Se guardan en
  `sigmas_<par>_B2Z.json` y `sigmas_<par>_B2.json`.
- Los polígonos `B2` y `B2Z` de **todos** los pares (para el área y los bordes, §12.3,
  métricas 4 y 5).

**Nota sobre la circularidad.** Como σ se mide por zona en el mismo par, la tasa de falsas
alarmas **promedio de cada zona** será casi uniforme por construcción con `B2Z`. Por eso las
métricas principales se calculan **por celda de 1 km** (dentro de las zonas), donde la
uniformidad no está garantizada: una zonificación buena agrupa celdas con ruido parecido; una
mala deja celdas muy distintas dentro de la misma zona. La uniformidad entre zonas se informa,
pero solo como descriptiva.

### 12.3 Métricas

Para cada par de reserva, para `B2` y para `B2Z`, y con intervalos bootstrap por celdas (1 000
repeticiones, remuestreo por bloques de 5 km para respetar la autocorrelación espacial):

1. **Dispersión del k efectivo por celda (métrica principal).** Para cada celda y clase de
   pendiente con ≥ 500 píxeles estables:
   `k_ef = |umbral aplicado| / σ_celda`, con σ_celda = IQR/1,349 del histograma de la celda.
   Con un umbral perfectamente coherente, `k_ef` ≈ 5,5 en todas las celdas (salvo donde manda el
   piso −0,15). Se informa:
   - el **rango intercuartílico** de `k_ef` (ponderado por píxeles estables), en todo el cantón y
     por zona;
   - la mediana de `k_ef` por zona: con B2 se espera que se aleje de 5,5 en algunas zonas;
   - la fracción de celdas con `k_ef` < 4 (umbral demasiado laxo) o > 8 (demasiado estricto).
2. **Uniformidad de falsas alarmas por celda.** Tasa de excedencia del umbral aplicado en los
   píxeles estables de cada celda (`NoiseHistograms.exceed_rate`):
   - coeficiente de variación entre celdas (ponderado);
   - fracción de celdas con una tasa > 3 veces la mediana del cantón;
   - mapa de la tasa por celda, B2 frente a B2Z.
3. **Uniformidad entre zonas (descriptiva).** Tasa media por zona y su coeficiente de
   variación. Se espera que mejore por construcción (§12.2); se informa para completar.
4. **Salto del umbral en las fronteras.** Para cada frontera entre zonas, diferencia absoluta
   media del umbral aplicado entre los píxeles a 250 m a cada lado, con la transición elegida
   (§11.3). Además, densidad de área candidata en una franja de 1 km a cada lado de la frontera
   frente al interior de las zonas: un pico en el borde indicaría un artefacto de la zonificación.
5. **Cambios en la detección (descriptivo).** Para todos los pares de la serie:
   - área candidata total y por zona, B2 frente a B2Z;
   - solapamiento: área B2∩B2Z, solo B2 y solo B2Z, por zona;
   - reparto de los candidatos por clase de pendiente;
   - tamaño medio de los polígonos (para detectar fragmentación).
6. **Estabilidad del σ por zona en el tiempo.** Coeficiente de variación del σ de cada zona ×
   pendiente entre los 7 pares. Un σ muy inestable en una zona indica que el ruido allí depende
   más del año (nubes, sequía) que de la zona, y debe señalarse como limitación.

### 12.4 SNGR, solo descriptiva

Exhaustividad por zona con su línea base al azar (`services.sngr_event_hits` y
`sngr_controls`), para B2 y B2Z, en los pares con registro SNGR (hasta 2023). **No interviene en
ninguna decisión**, salvo la comprobación de seguridad de §12.6 (punto 4). Recordar que `k =
5,5` se eligió mirando la SNGR (README, v0.6) y que los eventos son puntos de vía con error de
decenas a cientos de metros.

### 12.5 Comparaciones y pruebas estadísticas

- Diferencia `B2Z − B2` del rango intercuartílico de `k_ef` y del coeficiente de variación de
  la tasa de excedencia, con bootstrap **pareado** por bloques de 5 km (las mismas celdas en
  ambas variantes). Se informa la diferencia y su IC 95 %.
- Prueba de Levene (o Brown-Forsythe) sobre `log k_ef` por zona, B2 frente a B2Z, como apoyo.
- Todo se calcula por separado para cada par de reserva y luego en conjunto.

### 12.6 Regla de decisión (fijada en el protocolo, §3.3)

`B2Z` se declara **"umbral más coherente que B2"** si, en los pares de reserva:

1. el rango intercuartílico de `k_ef` se reduce, con el IC 95 % de la diferencia por debajo
   de 0, en **ambos** pares de reserva;
2. el coeficiente de variación de la tasa de excedencia por celda no aumenta (límite superior
   del IC 95 % de la diferencia ≤ 0,05) en ninguno de los dos pares;
3. no aparece un artefacto de borde: la densidad de área candidata en la franja de 1 km de las
   fronteras no supera en más de un 50 % la del interior;
4. comprobación de seguridad: la exhaustividad SNGR por zona no cae más de 10 puntos en
   ninguna zona.

**Consecuencias:**

- **Se cumple:** `B2Z` queda disponible en modo avanzado como "umbral coherente por zona,
  precisión no verificada". El detector por defecto sigue siendo `B` (`variant_mode` no cambia)
  y la ficha 🔒 no se modifica. La decisión de adoptarlo como detector vigente queda pendiente
  de la validación con etiquetas (Anexo A).
- **No se cumple:** se documenta que la zonificación no mejora la coherencia del umbral frente
  a la pendiente sola, y B2Z queda como experimento descartado.
- **Se cumple en un par de reserva y no en el otro:** resultado "no concluyente"; se informa
  así, sin elegir el par favorable.

### 12.7 Registro

Como no hay etiquetas, no se escribe en `resultados/experimentos/registro.csv` (sus columnas
son de métricas con etiquetas). Se crea `resultados/zonificacion/evaluacion_coherencia.csv`, con
una fila por par de reserva × variante y estas columnas:

`par, variante, zonas_sha256, transicion_m, iqr_k_ef, iqr_k_ef_ic95, frac_k_ef_lt4,
frac_k_ef_gt8, cv_excedencia, cv_excedencia_ic95, frac_celdas_3x, cv_entre_zonas,
salto_borde_medio, densidad_borde_vs_interior, area_km2, recall_sngr_min_zona, decision, nota`

Junto a ella, `evaluacion_coherencia.json` con el hash del protocolo, la versión del paquete y
la fecha.

### 12.8 Informe

Sección "Coherencia del umbral: B2 frente a B2Z" en `informe_zonificacion.md`:

- tabla de §12.7 y diferencias con IC;
- distribuciones de `k_ef` por zona (diagramas de caja o violín), B2 frente a B2Z;
- mapas por celda de `k_ef` y de la tasa de excedencia, lado a lado;
- perfil del umbral a través de dos fronteras representativas;
- tablas de área candidata y solapamiento por zona;
- exhaustividad SNGR por zona (descriptiva);
- decisión según §12.6 y un párrafo explícito de **limitaciones**: sin etiquetas no se conoce
  el efecto sobre la precisión real; los píxeles "estables" pueden contener cambios no
  registrados; la coherencia del ruido no garantiza la coherencia de la señal de un
  deslizamiento.

---

## 13. Fase Z10 — Interfaz y línea de comandos

### 13.1 Línea de comandos: `deslizamientos zonas ...`

| Comando | Qué hace | Salida |
|---|---|---|
| `zonas malla [--celda 1000]` | Crea la malla y su vecindad | `resultados/zonificacion/malla_1km.geojson` |
| `zonas variables [--celda 1000] [--periodo 2018-2025]` | Calcula las variables por celda (§5) | `variables_celdas_1km.csv` + JSON |
| `zonas ruido [--pares todos]` | Exporta los histogramas de ΔNDVI estable por celda y pendiente (§9.4) | `ruido/hist_<par>.parquet` |
| `zonas protocolo` | Escribe `protocolo.json` y su hash; falla si ya existe | `protocolo.json`, `protocolo.sha256` |
| `zonas comparar [--metodos M1,M3,...] [--procesos 4]` | Ejecuta la rejilla de métodos y calcula C1–C7 | `corridas/`, `metricas_metodos.csv` |
| `zonas seleccionar` | Aplica filtros, puntaje y desempate | `ranking.csv`, figuras |
| `zonas congelar --corrida <id> --nombres "..."` | Exporta la elegida a `data/zonas/` | `zonas_v1.geojson`, `.json`, `_celdas.csv` |
| `zonas coherencia [--transicion 1000]` | Evaluación de coherencia B2 frente a B2Z en los pares de reserva (§12); es el único comando que lee `ruido/reserva/` | `evaluacion_coherencia.csv` + JSON, figuras |

Todas las salidas llevan su JSON de trazabilidad. Los comandos `zonas muestra` y
`zonas evaluar` (muestra nueva y métricas con etiquetas) **no se implementan en esta versión**:
están descritos en el Anexo A.

### 13.2 App

- **Datos y método:** subsección "Zonificación del cantón" con el mapa de zonas (capa
  `folium.GeoJson`, colores categóricos), la ficha por zona (tabla) y un `st.expander` con la
  comparación de métodos (ranking y enlace al informe). Si no existe `zonas_v1.geojson`, un
  `st.info` explica que aún no hay zonificación.
- **Detección:** capa opcional "Zonas" en el mapa del par (contornos, sin relleno). En modo
  avanzado, `B2Z` aparece en el selector de variante y la tabla del par muestra σ por zona ×
  pendiente.
- **Datos y método** (continuación): dentro del mismo `st.expander`, resumen de la evaluación
  de coherencia (§12): tabla de `evaluacion_coherencia.csv`, distribución de `k_ef` por zona y la
  decisión, con el aviso visible "precisión no verificada con fotointerpretación".
- **Validación:** sin cambios en esta versión (no hay muestra nueva).
- **Contraste SNGR:** columna "zona" en el detalle por evento y tabla de exhaustividad por zona
  (descriptiva).
- El modo normal mantiene 5 pestañas; la ficha 🔒 sigue mostrando B o B2 como método vigente.
  Aunque se cumpla la regla de §12.6, `B2Z` no pasa a ser el método vigente hasta la validación
  con etiquetas (Anexo A).

---

## 14. Estructura de código y firmas

```
src/deslizamientos/
  config.py                    + ZoningConfig, Settings.zonificacion, variant_mode "B2Z"
  store.py                     + exclusión/inclusión de [zonificacion] y SHA-256 del archivo
  domain/zoning.py             NUEVO: malla, vecindad, variables, preprocesado, posproceso, métricas, selección
  domain/zoning_methods.py     NUEVO: envoltorios de M1–M7 y R0 con la misma interfaz
  gee/zoning.py                NUEVO: variables por celda, histogramas de ruido, imagen y pesos de zonas
  gee/detection.py             + noise_by_group, adaptive_threshold(..., zones=...)
  gee/analysis.py              + imagen de zonas cacheada; B2Z en pair_change
  domain/zoning_eval.py        NUEVO: métricas de coherencia de §12 (k efectivo, excedencia, bordes)
  app/services.py              + zone_layer, zone_summary, variante B2Z
  app/views/data_method.py     + subsección de zonificación
  app/views/detection.py       + capa de zonas, B2Z en avanzado
  app/views/sngr.py            + columna y tabla por zona
  cli.py                       + subcomando "zonas"
  precompute.py                + opción b2z
resultados/zonificacion/
  comparar_metodos.py          script reproducible de la comparación (usa domain/zoning*)
data/zonas/                    zonificación congelada
tests/
  test_zoning.py               NUEVO
  test_zoning_methods.py       NUEVO (importorskip para pygeoda/spopt)
  data/zonas_sinteticas.csv    NUEVO: malla 20×20 con 3 regiones conocidas
```

Firmas principales de `domain/zoning.py`:

```python
@dataclass(frozen=True)
class Grid:
    cells: gpd.GeoDataFrame        # cell_id, geometry (EPSG:32617), area_km2_aoi, frac_aoi, es_agua
    size_m: int
    def adjacency(self, kind: str = "rook") -> scipy.sparse.csr_matrix: ...

def build_grid(aoi_geojson: Mapping, size_m: int = 1000, min_frac: float = 0.25) -> Grid
def flag_water(grid: Grid, water_frac: Mapping[str, float], threshold: float = 0.5) -> Grid
def interpolate_rain(grid: Grid, rain: RainGrid, clim: RainClimatology) -> pd.DataFrame

@dataclass(frozen=True)
class FeatureSpec:
    groups: Mapping[str, tuple[str, ...]]  # grupo → variables
    log_vars: tuple[str, ...]
    logit_vars: tuple[str, ...]
    winsor: tuple[float, float] = (1, 99)
    scaling: str = "robust"                # "robust" | "zscore"
    pca_variance: float = 0.90

@dataclass(frozen=True)
class FeatureMatrix:
    X: np.ndarray
    cell_ids: tuple[str, ...]
    columns: tuple[str, ...]
    transform: dict                        # medianas, IQR, PCA: para aplicar a otra malla

def prepare_features(df: pd.DataFrame, spec: FeatureSpec) -> FeatureMatrix
def apply_features(df: pd.DataFrame, fm: FeatureMatrix, spec: FeatureSpec) -> np.ndarray

def postprocess(labels: np.ndarray, grid: Grid, W, min_area_km2: float,
                X: np.ndarray | None = None) -> tuple[np.ndarray, dict]
def renumber_by_elevation(labels: np.ndarray, elev: np.ndarray) -> np.ndarray

# Criterios
def homogeneity(X, labels) -> dict                  # r2, silhouette, ch, db
def shape_metrics(grid, labels) -> dict             # polsby_popper, size_ratio
def stability(runs: Sequence[np.ndarray]) -> float  # ARI medio por pares
def noise_utility(hist: NoiseHistograms, labels, train_pairs, validation_pairs,
                  k: float = 5.5, min_drop: float = -0.15, min_pixels: int = 2000) -> dict
    # lanza ValueError si algún par de reserva aparece en train_pairs o validation_pairs
def score_and_rank(metrics: pd.DataFrame, protocol: Mapping) -> pd.DataFrame
def load_noise_histograms(folder: Path, include_reserve: bool = False) -> NoiseHistograms

@dataclass(frozen=True)
class NoiseHistograms:
    pairs: tuple[str, ...]
    cell_ids: tuple[str, ...]
    slope_classes: tuple[int, ...]
    edges: np.ndarray                      # 121 bordes entre −0,6 y 0,6
    counts: np.ndarray                     # [par, celda, clase, bin]
    def sigma(self, mask_cells, pair_idx, slope_cls) -> float   # IQR/1,349 de los conteos combinados
    def exceed_rate(self, cell_idx, pair_idx, slope_cls, threshold) -> float
```

Interfaz común de `domain/zoning_methods.py`:

```python
@dataclass(frozen=True)
class MethodRun:
    method: str                 # "R0", "R1", "M1".."M7"
    params: Mapping[str, Any]
    seed: int | None
    labels: np.ndarray          # tras postprocess y renumeración
    raw_labels: np.ndarray      # antes de postprocess
    extra: Mapping[str, Any]    # posteriores GMM, dendrograma, k resultante de max-p, tiempo

def run_method(method: str, fm: FeatureMatrix, grid: Grid, W, params: Mapping, seed: int | None) -> MethodRun
def method_grid(protocol: Mapping) -> list[tuple[str, dict, int | None]]
```

Firmas de `domain/zoning_eval.py` (evaluación de coherencia, §12):

```python
@dataclass(frozen=True)
class AppliedThreshold:
    pair: str
    variant: str                           # "B2" | "B2Z"
    by_cell_slope: np.ndarray              # [celda, clase] umbral aplicado (media en la celda)

def applied_threshold(hist: NoiseHistograms, pair: str, labels: np.ndarray | None,
                      k: float = 5.5, min_drop: float = -0.15,
                      min_pixels: int = 2000) -> AppliedThreshold
    # labels=None → B2 (σ solo por pendiente, medido en el mismo par); con labels → B2Z
def effective_k(hist, thr: AppliedThreshold, min_pixels_cell: int = 500) -> pd.DataFrame
    # celda, clase, zona, sigma_celda, umbral, k_ef, n_estables
def exceedance_by_cell(hist, thr: AppliedThreshold) -> pd.DataFrame
def coherence_summary(k_ef: pd.DataFrame, exc: pd.DataFrame) -> dict
    # iqr_k_ef, frac_k_ef_lt4, frac_k_ef_gt8, cv_excedencia, frac_celdas_3x, cv_entre_zonas
def paired_block_bootstrap(df_b2: pd.DataFrame, df_b2z: pd.DataFrame, stat: Callable,
                           block_km: float = 5.0, n: int = 1000, seed: int = 20261209) -> tuple[float, float, float]
def border_metrics(threshold_img_profiles: pd.DataFrame, candidates: gpd.GeoDataFrame,
                   zones: gpd.GeoDataFrame, band_m: float = 1000) -> dict
def decide(summary_by_pair: Mapping[str, dict], protocol: Mapping) -> str   # "coherente" | "no_coherente" | "no_concluyente"
```

Los perfiles del umbral a través de las fronteras (métrica 4) se obtienen en Earth Engine con
`gee/zoning.threshold_profiles(...)`: muestreo de la imagen del umbral en puntos a ±250 m de cada
frontera, cada 500 m a lo largo de ella.

El σ de un conjunto de celdas se calcula **sumando los histogramas** y tomando el IQR del
histograma combinado. Así, cada zonificación se evalúa en milisegundos sin volver a Earth
Engine. La resolución de 0,01 en ΔNDVI basta, porque los σ están entre 0,02 y 0,05; comprobar en
una prueba que el error frente al cálculo exacto es < 0,001.

---

## 15. Plan de pruebas

### 15.1 Unitarias (`tests/test_zoning.py`, sin red)

Datos sintéticos: malla 20 × 20 con 3 regiones contiguas conocidas, variables con medias
distintas por región y ruido gaussiano, y una celda "isla".

| Prueba | Comprueba |
|---|---|
| `test_build_grid_cells_and_area` | Número de celdas, `frac_aoi` y descarte por debajo del 25 % con un AOI cuadrado |
| `test_adjacency_rook_queen_symmetric` | Simetría y número de vecinos de esquinas, bordes e interior |
| `test_graph_connected_after_island_fix` | La isla se une y el grafo queda conexo |
| `test_prepare_features_weights_groups` | Un grupo de 5 variables pesa igual que uno de 1 en la distancia |
| `test_prepare_features_robust_to_outliers` | Un valor extremo no cambia el escalado de las demás celdas |
| `test_apply_features_same_transform` | La malla de 500 m se transforma con los parámetros de la de 1 km |
| `test_postprocess_contiguity_and_min_area` | Tras posprocesar, cada zona es conexa y ≥ área mínima |
| `test_postprocess_merges_to_longest_border` | El fragmento va a la zona con más frontera común |
| `test_renumber_by_elevation` | La zona 1 es la de menor elevación mediana |
| `test_homogeneity_perfect_partition` | R² ≈ 1 con la partición verdadera sin ruido |
| `test_stability_identical_runs` | ARI = 1 con corridas idénticas |
| `test_noise_histogram_sigma_matches_exact` | σ por histograma frente a IQR/1,349 exacto: error < 0,001 |
| `test_noise_utility_prefers_true_zones` | Con σ sintético distinto por región, la partición verdadera mejora la transferencia y la uniformidad frente a R1 |
| `test_noise_utility_fallback` | Con pocos píxeles se usa el respaldo y se cuenta en la métrica 4 |
| `test_score_and_rank_filters_and_tiebreak` | Filtros eliminatorios y desempate por simplicidad |
| `test_independence_no_old_sample_columns` | `prepare_features` y `run_method` rechazan columnas de etiquetas, `estrato` o `particion` |
| `test_reserve_pairs_not_loaded_by_default` | `load_noise_histograms()` no devuelve los pares de reserva salvo con `include_reserve=True` |
| `test_noise_utility_rejects_reserve_pairs` | `noise_utility` lanza `ValueError` si recibe un par de reserva |
| `test_effective_k_perfect_coherence` | Con σ sintético igual al usado en el umbral, `k_ef` = 5,5 en todas las celdas (salvo donde manda el piso) |
| `test_effective_k_detects_incoherence` | Con dos regiones de σ distinto y umbral solo por pendiente, el IQR de `k_ef` es mayor que con umbral por zona |
| `test_exceedance_matches_histogram` | La tasa de excedencia coincide con la fracción exacta de una serie sintética (± 0,005) |
| `test_paired_block_bootstrap_deterministic` | Misma semilla, mismo IC; diferencia 0 cuando B2 = B2Z |
| `test_decide_rules` | Casos que producen "coherente", "no_coherente" y "no_concluyente" según §12.6 |

### 15.2 Métodos (`tests/test_zoning_methods.py`)

- Cada método M1–M7 (M7 con superpíxeles sintéticos) recupera las 3 regiones sintéticas con
  **ARI ≥ 0,9** tras el posprocesamiento.
- M3–M6 devuelven zonas contiguas **antes** del posprocesamiento.
- M6 devuelve más zonas con un área mínima menor.
- Mismas entradas y semilla → mismo resultado (determinismo).
- Pruebas de `pygeoda`/`spopt` con `pytest.importorskip`.

### 15.3 Regresión del detector

- `test_noise_by_group_equals_noise_by_slope` (marca `gee`): con `group = clase_pendiente`, los σ
  del par 2019→2020 coinciden con `sigmas_2019_2020.json` (± 1e-6).
- `test_adaptive_threshold_without_zones_unchanged` (marca `gee`): con `zones=None`, el área
  candidata B2 de 2019→2020 es idéntica a la precalculada.
- `test_store_fingerprint_unchanged_when_mode_none`: las huellas actuales no cambian con
  `[zonificacion]` por defecto.
- `test_fingerprint_changes_with_zone_file`: con `B2Z`, modificar el GeoJSON cambia la huella.

### 15.4 Integración con Earth Engine (marca `gee`)

| Prueba | Comprueba |
|---|---|
| `test_cell_features_ranges` | Rangos físicos de §5.4 en 50 celdas al azar |
| `test_zone_image_matches_geojson` | 200 puntos al azar: la zona de la imagen coincide con la del polígono (salvo a < 30 m del borde) |
| `test_zone_weights_sum_to_one` | Pesos ∈ [0, 1] que suman 1 ± 1e-6 |
| `test_b2z_subset_logic` | B2Z respeta los mismos filtros de B2 (pendiente, agua, cultivos): solo cambia el umbral |
| `test_noise_histograms_export_small` | Exportación de histogramas para 10 celdas y un par: suma de conteos = píxeles estables |

### 15.5 Evaluación de coherencia (integración, marca `gee`)

- `test_threshold_profiles_small`: perfiles a ±250 m en una frontera corta devuelven valores
  en ambos lados y, con `transicion_m = 0`, el salto coincide con la diferencia de σ × k entre
  las dos zonas.
- `test_coherence_command_writes_outputs`: `zonas coherencia` con histogramas sintéticos
  (sustituidos con `monkeypatch`) escribe `evaluacion_coherencia.csv` con las columnas de §12.7
  y su JSON.

(Las pruebas de la muestra nueva están en el Anexo A, para cuando se implemente.)

### 15.6 Interfaz

- *Datos y método* muestra el mapa de zonas si existe el archivo y un `st.info` si no.
- El modo normal sigue con 5 pestañas; `B2Z` solo aparece en modo avanzado.

### 15.7 Calidad

`ruff check`, `ruff format --check` y `pytest` en verde (sin `-m gee`); las pruebas `gee` con
`EE_PROJECT=galapagossafe`.

---

## 16. Salidas, trazabilidad y documentación

### 16.1 Árbol de salidas

```
data/zonas/
  zonas_v1.geojson              zonificación congelada
  zonas_v1.json                 método, parámetros, protocolo, puntaje, SHA-256
  zonas_v1_celdas.csv           cell_id → zona
  vertiente.geojson             (si hubo que digitalizarla)
resultados/zonificacion/
  protocolo.json / .sha256      pre-registro
  malla_1km.geojson, malla_500m.geojson
  variables_celdas_1km.csv (+ .json), variables_celdas_500m.csv
  correlaciones.csv, pca_cargas.csv
  ruido/hist_<par>.parquet      histogramas de ΔNDVI estable (entrenamiento y validación)
  ruido/reserva/hist_<par>.parquet   pares de reserva: solo los lee "zonas coherencia"
  corridas/<huella>.csv         una por corrida
  metricas_metodos.csv          C1–C7 por corrida y combinación
  ranking.csv                   filtros, puntaje, bootstrap del ranking
  sigmas_<par>_B2.json, sigmas_<par>_B2Z.json
  evaluacion_coherencia.csv / .json   resultado de §12
  figuras/                      variables, mapas por método, dendrogramas, σ, k efectivo, falsas alarmas, bordes
  informe_zonificacion.md
  LEEME.md                      columnas y unidades de cada archivo
```

### 16.2 Documentación a actualizar

1. **README.md:** sección "Zonificación y variante B2Z (v2.2)" con qué es, cómo se eligió el
   método, comandos y resultados. Versión `2.2.0` en `pyproject.toml`.
2. **GUIA_DE_USO.md:** qué son las zonas, cómo verlas en la app y qué cambia en B2Z, en lenguaje
   sencillo.
3. **revision.md:** nueva técnica "Umbral por zona × pendiente", con su estado y enlace al
   informe.
4. **Ficha metodológica** (`views/methodology.py`): no cambia en esta versión. B2Z solo se
   añadiría con su candado tras la validación con etiquetas (Anexo A).
5. **Informe del curso:** la comparación de métodos (§10.5) y la evaluación de coherencia
   (§12.8) son directamente secciones de metodología y resultados. La limitación "precisión no
   verificada" y el Anexo A van en la sección de trabajo futuro.

---

## 17. Cronograma y dependencias

| Fase | Contenido | Depende de | Esfuerzo |
|---|---|---|---|
| Z0 | Dependencias, configuración, huella, protocolo | — | 0,5 día |
| Z1 | Malla, vecindad, agua, SNIC | Z0 | 0,5 día |
| Z2 | Variables por celda (incluida `frac_limpia`) | Z1 | 1,5 días (Earth Engine) |
| Z3 | Preprocesamiento | Z2 | 0,5 día |
| Z4–Z5 | Métodos y posprocesamiento | Z3 | 1,5 días |
| Z6 | Criterios, incluida la exportación de histogramas de ruido | Z5 (histogramas: en paralelo desde Z1) | 2 días |
| Z7 | Selección, congelamiento, informe de la comparación | Z6 | 1 día |
| Z8 | Integración B2Z en la detección y regresión | Z7 | 1,5 días |
| Z9 | Evaluación de coherencia sin etiquetas (pares de reserva, perfiles de borde, polígonos B2Z de la serie) | Z8 | 1,5 días (incluye el precálculo de B2Z) |
| Z10 | CLI y app | Z7 (app), Z8 (B2Z) | 1,5 días |
| Doc | Documentación y cierre | Todas | 0,5 día |

**Ruta crítica:** Z0 → Z1 → Z2 → Z3 → Z4/Z5 → Z6 → Z7 → Z8 → Z9. Los histogramas de ruido (§9.4)
pueden exportarse en Earth Engine mientras se programan Z3–Z5.

**Total estimado:** unos 12 días de trabajo, sin etiquetado manual.

**Puntos de parada naturales:**

- al terminar Z7: comparación de métodos con criterios objetivos y zonificación elegida;
- al terminar Z9: además, la respuesta a si el umbral por zona es más coherente que el de B2.

La validación con etiquetas (Anexo A) no está en este cronograma.

---

## 18. Riesgos y mitigaciones

| Riesgo | Efecto | Mitigación |
|---|---|---|
| `pygeoda` no instala en Windows | No se comparan SKATER, REDCAP ni max-p | Alternativa `spopt`; si falla, documentarlo y comparar M1–M3, M7 y R0 |
| Elegir el método mirando resultados | Selección sesgada | Protocolo con hash antes de ejecutar; cambios solo en `protocolo_v2.json` con motivo |
| Píxeles "estables" contaminados por cambios reales | σ inflado en zonas con más cambio | Exclusión de Hansen, quemas, agua y cultivos; σ robusto (IQR) |
| Muchas zonas → combinaciones con pocos píxeles | σ inestable | `sigma_min_pixeles`, respaldo jerárquico, métrica 4 de C4, límite K ≤ 6 |
| Saltos del umbral en las fronteras | Candidatos que aparecen o desaparecen en el borde | Transición suave (`transicion_m`); revisar candidatos a < 1 km de bordes en Z9 |
| Zonas que dependen del periodo de las variables dinámicas | Zonificación inestable en el tiempo | Estabilidad temporal (§9.3) como criterio; F1 (solo física permanente) en la rejilla |
| Bordes cuadrados de la malla de 1 km | Fronteras poco naturales | M7 (SNIC) y simplificación de polígonos; la transición suave reduce el efecto en el umbral |
| Silueta que castiga a los métodos con contigüidad | Comparación injusta | Silueta solo como criterio menor (10 % junto a R²) y comparada dentro del mismo k |
| Ninguna zonificación supera a R1 | No hay B2Z | Resultado válido; se documenta y se conserva B2 |
| Un umbral más coherente no implica mejor detección | Se sobrevalora B2Z | B2Z no pasa a ser el detector vigente; el informe declara "precisión no verificada" y remite al Anexo A |
| Circularidad: σ medido por zona hace uniforme la tasa media por zona | Mejora aparente | Métricas principales por celda (§12.2); la uniformidad entre zonas solo es descriptiva |
| Mirar los pares de reserva antes de tiempo | Evaluación final sesgada | Carpeta `ruido/reserva/`, `include_reserve=False` por defecto y pruebas que lo verifican |
| Los dos pares de reserva discrepan | Conclusión débil | Resultado "no concluyente" fijado en §12.6; no se elige el par favorable |

---

## 19. Criterios de aceptación

1. `protocolo.json` existe con su hash **antes** de la primera corrida de métodos (fechas en el
   informe).
2. Se compararon al menos R0, R1, M1, M2, M3 y M7; y M4, M5 y M6 si su librería pudo
   instalarse (si no, consta el motivo).
3. `metricas_metodos.csv` contiene C1–C7 para todas las corridas; `ranking.csv` aplica los
   filtros, el puntaje y el desempate del protocolo, y su porcentaje de bootstrap.
4. `zonas_v1.geojson` está congelado con su JSON y SHA-256, y todas sus zonas son contiguas y
   ≥ 100 km². O bien consta que ninguna zonificación superó a R1.
5. Con `modo = "ninguna"`, la detección B/B2 y las huellas de caché son idénticas a las
   anteriores (pruebas en verde).
6. `B2Z` funciona en la CLI y en la app (modo avanzado) y guarda σ por zona × pendiente por par.
7. Los pares de reserva no se leyeron antes de congelar las zonas (pruebas de §15.1 en verde y
   fechas de los archivos en el informe).
8. `evaluacion_coherencia.csv` contiene las métricas de §12.3 para los dos pares de reserva,
   B2 y B2Z, con sus IC, y la decisión ("coherente", "no coherente" o "no concluyente") sigue
   la regla de §12.6.
9. El informe declara de forma explícita que la precisión de B2Z no está verificada y remite al
   Anexo A.
10. Ninguna etapa usó la muestra de 160 puntos (prueba de independencia en verde).
11. `ruff` y `pytest` en verde; pruebas `gee` en verde con `EE_PROJECT`.

---

## 20. Lista de verificación final

- [ ] Z0 · `pygeoda` (o `spopt`) instalado y argumentos verificados con `help()`
- [ ] Z0 · `ZoningConfig`, `[zonificacion]`, `variant_mode = "B2Z"` y huella de caché
- [ ] Z0 · `protocolo.json` y `protocolo.sha256` creados antes de cualquier corrida
- [ ] Z1 · Mallas de 1 km y 500 m, vecindad torre/reina, agua, islas
- [ ] Z1 · Superpíxeles SNIC (tamaños 10 y 20)
- [ ] Z2 · Variables de terreno, clima, nubosidad, vegetación, cobertura y vertiente
- [ ] Z2 · Controles de calidad, mapas de variables y correlaciones
- [ ] Z3 · Preprocesamiento con pesos por grupo y PCA; conjuntos F1, F2 y F3
- [ ] Z4 · R0, R1 y M1–M7 con sus rejillas y semillas
- [ ] Z5 · Posprocesamiento común aplicado a todos
- [ ] Z6 · Histogramas de ruido de todos los pares exportados
- [ ] Z6 · C1–C7 calculados para todas las corridas
- [ ] Z7 · Filtros, puntaje, bootstrap del ranking y desempate
- [ ] Z7 · `zonas_v1.*` congelado e informe de comparación escrito
- [ ] Z8 · `noise_by_group`, `adaptive_threshold(zones=...)`, transición suave y variante B2Z
- [ ] Z8 · Pruebas de regresión de B/B2 en verde
- [ ] Z8 · `transicion_m` elegida con los pares de validación (§11.3)
- [ ] Z9 · Polígonos B2Z de la serie precalculados; σ de B2 y B2Z por par guardados
- [ ] Z9 · k efectivo, excedencia por celda, bordes y cambios de área en los pares de reserva
- [ ] Z9 · Bootstrap pareado por bloques, decisión según §12.6 y `evaluacion_coherencia.*`
- [ ] Z9 · SNGR por zona (descriptiva) e informe con la limitación "precisión no verificada"
- [ ] Z10 · Comandos `deslizamientos zonas ...` y vistas de la app
- [ ] Pruebas unitarias, de métodos, de regresión, de integración y de interfaz en verde
- [ ] README, GUIA_DE_USO, revision.md, `LEEME.md` e informe; versión 2.2.0

---

## 21. Referencias

- Assunção, R. M., Neves, M. C., Câmara, G. y da Costa Freitas, C. (2006). Efficient
  regionalization techniques for socio-economic geographical units using minimum spanning
  trees. *International Journal of Geographical Information Science*, 20(7), 797–811. (SKATER)
- Guo, D. (2008). Regionalization with dynamically constrained agglomerative clustering and
  partitioning (REDCAP). *International Journal of Geographical Information Science*, 22(7),
  801–823.
- Duque, J. C., Anselin, L. y Rey, S. J. (2012). The max-p-regions problem. *Journal of Regional
  Science*, 52(3), 397–419.
- Achanta, R. y Süsstrunk, S. (2017). Superpixels and polygons using simple non-iterative
  clustering. *CVPR*. (SNIC)
- Ward, J. H. (1963). Hierarchical grouping to optimize an objective function. *Journal of the
  American Statistical Association*, 58(301), 236–244.
- Hubert, L. y Arabie, P. (1985). Comparing partitions. *Journal of Classification*, 2, 193–218.
  (ARI)
- Olofsson, P. et al. (2014). Good practices for estimating area and assessing accuracy of land
  change. *Remote Sensing of Environment*, 148, 42–57.
- Funk, C. et al. (2015). The climate hazards infrared precipitation with stations — a new
  environmental record for monitoring extremes. *Scientific Data*, 2, 150066. (CHIRPS)

---

## Anexo A — Trabajo futuro: validación con etiquetas

**Estado:** no se implementa en esta versión (decisión del 9 de diciembre de 2026). Se
documenta aquí para que pueda retomarse sin rediseñar nada. Requiere fotointerpretación
**manual** por una persona; ninguna parte puede automatizarse sin perder la independencia de la
referencia.

> **Actualización (13 de diciembre de 2026): implementado con un diseño por discrepancias que
> sustituye a A.2–A.4.** B2 y B2Z solo difieren en el 2–7 % del área detectada. Las zonas donde
> ambas detectan, o ninguna, se cancelan al compararlas, así que solo se etiquetan los lugares
> donde difieren:
>
> 1. `deslizamientos zonas discrepancias` toma en Earth Engine **todos** los píxeles de 10 m en
>    discrepancia de los 6 pares (2019→2025), en teselas, y guarda el área exacta por par ×
>    estrato × zona (`data/validacion/zonas_b2_b2z.json`).
> 2. Sortea 60 puntos donde B2Z **añade** detección (solo_B2Z), 60 donde la **quita**
>    (solo_B2) y 30 controles donde ambas detectan. El sorteo es al azar entre píxeles, así que
>    la muestra es autoponderada por área, con ≥ 30 m entre puntos del mismo par.
> 3. Se etiqueta a ciegas en la app (*Validación → B2 vs B2Z (zonas)*, teclas D/N/I): el
>    archivo de etiquetas no lleva estrato ni zona, que van en `zonas_b2_b2z_claves.csv`.
> 4. Métricas (Olofsson et al., 2014): ΔTP = A(añade)·p(añade) − A(quita)·p(quita) y
>    ΔFP = A(añade)·(1 − p(añade)) − A(quita)·(1 − p(quita)), con IC95 por bootstrap.
>    Veredicto: `B2Z_mejor` / `B2_mejor` / `compromiso` / `insuficiente`.
>
> El código está en `domain/zone_labels.py`, `gee/zone_labels.py` y
> `app/views/zone_labeling.py`. No usa la muestra de 160 puntos.

### A.1 Qué respondería

Si `B2Z` es más preciso o más exhaustivo que `B2`, por zona y para todo el cantón. Es la
condición para que `B2Z` pueda pasar a ser el detector vigente.

### A.2 Diseño de la muestra

- **Par:** 2019→2020, por la disponibilidad de imágenes Wayback (README, v0.5). Como
  sensibilidad, un segundo par reciente con buena disponibilidad Wayback.
- **Estratos:** zona (K zonas) × condición de detección:
  - `ambas`: B2∩B2Z;
  - `solo_B2Z`: lo que B2Z añade;
  - `solo_B2`: lo que B2Z quita;
  - `ninguna`: el resto.
- **Tamaño:** para estimar una precisión cercana a 0,3 con un semiancho del intervalo de ±0,15
  hacen falta n ≈ 1,96² · 0,3 · 0,7 / 0,15² ≈ 36 puntos. Con eso:
  - `ambas`: 36 por zona;
  - `solo_B2Z` y `solo_B2`: 36 cada uno en total, repartidos entre zonas en proporción al área
    (mínimo 5 por zona);
  - `ninguna`: 20 por zona.
  - Con K = 4: unos **300 puntos** (5–10 horas efectivas de etiquetado, más la segunda revisión).
  - **Mínimo defendible:** unos 150 puntos (`solo_B2Z` + `solo_B2` + 20 de `ambas` por zona),
    con intervalos más anchos.
- **Exclusiones:** ningún punto a menos de 200 m de la muestra de 160 (independencia del
  intérprete), ni a menos de 30 m de otro de la muestra nueva, ni en agua.
- **Partición:** bloques espaciales de 5 km asignados al 50 % a `calibracion` y `prueba`, con una
  semilla nueva y fija.
- **Implementación:** extender `gee/validation.stratified_sample` con un argumento
  `class_image` opcional (`zona*10 + estrato`), `n_per_stratum` por clase compuesta y una lista
  de puntos a excluir con su radio. Salida: `data/validacion/muestra_zonas_<par>.csv`, `.kml` y
  `.json` (con los parámetros de B2, B2Z y el SHA-256 de `zonas_v1.geojson`). El candado 🔒/⚠️
  debe vigilar también `[zonificacion]` para esta muestra. Comando: `deslizamientos zonas
  muestra --desde 2019 --hasta 2020`.

### A.3 Etiquetado

- Mismo flujo que la muestra de 160: etiquetado **ciego** (sin estrato, zona ni predicciones),
  en la app o en Google Earth Pro, con imágenes Wayback y su fecha de captura en las notas.
- Mismas clases (`deslizamiento`, `no_deslizamiento`, `incierto`) y causa en los negativos.
- Segunda revisión del 20 % de cada estrato (`double_review_ids`, semilla fija) por otra
  persona, y kappa de Cohen.
- Orden de los puntos barajado.
- Se puede escalonar: primero `calibracion`, después `prueba`.

### A.4 Métricas

Con `domain/validation.evaluate` y los estimadores ponderados por área (Olofsson et al., 2014),
por zona y para todo el cantón:

- precisión, exhaustividad, F1 y MCC con intervalos bootstrap;
- diferencia B2Z − B2 con bootstrap pareado (`paired_bootstrap_diff`) y prueba de McNemar sobre
  `solo_B2Z` ∪ `solo_B2`;
- precisión de los estratos de diferencia (qué fracción de lo que B2Z añade, o quita, es
  deslizamiento).

Comando: `deslizamientos zonas evaluar --muestra ...`, con registro en
`resultados/experimentos/registro.csv` (identificadores `Z-B2-prueba` y `Z-B2Z-prueba`).

### A.5 Uso de la partición y regla de decisión

- `calibracion`: solo para revisar decisiones abiertas (por ejemplo, `transicion_m` o Z-E2) con
  la nueva evidencia.
- `prueba`: una sola evaluación con la configuración congelada.
- Adoptar `B2Z` como detector vigente si: el límite inferior del IC 95 % de ΔF1 (B2Z − B2) es
  > −0,02; la precisión mejora en al menos la mitad de las zonas (o la coherencia de §12 se
  cumplió y la precisión global no empeora); y la exhaustividad SNGR por zona no cae más de 10
  puntos en ninguna zona.

### A.6 Pruebas a añadir cuando se implemente

- Ningún punto a menos de 200 m de la muestra de 160 ni a menos de 30 m de otro.
- Los conteos por estrato coinciden con el diseño (o con el máximo disponible, avisándolo).
- El CSV de etiquetado no contiene estrato, zona ni predicciones.

### A.7 Después

Con positivos confirmados por zona, si alguna llega a ≥ 10 deslizamientos en `calibracion`, se
puede plantear calibrar en ella parámetros con etiquetas (pendiente mínima, `k`), con su propio
protocolo y sin tocar `prueba`.
