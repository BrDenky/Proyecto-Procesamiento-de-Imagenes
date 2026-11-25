# Susceptibilidad por movimientos en masa (IIGE, 2013) — recorte Cotacachi

**Fuente**: Instituto de Investigación Geológico y Energético (IIGE), antes INIGEMM.
*Mapa de Susceptibilidad por Movimientos en Masa del Ecuador Continental, escala 1:1 000 000,
año 2013* (proyecto "Zonificación de susceptibilidad y peligros/amenazas por procesos de
movimientos en masa, escala 1:50 000, Fase I", con PUCE, EPN e INAMHI).
Ficha de metadatos: https://metadatos.geoenergia.gob.ec/geonetwork/srv/api/records/2968dc9a-aac9-4e39-b60a-363d742e98dc

**Cómo se obtuvo** (2026-11-25): servicio público
`https://capas.geoenergia.gob.ec/arcgis/rest/services/Movimientos_en_masa/MapServer`
(operación `export`, recuadro EPSG:32617 690000–812000 E, 20000–67000 N, píxel de 100 m).

| Archivo | Contenido |
|---|---|
| `susceptibilidad_iige_2013_cotacachi.png` | Imagen RGBA del mapa (abre en QGIS con el `.pgw` y el `.prj`) |
| `.pgw` / `.prj` | Georreferenciación (world file) y sistema WGS 84 / UTM 17N |

**Clases** (verificadas consultando el valor del raster con `identify` en un píxel de cada color):

| Color RGB | Valor | Clase |
|---|---|---|
| 56, 168, 0 | 1 | Muy baja |
| 139, 209, 0 | 2 | Baja |
| 255, 255, 0 | 3 | Media |
| 255, 128, 0 | 4 | Alta |
| 255, 0, 0 | 5 | Muy alta |

**Limitaciones**: escala nacional 1:1 000 000 (resolución nativa ≈ 500 m; el píxel de 100 m de la
exportación es un remuestreo), año 2013; describe dónde *podría* haber deslizamientos, no dónde
los hubo. El inventario de eventos en el que se basa figura como "inédito" y no está publicado.
