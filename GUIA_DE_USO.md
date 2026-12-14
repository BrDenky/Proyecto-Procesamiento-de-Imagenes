# Guía de uso — Detección de deslizamientos en Cotacachi

Guía práctica en lenguaje sencillo para geólogos e intérpretes: qué hace la aplicación web 3D, cómo explorar y exportar candidatos para QGIS, cómo etiquetar a ciegas por teclado y cómo interpretar los resultados.

---

## Guía rápida de la nueva aplicación web 3D

### Cómo abrirla

- **Uso habitual (con Google Earth Engine):** ejecute `.venv\Scripts\deslizamientos-web` en una terminal y abra `http://127.0.0.1:8000`.
- **Modo sin conexión / demostración:** ejecute `$env:DESLIZAMIENTOS_DEMO="1"; .venv\Scripts\deslizamientos-web` (usa datos locales de prueba y no toca sus CSV reales de `data/validacion/`).
- **Acelerar el mapa (recomendado una vez):** ejecute `.venv\Scripts\deslizamientos teselas precalcular --zoom 9-14` para dejar cacheadas en disco las teselas de Sentinel-2, ΔNDVI, pendiente y relieve 3D del cantón.
- *(Durante la transición previa al cierre de la campaña `zonas_b2_b2z`, la interfaz anterior de Streamlit sigue disponible mediante `iniciar_app.bat` o `.venv\Scripts\streamlit run app.py`.)*

### Las 4 secciones de la barra superior

1. **Explorar (`/explorar`) — Mapa 3D, filtros y selección de área**
   - **Relieve 3D:** el mapa inicia con vista inclinada sobre el Copernicus DEM GLO-30. Use el botón **3D / 2D** en la barra flotante para alternar a vista plana cartográfica o ajustar la exageración vertical (`1×`, `1,5×`, `2×`).
   - **Capas (panel izquierdo):** active/desactive capas en 4 grupos (*Detección*, *Imágenes satelitales*, *Terreno y contexto*, *Referencia SNGR*) y regule su opacidad.
   - **Filtros instantáneos:** filtre por confianza (`Alta`/`Media`/`Baja`), zona altitudinal, área mínima, pendiente mínima, probabilidad ML y exclusión de quemas o pérdida de bosque.
   - **Seleccionar un área de trabajo:** dibuje un **polígono**, **rectángulo** o **radio**, cargue un **GeoJSON/KML/ZIP** o presione **`Ctrl+K`** para buscar una **parroquia**, **zona altitudinal**, **evento SNGR** o **coordenada** (acepta WGS84 decimal y **UTM 17N**).
   - **Inspector derecho:** al hacer clic en un punto (serie NDVI + Wayback), un candidato (atributos + puntaje ML + contexto), un evento SNGR o un área seleccionada (resumen inmediato, tabla ordenable y análisis local bajo demanda ≤ 150 km²). También puede trazar un **perfil topográfico** y usar **Comparar antes/después**.
   - **Exportar para QGIS:** pulse **Exportar** para descargar **GeoPackage (`.gpkg`)** con 4 capas (`candidatos`, `area_seleccionada`, `eventos_sngr`, `metadatos`), además de GeoJSON, KML, CSV o envío a Google Drive.

2. **Validar (`/validar`) — Fotointerpretación ciega por teclado**
   - Elija una de las 4 campañas disponibles (por ejemplo, **B2 vs B2Z — 150 puntos**).
   - Las imágenes de **Esri Wayback** y **Sentinel-2** de los 2 puntos siguientes se precargan automáticamente en segundo plano.
   - **Atajos de teclado:** `D` deslizamiento · `N` no deslizamiento · `I` incierto · `1`–`9` causa del cambio · `←` / `→` navegar · `Z` deshacer último guardado · `Espacio` pantalla completa alternando antes/después · `G` abrir en Google Earth Web.
   - El sistema garantiza **ceguera estricta** (no muestra estrato, zona ni predicción del modelo), bloquea escritura concurrente y permite descargar/subir la **segunda revisión (20 %)** para calcular el **kappa de Cohen**.

