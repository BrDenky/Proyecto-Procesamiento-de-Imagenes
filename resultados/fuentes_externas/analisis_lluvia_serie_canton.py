"""Prueba de viabilidad: lluvia satelital (CHIRPS, IMERG, ERA5-Land) vs eventos SNGR en Cotacachi."""
import sys, json
import ee, pandas as pd, numpy as np

base = sys.argv[1]
ee.Initialize(project="galapagossafe")

d = pd.read_csv(f"{base}/data/sngr/sngr_cotacachi_2010_2023.csv", parse_dates=["fecha"])
m = d[d.tipo.str.upper().str.contains("DESLIZ|ALUVI|HUNDIM")].copy()
m = m[m.fecha >= "2011-01-01"].reset_index(drop=True)

aoi = ee.FeatureCollection("FAO/GAUL/2015/level2").filter(ee.Filter.eq("ADM2_NAME", "Cotacachi")).geometry()

SETS = {
    "CHIRPS": ("UCSB-CHG/CHIRPS/DAILY", "precipitation", 1.0, 5566),
    "IMERG": ("NASA/GPM_L3/IMERG_V07", "precipitation", 0.5, 11132),  # mm/h cada 30 min -> *0.5 mm
    "ERA5L": ("ECMWF/ERA5_LAND/DAILY_AGGR", "total_precipitation_sum", 1000.0, 11132),
}

# 1) cobertura temporal (barato: primera y última imagen)
info = {}
for k, (cid, band, f, sc) in SETS.items():
    c = ee.ImageCollection(cid)
    first = ee.Date(c.sort("system:time_start").first().get("system:time_start")).format("YYYY-MM-dd")
    last = ee.Date(c.filterDate("2026-01-01", "2027-01-01").sort("system:time_start", False).first().get("system:time_start")).format("YYYY-MM-dd")
    try:
        info[k] = {"inicio": first.getInfo(), "ultimo": last.getInfo(), "escala_m": sc}
    except Exception as e:
        info[k] = {"error": str(e)[:120]}
print(json.dumps(info, indent=1), flush=True)

# 2) serie diaria media del cantón 2011-2023 por producto (para climatología y percentiles)
def daily_series(k, start, end):
    cid, band, f, sc = SETS[k]
    c = ee.ImageCollection(cid).select(band).filterDate(start, end)
    if k == "IMERG":
        days = ee.List.sequence(0, ee.Date(end).difference(ee.Date(start), "day").subtract(1))
        def agg(i):
            d0 = ee.Date(start).advance(i, "day")
            return c.filterDate(d0, d0.advance(1, "day")).sum().multiply(f).set("system:time_start", d0.millis())
        c = ee.ImageCollection(days.map(agg))
    else:
        c = c.map(lambda im: im.multiply(f).copyProperties(im, ["system:time_start"]))
    fc = c.map(lambda im: ee.Feature(None, {
        "t": im.get("system:time_start"),
        "p": im.reduceRegion(ee.Reducer.mean(), aoi, sc, maxPixels=1e9, bestEffort=True).values().get(0)}))
    r = fc.reduceColumns(ee.Reducer.toList(2), ["t", "p"]).get("list").getInfo()
    s = pd.Series({pd.to_datetime(t, unit="ms").normalize(): p for t, p in r}).sort_index()
    return s

series = {}
for k in SETS:
    parts = []
    for y in range(2011, 2024):
        if k == "IMERG":  # pesado: de a medio año
            for a, b in [(f"{y}-01-01", f"{y}-07-01"), (f"{y}-07-01", f"{y+1}-01-01")]:
                parts.append(daily_series(k, a, b))
        else:
            parts.append(daily_series(k, f"{y}-01-01", f"{y+1}-01-01"))
        print(k, y, flush=True)
    series[k] = pd.concat(parts).astype(float)
df = pd.DataFrame(series)
df.to_csv(sys.argv[2])
print(df.describe(), flush=True)
