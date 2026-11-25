"""Exploración de filtros sobre los candidatos etiquetados (revision.md, sección 2.4).

ATENCIÓN: usa TODAS las etiquetas (calibración + prueba), así que sirve para formular hipótesis,
no para elegir parámetros. La elección final se hace con la partición de calibración y se
confirma en la de prueba (revision.md, sección 3).

Uso: .venv/Scripts/python.exe resultados/experimentos/exploracion_filtros_v1.py
"""

import pandas as pd

d = pd.read_csv("data/validacion/muestra_2019_2020.csv")
c = d[(d.estrato > 0) & (d.etiqueta != "incierto")].copy()
c["pos"] = c.etiqueta == "deslizamiento"
P = int(c.pos.sum())
base = (c.slope >= 15) & (c.NDVI_pre >= 0.6) & (c.elevation < 2600)
rules = {
    "A (todo)": c.index == c.index,
    "B (v1)": c.estrato == 2,
    "A y pendiente>=20": c.slope >= 20,
    "A y NDVI previo>=0,6": c.NDVI_pre >= 0.6,
    "A y elevación<2600": c.elevation < 2600,
    "A y pend>=15 y NDVIpre>=0,6": (c.slope >= 15) & (c.NDVI_pre >= 0.6),
    "A y pend>=15 y NDVIpre>=0,6 y elev<2600": base,
    "  + ΔNDVI<=-0,20": base & (c.dNDVI <= -0.20),
    "  + ΔNDVI<=-0,25": base & (c.dNDVI <= -0.25),
}
print(f"Candidatos A etiquetados (sin inciertos): {len(c)} · deslizamientos: {P}")
for name, mask in rules.items():
    s = c[mask]
    tp = int(s.pos.sum())
    print(f"{name:<44} candidatos {len(s):>3} · deslizamientos {tp:>2}/{P} · precisión {tp / len(s):.0%}")