3. **Resultados (`/resultados`) — Métricas y evidencia científica**
   - Reúne el **Resumen ejecutivo**, **Validación** (Olofsson + IC95 %, calibración de umbrales e IoU cargando polígonos de referencia), **Contraste SNGR** (prueba exacta de Fisher), comparación **B2 vs B2Z**, **Serie temporal 2019–2025** y **Zonificación**.
   - Todos los gráficos y tablas enlazan con **«Ver en el mapa»** para inspeccionar el par o zona en `/explorar`.

4. **Datos y método (`/datos`) — Transparencia y reproducibilidad**
   - **Cobertura Sentinel-2** y auditoría por escena, **Precipitación** (CHIRPS / IMERG / ERA5-Land), **Zonificación** (4 zonas y umbrales σ), **Catálogo de 16 fuentes**, **Metodología** con ecuaciones del método congelado y **Eventos conocidos**.
   - **Modo investigador:** desde el indicador **🔒 Método v2.1.0** de la barra superior puede activar el *Modo investigador* para probar umbrales alternativos en memoria (*Escenario no oficial*) sin alterar `config.toml` ni las campañas congeladas.

---

## 1. ¿Qué hace la aplicación, en una frase?

Compara imágenes satelitales Sentinel-2 de un año con las del año siguiente y señala los
lugares del cantón donde **una ladera con vegetación quedó, de golpe, como tierra o roca**.
Esos lugares son **candidatos** a deslizamiento. Ahora, además, permite **medir qué tan bien
acierta** al compararlos con lo que una persona ve en imágenes de alta resolución.

> Un candidato **no** es un deslizamiento confirmado: una quema, una tala o un cultivo nuevo
> también quitan la vegetación. Por eso existe la pestaña de **Validación**.

---

## 2. ¿Qué hay en la versión v2.0?

A partir de los **160 puntos fotointerpretados** en `muestra_2019_2020.csv` y sin tocar la partición de prueba durante los ajustes, se mejoró el detector y se simplificó la aplicación:

- **Interfaz más clara:** al abrir la app verá **5 pestañas** (*Resumen*, *Detección*, *Validación*, *Contraste SNGR*, *Datos y método*) y una ficha lateral con candado (🔒/⚠️). Las herramientas técnicas (*Eventos conocidos*, *Radar Sentinel-1*, controles avanzados y generación de muestras) están bajo el interruptor **Herramientas avanzadas**.
- **Reglas mejoradas `B2`:** combina compuesto por mediana, filtro estricto de nubes Cloud Score+ (≥ 0,70), pendiente máxima local de 30 m (> 17°), agua dinámica JRC, cultivos Dynamic World, detección espectral de quemas en altura y unidad mínima de 8 píxeles.
- **Desempeño validado en la partición independiente de prueba:** la precisión subió de **0,2105** (`V1-B`: 4 aciertos y 15 falsas alarmas) a **0,3333** (`B2`: 4 aciertos y 8 falsas alarmas, `F1 = 0,4690`), reduciendo entre **29 % y 79 %** el área candidata anual en 2019–2025 sin perder detección frente a eventos SNGR.
- **Puntaje ML experimental (`prob_deslizamiento`):** los polígonos en *Detección* y *Contraste SNGR* muestran también la probabilidad estimada por un modelo entrenado con métricas espectrales, topográficas, IIGE y de forma poligonal (útil para ordenar prioridades; `B2` sigue siendo la regla binaria recomendada mientras no se complete la Fase 4).

## 2b. Precipitación satelital (novedad v2.1)

La aplicación integra precipitación diaria satelital (**CHIRPS** como fuente principal y **GPM IMERG V07** como control; **ERA5-Land** solo en términos relativos) para dar **contexto climático** y ayudar a ubicar tormentas extremas, sin descartar candidatos a escala de 10 m:

