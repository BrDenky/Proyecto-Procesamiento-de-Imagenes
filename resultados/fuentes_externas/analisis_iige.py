"""Susceptibilidad IIGE 2013 en Cotacachi frente a eventos SNGR y candidatos del modelo."""

import csv
import gzip
import json
import pickle
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import Point

ROOT = Path(r"C:\Users\ASUS\Desktop\Yachay\8vo\Proyecto Procesamiento de Imagenes\imagenes")
SRC = Path(sys.argv[1])  # carpeta con susc_100m.png
OUT = ROOT / "resultados" / "fuentes_externas"
DATA = ROOT / "data" / "externas" / "iige"
OUT.mkdir(parents=True, exist_ok=True)
DATA.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT / "src"))
from deslizamientos.domain import sngr  # noqa: E402

X0, Y0, X1, Y1 = 690000, 20000, 812000, 67000  # EPSG:32617
COLORS = {(56, 168, 0): 1, (139, 209, 0): 2, (255, 255, 0): 3, (255, 128, 0): 4, (255, 0, 0): 5}
NAMES = {1: "Muy baja", 2: "Baja", 3: "Media", 4: "Alta", 5: "Muy alta"}

im = Image.open(SRC / "susc_100m.png").convert("RGBA")
W, H = im.size
rgb = np.asarray(im)[:, :, :3]
cls = np.zeros((H, W), np.uint8)
for c, v in COLORS.items():
    cls[np.all(rgb == c, axis=2)] = v
px_w, px_h = (X1 - X0) / W, (Y1 - Y0) / H

# Copia georreferenciada para QGIS (PNG + world file + .prj)
im.save(DATA / "susceptibilidad_iige_2013_cotacachi.png")
(DATA / "susceptibilidad_iige_2013_cotacachi.pgw").write_text(
    f"{px_w}\n0\n0\n{-px_h}\n{X0 + px_w / 2}\n{Y1 - px_h / 2}\n", encoding="utf-8"
)
(DATA / "susceptibilidad_iige_2013_cotacachi.prj").write_text(
    (ROOT / "data/aoi/Cotacachi.prj").read_text(encoding="utf-8"), encoding="utf-8"
)

aoi = gpd.read_file(ROOT / "data/aoi/Cotacachi.shp").to_crs(32617).geometry.iloc[0]
mask_img = Image.new("L", (W, H), 0)
draw = ImageDraw.Draw(mask_img)
polys = list(getattr(aoi, "geoms", [aoi]))
for p in polys:
    draw.polygon([((x - X0) / px_w, (Y1 - y) / px_h) for x, y in p.exterior.coords], fill=1)
    for hole in p.interiors:
        draw.polygon([((x - X0) / px_w, (Y1 - y) / px_h) for x, y in hole.coords], fill=0)
inside = np.asarray(mask_img).astype(bool)

px_km2 = px_w * px_h / 1e6
area = {v: float((inside & (cls == v)).sum() * px_km2) for v in NAMES}
nodata = float((inside & (cls == 0)).sum() * px_km2)
total = sum(area.values())


def class_at(x, y):
    i, j = int((x - X0) / px_w), int((Y1 - y) / px_h)
    if 0 <= i < W and 0 <= j < H:
        return int(cls[j, i])
    return 0


def to_utm(lons, lats):
    g = gpd.GeoSeries([Point(lo, la) for lo, la in zip(lons, lats)], crs=4326).to_crs(32617)
    return [(p.x, p.y) for p in g]


def distribution(points_utm, weights=None):
    counts = dict.fromkeys(NAMES, 0.0)
    n = 0.0
    for k, (x, y) in enumerate(points_utm):
        if not aoi.contains(Point(x, y)):
            continue
        v = class_at(x, y)
        if v == 0:
            continue
        w = 1.0 if weights is None else weights[k]
        counts[v] += w
        n += w
    return counts, n


rows = []


def add(name, counts, n):
    hi = counts[4] + counts[5]
    area_hi = (area[4] + area[5]) / total
    row = {"conjunto": name, "n": round(n, 1)}
    for v in NAMES:
        row[f"% {NAMES[v]}"] = round(100 * counts[v] / n, 1) if n else None
    row["% Alta+Muy alta"] = round(100 * hi / n, 1) if n else None
    row["veces vs área (Alta+Muy alta)"] = round((hi / n) / area_hi, 2) if n else None
    rows.append(row)


add("Área del cantón (km²)", area, total)

recs = sngr.load_extract_file(ROOT / "data/sngr/sngr_cotacachi_2010_2023.csv")
mm = sngr.select(recs)
pts = to_utm([r.lon for r in mm], [r.lat for r in mm])
add("Eventos SNGR movimientos en masa 2010–2023", *distribution(pts))
fires = sngr.select(recs, (sngr.FOREST_FIRE,))
add("Incendios forestales SNGR (comparación)", *distribution(to_utm([r.lon for r in fires], [r.lat for r in fires])))

# Candidatos del modelo (precálculo), ponderados por área
per_pair = []
for meta_path in sorted((ROOT / "resultados/precalculo/poligonos").glob("*.json")):
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    args = meta["argumentos"][0]
    pair, variant = args[2], args[6]
    feats = pickle.load(gzip.open(meta_path.with_name(meta_path.name.replace(".json", ".pkl.gz")), "rb"))
    feats = feats.get("features", [])
    lons = [f["properties"]["lon"] for f in feats]
    lats = [f["properties"]["lat"] for f in feats]
    areas = [f["properties"].get("area_m2") or 0 for f in feats]
    counts, n = distribution(to_utm(lons, lats), weights=[a / 1e6 for a in areas])
    label = f"{pair['year_from']}→{pair['year_to']}"
    per_pair.append((variant, label, counts, n, len(feats)))
for variant in ("A", "B"):
    agg = dict.fromkeys(NAMES, 0.0)
    nn = 0.0
    npoly = 0
    for v, label, counts, n, k in per_pair:
        if v == variant:
            for c in NAMES:
                agg[c] += counts[c]
            nn += n
            npoly += k
    add(f"Candidatos variante {variant}, todos los pares (km², por área)", agg, nn)
for v, label, counts, n, k in sorted(per_pair, key=lambda t: (t[0], t[1])):
    if v == "B":
        add(f"  B {label} ({k} polígonos)", counts, n)

with (OUT / "iige_susceptibilidad_vs_eventos_y_candidatos.csv").open("w", encoding="utf-8", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=rows[0].keys())
    w.writeheader()
    w.writerows(rows)

print(f"Área analizada {total:.1f} km² (sin dato dentro del cantón: {nodata:.1f} km²) · píxel exportado {px_w:.0f} m")
for r in rows:
    print(r)
