# Resultados de precipitación satelital (`resultados/lluvia/`)

Generados en **v2.1.0** a partir de Google Earth Engine mediante el módulo `deslizamientos.gee.precipitation` y los subcomandos `deslizamientos lluvia ...` (periodo climatológico base: `2001–2025`, AOI oficial de Cotacachi más margen de 10 km en grilla nativa).

> Cada archivo `.csv` se acompaña de un archivo `.json` homónimo con metadatos de trazabilidad: `generado_utc`, `version_paquete`, `producto`, `coleccion`, `resolucion_grados`, `convencion_dia`, `periodo_base`, `ventanas_dias`, `ventana_episodio_dias`, `percentil_episodio`, `provisional_from`, `rango_fechas`, `dias_faltantes_n` y conteos propios de cada salida.

---

## 1. Archivos y descripción

### `resumen_anual.csv` y `resumen_anual.json`
Comando: `deslizamientos lluvia resumen` (26 filas: años `2001–2026`, producto `chirps`).

| Columna | Unidad / Tipo | Significado |
|---|---|---|
| `anio` | entero | Año calendario analizado (`2001`–`2026`). |
| `producto` | texto | Identificador del producto (`chirps`). |
| `total_mm` | mm | Suma anual de la lluvia media diaria espacial sobre los píxeles dentro del AOI. |
| `media_base_mm` | mm | Media anual cantonal del periodo base `2001–2025` (`1680.4 mm` en CHIRPS). |
| `anomalia_pct` | % | Variación relativa `(total_mm - media_base_mm) / media_base_mm × 100`. |
| `dias_sobre_p95` | días | Días del año con al menos un píxel dentro del AOI cuyo acumulado de 5 días supera su umbral `P95` climatológico. |
| `max_5d_mm` | mm | Máximo acumulado de 5 días registrado en cualquier píxel del AOI durante el año. |
| `dias_validos` | días | Días con datos válidos dentro del año (`365`/`366` en años cerrados; `304` en `2026`). |
| `dias_faltantes` | días | Días faltantes reportados en la serie descargada (`0` en CHIRPS). |
| `provisional` | booleano | `True` si corresponde al año en curso o incluye fechas `>= provisional_from`. |

### `climatologia_mensual.csv` y `climatologia_mensual.json`
Comando: `deslizamientos lluvia resumen` (12 filas, enero a diciembre).

| Columna | Unidad / Tipo | Significado |
|---|---|---|
| `mes` | 1–12 | Número del mes calendario. |
| `nombre_mes` | texto | Abreviatura del mes en español (`Ene`..`Dic`). |
| `media_mm` | mm/mes | Promedio mensual cantonal en el periodo base cerrado (`2001–2025`). |
| `producto` | texto | Producto (`chirps`). |

### `acuerdo_productos.csv` y `acuerdo_productos.json`
Comando: `deslizamientos lluvia resumen` (comparación `chirps` vs `imerg` sobre ventana móvil de 5 días).

| Columna | Unidad / Tipo | Significado |
|---|---|---|
| `producto_a`, `producto_b` | texto | Productos comparados (`chirps` frente a `imerg`). |
| `ventana_dias` | días | Tamaño de ventana acumulada (`5`). |
| `n_dias_comunes` | días | Días con acumulado válido en ambos productos (`9435`). |
| `pearson` | −1..1 | Correlación lineal de Pearson (`0.7351`). |
| `spearman` | −1..1 | Correlación por rangos de Spearman (`0.7643`). |
| `cociente_b_sobre_a` | razón | Cociente de sumas `IMERG / CHIRPS` en días comunes (`1.039`). |
| `episodios_a`, `episodios_b` | entero | Días activos con media cantonal `> P95` en cada producto (`294` vs `261`). |
| `fraccion_episodios_coincidentes` | 0..1 | Fracción de días `> P95` de `producto_a` con coincidencia en `±1 día` en `producto_b` (`0.435`). |

### `episodios_chirps.csv` y `episodios_chirps.json`
Comando: `deslizamientos lluvia episodios --desde 2017` (102 episodios `2017–2026`, `≥ P95` en ≥ 2 píxeles del AOI, fusionando huecos ≤ 3 días; cruzados con 80 eventos SNGR `2017–2023` dentro de ±3 días y ≤ 10 km o bbox).