- **Dónde ver la lluvia en la app:**
  - En **Resumen**: indicador breve con la anomalía anual de lluvia respecto al promedio histórico (`2001–2025`) cuando los datos cacheados están disponibles.
  - En **Datos y método → Precipitación (contexto)**: gráfico de lluvia total anual en Cotacachi (con días extremos y aviso si hay datos provisionales) y gráfico de lluvia media por mes (`2001–2025`).
  - En **Contraste SNGR**: la tabla de eventos SNGR añade cuánta lluvia cayó en los **3, 5 y 10 días** previos a cada reporte (mm y percentil local) y muestra el porcentaje de eventos por encima de `P80`.
  - En **Eventos conocidos** *(dentro de Herramientas avanzadas)*: el selector *Origen de eventos* permite elegir **Episodios de lluvia** (`≥ P95`), fijar por defecto ventanas de ±60 días y ver la lluvia antecedente (3, 5 y 10 d) en ese lugar.
- **Cómo leer el percentil (por ejemplo `P95`):** `P95` significa que **solo en el 5 % de los días de 2001–2025 llovió más en ese mismo lugar** (`P80` = solo el 20 % más lluvioso). Como Intag recibe mucha más lluvia anual que la sierra alta de Cotacachi, comparar en percentiles permite identificar cuándo un episodio fue realmente extremo para cada zona.

<details>
<summary>Contexto previo del avance v0.3</summary>

Todo sale de la **propuesta del proyecto** de la revisión de literatura (sección 6 del PDF y
diapositivas 13–15). Antes la app *encontraba* candidatos; ahora además los **evalúa**.

| Lo que pedía la revisión | Qué hay ahora en la app |
|---|---|
| "Comparar dos variantes: cambio espectral solo vs. cambio con filtros contextuales" | **Variante A** (solo la caída de vegetación) y **variante B** (A + pendiente, vegetación previa y tipo de cobertura). Se ven lado a lado. |
| "Validar con una referencia independiente" | Pestaña **Validación (A vs B)**: una muestra de puntos que ustedes etiquetan mirando imágenes, sin ver qué dijo el modelo. |
| "Precisión, exhaustividad, F1, IoU, MCC y matriz de confusión" | Se calculan solas al etiquetar, para A y para B. |
| "Calibrar con muestras distintas a las de prueba" | Los puntos se reparten por zonas: unos sirven para **ajustar** umbrales y otros para **evaluar**. |
| "Muestras negativas: cultivos, tala, cauces…" | Al etiquetar se anota la **causa** del cambio; la app muestra qué confunde más al método. |
| "Auditoría de disponibilidad de imágenes" | En **Cobertura de datos**: lista de cada escena (fecha, identificador, nubosidad, área limpia). |
| "Factor de escala 0,0001 y máscara de nubes y sombras" | Aplicado a todas las imágenes. |
| Índices NDVI, NDMI, MSAVI, BSI | Calculados; la calibración permite comparar NDVI, MSAVI y NDMI con datos locales. |
| Confusión con quemas y tala | Cada candidato indica si hubo **quema** (MODIS) o **pérdida de bosque** (Hansen) en el periodo; las quemas se pueden excluir. |
| Registrar ids, fechas y parámetros | Cada muestra y auditoría se guarda con un archivo `.json` de trazabilidad. |

**Resultados ya medidos con datos reales:**

- **Imágenes:** cada año entre 210 y 270 escenas tocan el cantón, pero solo ~1 de cada 4 pasa el
  filtro de nubes y cada una deja limpia apenas la mitad del área. Por eso se combinan todas las
  del año.
- **A vs B en toda la serie 2019–2025:** los filtros de contexto eliminan entre el **54 % y el
  73 %** del área que marca la variante A (por ejemplo 2019→2020: 3,14 → 1,44 km²).
