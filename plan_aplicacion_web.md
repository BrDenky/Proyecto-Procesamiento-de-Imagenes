# Plan de implementación — Aplicación web profesional (migración desde Streamlit)

**Proyecto:** Detección de deslizamientos de tierra — cantón Cotacachi (Imbabura, Ecuador)
**Versión del plan:** 1.0 · 13 de diciembre de 2026
**Estado:** propuesto, no iniciado
**Sustituye a:** la interfaz Streamlit (`app.py`, `src/deslizamientos/app/`)
**No cambia:** el método congelado (v2.1.0, variante B / B2), la CLI `deslizamientos`, los módulos
`domain/`, `gee/` e `imagery/`, los datos de `data/` ni los resultados de `resultados/`

---

## Índice

1. [Resumen](#1-resumen)
2. [Objetivos y no objetivos](#2-objetivos-y-no-objetivos)
3. [Punto de partida: qué hay hoy](#3-punto-de-partida-qué-hay-hoy)
4. [Arquitectura](#4-arquitectura)
5. [Estructura de carpetas](#5-estructura-de-carpetas)
6. [Backend: API en FastAPI](#6-backend-api-en-fastapi)
7. [Frontend: arquitectura](#7-frontend-arquitectura)
8. [Arquitectura de la información (pantallas)](#8-arquitectura-de-la-información-pantallas)
9. [El mapa 3D y la selección de áreas](#9-el-mapa-3d-y-la-selección-de-áreas)
10. [Sistema de diseño: paleta, tipografía y componentes](#10-sistema-de-diseño-paleta-tipografía-y-componentes)
11. [Animaciones](#11-animaciones)
12. [Tabla de migración: cada función actual y su destino](#12-tabla-de-migración-cada-función-actual-y-su-destino)
13. [Calidad: pruebas, accesibilidad y rendimiento](#13-calidad-pruebas-accesibilidad-y-rendimiento)
14. [Fases, entregables y criterios de aceptación](#14-fases-entregables-y-criterios-de-aceptación)
15. [Retiro de Streamlit](#15-retiro-de-streamlit)
16. [Despliegue](#16-despliegue)
17. [Riesgos y mitigaciones](#17-riesgos-y-mitigaciones)
18. [Lista de verificación final](#18-lista-de-verificación-final)

---

## 1. Resumen

La interfaz actual en Streamlit creció por acumulación: 5 pestañas visibles, 2 avanzadas, ~13
secciones de parámetros en la barra lateral, ~40 bloques entre subtítulos y desplegables, y 5
archivos de vistas que ya no se usan. Además, Streamlit vuelve a ejecutar la página entera con cada
interacción, lo que impide un mapa 3D con dibujo de áreas y filtros inmediatos.

Se construye una **aplicación web propia** con dos piezas:

| Pieza | Tecnología | Rol |
|---|---|---|
| **API** | Python 3.11 + FastAPI | Expone, sin reescribirla, la lógica actual (`domain/`, `gee/`, `imagery/`, `store`). Sirve teselas de Earth Engine, polígonos, series, validación y trabajos largos. |
| **Web** | TypeScript + React 19 + Vite + MapLibre GL JS + deck.gl | Mapa 3D a pantalla completa, selección de áreas, filtros, inspector, validación y resultados. |

La aplicación se reorganiza en **4 secciones** (Explorar, Validar, Resultados, Datos y método)
alrededor de un mapa 3D, con una paleta oscura sobria («Basalto») y animaciones cortas,
funcionales y estables.

**Esfuerzo estimado:** 45–55 días de trabajo (≈ 9–11 semanas a media jornada, ≈ 6–7 semanas a
jornada completa). Ver la [sección 14](#14-fases-entregables-y-criterios-de-aceptación).

**Regla de transición:** Streamlit sigue funcionando hasta que la nueva aplicación cubra todo
(fase 9). En particular, el etiquetado B2 vs B2Z en curso puede continuar en Streamlit: ambos
leen y escriben los mismos archivos de `data/validacion/`.

---

## 2. Objetivos y no objetivos

### 2.1 Objetivos

1. **Útil para geólogos.** Navegar el cantón en 3D sobre el relieve real; seleccionar un área
   (polígono, rectángulo, lazo, buffer de un punto o de una parroquia/zona); ver qué se detectó
   ahí, filtrarlo y exportarlo a formatos SIG (GeoPackage, GeoJSON, KML, CSV).
2. **Migrar todo lo que aporta.** Cada función de la app actual tiene un destino explícito
   ([sección 12](#12-tabla-de-migración-cada-función-actual-y-su-destino)); lo que se elimina se
   justifica.
3. **Limpio.** 4 secciones, sin barra lateral de parámetros; el método congelado se muestra, no
   se edita (salvo en un modo investigador explícito).
4. **Profesional.** Paleta sobria y accesible (WCAG 2.2 AA), tipografía técnica, cifras con
   unidades e incertidumbre, enlaces compartibles a una vista exacta del mapa.
5. **Animaciones vistosas pero estables.** 60 fps, sin saltos de maquetación, con respeto a
   `prefers-reduced-motion`.
6. **Mantenible.** Tipos compartidos generados desde la API (OpenAPI), pruebas en las dos piezas,
   cero lógica científica duplicada en el frontend.

### 2.2 No objetivos (en esta versión)

- No se cambia el método de detección ni sus parámetros congelados.
- No se reescribe la lógica científica en TypeScript: el frontend solo filtra y dibuja.
- No hay cuentas de usuario múltiples ni permisos (aplicación de un equipo; ver
  [sección 16](#16-despliegue) si se publica).
- No hay modo sin conexión: Earth Engine es imprescindible para las capas en vivo.
- No hay app móvil; el diseño es para escritorio (≥ 1280 px) y se degrada con dignidad en tableta.

---

## 3. Punto de partida: qué hay hoy

### 3.1 Código

| Capa | Archivos | Líneas | ¿Depende de Streamlit? |
|---|---|---|---|
| Lógica científica | `domain/` (19 módulos) | ~7 900 | No |
| Earth Engine | `gee/` (17 módulos) | ~3 500 | No |
| Imágenes de alta resolución | `imagery/wayback.py` | 278 | No |
| Caché en disco | `store.py`, `precompute.py` | 484 | No |
| CLI | `cli.py`, `zoning_cli.py`, `zoning_compare.py`, `zoning_c5.py` | ~3 700 | No |
| **Interfaz** | `app/` (`services.py`, `sidebar.py`, `maps.py`, `charts.py`, 14 vistas) | ~5 900 | **Sí** |

Solo `app/` importa Streamlit. La mayor parte del trabajo de backend consiste en **separar
`app/services.py` de `st.cache_data`** (25 usos) y exponerlo por HTTP.

### 3.2 Interfaz actual

- **Pestañas visibles:** Resumen, Detección, Validación (con dos modos: muestra A/B y B2 vs B2Z),
  Contraste SNGR, Datos y método.
- **Pestañas avanzadas:** Eventos conocidos, Radar Sentinel-1.
- **Barra lateral:** conexión GEE, periodo, detección (variante, umbral), calidad de datos, nubes y
  compuesto, radar, lluvia, par de años, ficha del método vigente.
- **Vistas sin uso** (no las importa nadie): `inventory.py`, `pairs.py`, `coverage.py`,
  `comparison.py`, `sngr_reference.py` (~890 líneas).
- **Mapas:** folium + streamlit-folium, con capas de Earth Engine (`maps.ee_layer` → URL de
  teselas de `getMapId`).
- **Gráficos:** Plotly (`charts.py`).

### 3.3 Datos que la interfaz lee y escribe

| Ruta | Uso |
|---|---|
| `config.toml` | Parámetros del método y de la app |
| `data/aoi/Cotacachi.shp` | Límite del cantón |
| `data/zonas/zonas_v1.*` | Zonificación congelada ZE (4 zonas) |
| `data/sngr/sngr_cotacachi_2010_2023.csv` | Eventos SNGR |
| `data/eventos_conocidos.csv` | Eventos conocidos |
| `data/validacion/*.csv/json/kml` | Muestras y etiquetas (**escritura**) |
| `resultados/precalculo/` | Caché en disco (`store.disk_cached`) |
| `resultados/zonificacion/` | Ranking, coherencia Z9, fichas |
| `resultados/*.csv/json` | Auditorías, SNGR, modelo de probabilidad |

La nueva aplicación **conserva estos formatos** (la CLI y las pruebas dependen de ellos).

---

## 4. Arquitectura

```
┌──────────────────────────── Navegador ─────────────────────────────┐
│ React 19 + TypeScript (Vite)                                       │
│  ├─ MapLibre GL JS 5  ── mapa base, terreno 3D (raster-dem), capas │
│  ├─ deck.gl 9 (MapboxOverlay, intercalado) ── polígonos, puntos,   │
│  │                                             columnas 3D, selección│
│  ├─ Terra Draw ── dibujo de polígono / rectángulo / lazo / círculo │
│  ├─ Turf.js ── área, intersección, buffers (solo geometría ligera) │
│  ├─ TanStack Query ── caché y reintentos de la API                 │
│  ├─ Zustand ── estado del mapa, selección y filtros                │
│  └─ Apache ECharts 5 ── gráficos (series NDVI, lluvia, barras)     │
└───────────────▲───────────────────────────────▲────────────────────┘
                │ JSON / GeoJSON / PNG           │ SSE (progreso)
┌───────────────┴──────────── API (FastAPI) ─────┴────────────────────┐
│ routers/ → servicios/ (antes app/services.py, sin Streamlit)        │
│  ├─ proxy de teselas GEE con caché en disco                         │
│  ├─ trabajos largos (ThreadPoolExecutor + SSE)                      │
│  └─ lectura/escritura atómica de etiquetas (con bloqueo)            │
├─────────────────────────────────────────────────────────────────────┤
│ domain/  gee/  imagery/  store.py   (sin cambios)                   │
└───────────────▲─────────────────────────────────────────────────────┘
                │ earthengine-api
         Google Earth Engine (proyecto galapagossafe)
```

### 4.1 Decisiones y por qué

| Decisión | Elegido | Alternativas descartadas | Motivo |
|---|---|---|---|
| Backend | **FastAPI** | Django, Flask | Tipado con Pydantic, OpenAPI automático (tipos para el frontend), ejecuta funciones bloqueantes en hilos sin esfuerzo. |
| Empaquetado web | **Vite + SPA** | Next.js | No hace falta renderizado en servidor ni SEO; una SPA estática se sirve desde la misma API. Menos piezas. |
| Mapa | **MapLibre GL JS** | Leaflet, OpenLayers, Mapbox GL | Libre (sin token), WebGL, terreno 3D nativo, estilos declarativos, transiciones suaves. Leaflet no hace 3D. |
| Capas analíticas | **deck.gl** (intercalado en MapLibre) | Solo capas de MapLibre | Selección por píxel (*picking*) rápida, extrusiones 3D, miles de polígonos a 60 fps, transiciones animadas de atributos. |
| 3D global | — | CesiumJS | Cesium es excelente para globo y nubes de puntos, pero es pesado (~3 MB) y su estética es menos controlable. Para un cantón, MapLibre + deck.gl basta. |
| Dibujo | **Terra Draw** | mapbox-gl-draw | Mantenido, compatible con MapLibre 5, modos polígono/rectángulo/círculo/lazo/selección. |
| Componentes | **Radix UI + Tailwind CSS 4** (patrón shadcn/ui) | MUI, Ant Design | Accesibles, sin estética impuesta: la paleta es nuestra. |
| Gráficos | **Apache ECharts** | Plotly, Recharts | Canvas rápido, animaciones de entrada controlables, temas por tokens, tamaño razonable con importación por partes. |
| Animación de interfaz | **Motion** (antes Framer Motion) | CSS puro | Transiciones de montaje/desmontaje y de maquetación sin saltos; respeta reducción de movimiento. |
| Estado del servidor | **TanStack Query** | Redux | Caché, reintentos, cancelación y estados de carga sin código repetido. |
| Estado de la interfaz | **Zustand** | Redux, Context | Pequeño, sin repintados innecesarios del mapa. |
| Rutas | **React Router 7** | TanStack Router | Suficiente; el estado del mapa vive en la URL (ver 7.4). |

---

## 5. Estructura de carpetas

```
imagenes/
├── src/deslizamientos/
│   ├── domain/ gee/ imagery/         # sin cambios
│   ├── store.py precompute.py        # sin cambios
│   ├── cli.py zoning_cli.py …        # sin cambios
│   ├── servicios/                    # NUEVO: antes app/services.py, sin Streamlit
│   │   ├── __init__.py
│   │   ├── contexto.py               # Settings + AOI + Analysis cargados una vez
│   │   ├── capas.py                  # catálogo de capas y getMapId (antes maps.ee_layer)
│   │   ├── deteccion.py              # pares, estadísticas, candidatos, región
│   │   ├── series.py                 # serie temporal de un punto
│   │   ├── imagenes.py               # Wayback y miniaturas Sentinel-2
│   │   ├── validacion.py             # campañas, etiquetas, resultados, kappa
│   │   ├── sngr.py                   # eventos, aciertos, controles, Fisher
│   │   ├── lluvia.py                 # episodios, climatología, lluvia en eventos
│   │   ├── zonas.py                  # zonas, ranking, coherencia, σ por zona
│   │   ├── eventos.py                # análisis óptico + radar de un evento
│   │   └── exportacion.py            # GeoPackage, GeoJSON, KML, CSV, Drive
│   └── api/                          # NUEVO
│       ├── __init__.py
│       ├── main.py                   # crea la app, monta /api y la SPA
│       ├── esquemas.py               # modelos Pydantic (contratos)
│       ├── trabajos.py               # cola de trabajos largos + SSE
│       ├── teselas.py                # proxy de teselas con caché
│       └── routers/
│           ├── estado.py  mapa.py  region.py  punto.py
│           ├── validacion.py  sngr.py  lluvia.py  zonas.py
│           └── eventos.py  datos.py  exportacion.py
├── web/                              # NUEVO: frontend
│   ├── package.json  vite.config.ts  tsconfig.json  index.html
│   ├── src/
│   │   ├── main.tsx  App.tsx  routes.tsx
│   │   ├── api/
│   │   │   ├── schema.d.ts           # GENERADO desde OpenAPI (no editar)
│   │   │   ├── client.ts             # openapi-fetch tipado
│   │   │   └── queries/              # hooks de TanStack Query por recurso
│   │   ├── design/
│   │   │   ├── tokens.css            # paleta, tipografía, espaciado (variables CSS)
│   │   │   ├── data-palettes.ts      # paletas de datos (leyendas y deck.gl)
│   │   │   ├── motion.ts             # duraciones y curvas
│   │   │   └── echarts-theme.ts
│   │   ├── components/               # primitivas: Button, Panel, Tabs, Kpi, Legend…
│   │   ├── features/
│   │   │   ├── shell/                # barra superior, navegación, paleta de comandos
│   │   │   ├── explorar/
│   │   │   │   ├── MapView.tsx
│   │   │   │   ├── terrain.ts
│   │   │   │   ├── layers/           # catálogo, panel de capas, leyendas
│   │   │   │   ├── tools/            # selección, dibujo, medición, perfil, comparador
│   │   │   │   ├── inspector/        # punto, polígono, área
│   │   │   │   ├── filters/
│   │   │   │   └── timeline/
│   │   │   ├── validar/
│   │   │   ├── resultados/
│   │   │   ├── eventos/
│   │   │   └── datos/
│   │   ├── stores/                   # mapStore, selectionStore, filterStore
│   │   └── lib/                      # formato, coordenadas (UTM 17N), teclado, URL
│   ├── public/fonts/                 # IBM Plex Sans / Mono (autoalojadas)
│   └── tests/
│       ├── unit/                     # Vitest + Testing Library
│       └── e2e/                      # Playwright (+ capturas de referencia)
├── tests/                            # pytest existente + tests/api/
├── app.py  src/deslizamientos/app/   # LEGADO: se elimina en la fase 9
└── plan_aplicacion_web.md
```

---

## 6. Backend: API en FastAPI

### 6.1 Separar los servicios de Streamlit (primer paso, imprescindible)

`app/services.py` mezcla tres cosas: caché en memoria (`st.cache_data`, 25 usos), caché en disco
(`store.disk_cached`) y lógica de orquestación. Se mueve a `servicios/` así:

1. Cada función `@st.cache_data(...)` pasa a `@memo(ttl=6 h)`, un decorador propio sobre
   `cachetools.TTLCache` con bloqueo por clave (dos peticiones iguales simultáneas calculan una
   sola vez). `store.disk_cached` se conserva tal cual.
2. Los argumentos `settings`/`aoi_key` desaparecen de la firma pública: un `Contexto` único
   (`servicios/contexto.py`) carga `config.toml`, resuelve el AOI e inicializa Earth Engine al
   arrancar la API. Las funciones internas siguen recibiendo `Settings` para que las claves de
   caché en disco **no cambien** (se reutiliza `resultados/precalculo/`, 219 MB).
3. `maps.ee_layer` (folium) se reemplaza por `capas.publicar(image, vis)` que devuelve el
   `url_format` de `getMapId`; la parte de folium se elimina.
4. Mientras dure la transición, `app/services.py` queda como capa delgada que importa de
   `servicios/` y añade `st.cache_data`, para que Streamlit siga funcionando.

**Prueba de aceptación:** `pytest` completo pasa; Streamlit sigue funcionando; ninguna ruta de
`resultados/precalculo/` se regenera al abrir la app (mismas claves).

### 6.2 Convenciones

- Prefijo `/api`, JSON en `snake_case`, textos para el usuario en español.
- Identificador de par: `"2019-2020"`. Variantes: `"A" | "B" | "B2" | "B2Z"`.
- Geometrías en GeoJSON WGS84 (EPSG:4326). Áreas en m², distancias en m.
- Errores: `{"error": {"codigo": "gee_timeout", "mensaje": "…", "detalle": {...}}}` con códigos
  estables: `gee_no_autenticado`, `gee_timeout`, `gee_cuota`, `region_demasiado_grande`,
  `no_encontrado`, `conflicto_etiqueta`, `entrada_invalida`.
- Todas las funciones que llaman a Earth Engine son `def` (no `async def`): FastAPI las ejecuta en
  su grupo de hilos. Un semáforo global limita a **6** las llamadas simultáneas a GEE.

### 6.3 Endpoints

**Estado y contexto**

| Método | Ruta | Devuelve | Origen actual |
|---|---|---|---|
| GET | `/api/estado` | versión, método congelado (huella), proyecto GEE, conexión OK | `sidebar._method_card`, `services.connect` |
| GET | `/api/aoi` | GeoJSON del cantón + límites | `services.default_aoi` |
| GET | `/api/cobertura` | por año: cobertura válida, n.º de observaciones, clase de calidad | `services.coverages` + `classify_years` |
| GET | `/api/pares` | pares de la serie con calidad | `main._select_pairs` |

**Mapa y capas**

| Método | Ruta | Devuelve | Origen |
|---|---|---|---|
| GET | `/api/capas?par=2019-2020` | catálogo de capas (id, nombre, grupo, leyenda, `tiles` proxificadas, opacidad, visible por defecto) | `pair_layers`, `year_layers`, `series_layers` |
| GET | `/api/teselas/{capa}/{z}/{x}/{y}.png` | PNG (proxy con caché) | `getMapId().tile_fetcher` |
| GET | `/api/terreno/{z}/{x}/{y}.png` | DEM codificado Terrarium (opcional, ver 9.1) | nuevo |
| GET | `/api/pares/{par}/estadisticas` | área por clase de confianza, por variante | `pair_stats` |
| GET | `/api/pares/{par}/candidatos?variante=B2` | GeoJSON de polígonos con atributos (área, pendiente, ΔNDVI, confianza, zona, cobertura) | `candidate_features` |
| GET | `/api/zonas` | GeoJSON de las 4 zonas + resumen | `zone_geojson`, `zone_summary` |

**Punto e imágenes**

| Método | Ruta | Devuelve | Origen |
|---|---|---|---|
| GET | `/api/punto/serie?lat&lon` | serie NDVI anual/mensual | `point_series` |
| GET | `/api/punto/contexto?lat&lon&par` | pendiente, altitud, cobertura, zona, ΔNDVI, umbral aplicado, lluvia | nuevo (reduceRegion de un píxel) |
| GET | `/api/imagenes/wayback?lat&lon&desde&hasta` | capturas Esri Wayback con fecha | `wayback_captures` |
| GET | `/api/imagenes/wayback/recorte?url&lat&lon` | JPEG del recorte | `wayback_snapshot` |
| GET | `/api/imagenes/sentinel2?lat&lon&par` | miniaturas S2 antes/después | `thumbnail_images` |

**Región (área seleccionada)** — ver [sección 9.3](#93-flujo-de-selección-de-áreas)

| Método | Ruta | Devuelve |
|---|---|---|
| POST | `/api/region/resumen` | `{geometria, par}` → área, zonas que cruza (%), histograma de pendiente y altitud, cobertura, área candidata por variante. Respuesta < 5 s (reduceRegion a 30 m). |
| POST | `/api/region/analisis` | `{geometria, par, variante, parametros?}` → **trabajo**: detección a 10 m solo en la región, polígonos y estadísticas. Límite: 150 km² (si no, `region_demasiado_grande`). |
| POST | `/api/region/perfil` | `{linea, n=256}` → perfil de altitud, pendiente y ΔNDVI a lo largo de una línea |

**Trabajos largos**

| Método | Ruta | Devuelve |
|---|---|---|
| GET | `/api/trabajos/{id}` | estado (`en_cola`, `ejecutando`, `listo`, `error`), progreso 0–1, resultado o error |
| GET | `/api/trabajos/{id}/eventos` | SSE: `progreso`, `mensaje`, `listo`, `error` |
| DELETE | `/api/trabajos/{id}` | cancelación cooperativa |

Se usan para: análisis de región, análisis de evento, controles SNGR, auditoría de escenas larga,
exportaciones a Drive. Implementación: `ThreadPoolExecutor(max_workers=3)` + diccionario en
memoria con expiración de 1 h. No hace falta Celery/Redis para un equipo.

**Validación**

| Método | Ruta | Devuelve | Origen |
|---|---|---|---|
| GET | `/api/validacion/campanas` | campañas disponibles (muestra A/B 2019→2020, confirmación v2, episodio 2024-01-02, B2 vs B2Z), con progreso | archivos de `data/validacion/` |
| GET | `/api/validacion/{campana}/puntos?pendientes=1` | puntos **ciegos** (sin estrato) en orden de etiquetado | `validation.py`, `zone_labeling.py` |
| PUT | `/api/validacion/{campana}/puntos/{id}` | `{etiqueta, causa, interprete, notas, version}` → punto guardado. Escritura atómica con bloqueo; `409 conflicto_etiqueta` si `version` no coincide. | `_save` |
| POST | `/api/validacion/{campana}/deshacer` | revierte la última etiqueta del intérprete | historial `zb_history` |
| POST | `/api/validacion/{campana}/importar` | CSV de Google Earth Pro | importación actual |
| GET | `/api/validacion/{campana}/resultados` | métricas (precisión, exhaustividad ponderada por área, IC), veredicto B2 vs B2Z, por par y por zona | `domain/validation`, `domain/zone_labels.compare` |
| GET | `/api/validacion/{campana}/kappa` | acuerdo entre intérpretes | `agreement.py` |
| POST | `/api/validacion/campanas` | generar una nueva muestra (modo investigador) | `draw_sample` |
| GET | `/api/validacion/{campana}/iou` | IoU con polígonos de referencia | `reference_iou` |

**SNGR, lluvia, zonas, eventos, datos y exportación**

| Método | Ruta | Origen |
|---|---|---|
| GET | `/api/sngr/eventos?par` | `domain/sngr` |
| GET | `/api/sngr/aciertos?par&variante` | `sngr_event_hits` |
| POST | `/api/sngr/controles` (trabajo) | `sngr_controls` + Fisher |
| GET | `/api/lluvia/anual`, `/episodios`, `/climatologia`, `/en-eventos` | `rain_*` |
| GET | `/api/zonas/ranking`, `/coherencia`, `/api/pares/{par}/sigmas` | `zone_ranking_rows`, `coherence_rows`, `pair_zone_sigmas_table` |
| GET | `/api/eventos` | eventos conocidos + SNGR, unificados |
| POST | `/api/eventos/{id}/analisis` (trabajo) | `event_analysis` + `sar_analysis` |
| GET | `/api/datos/auditoria?inicio&fin` | `scene_audit` |
| GET | `/api/datos/fuentes` | fuentes externas (IIGE) |
| POST | `/api/exportar` | `{objeto: candidatos\|region\|validacion, formato: gpkg\|geojson\|kml\|csv, filtros}` → archivo |
| POST | `/api/exportar/drive` (trabajo) | `start_vector_export`, `start_raster_export` |
| GET | `/api/exportar/drive` | `tasks` |

### 6.4 Proxy de teselas

Las URL de `getMapId` caducan (horas) y exponen el token de la sesión. Por eso el navegador nunca
recibe URL de Earth Engine:

1. `/api/capas` registra cada capa con un id estable: `sha256(par, capa, vis, versión_método)[:16]`.
2. `/api/teselas/{id}/{z}/{x}/{y}.png` obtiene (o renueva si caducó) el `getMapId`, descarga la
   tesela y la guarda en `resultados/precalculo/teselas/{id}/{z}/{x}/{y}.png`.
3. Cabeceras: `Cache-Control: public, max-age=604800, immutable` (el id ya cambia si cambia el
   método). Teselas fuera del AOI + margen → `204` sin llamar a GEE.
4. Comando `deslizamientos teselas precalcular --zoom 9-14` para llenar la caché de las capas
   principales de los 6 pares (la apertura del mapa pasa a ser instantánea).

### 6.5 Etiquetas: escritura segura

- Bloqueo por archivo (`filelock`), escritura en temporal + `os.replace` (atómica).
- Cada punto lleva `version` (contador) para detectar ediciones simultáneas (dos pestañas abiertas).
- Se mantiene el formato CSV ciego actual (la CLI y `domain/zone_labels.py` lo leen); claves en
  archivo aparte, **nunca** expuestas por los endpoints de etiquetado.

### 6.6 Pruebas de la API

`tests/api/` con `fastapi.testclient.TestClient` y servicios simulados (como `_fake_services` en
`tests/test_app_ui.py`): contratos de cada endpoint, códigos de error, escritura de etiquetas
concurrente (dos hilos), que ningún endpoint de etiquetado filtre estrato ni zona, y que el proxy
de teselas no llame a GEE fuera del AOI. Las pruebas reales con GEE llevan el marcador `gee`.

---

## 7. Frontend: arquitectura

### 7.1 Herramientas

| Herramienta | Uso |
|---|---|
| Node 22 LTS + npm 10 | ya instalados en el equipo (v22.14 / 10.9) |
| Vite 6 | servidor de desarrollo con *proxy* a `http://localhost:8000/api` |
| TypeScript 5 en modo `strict` | sin `any` implícito |
| ESLint 9 + Prettier | estilo uniforme; regla `jsx-a11y` |
| `openapi-typescript` + `openapi-fetch` | `npm run api:tipos` regenera `src/api/schema.d.ts` desde `/api/openapi.json` |
| Vitest + Testing Library | pruebas unitarias y de componentes |
| Playwright | pruebas de extremo a extremo y capturas de referencia |

### 7.2 Estado

- **Servidor (TanStack Query):** una clave por recurso (`['candidatos', par, variante]`).
  `staleTime` largo (el método está congelado): 1 h para capas y candidatos, 0 para etiquetas.
  Las etiquetas usan **actualización optimista** (la interfaz avanza al siguiente punto sin esperar
  al servidor; si falla, se revierte y se avisa).
- **Interfaz (Zustand):** `mapStore` (cámara, 2D/3D, exageración, capas activas, opacidades),
  `selectionStore` (punto, polígono o área seleccionada), `filterStore` (filtros activos).
- **Sin lógica científica en el cliente:** el cliente filtra atributos ya calculados y mide
  geometrías con Turf; todo lo demás viene de la API.

### 7.3 Rutas

| Ruta | Pantalla |
|---|---|
| `/explorar` | Mapa (pantalla de inicio) |
| `/validar` · `/validar/:campana` | Lista de campañas · etiquetador |
| `/resultados` · `/resultados/:seccion` | Resumen y secciones de resultados |
| `/datos` · `/datos/:seccion` | Datos y método |

### 7.4 La URL guarda la vista

`/explorar?par=2020-2021&capas=b2,zonas,sngr&cam=0.3517,-78.7002,13.2,60,-20&sel=…` reproduce
exactamente cámara (lat, lon, zoom, inclinación, rumbo), par, capas y selección. Botón
**«Copiar enlace a esta vista»**: un geólogo comparte un hallazgo con un enlace.

---

## 8. Arquitectura de la información (pantallas)

### 8.1 Estructura general

```
┌─────────────────────────────────────────────────────────────────────────┐
│ ▲ Deslizamientos · Cotacachi   [Par: 2019 → 2020 ▾]   🔒 Método v2.1.0  ⌘K │  barra superior 48 px
├──┬──────────────────────────────────────────────────────────────────────┤
│🗺│                                                                      │
│✓ │                          contenido de la sección                     │
│📊│                                                                      │
│📚│                                                                      │
└──┴──────────────────────────────────────────────────────────────────────┘
 riel de navegación 56 px: Explorar · Validar · Resultados · Datos y método
```

- **Barra superior:** nombre del producto, selector de par (afecta a todas las secciones), insignia
  del método congelado (al pulsarla, abre la ficha del método), estado de conexión con GEE, paleta
  de comandos.
- **Paleta de comandos (Ctrl+K):** ir a coordenadas (WGS84 o UTM 17N), a una parroquia, a un evento
  SNGR, a un punto de validación por id; cambiar par; activar capas; acciones («Exportar
  selección»…).
- **Sin barra lateral de parámetros.** Los parámetros se ven en la ficha del método; solo se
  cambian en el **modo investigador** (sección 8.6).

### 8.2 Explorar (pantalla principal)

```
┌──────────┬────────────────────────────────────────────────┬─────────────┐
│ CAPAS    │                                                │ INSPECTOR   │
│ ▸ Detección│               MAPA 3D                       │ (aparece al │
│ ▸ Contexto │                                              │ seleccionar)│
│ ▸ Imagen   │     [herramientas ▣ ✎ ⬚ ◯ ⟋ 📏 ⇆]           │             │
│ ▸ Referencia│                                             │             │
│ FILTROS  │                              [2D|3D] [⟲] [N]   │             │
├──────────┴────────────────────────────────────────────────┴─────────────┤
│ LÍNEA DE TIEMPO  2019→20 ● 2020→21 ○ 2021→22 ○ 2022→23 ○ 2023→24 ○ …   │
└─────────────────────────────────────────────────────────────────────────┘
```

**Panel de capas** (izquierda, 280 px, plegable), en 4 grupos con leyenda, opacidad y
visibilidad:

| Grupo | Capas |
|---|---|
| Detección | Candidatos B2 (confianza 1–3), variante B2Z, variante A (solo espectral), sin evidencia, ΔNDVI, recurrencia en la serie |
| Contexto | Zonas ZE, pendiente, sombreado, quemas MODIS, lluvia del periodo, cobertura del suelo |
| Imagen | Sentinel-2 RGB año inicial / final, alta resolución (Esri Wayback), observaciones limpias (n_obs) |
| Referencia | Eventos SNGR, eventos conocidos, puntos de validación (con su etiqueta, sin estrato) |

**Herramientas** (barra flotante, con atajos):

| Herramienta | Atajo | Qué hace |
|---|---|---|
| Seleccionar | `V` | clic en polígono/punto → inspector |
| Polígono | `P` | dibuja un área |
| Rectángulo | `R` | dibuja un área rectangular |
| Círculo / buffer | `C` | radio desde un punto |
| Lazo | `L` | selección a mano alzada |
| Perfil | `F` | traza una línea → perfil de altitud, pendiente y ΔNDVI |
| Medir | `M` | distancia y área |
| Comparador | `S` | cortina antes/después (año inicial vs final) |

**Inspector** (derecha, 380 px, aparece al seleccionar):

- *Punto:* coordenadas WGS84 + UTM 17N (copiables), pendiente, altitud, zona, cobertura, ΔNDVI y
  umbral aplicado, imágenes Wayback antes/después con fecha, miniaturas Sentinel-2, serie NDVI,
  lluvia acumulada; enlaces a Google Earth / Maps.
- *Polígono candidato:* área, confianza, pendiente media, ΔNDVI, zona, recurrencia, evento SNGR más
  cercano, etiqueta de validación si existe.
- *Área seleccionada:* ver 9.3.

**Línea de tiempo** (abajo): los 6 pares con su calidad de datos (punto lleno/hueco/rayado);
flechas `←/→` cambian de par con un fundido de capas; botón ▶ recorre la serie.

**Filtros** (debajo de las capas): sobre los candidatos cargados, instantáneos: área mínima,
pendiente, confianza, zona, cobertura, distancia a ríos/vías (si se añade), «solo en el área
seleccionada». Una insignia indica cuántos polígonos quedan visibles.

### 8.3 Validar

- **Lista de campañas** (tarjetas): nombre, par, n.º de puntos, progreso, intérpretes, fecha.
  Campañas actuales: muestra A/B 2019→2020, confirmación v2, episodio 2024-01-02, B2 vs B2Z.
- **Etiquetador** (pantalla enfocada, sin distracciones):

```
┌───────────────────────────────────────────────┬─────────────────────┐
│  ANTES (Wayback 2019-09-03)  │  DESPUÉS (…)    │ zb-049 · 12 / 150   │
│                              │                 │ ███████░░░░░ 8 %     │
│        [ imagen ]            │   [ imagen ]    │ Pendiente 34° · 2629 m│
│                              │                 │ Causa  1 2 3 … 9      │
├──────────────────────────────┴─────────────────┤ Notas                │
│ S2 2020 │ S2 2021 │ mini-mapa 3D del entorno   │ [D] Deslizamiento    │
│                                                │ [N] No es            │
│ Abrir en Google Earth · copiar coordenadas     │ [I] Incierto         │
└────────────────────────────────────────────────┴─────────────────────┘
```

  Teclas: `D/N/I` etiquetan y avanzan; `1–9` causa; `←/→` navegar; `Z` deshacer; `Espacio`
  alterna antes/después a pantalla completa; `G` abre Google Earth. Precarga de las imágenes de los
  2 puntos siguientes (la espera desaparece; hoy tarda 10–20 s por punto).
- **Ceguera garantizada:** el etiquetador no recibe estrato, zona ni variante (contrato de la API).
- **Resultados de la campaña:** ocultos hasta completar, o tras confirmación explícita (como hoy).
- **Segunda revisión y kappa**, **importar CSV de Google Earth Pro**, **nueva campaña** (modo
  investigador).

### 8.4 Resultados

Página de lectura, en tarjetas, con las cifras clave arriba (animación de conteo):

1. **Rendimiento del método** — precisión y exhaustividad ponderada por área con IC95 (muestra
   2019→2020), con la advertencia de tamaño de muestra que ya existe.
2. **Contraste con el SNGR** — eventos detectados por variante, mapa de eventos, prueba exacta de
   Fisher frente a controles al azar, detalle por evento, cruce 1:1 con la muestra.
3. **B2 vs B2Z** — veredicto, ΔTP y ΔFP con IC, por par y por zona (cuando el etiquetado termine).
4. **Serie temporal** — área candidata por par y variante; recurrencia.
5. **Zonificación** — ranking de métodos, coherencia Z9, σ por zona × pendiente.

Cada tarjeta: «Ver en el mapa» (lleva a Explorar con las capas correctas) y «Exportar» (CSV/PNG).

### 8.5 Datos y método

1. **Ficha del método congelado** (lo que hoy está en la barra lateral, solo lectura).
2. **Cobertura de datos** — por año, mapa de observaciones limpias, auditoría de escenas
   Sentinel-2 (tabla con búsqueda).
3. **Precipitación** — productos, acuerdo entre productos, climatología.
4. **Zonificación del cantón** — mapa y descripción de las 4 zonas.
5. **Fuentes externas y oficiales** — SNGR, IIGE, referencias.
6. **Metodología** — texto de `methodology.py`, con fórmulas.

### 8.6 Modo investigador

Interruptor en la ficha del método (con aviso). Permite: cambiar parámetros de detección para un
**escenario temporal** (no altera el método congelado ni los archivos), generar campañas nuevas,
exportar a Google Drive, ver capas de diagnóstico. Todo lo creado en este modo lleva una marca
visible «Escenario no oficial».

### 8.7 Eventos

No es una sección aparte: desde Explorar (capa Referencia) o desde la paleta de comandos se elige
un evento SNGR o conocido → la cámara vuela al lugar y el inspector muestra el **análisis del
evento**: escenas S2 y S1 antes/después, cobertura óptica, candidatos ópticos, cambio de
retrodispersión Sentinel-1 (dB), lluvia en 1/3/7/30 días con percentil. Así se migran las pestañas
«Eventos conocidos» y «Radar Sentinel-1».

---

## 9. El mapa 3D y la selección de áreas

### 9.1 Terreno

- Fuente `raster-dem` con codificación Terrarium. **Por defecto:** AWS Terrain Tiles (libre, sin
  clave, CDN). **Opción de rigor:** `/api/terreno/{z}/{x}/{y}.png` que codifica en Earth Engine el
  mismo Copernicus DEM GLO-30 del análisis (`R = floor((h+32768)/256)`, `G = floor(h+32768) mod
  256`, `B = fracción·256`), para que lo que se ve y lo que se calcula usen el mismo relieve.
- `setTerrain({source, exaggeration})` con control de exageración 1×–3× (por defecto 1,5×).
- Cielo y niebla (`setSky`) suaves en 3D para dar profundidad sin distraer.
- Sombreado del relieve (`hillshade`) sobre el mapa base oscuro.

### 9.2 Capas sobre el terreno

- **Teselas raster de GEE** (candidatos, ΔNDVI, pendiente…) como fuentes `raster` de MapLibre:
  se drapean sobre el relieve automáticamente.
- **Polígonos candidatos** como `GeoJsonLayer` de deck.gl intercalado (`MapboxOverlay` con
  `interleaved: true`): selección por clic, resaltado al pasar el ratón, y en 3D opción de
  **extrusión por confianza o por ΔNDVI** (altura exagerada, desactivable).
- **Eventos SNGR** como `ScatterplotLayer`/`IconLayer`; **puntos de validación** coloreados por
  etiqueta.
- Mapa base: estilo vectorial oscuro propio (OpenFreeMap / Protomaps, sin clave) con etiquetas
  de parroquias y ríos; alternativa de imagen satelital (Esri World Imagery).
- Límite del cantón siempre visible; fuera del AOI, velo oscuro al 60 % (como hoy).

### 9.3 Flujo de selección de áreas

1. **Definir el área:** dibujarla (polígono, rectángulo, círculo, lazo), o «Usar como área»
   desde una zona ZE, una parroquia o un buffer alrededor de un evento.
2. **Resumen inmediato** (cliente, < 100 ms): área en km², n.º de candidatos y hectáreas por
   confianza dentro del área (Turf + polígonos ya cargados).
3. **Resumen del terreno** (`POST /api/region/resumen`, < 5 s): zonas que cruza, histogramas de
   pendiente y altitud, cobertura del suelo, área candidata por variante.
4. **Filtrar** solo dentro del área: los filtros de 8.2 con el ámbito «Área seleccionada».
   Fuera del área, los polígonos se atenúan al 25 %.
5. **Analizar en detalle** (`POST /api/region/analisis`, trabajo con barra de progreso): repite la
   detección a 10 m solo en el área (útil para pares sin precálculo, otra variante o un escenario
   del modo investigador). El resultado sustituye a los candidatos dentro del área, con un
   comparador «antes/ahora».
6. **Exportar**: GeoPackage (capas: área, candidatos filtrados, eventos SNGR dentro), GeoJSON,
   KML (Google Earth) o CSV de atributos. El archivo incluye un metadato con versión del método,
   par, filtros y fecha.
7. **Guardar como enlace** (URL) o como «área guardada» en `data/areas/*.geojson` para reabrirla.

### 9.4 Perfil del terreno

Herramienta pedida a menudo por geólogos: una línea sobre el mapa → gráfico de altitud con la
pendiente coloreada y los tramos con candidatos marcados; al mover el cursor sobre el gráfico, un
marcador recorre la línea en el mapa.

### 9.5 Rendimiento del mapa

- Máx. 2000 polígonos por par (límite actual de `candidate_features`); por encima, cambiar a
  teselas vectoriales (FlatGeobuf/PMTiles generadas por la CLI).
- `raster-fade-duration: 250` para que las teselas aparezcan con fundido y no «a saltos».
- En equipos sin GPU dedicada: 3D sigue disponible, pero se desactivan cielo, extrusiones y
  antialiasing (detección por `navigator.hardwareConcurrency` + medición de fps los primeros 2 s).

---

## 10. Sistema de diseño: paleta, tipografía y componentes

### 10.1 Principios

1. **El mapa es el protagonista:** la interfaz es oscura y neutra para que los colores de los datos
   destaquen; nada de colores saturados en la interfaz salvo para acciones y alertas.
2. **Un color, un significado:** los colores de datos no se reutilizan para la interfaz.
3. **Sobriedad institucional:** sin degradados llamativos, sin sombras duras, sin emojis en la
   interfaz (los iconos son de Lucide, trazo de 1,5 px).
4. **Accesible:** contraste de texto ≥ 4,5:1 (AA); paletas de datos aptas para daltonismo
   (comprobadas con simulación deuteranopía/protanopía); nunca solo color para comunicar.

### 10.2 Paleta de interfaz «Basalto» (tema oscuro, por defecto)

| Token | Hex | Uso |
|---|---|---|
| `--bg` | `#0E1216` | fondo de la aplicación |
| `--surface-1` | `#151B21` | paneles |
| `--surface-2` | `#1C242C` | tarjetas, campos |
| `--surface-3` | `#25303A` | elementos elevados, menú abierto |
| `--border` | `#2C3843` | bordes y separadores |
| `--border-strong` | `#3B4A57` | bordes de foco secundario |
| `--text-1` | `#E7ECF0` | texto principal (contraste 15,8:1 sobre `--bg`; 13,2:1 sobre `--surface-2`) |
| `--text-2` | `#A3B0BC` | texto secundario (8,5:1; 7,1:1 sobre `--surface-2`) |
| `--text-3` | `#8694A2` | ayudas y ejes (6,1:1; 5,1:1 sobre `--surface-2`) |
| `--accent` | `#4C9BD6` | acción principal, selección, foco (azul acero; 6,2:1) |
| `--accent-hover` | `#6AAEE0` | |
| `--accent-muted` | `#4C9BD61F` | fondo de elementos seleccionados |
| `--success` | `#3FA37F` | guardado, conexión OK |
| `--warning` | `#D9A33E` | datos escasos, avisos |
| `--danger` | `#D4574E` | errores, acciones destructivas |
| `--info` | `#7A9CC6` | notas metodológicas |

### 10.3 Tema claro «Caliza» (para informes y proyector)

| Token | Hex |
|---|---|
| `--bg` | `#F5F6F4` |
| `--surface-1` | `#FFFFFF` |
| `--surface-2` | `#EEF0ED` |
| `--border` | `#D7DCD8` |
| `--text-1` | `#18212A` |
| `--text-2` | `#4A5866` |
| `--text-3` | `#5C6874` |
| `--accent` | `#1F6FAE` |
| `--success` / `--warning` / `--danger` | `#25765A` / `#8A6100` / `#B8413A` |

Todos los colores de texto y de estado de ambos temas superan 4,5:1 sobre todas sus superficies
(comprobado con la fórmula de luminancia relativa de WCAG). Selector de tema en la barra
superior (sistema / oscuro / claro).

### 10.4 Paletas de datos (iguales en ambos temas)

| Variable | Tipo | Colores | Nota |
|---|---|---|---|
| Confianza del candidato 1–3 | ordinal | `#F6C177` → `#E8803A` → `#C8402B` | tonos ocre-óxido: «tierra removida» |
| Variante A (solo espectral) | categórica | `#9B7FD1` | morado atenuado (hoy `#b15dff`, demasiado saturado) |
| Sin evidencia (nubes) | categórica | `#7D8792` al 45 % con trama | trama diagonal: no depende del color |
| ΔNDVI | divergente | `#8E3B2E` `#D08A5C` `#EFE6D8` `#7FB08A` `#2E6B4F` | pérdida → ganancia de vegetación |
| Pendiente 0–45° | secuencial | `#F3EEE4` → `#C9A27A` → `#7A4B2A` | |
| Recurrencia 1–4 | secuencial | `#F3D9C6` `#E3A07D` `#C9603F` `#8E2F22` | |
| Zonas ZE | categórica | Intag bajo `#5E8C6A` · Intag medio-alto `#8FA66B` · Valle interandino `#C4A266` · Páramo y cumbre `#8FA0B3` | tonos de paisaje |
| Eventos SNGR | símbolo | círculo `#F2D16B` con borde `#0E1216` | amarillo «registro oficial» |
| Etiquetas de validación | categórica | Deslizamiento `#D4574E` · No `#4C9BD6` · Incierto `#9AA5AF` | rojo/azul (seguro para daltonismo), nunca rojo/verde |
| Lluvia | secuencial | `#E8F1F8` → `#6FA3CF` → `#1D4E89` | |

Todas se definen una sola vez en `design/data-palettes.ts` y se envían a la API como parámetro
`vis` de las capas raster, para que mapa y leyenda coincidan siempre.

### 10.5 Tipografía

- **IBM Plex Sans** (interfaz) e **IBM Plex Mono** (coordenadas, ids, cifras en tablas), autoalojadas
  (`woff2`, subconjunto latino), `font-variant-numeric: tabular-nums` en cifras.
- Escala (px): 12 · 13 · 14 (base) · 16 · 20 · 24 · 32 (KPI). Interlineado 1,45 en texto, 1,2 en
  títulos. Pesos: 400, 500, 600.
- Formato de números con `Intl.NumberFormat('es-EC')`; unidades siempre visibles (ha, km², °, m).

### 10.6 Espaciado, forma y elevación

- Retícula de 4 px; espaciados 4/8/12/16/24/32.
- Radios: 6 px (controles), 10 px (paneles y tarjetas), 999 px (insignias).
- Elevación por luminosidad de superficie, no por sombras; sombra única para elementos flotantes
  sobre el mapa: `0 8px 24px rgb(0 0 0 / .35)`.
- Paneles flotantes sobre el mapa: `--surface-1` al 92 % + `backdrop-filter: blur(12px)`.

### 10.7 Componentes base

`Button` (primario, secundario, fantasma, peligro), `IconButton` con tooltip y atajo, `Panel`
(plegable), `Tabs`, `SegmentedControl` (2D/3D, variantes), `Slider`, `Switch`, `Select`,
`Combobox`, `Kpi` (valor, unidad, IC, tendencia), `Legend` (ordinal, divergente, categórica),
`DataTable` (TanStack Table: orden, búsqueda, exportar), `Toast`, `Dialog`, `Skeleton`,
`ProgressBar` (determinada e indeterminada), `Kbd` (tecla), `CoordinateText` (WGS84/UTM, copiar),
`EmptyState`, `ErrorState` (con «reintentar» y código de error).

Se documentan en una página interna `/dev/componentes` (solo en desarrollo) en lugar de Storybook,
para no añadir otra herramienta.

---

## 11. Animaciones

### 11.1 Reglas («vistosas pero estables»)

1. **Toda animación comunica algo** (origen, cambio de estado, progreso). Ninguna es decorativa en
   bucle, salvo el indicador de carga.
2. **Solo `transform` y `opacity`** en la interfaz (sin animar `width`, `height`, `top`): sin
   saltos de maquetación (CLS = 0) y a 60 fps.
3. **Duraciones fijas por token:**

   | Token | Duración | Uso |
   |---|---|---|
   | `--dur-instant` | 100 ms | pulsación, foco |
   | `--dur-fast` | 160 ms | tooltips, menús |
   | `--dur-base` | 240 ms | paneles, pestañas, filtros |
   | `--dur-slow` | 420 ms | cambio de sección, KPI |
   | cámara | 900–1600 ms | `flyTo`, cambio 2D↔3D |

4. **Curvas:** entrada `cubic-bezier(0.2, 0, 0, 1)` (desaceleración), salida
   `cubic-bezier(0.4, 0, 1, 1)`; resortes de Motion solo para paneles (`stiffness 380, damping 36`,
   sin rebote visible).
5. **Una animación grande a la vez:** si la cámara vuela, los paneles esperan a que termine
   (`moveend`) para entrar.
6. **Reducción de movimiento:** con `prefers-reduced-motion: reduce` las animaciones se sustituyen
   por fundidos de 120 ms y la cámara salta sin vuelo.
7. **Nada se mueve mientras el usuario lee:** los datos que llegan tarde se funden en su sitio
   (con *skeleton* de tamaño fijo reservado), no empujan el contenido.

### 11.2 Catálogo de animaciones

| Momento | Animación |
|---|---|
| Apertura de la app | El cantón aparece desde arriba en 2D y la cámara se inclina a 3D (60°) con un giro de 20° en 1,6 s; las capas entran con fundido escalonado (80 ms entre grupos). Solo la primera vez por sesión. |
| Cambio 2D ↔ 3D | Interpolación de inclinación y exageración del terreno (0 → 1,5×) en 1 s. |
| Seleccionar un candidato | `flyTo` al polígono con encuadre; contorno con un pulso suave (2 ciclos, luego fijo); inspector entra desde la derecha (240 ms). |
| Cambio de par en la línea de tiempo | Fundido cruzado entre capas del par anterior y nuevo (400 ms); los polígonos de deck.gl interpolan color/altura (`transitions`). |
| Recorrer la serie (▶) | Avance automático cada 2,5 s con fundido; la línea de tiempo marca el progreso. |
| Dibujar un área | El trazo se dibuja con línea discontinua animada; al cerrar, el relleno aparece y lo de fuera se atenúa (300 ms). |
| Filtros | Los polígonos que salen se desvanecen (opacidad), no desaparecen de golpe; el contador hace conteo. |
| KPI en Resultados | Conteo desde 0 (600 ms) la primera vez que la tarjeta entra en pantalla; nunca al refrescar. |
| Gráficos | Entrada de ECharts de 500 ms, sin animación en actualizaciones posteriores. |
| Etiquetar un punto | La tarjeta sale hacia la izquierda y la siguiente entra (200 ms); la barra de progreso crece; *toast* «Guardado» discreto. Las imágenes ya están precargadas, así que no hay parpadeo. |
| Trabajos largos | Barra de progreso determinada con mensajes de etapa («Calculando σ por pendiente…»); al terminar, el resultado se funde sobre el mapa. |
| Carga de teselas | `raster-fade-duration` 250 ms. |
| Cambio de sección | Fundido + desplazamiento de 8 px (240 ms). |

### 11.3 Cómo se verifica la estabilidad

- Playwright mide fps con `requestAnimationFrame` durante `flyTo`, cambio de par y filtro: mínimo
  50 fps en el equipo de referencia.
- Lighthouse: CLS < 0,02.
- Capturas de referencia con animaciones desactivadas (`reducedMotion: 'reduce'` en Playwright)
  para que las pruebas visuales sean deterministas.

---

## 12. Tabla de migración: cada función actual y su destino

| Hoy (Streamlit) | Dónde queda | Notas |
|---|---|---|
| Barra lateral · Conexión GEE | Barra superior (estado) + Datos y método | El proyecto se configura en `config.toml` / variable de entorno |
| Barra lateral · Periodo, detección, calidad, nubes, radar, lluvia | Ficha del método (solo lectura) + modo investigador | Método congelado |
| Barra lateral · Par de años / par personalizado | Selector de par (barra superior) + línea de tiempo | Par personalizado: modo investigador |
| Barra lateral · Ficha del método vigente | Insignia 🔒 → ficha | |
| Resumen · 1. Validación por fotointerpretación | Resultados § 1 | |
| Resumen · 2. Exhaustividad SNGR | Resultados § 2 | |
| Resumen · 3. Área candidata B vs B2 | Resultados § 4 | |
| Resumen · 4. ¿Qué encuentra en cada pestaña? | **Se elimina** | La navegación nueva se explica sola; ayuda contextual en cada sección |
| Detección · Mapa e inventario de candidatos | Explorar | |
| Detección · Opciones de vectorización | Modo investigador | |
| Detección · Área de candidatos en toda la serie | Resultados § 4 | |
| Detección · Color por confianza/variante | Panel de capas | |
| Detección · Umbral σ por zona × pendiente | Resultados § 5 y inspector de punto («umbral aplicado») | |
| Detección · Serie NDVI de un punto | Inspector de punto | |
| Detección · Exportar a Google Drive | Exportar (modo investigador) | Además, exportación directa GPKG/GeoJSON/KML/CSV |
| Validación · Muestra A/B: generar, etiquetar, importar, segunda revisión, kappa | Validar | |
| Validación · Calibración de umbrales (partición) | Resultados § 1 (desplegable) | |
| Validación · IoU con polígonos de referencia | Resultados § 1 (desplegable) | |
| Validación · B2 vs B2Z | Validar (campaña) + Resultados § 3 | |
| Contraste SNGR · todo | Resultados § 2 + capa Referencia en Explorar | |
| Datos y método · cobertura, auditoría, mapa de observaciones | Datos y método § 2 + capa n_obs | |
| Datos y método · fuentes externas | Datos y método § 5 | |
| Datos y método · precipitación | Datos y método § 3 + capa lluvia + inspector | |
| Datos y método · zonificación y comparación de métodos | Datos y método § 4 + Resultados § 5 | |
| Datos y método · metodología (`methodology.py`) | Datos y método § 6 | |
| Eventos conocidos (avanzado) | Análisis de evento en Explorar | Agregar/cargar eventos: modo investigador |
| Radar Sentinel-1 (avanzado) | Análisis de evento en Explorar | |
| `inventory.py`, `pairs.py`, `coverage.py`, `comparison.py`, `sngr_reference.py` | **Se eliminan** | Sin uso hoy; su contenido ya está en otras vistas |
| `charts.py` (Plotly) | ECharts en el frontend | |
| `maps.py` (folium) | `servicios/capas.py` (solo `getMapId`) + MapLibre | |

---

## 13. Calidad: pruebas, accesibilidad y rendimiento

### 13.1 Pruebas

| Nivel | Herramienta | Qué cubre | Umbral |
|---|---|---|---|
| Python existente | pytest | `domain/`, `gee/` (simulado), CLI | 191 pruebas siguen pasando |
| API | pytest + TestClient | contratos, errores, etiquetas concurrentes, ceguera, proxy | cobertura ≥ 85 % de `api/` y `servicios/` |
| Unitarias web | Vitest | formato, coordenadas UTM, filtros, almacenes, URL | ≥ 80 % de `lib/` y `stores/` |
| Componentes | Testing Library | inspector, panel de capas, etiquetador (teclado) | flujos clave |
| Extremo a extremo | Playwright (API simulada) | abrir → seleccionar → filtrar → exportar; etiquetar 3 puntos con teclado y deshacer; cambiar de par; enlace de vista | todos pasan en CI local |
| Visuales | Playwright `toHaveScreenshot` | 12 pantallas en tema oscuro y claro | diferencia < 0,2 % |
| Integración real | pytest `-m gee` | 1 par extremo a extremo contra GEE | manual antes de cada versión |

Datos de prueba: un «modo demostración» de la API (`DESLIZAMIENTOS_DEMO=1`) que responde con
datos fijos de `tests/fixtures/` (sin GEE). Sirve para Playwright y para presentar sin conexión.

### 13.2 Accesibilidad (WCAG 2.2 AA)

- Navegación completa por teclado; foco visible (`--accent`, 2 px, desplazamiento 2 px).
- Herramientas del mapa con nombre accesible y atajo; anuncios `aria-live` para «Guardado»,
  «Trabajo terminado», n.º de polígonos tras filtrar.
- Contraste comprobado con `axe-core` en Playwright (0 violaciones serias).
- Leyendas con texto, tramas para «sin evidencia», nunca solo color.

### 13.3 Presupuestos de rendimiento

| Métrica | Objetivo |
|---|---|
| JS inicial (gzip) | ≤ 450 kB (MapLibre ~230 kB + deck.gl por partes + app) |
| Primera vista del mapa (caché de teselas llena) | ≤ 2 s |
| Respuesta a un filtro | ≤ 100 ms con 2000 polígonos |
| Cambio de par (teselas en caché) | ≤ 600 ms |
| `/api/region/resumen` | ≤ 5 s |
| fps durante animaciones de cámara | ≥ 50 |

---

## 14. Fases, entregables y criterios de aceptación

Estimación en días de trabajo efectivo (una persona con apoyo de Claude Code).

| Fase | Contenido | Días | Entregable | Aceptación |
|---|---|---|---|---|
| **0. Preparación** | Carpetas `web/` y `api/`; Vite + TS + ESLint + Prettier; FastAPI mínimo; tarea `npm run dev` + `uvicorn` en `.claude/launch.json`; decisiones registradas | 2 | Esqueleto que arranca | `GET /api/estado` responde; la web muestra el shell vacío |
| **1. Servicios sin Streamlit** | `servicios/` (6.1), `@memo`, `Contexto`; `app/services.py` como envoltorio | 4 | Lógica reutilizable | pytest completo pasa; Streamlit sigue igual; sin recálculo de caché |
| **2. API base** | Estado, AOI, cobertura, pares, capas + proxy de teselas, candidatos, zonas, punto, imágenes; esquemas Pydantic; trabajos + SSE; tipos TS generados | 6 | API documentada en `/api/docs` | pruebas de API ≥ 85 %; teselas se sirven desde caché |
| **3. Sistema de diseño y shell** | Tokens (10), temas, tipografía, componentes base, barra superior, riel, paleta de comandos, rutas, `/dev/componentes` | 5 | Interfaz navegable vacía | contraste AA verificado; capturas de referencia |
| **4. Explorar: mapa 3D** | MapLibre + terreno + cielo, mapa base oscuro, catálogo de capas y leyendas, línea de tiempo, inspector de punto y de polígono, comparador, URL con la vista, animaciones de cámara | 8 | El mapa sustituye a «Detección» | todas las capas de hoy visibles; 2D/3D fluido ≥ 50 fps |
| **5. Áreas, filtros y exportación** | Terra Draw, flujo 9.3 completo, filtros, perfil, medición, `region/resumen`, `region/analisis`, exportación GPKG/GeoJSON/KML/CSV, áreas guardadas | 7 | Selección y análisis por área | E2E «dibujar → filtrar → exportar» pasa; el GPKG abre en QGIS |
| **6. Validar** | Campañas, etiquetador con teclado y precarga, deshacer, segunda revisión, kappa, importación, resultados ocultos, escritura atómica | 6 | Validación completa en la web | mismas etiquetas que Streamlit (ida y vuelta de archivos idéntica); E2E de teclado pasa |
| **7. Resultados y Datos y método** | Secciones 8.4 y 8.5, tablas, gráficos ECharts, «Ver en el mapa» | 6 | Todo el contenido informativo migrado | cada fila de la tabla 12 marcada |
| **8. Eventos y modo investigador** | Análisis de evento (óptico + radar + lluvia), escenarios de parámetros, generar campañas, exportar a Drive | 4 | Funciones avanzadas migradas | tabla 12 completa |
| **9. Pulido** | Animaciones (11.2), accesibilidad, rendimiento, modo demostración, tema claro, pruebas visuales | 5 | Versión candidata | presupuestos de 13.3 cumplidos; 0 violaciones axe serias |
| **10. Retiro de Streamlit y documentación** | Sección 15; README; guía de uso para geólogos (PDF de 4–6 páginas) | 2 | v3.0.0 | sin dependencias de Streamlit; CLI intacta |
| **Total** | | **55** | | |

**Orden y paralelismo:** 0 → 1 → 2 son secuenciales. A partir de 2, la fase 3 puede avanzar en
paralelo a la 2. 4 → 5 secuenciales; 6 y 7 pueden ir en paralelo tras 4. El etiquetado B2 vs B2Z
**no espera** a la fase 6: se hace en Streamlit con los mismos archivos.

**Hitos de revisión con el profesor/usuarios:** al terminar la fase 4 (mapa) y la fase 6
(validación), una sesión de 30 min con un geólogo usando la app con tareas reales («encuentra los
candidatos de más de 1 ha en el valle interandino en 2022→2023 y expórtalos»).

---

## 15. Retiro de Streamlit

Se hace solo cuando todas las filas de la tabla 12 estén marcadas y los hitos de revisión
aprobados:

1. Eliminar `app.py`, `src/deslizamientos/app/` (incluidas las 5 vistas sin uso),
   `tests/test_app_ui.py` (sustituida por las pruebas de API y Playwright).
2. Quitar `streamlit`, `streamlit-folium`, `folium` de `pyproject.toml`; `plotly` solo si ya no
   lo usa la CLI (`zoning_cli` usa matplotlib).
3. Añadir `fastapi`, `uvicorn[standard]`, `cachetools`, `filelock`, `pyogrio` (exportar GPKG) y el
   *script* `deslizamientos-web = deslizamientos.api.main:run`.
4. Actualizar `.claude/launch.json` (API en 8000, web en 5173) y el README (sección «Uso»).
5. Versión **3.0.0** (cambio de interfaz incompatible), registro de cambios.

---

## 16. Despliegue

**Uso local (por defecto):** `deslizamientos-web` arranca la API y sirve la web compilada
(`web/dist`) en `http://localhost:8000`. Autenticación de GEE con las credenciales del usuario,
como hoy.

**Uso por el equipo / geólogos (opcional, posterior):**

- Imagen Docker multietapa (Node compila la web → Python sirve todo).
- Cuenta de servicio de Earth Engine registrada en el proyecto `galapagossafe` (archivo de clave
  montado como secreto, nunca en el repositorio).
- Protección mínima: acceso por contraseña única del equipo o detrás de un proxy con
  autenticación (Cloudflare Access / Tailscale). La escritura de etiquetas exige nombre de
  intérprete.
- Volumen persistente para `data/validacion/` y `resultados/precalculo/`.
- Copia de seguridad diaria de `data/validacion/`.

---

## 17. Riesgos y mitigaciones

| Riesgo | Prob. | Impacto | Mitigación |
|---|---|---|---|
| Earth Engine lento o agota tiempo en análisis de región | Alta | Medio | Límite de 150 km², teselado como en `gee/zone_labels.py`, trabajos con progreso, caché en disco, σ materializado |
| URL de teselas caducan | Alta | Bajo | Proxy con renovación (6.4) |
| 3D lento en portátiles modestos | Media | Medio | Detección de rendimiento y degradación (9.5); 2D siempre disponible |
| Curva de aprendizaje de TypeScript/React | Media | Medio | Estructura por funcionalidades, tipos generados, componentes base reducidos; empezar por fases pequeñas |
| Alcance que crece («ya que estamos…») | Alta | Alto | La tabla 12 es el alcance; lo nuevo va a una lista «v3.1» |
| Desincronización Streamlit ↔ web durante la transición | Media | Medio | Mismos archivos y mismos servicios (fase 1); pruebas de ida y vuelta de etiquetas |
| Sin imágenes de alta resolución recientes (Wayback ≤ 2021 en la zona) | Alta | Medio | Aviso explícito (ya existe), enlace a Google Earth Pro, comparador con Sentinel-2 |
| Exposición de credenciales al desplegar | Baja | Alto | Proxy de teselas (sin token en el navegador), cuenta de servicio como secreto |
| Animaciones que estorban | Media | Bajo | Reglas 11.1, reducción de movimiento, pruebas de fps |

---

## 18. Lista de verificación final

**Funcional**
- [ ] Todas las filas de la tabla 12 tienen su destino implementado
- [ ] Explorar: terreno 3D, 2D/3D, todas las capas con leyenda, línea de tiempo, comparador
- [ ] Selección por polígono, rectángulo, círculo, lazo, zona y parroquia
- [ ] Filtros instantáneos dentro y fuera del área; análisis de región con progreso
- [ ] Perfil y medición
- [ ] Exportación GPKG / GeoJSON / KML / CSV con metadatos; el GPKG abre en QGIS
- [ ] Enlace compartible reproduce la vista exacta
- [ ] Validar: 4 campañas, teclado completo, deshacer, precarga, ceguera, kappa, importación
- [ ] Resultados y Datos y método completos; «Ver en el mapa» funciona
- [ ] Análisis de evento (óptico + radar + lluvia)
- [ ] Modo investigador con marca «Escenario no oficial»

**Calidad**
- [ ] pytest (existentes + API) y Vitest + Playwright pasan
- [ ] Contraste AA y 0 violaciones axe serias, en tema oscuro y claro
- [ ] Presupuestos de rendimiento (13.3) y ≥ 50 fps en animaciones
- [ ] `prefers-reduced-motion` respetado
- [ ] Sin token de GEE en el navegador

**Cierre**
- [ ] Streamlit retirado (sección 15) y dependencias limpias
- [ ] README y guía para geólogos actualizados
- [ ] Versión 3.0.0 etiquetada; método congelado sin cambios (misma huella)
