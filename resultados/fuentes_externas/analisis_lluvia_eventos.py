"""Lluvia antecedente CHIRPS/ERA5-Land en el punto de cada evento SNGR vs fechas de control en el mismo punto."""
import sys
import ee, pandas as pd, numpy as np

base, out = sys.argv[1], sys.argv[2]
ee.Initialize(project="galapagossafe")
d = pd.read_csv(f"{base}/data/sngr/sngr_cotacachi_2010_2023.csv", parse_dates=["fecha"])
m = d[d.tipo.str.upper().str.contains("DESLIZ|ALUVI|HUNDIM")].dropna(subset=["lat", "lon"]).reset_index(drop=True)

rng = np.random.default_rng(42)
rows = []
for i, r in m.iterrows():
    rows.append((r.id, r.fecha, r.lat, r.lon, 1))
    # 10 controles: misma ubicación, fecha al azar entre 2011-2023 (fuera de ±15 d de cualquier evento)
    k = 0
    while k < 10:
        dd = pd.Timestamp("2011-02-01") + pd.Timedelta(days=int(rng.integers(0, 4700)))
        if (abs((m.fecha - dd).dt.days) <= 15).any():
            continue
        rows.append((r.id, dd, r.lat, r.lon, 0)); k += 1
P = pd.DataFrame(rows, columns=["id", "fecha", "lat", "lon", "evento"])

WIN = [1, 3, 5, 10, 30]
chirps = ee.ImageCollection("UCSB-CHG/CHIRPS/DAILY").select("precipitation")
era = ee.ImageCollection("ECMWF/ERA5_LAND/DAILY_AGGR").select("total_precipitation_sum")

def feat(row):
    end = ee.Date(row["fecha"].strftime("%Y-%m-%d")).advance(1, "day")  # incluye el día del evento
    bands = []
    for w in WIN:
        bands.append(chirps.filterDate(end.advance(-w, "day"), end).sum().rename(f"chirps_{w}d"))
        bands.append(era.filterDate(end.advance(-w, "day"), end).sum().multiply(1000).rename(f"era5_{w}d"))
    return ee.Image.cat(bands), ee.Geometry.Point([row["lon"], row["lat"]])

res = []
B = 40
for s in range(0, len(P), B):
    chunk = P.iloc[s:s + B]
    feats = []
    for _, row in chunk.iterrows():
        img, pt = feat(row)
        feats.append(ee.Feature(pt, img.reduceRegion(ee.Reducer.first(), pt, 5566)))
    vals = ee.FeatureCollection(feats).aggregate_array("system:index")  # force
    props = ee.FeatureCollection(feats).map(lambda f: f).getInfo()["features"]
    res += [f["properties"] for f in props]
    print(s, flush=True)
R = pd.concat([P.reset_index(drop=True), pd.DataFrame(res)], axis=1)
R.to_csv(out, index=False)
print(R.groupby("evento")[[f"chirps_{w}d" for w in WIN] + [f"era5_{w}d" for w in WIN]].median().T)