- **Qué elimina B:** los puntos que solo marca A están en terreno casi plano (~7°), a baja
  altura (~500 m) y muchos sobre **ríos o agua**. Los que marcan ambas están en laderas
  empinadas (~32°), que es donde se esperan deslizamientos.
- **Quemas:** el 12 % del área candidata de 2019→2020 coincide con quemas registradas por
  MODIS; el candidato más grande (36 ha, páramo a 3 200 m) tiene el 43 % quemado. Es probable
  que sea una quema y no un deslizamiento: la validación lo dirá.

¿Lo que eliminan los filtros eran falsas alarmas o deslizamientos reales que se perdieron?
**Eso es justo lo que responde la validación** cuando se etiquete la muestra.
</details>

---

## 3. Cómo abrir la aplicación

**Opción fácil:** doble clic en **`iniciar_app.bat`** (en la carpeta del proyecto). Se abre el
navegador en `http://localhost:8501`. La primera carga tarda 1–2 minutos.

**Carga rápida (recomendado una vez):** en una terminal ejecute
`.venv\Scripts\deslizamientos precalcular`. Calcula y guarda en `resultados/precalculo/`
la cobertura, las estadísticas, los polígonos y los resultados SNGR de todos los pares, y las
fechas de las imágenes Wayback de la muestra (20–40 min la primera vez). Después la app abre
cada pestaña en segundos. Si cambia parámetros en la barra lateral, la app calcula lo nuevo y
también lo guarda. Los mapas solo muestran el cantón y su entorno (lo de afuera se oscurece).

**Desde una terminal:**

```
.venv\Scripts\streamlit run app.py
```

Si dice que no puede conectar con Earth Engine: en una terminal ejecute
`.venv\Scripts\earthengine authenticate --force` e inicie sesión con la cuenta que tiene el
proyecto **galapagossafe**.

---

## 4. Recorrido por las pestañas

**Barra lateral (izquierda):** en el modo normal muestra únicamente el **proyecto de Earth Engine**,
el **par de años** en revisión y una **tarjeta de solo lectura del método vigente** (versión,
umbral, filtros y el candado 🔒 o ⚠️). El interruptor **Herramientas avanzadas** (desactivado por
defecto) despliega las pestañas de investigación (*Eventos conocidos* y *Radar Sentinel-1*), el
generador de muestras, la exportación a Google Drive y los 25 controles de parámetros (con
advertencia de que modificarlos invalida la comparación directa con la muestra).

Las **5 pestañas** del modo normal responden las preguntas del proyecto en orden:

1. **Resumen** — *¿Qué tan bien funciona el método hoy?* Versión y candado del método, métricas de
   precisión y exhaustividad con intervalos de confianza (IC95 %), exhaustividad SNGR frente al
   azar y avance del etiquetado y de la segunda revisión.
2. **Detección** — *¿Dónde están los candidatos?* Estadísticas del par (variante A frente a B/B2),
   mapa interactivo con polígonos coloreados por confianza o probabilidad, tabla del inventario y
   descarga directa GeoJSON/CSV. Las capas ráster en vivo de Earth Engine (RGB, ΔNDVI, pendiente,
   recurrencia) y las series temporales al hacer clic son opcionales.
3. **Validación** — *¿Cuántos candidatos son deslizamientos?* Etiquetado rápido (teclas D/N/I,
   1–9, Z) y resultados: métricas ponderadas, IC95 %, matriz de confusión, causas de falsos
   positivos, calibración de umbrales, segunda revisión (kappa de Cohen) e IoU.
4. **Contraste SNGR** — *¿Encuentra los eventos reales?* Mapa conjunto de polígonos del modelo y
   movimientos en masa reportados por la SNGR, exhaustividad por evento, prueba exacta de Fisher
   frente a controles al azar (cantón y anillo 1–3 km) y cruce 1:1 con la muestra.
5. **Datos y método** — *¿Con qué datos y supuestos?* Diagnóstico de cobertura por año, auditoría
   de escenas Sentinel-2, explicación metodológica, limitaciones y catálogo de fuentes externas.

