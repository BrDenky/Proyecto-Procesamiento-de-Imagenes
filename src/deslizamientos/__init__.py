"""Detección de candidatos a deslizamientos de tierra en el cantón Cotacachi (Ecuador).

Estructura del paquete:

- ``deslizamientos.config``: parámetros del análisis (validados, cargables desde TOML).
- ``deslizamientos.domain``: lógica pura sin dependencia de Earth Engine (calidad de años,
  selección de pares, eventos conocidos, geometría). Totalmente testeable offline.
- ``deslizamientos.gee``: construcción de los objetos de Google Earth Engine
  (Sentinel-2, Sentinel-1, DEM, detección, estadísticas, exportación).
- ``deslizamientos.app``: interfaz Streamlit.
- ``deslizamientos.cli``: línea de comandos para corridas reproducibles por lotes.
"""

__version__ = "2.0.0"
