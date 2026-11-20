"""Construcción de objetos de Google Earth Engine.

Todas las funciones de este subpaquete son *perezosas*: devuelven objetos ``ee`` sin hacer
peticiones al servidor. Las únicas funciones que llaman a ``getInfo()`` están en
``deslizamientos.gee.stats`` y ``deslizamientos.gee.export``, para que el costo de red quede
concentrado y sea fácil de cachear.
"""