*(En **Herramientas avanzadas**, se añaden **6. Eventos conocidos** para ventanas pre/post por
fecha exacta y **7. Radar Sentinel-1** para ΔVH en zonas con nubosidad persistente.)*

---

## 5. Cómo hacer la validación (lo más importante de este avance)

Ya está generada una muestra de **160 puntos** para el par **2019→2020** en
`data/validacion/muestra_2019_2020.csv`, sorteada con el método actual (Cloud Score+). Falta
**etiquetarla**.

**¿Por qué 2019→2020 y no un par más reciente?** Para etiquetar hace falta una imagen de alta
resolución de antes y otra de después. En una prueba con 30 puntos al azar del cantón, el
par 2019→2020 tenía ambas en 14 puntos (en un plazo de 2 años) y el 2022→2023 solo en 5. La
**exhaustividad** de los pares recientes se mide aparte con la SNGR (paso 4).

**Antes de empezar (método congelado):** no cambie parámetros en la barra lateral mientras
etiqueta. La pestaña muestra 🔒 si el método coincide con el de la muestra y ⚠️ si cambió.

**Paso 1 · Generar muestra** — ya hecho. Solo se repite para otro par de años o para más puntos.

**Paso 2 · Etiquetar** — para cada punto la app muestra la imagen Sentinel-2 **antes** y
**después** y, debajo, **dos imágenes de alta resolución (Esri Wayback) con su fecha real de
captura**: elija en *Antes* una anterior a fines de 2019 y en *Después* una posterior a
enero de 2020 (la app las propone sola). Si no hay imagen posterior, la app lo avisa: use
Google Earth Pro o marque *Incierto*. Las fechas usadas se guardan en las notas del punto.
**Modo rápido**: un clic (o una tecla) guarda y pasa al siguiente punto, ~0,6 s por punto.
Teclas: **D** deslizamiento · **N** no es deslizamiento · **I** incierto · **1–9** causa del
cambio (elíjala antes de N) · **← →** anterior/siguiente · **Z** deshacer. Los puntos aparecen en
orden barajado para no ver seguidos los del mismo estrato. Si no hay imagen de alta resolución
posterior al cambio, abra el enlace de Google Earth (tiene otras fechas) antes de marcar *Incierto*.

Hay que responder:

- **Deslizamiento:** se ve una cicatriz en la ladera (tierra o roca expuesta, forma alargada
  hacia abajo, material acumulado al pie).
- **No es deslizamiento:** no hay cambio, o el cambio es otra cosa.
- **Incierto:** no se puede decidir. Mejor *incierto* que adivinar.

Y elegir la **causa** del cambio (quema, tala, cultivo, vía, río…). Pulsar **Guardar y
siguiente**. Se guarda automáticamente; se puede parar y seguir otro día.

> Los datos del modelo están **ocultos** a propósito: si se ve que el modelo dijo
> "deslizamiento", uno tiende a darle la razón. La referencia debe ser independiente.

**Para mayor certeza:** descargue el **KML** (paso 1), ábralo en **Google Earth Pro** y use el
botón del reloj (*imágenes históricas*) para ver fotos de alta resolución de 2019 y 2020. Anote
las etiquetas en el CSV (columnas `etiqueta` y `causa`) e impórtelo en el paso 2.

**Segunda revisión (obligatoria para un resultado defendible):** en el paso 2, despliegue
*Segunda revisión* y descargue el CSV (o el KML) con **32 puntos (20 %)**. Otra persona los
etiqueta **sin ver** el modelo ni las etiquetas del primero y luego se carga su CSV en el mismo
lugar. El paso 3 muestra el **kappa de Cohen**: si es menor que 0,60, revisen juntos los
desacuerdos y precisen el criterio antes de confiar en las métricas.

**Paso 3 · Resultados** — aparece automáticamente:

