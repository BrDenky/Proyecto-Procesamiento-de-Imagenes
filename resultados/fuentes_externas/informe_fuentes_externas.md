# Fuentes externas gratuitas: revisión para Cotacachi (2026-11-25)

Objetivo: ver qué fuentes públicas sirven para validar o contextualizar los candidatos del
modelo en el cantón (límite oficial CONALI, 1864,9 km²). Solo se analizaron las fuentes de
utilidad media o alta; las demás se descartaron por ser solo contexto (ThinkHazard, PDOT,
tesis) o por cubrir otra fecha o fenómeno (Copernicus EMS EMSR789, NASA LHASA).

## Veredicto

| Fuente | Qué es | En Cotacachi | Utilidad final |
|---|---|---|---|
| **IIGE – Mapa de susceptibilidad 2013 (1:1 000 000)** | Raster de 5 clases, servicio público | Cubre todo el cantón | **Media**: contexto y variable explicativa, no verdad de referencia |
| **IIGE – Inventario de movimientos en masa** | Inventario nacional de eventos | No publicado ("inédito" en la ficha); el servicio público solo contiene la susceptibilidad | **Alta si se consigue**: pedirlo formalmente al IIGE |
| **NASA COOLR / Global Landslide Catalog** | Eventos reportados en prensa, mundial | **0 registros** en el cantón (39 en todo Ecuador; los 2 más cercanos, en San José de Minas, Pichincha) | **Nula** para este proyecto |

Nota sobre COOLR: se consultó una copia pública en ArcGIS Online (`nasa_global_landslide_catalog_point`,
actualizada en agosto de 2023); el servicio de mapas de NASA (maps.nccs.nasa.gov) no respondió.
Con 39 registros para todo el país, es improbable que la versión más reciente cambie el resultado.

## Susceptibilidad IIGE frente a eventos reales y candidatos del modelo

Cada fila indica en qué clase de susceptibilidad caen los elementos del conjunto, dentro del
límite oficial. "×área" es el porcentaje en Alta + Muy alta dividido por el porcentaje del área
del cantón en esas clases (1,00 = igual que el azar).
Tabla completa: `iige_susceptibilidad_vs_eventos_y_candidatos.csv`.

| Conjunto | n | Media | Alta | Muy alta | Alta+Muy alta | ×área |
|---|---|---|---|---|---|---|
| Área del cantón | 1886 km² | 22,9 % | 47,0 % | 20,5 % | 67,5 % | 1,00 |
| **Eventos SNGR de movimientos en masa 2010–2023** | 91 | 15,4 % | 36,3 % | **46,2 %** | **82,4 %** | **1,22** |
| Incendios forestales SNGR | 342 | **53,2 %** | 34,5 % | 8,2 % | 42,7 % | 0,63 |
| Candidatos variante A (todos los pares, por área) | 67,4 km² | 27,9 % | 37,9 % | 16,8 % | 54,7 % | 0,81 |
| Candidatos variante B (todos los pares, por área) | 44,0 km² | 22,1 % | 46,6 % | 23,5 % | 70,1 % | 1,04 |
| B 2024→2025 | 10,0 km² | 38,0 % | 31,3 % | 15,1 % | 46,4 % | 0,69 |

**Lectura**

1. **El mapa del IIGE es coherente con los eventos reales de Cotacachi.** Los deslizamientos
   SNGR caen en "Muy alta" 2,3 veces más de lo que ocuparía ese suelo por azar (46,2 % frente a
   20,5 %). Los incendios forestales, en cambio, se concentran en "Media". El mapa sirve como
   referencia de contexto independiente del satélite.
2. **El mapa discrimina poco a escala cantonal**: dos tercios del cantón son Alta o Muy alta. No
   sirve para decir si un candidato concreto es un deslizamiento.
3. **La variante B se ubica donde se esperan deslizamientos mejor que A**: A queda por debajo
   del azar (×0,81, porque incluye cambios en terreno plano), B queda en el azar (×1,04). Pero B
   no se concentra en "Muy alta" como los eventos reales (23,5 % frente a 46,2 %). Es
   coherente con que parte de los candidatos sean otros cambios (cultivos, quemas, tala), y es
   lo que debe confirmar el etiquetado.
4. **El par 2024→2025 se aparta**: sus candidatos B caen más en "Media", la clase típica de los
   incendios. Hipótesis por verificar: la temporada de incendios de 2024 en Ecuador.

**Limitaciones**: escala 1:1 000 000 (≈500 m) frente a polígonos de 10 m. Los candidatos son
los 2000 polígonos de mayor área de cada par, porque se alcanzó el límite del precálculo. Los
eventos SNGR son puntos de la vía, con error de decenas a cientos de metros.

## Cómo usarlo en el proyecto

- **Marco y discusión**: citar que los eventos registrados confirman la zonificación oficial y
  comparar la distribución de los candidatos con ella (tabla anterior).
- **Después del etiquetado**: usar la clase de susceptibilidad como variable en el modelo
  (Random Forest) y reportar la precisión por clase. Se espera mayor precisión en "Muy alta".
- **Pedir al IIGE el inventario de movimientos en masa** del Ecuador continental (base del mapa
  de 2013): es la única fuente nueva que podría servir como verdad de referencia adicional.

Fuentes: geoportal IIGE (https://geoportal.geoenergia.gob.ec/mapas-y-aplicaciones/), servicio
`capas.geoenergia.gob.ec/arcgis/rest/services/Movimientos_en_masa/MapServer`, ficha de metadatos
2968dc9a-aac9-4e39-b60a-363d742e98dc; NASA COOLR (https://gpm.nasa.gov/applications/landslides/coolr),
copia ArcGIS Online item b80a04dce63d4cc1bf081a6174ee2586.