| Columna | Unidad / Tipo | Significado |
|---|---|---|
| `episodio_id` | texto | Identificador único `EP-YYYYMMDD-producto` (fecha pico). |
| `inicio`, `fin`, `pico_fecha` | ISO `YYYY-MM-DD` | Primer día, último día y día máximo del episodio. |
| `pico_mm` | mm | Máximo acumulado de 5 días observado en la grilla durante el episodio. |
| `pico_percentil` | 0–100 | Percentil climatológico local en la celda pico. |
| `n_pixeles_max` | entero | Máximo número de píxeles simultáneamente `> P95`. |
| `area_km2` | km² | Área aproximada de esos píxeles (corregida por latitud). |
| `centroide_lat`, `centroide_lon` | grados WGS84 | Centroide ponderado por exceso sobre el umbral. |
| `n_eventos_sngr` | entero | Eventos SNGR asociados (`±3 días` y dentro del bbox o `≤ 10 km`). |
| `sngr_ids` | texto `;` | IDs SNGR emparejados. |
| `dist_min_km` | km | Distancia mínima centroide–evento SNGR (vacío si `n_eventos_sngr = 0`). |

### `lluvia_eventos_sngr.csv` y `lluvia_eventos_sngr.json`
Comando: `deslizamientos lluvia eventos` (93 movimientos en masa SNGR `2011–2023` con coordenadas válidas).

| Columna | Unidad / Tipo | Significado |
|---|---|---|
| `sngr_id`, `fecha`, `tipo`, `parroquia`, `lat`, `lon` | metadatos SNGR | Identificador, fecha de reporte y ubicación del evento SNGR. |
| `used_date`, `imerg_used_date` | ISO `YYYY-MM-DD` | Fecha efectiva seleccionada dentro de la tolerancia (`±1 día` por defecto en el CLI; maximiza el acumulado de la ventana principal de 5 d). |
| `chirps_{3,5,10}d_mm` / `imerg_{3,5,10}d_mm` | mm | Lluvia acumulada en 3, 5 y 10 días hasta `used_date`. |
| `chirps_{3,5,10}d_pct` / `imerg_{3,5,10}d_pct` | 0–100 | Percentil local de dicho acumulado frente a `2001–2025`. |

### `episodios_analisis.csv`, `episodios_analisis.json` y `analisis_episodios.md`
Script exploratorio de Fase P7 (T27): `resultados/lluvia/analizar_episodios.py`. Compara 5 episodios con cobertura óptica (`3` prioritarios con eventos SNGR y `2` controles fuertes sin reportes SNGR) usando ventanas cortas `±60 d` (o `±90 d` si cobertura S2 < 50 %) frente al par anual que contiene cada episodio. La columna `sngr_evaluables_ep` indica cuántos eventos SNGR cayeron dentro del radio circular de análisis (`≤ 15 km` del centroide de lluvia).

Como parte del cierre exploratorio de P7, el script sorteó la muestra estratificada independiente `data/validacion/muestra_episodio_20240102.csv` (`.kml` y `.json`, 30 puntos sin solape a `< 100 m` con muestras previas) para fotointerpretación ciega futura.

### NDVI en ventanas secas y lluviosas

El informe [comparacion_ndvi_lluvia.md](comparacion_ndvi_lluvia.md) resume el contraste temporal de Sentinel-2 con CHIRPS para 2019–2020. `comparacion_ndvi_lluvia.csv` contiene los grupos comparables por punto, mes y duración. `sensibilidad_ndvi_lluvia.csv` muestra la rejilla de cortes adicionales de NDVI y lluvia sobre B2 en calibración, con la pendiente fija.

```powershell
.\.venv\Scripts\python.exe resultados/lluvia/comparar_ndvi_lluvia.py --proyecto MI_PROYECTO
```

Para repetir únicamente la rejilla con los datos publicados, use `--solo-sensibilidad`. Los rangos de pendiente solicitados para una evaluación posterior quedan en [plan_pendiente.md](../../plan_pendiente.md).

### Resolución de las fuentes de lluvia

El producto **GOES-16 ABI RRQPE en disco completo** es una alternativa histórica a CHIRPS con píxeles nominales de **2 km**. Incluso a esa escala, un píxel de lluvia cubre numerosas celdas de la malla de 1 km y miles de píxeles Sentinel-2 de 10 m. Se conserva CHIRPS para mantener la base climatológica y la comparación reproducible publicada. Para comprobar lluvia a escala local se necesitan observaciones de estaciones o radar meteorológico con cobertura comprobada en Cotacachi durante las fechas del estudio. El repositorio carece de esas series de referencia. [Especificación de NOAA](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc%3AC01517) · [Archivo GOES-16](https://registry.opendata.aws/noaa-goes/) · [Visor del INAMHI](https://servicios.inamhi.gob.ec/aplicaciones-web/)