- tabla con **precisión**, **exhaustividad**, **F1** y **MCC** de A y de B;
- **matriz de confusión** y qué causas confunden más al método;
- **calibración**: qué umbral e índice (NDVI, MSAVI o NDMI) funcionan mejor en Cotacachi;
- **IoU**, si se cargan polígonos de deslizamientos dibujados a mano.

Cómo leer las métricas:

| Métrica | Pregunta que responde |
|---|---|
| Precisión | De lo que el método marcó, ¿cuánto era deslizamiento de verdad? |
| Exhaustividad | De los deslizamientos que existen, ¿cuántos encontró? |
| F1 | Resumen de las dos anteriores (0 = malo, 1 = perfecto). |
| MCC | Acierto general, de −1 a 1; no es un porcentaje. |
| IoU | ¿Cuánto coinciden los bordes dibujados por el método y por la persona? |

> Con menos de ~30 puntos etiquetados las cifras cambian mucho; lo recomendable es etiquetar
> los 160. Las métricas finales se informan con la partición de **prueba**.

---

## 6. ¿Qué se puede decir hoy en una presentación?

- Se tiene un **sistema funcionando** que audita las imágenes, detecta candidatos con dos
  variantes y está listo para medir su desempeño, siguiendo el diseño de la revisión.
- Resultados ya medidos: **los filtros de contexto eliminan entre el 54 % y el 73 % del área
  marcada** en todos los pares, sobre todo cambios en terreno plano y en ríos; y parte de los
  candidatos de páramo coincide con **quemas** registradas por MODIS.
- Lo que **no** se puede decir todavía: "el método acierta X %". Esa cifra sale **después** de
  etiquetar la muestra. La revisión pide exactamente esto: no fijar porcentajes antes de validar.

---

## 7. Línea de comandos (opcional)

```
.venv\Scripts\deslizamientos cobertura
.venv\Scripts\deslizamientos auditoria --anio 2020
.venv\Scripts\deslizamientos muestra --desde 2019 --hasta 2020
.venv\Scripts\deslizamientos validar --muestra data/validacion/muestra_2019_2020.csv
.venv\Scripts\deslizamientos lluvia descargar --desde 2001 --hasta 2026
.venv\Scripts\deslizamientos lluvia resumen
.venv\Scripts\deslizamientos lluvia eventos
.venv\Scripts\deslizamientos lluvia episodios --desde 2017
```

**Para Fase 4 (confirmación independiente con B2 y segundo intérprete):**

```
.venv\Scripts\deslizamientos muestra --desde 2019 --hasta 2020 --variante B2 --prefijo muestra_confirmacion_v2 --n-ab 40 --n-a 20 --n-ninguna 120 --semilla 2026 --excluir data/validacion/muestra_2019_2020.csv --distancia-min 100
```

(Ya sorteada: `data/validacion/muestra_confirmacion_v2_2019_2020.csv`, 180 puntos. `--excluir`
evita repetir terreno de la muestra v1, que se usó para calibrar B2.)

Luego, en **Validación**, elija *Muestra de confirmación v2* en el selector **Muestra**,
etiquete los puntos y utilice *Segunda revisión* para descargar el 20 % estratificado, que deberá etiquetar una segunda persona (`interprete_2`) sin ver las respuestas previas para medir el **kappa de Cohen**.

## 8. Dónde quedan los archivos

| Carpeta / archivo | Contenido |
|---|---|
| `data/validacion/` | Muestras de validación (CSV, KML) y su trazabilidad (JSON) |
| `resultados/` | Tablas, inventarios y auditorías exportadas |
| `resultados/lluvia/` | Resúmenes anuales, climatología, acuerdo CHIRPS–IMERG, episodios y lluvia en eventos SNGR (ver `LEEME.md`) |
| `config.toml` | Parámetros por defecto |
| `deteccion_deslizamientos_cotacachi_v3.ipynb` | Notebook del avance con resultados reales |
