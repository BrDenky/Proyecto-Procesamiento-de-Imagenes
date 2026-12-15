"""Prueba de factibilidad: segmentación de trayectorias de NDVI (CCDC) en la muestra 2019→2020.

Uso: python resultados/trayectorias/factibilidad_trayectorias.py [--recalcular]

Preguntas:

1. ¿Hay suficientes observaciones despejadas por punto para segmentar la serie?
2. ¿CCDC encuentra un quiebre en 2019–2020 en los deslizamientos de referencia, y no en los
   puntos sin cambio visible?
3. ¿La forma de la trayectoria (magnitud, recuperación, número de quiebres) separa los
   deslizamientos de las causas que confunden a B2 (cultivos, quemas, ríos)?
4. ¿Una regla fijada antes de mirar los datos, «B2 y quiebre CCDC en la ventana», reduce
   falsas alarmas de B2 en calibración sin perder aciertos?

Fuentes comparadas: Sentinel-2 SR (la del proyecto, con datos en Cotacachi desde diciembre de
2018) y Sentinel-2 L1C TOA (desde 2016), ambas con Cloud Score+ ≥ 0,70 como B2.

Las consultas a Earth Engine se guardan en esta carpeta (``observaciones_*.csv`` y
``ccdc_*.json``); ``--recalcular`` las renueva.
"""

from __future__ import annotations

import argparse
import itertools
import json
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from deslizamientos import __version__
from deslizamientos.config import PROJECT_ROOT, load_settings
from deslizamientos.domain.experiments import current_git_commit
from deslizamientos.domain.validation import (
    CALIBRATION,
    LANDSLIDE,
    NOT_LANDSLIDE,
    TEST,
    ValidationSample,
    binary_metrics,
    samples_from_csv,
)

CARPETA = Path(__file__).resolve().parent
MUESTRA = PROJECT_ROOT / "data/validacion/muestra_2019_2020.csv"
PREDICCIONES = PROJECT_ROOT / "resultados/experimentos/b2_muestra_2019_2020.json"
DESDE, HASTA = "2016-01-01", "2026-01-01"  # HASTA exclusivo
FUENTES = {
    "sr": "COPERNICUS/S2_SR_HARMONIZED",
    "toa": "COPERNICUS/S2_HARMONIZED",
}
CS_PLUS = "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"
CS_UMBRAL = 0.70
NUBES_ESCENA_MAX = 70
# Ventana del par: el cambio entre los compuestos 2019 y 2020 puede ocurrir en todo ese lapso.
VENTANA = (2019.0, 2021.0)
# Parámetros de CCDC fijados antes de ejecutar. lambda = 20/10000 porque el NDVI está en [-1, 1].
CCDC = {
    "minObservations": 6,
    "chiSquareProbability": 0.99,
    "minNumOfYearsScaler": 1.33,
    "dateFormat": 1,
    "lambda": 0.002,
    "maxIterations": 25000,
}


# --- Earth Engine ----------------------------------------------------------------------------


def coleccion_ndvi(fuente: str, aoi: Any, desde: str, hasta: str) -> Any:
    import ee

    scenes = (
        ee.ImageCollection(FUENTES[fuente])
        .filterBounds(aoi)
        .filterDate(desde, hasta)
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", NUBES_ESCENA_MAX))
        .linkCollection(ee.ImageCollection(CS_PLUS), ["cs_cdf"])
    )

    def ndvi(img: Any) -> Any:
        img = ee.Image(img)
        clear = img.select("cs_cdf").gte(CS_UMBRAL)
        out = img.normalizedDifference(["B8", "B4"]).rename("NDVI").toFloat().updateMask(clear)
        return out.copyProperties(img, ["system:time_start", "system:index"])

    return scenes.map(ndvi)


def _puntos_fc(muestras: Sequence[ValidationSample]) -> Any:
    import ee

    return ee.FeatureCollection(
        [ee.Feature(ee.Geometry.Point([s.lon, s.lat]), {"sid": s.id}) for s in muestras]
    )


def descargar_observaciones(
    fuente: str, aoi: Any, muestras: Sequence[ValidationSample]
) -> pd.DataFrame:
    import ee

    from deslizamientos.gee.terrain import WORKING_CRS

    fc = _puntos_fc(muestras)

    def tramo(rango: tuple[str, str]) -> list[list[Any]]:
        col = coleccion_ndvi(fuente, aoi, *rango)

        def muestrear(img: Any) -> Any:
            fecha = ee.Image(img).date().format("YYYY-MM-dd", "America/Guayaquil")
            return (
                ee.Image(img)
                .sampleRegions(collection=fc, properties=["sid"], scale=10, projection=WORKING_CRS)
                .map(lambda f: f.set("fecha", fecha))
            )

        flat = ee.FeatureCollection(col.map(muestrear)).flatten()
        return (
            flat.reduceColumns(ee.Reducer.toList(3), ["sid", "fecha", "NDVI"]).get("list").getInfo()
        )

    fechas = [f"{y}-{m:02d}-01" for y in range(2016, 2026) for m in (1, 4, 7, 10)] + [HASTA]
    tramos = list(itertools.pairwise(fechas))
    with ThreadPoolExecutor(max_workers=4) as pool:
        lotes = list(pool.map(tramo, tramos))
    df = pd.DataFrame(itertools.chain.from_iterable(lotes), columns=["id", "fecha", "ndvi"])
    # Un punto en el solape de dos teselas aparece dos veces en la misma fecha.
    return df.groupby(["id", "fecha"], as_index=False)["ndvi"].median()


def descargar_ccdc(fuente: str, aoi: Any, muestras: Sequence[ValidationSample]) -> dict[str, Any]:
    import ee

    from deslizamientos.gee.terrain import WORKING_CRS

    col = coleccion_ndvi(fuente, aoi, DESDE, HASTA)
    ccdc = ee.Algorithms.TemporalSegmentation.Ccdc(
        collection=col, breakpointBands=["NDVI"], **CCDC
    ).select(["tStart", "tEnd", "tBreak", "changeProb", "numObs", "NDVI_coefs", "NDVI_magnitude"])
    t0 = time.perf_counter()
    feats = ccdc.reduceRegions(
        collection=_puntos_fc(muestras),
        reducer=ee.Reducer.first(),
        scale=10,
        crs=WORKING_CRS,
        tileScale=4,
    ).getInfo()["features"]
    segundos = time.perf_counter() - t0
    puntos = {str(f["properties"].pop("sid")): f["properties"] for f in feats}
    return {"fuente": fuente, "segundos": segundos, "parametros": CCDC, "puntos": puntos}


# --- Análisis local --------------------------------------------------------------------------


def _anio_fraccion(fechas: pd.Series) -> pd.Series:
    d = pd.to_datetime(fechas)
    inicio = pd.to_datetime(d.dt.year.astype(str) + "-01-01")
    dias = np.where(d.dt.is_leap_year, 366, 365)
    return d.dt.year + (d - inicio).dt.days / dias


def densidad(obs: pd.DataFrame, ids: Sequence[str]) -> pd.DataFrame:
    """Observaciones despejadas por punto y año, y el mayor hueco entre ellas."""
    o = obs.copy()
    o["fecha"] = pd.to_datetime(o["fecha"])
    o["anio"] = o["fecha"].dt.year
    por_anio = o.groupby(["id", "anio"]).size().unstack(fill_value=0)
    por_anio = por_anio.reindex(index=list(ids), columns=range(2016, 2026), fill_value=0)
    hueco = o.sort_values("fecha").groupby("id")["fecha"].apply(lambda s: s.diff().dt.days.max())
    por_anio["hueco_max_dias"] = hueco.reindex(por_anio.index)
    previa = o[o["fecha"] < "2019-01-01"].groupby("id").size()
    por_anio["obs_antes_2019"] = previa.reindex(por_anio.index).fillna(0).astype(int)
    return por_anio


def rasgos_ccdc(puntos: Mapping[str, Mapping[str, Any]]) -> pd.DataFrame:
    """Rasgos de la segmentación de cada punto."""
    filas = []
    for sid, p in puntos.items():
        t_break = [t for t in (p.get("tBreak") or []) if t]
        t_start = p.get("tStart") or []
        t_end = p.get("tEnd") or []
        mags = p.get("NDVI_magnitude") or []
        coefs = p.get("NDVI_coefs") or []
        en_ventana = [
            (i, t)
            for i, t in enumerate(p.get("tBreak") or [])
            if t and VENTANA[0] <= t < VENTANA[1]
        ]
        fila: dict[str, Any] = {
            "id": sid,
            "segmentos": len(t_start),
            "inicio_modelo": min(t_start) if t_start else None,
            "fin_modelo": max(t_end) if t_end else None,
            "quiebres_total": len(t_break),
            "quiebre_en_ventana": bool(en_ventana),
            "fecha_quiebre": en_ventana[0][1] if en_ventana else None,
            "magnitud_quiebre": None,
            "pendiente_despues": None,
        }
        if en_ventana:
            i = en_ventana[0][0]
            fila["magnitud_quiebre"] = mags[i] if i < len(mags) else None
            # Pendiente (NDVI por año) del segmento que sigue al quiebre: recuperación si > 0.
            if i + 1 < len(coefs) and coefs[i + 1]:
                fila["pendiente_despues"] = coefs[i + 1][1]
        filas.append(fila)
    return pd.DataFrame(filas)


def caida_simple(obs: pd.DataFrame) -> pd.DataFrame:
    """Referencia sin modelo: mediana antes, mínimo del par y mediana después."""
    o = obs.copy()
    o["t"] = _anio_fraccion(o["fecha"])
    antes = o[o["t"] < VENTANA[0]].groupby("id")["ndvi"].median()
    durante = o[(o["t"] >= VENTANA[0]) & (o["t"] < VENTANA[1])].groupby("id")["ndvi"].quantile(0.1)
    despues = o[o["t"] >= 2022.0].groupby("id")["ndvi"].median()
    df = pd.DataFrame({"ndvi_antes": antes, "ndvi_p10_par": durante, "ndvi_despues": despues})
    df["caida"] = df["ndvi_p10_par"] - df["ndvi_antes"]
    df["recuperacion"] = (df["ndvi_despues"] - df["ndvi_p10_par"]) / (-df["caida"])
    return df.reset_index(names="id")


def grupo(s: ValidationSample) -> str:
    if s.label == LANDSLIDE:
        return "deslizamiento"
    if s.label == NOT_LANDSLIDE:
        return s.cause or "sin causa"
    return "incierto"


def regla_b2_quiebre(
    muestras: Sequence[ValidationSample],
    b2: Mapping[str, bool],
    quiebre: Mapping[str, bool],
    split: str,
) -> dict[str, Any]:
    """Compara B2 con «B2 y quiebre CCDC en la ventana» en una partición (conteos)."""
    pool = [s for s in muestras if s.split == split and s.truth is not None]
    out = {}
    for nombre, pred in (
        ("B2", lambda s: b2[s.id]),
        ("B2 ∧ quiebre", lambda s: b2[s.id] and quiebre.get(s.id, False)),
    ):
        c = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
        for s in pool:
            p = pred(s)
            c[("t" if p == s.truth else "f") + ("p" if p else "n")] += 1
        m = binary_metrics(**c)
        out[nombre] = {**c, "precision": m.precision, "sensibilidad": m.recall}
    return out


# --- Informe ---------------------------------------------------------------------------------


def _f(v: Any, d: int = 2) -> str:
    return "—" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:.{d}f}"


def diagnostico(tabla: pd.DataFrame) -> list[str]:
    """Dónde caen los quiebres y qué aportan frente a B2 (fuente TOA)."""
    q = "quiebre_en_ventana_toa"
    sc = tabla[tabla["grupo"] == "sin cambio visible"]
    sc_est = sc.groupby("estrato")[q].agg(["sum", "size"])
    nombres = {0: "ninguna variante", 1: "solo A", 2: "A y B"}
    des = tabla[tabla["grupo"] == "deslizamiento"]
    fechas = des.loc[des[q], "fecha_quiebre_toa"]
    meses = sorted(
        {
            pd.Timestamp(year=int(f), month=1, day=1) + pd.Timedelta(days=(f % 1) * 365)
            for f in fechas
        }
    )
    sin_quiebre = des[~des[q]]
    rescatados = des[des[q] & ~des["b2"]]
    lineas = [
        "## 6. Diagnóstico",
        "",
        "- **Quiebres en puntos «sin cambio visible» según el estrato de muestreo:** "
        + "; ".join(
            f"{nombres[int(h)]}: {int(r['sum'])} de {int(r['size'])}" for h, r in sc_est.iterrows()
        )
        + ". CCDC casi no marca quiebres donde ninguna variante vio cambio, y sí donde A o B "
        "detectaron una caída de NDVI que el intérprete no confirmó. Es la misma señal espectral "
        "que usa B2, no información independiente sobre la causa.",
        f"- **Deslizamientos sin quiebre en la ventana:** {len(sin_quiebre)} "
        f"({', '.join(sin_quiebre['id'])}); su caída simple de NDVI es "
        + ", ".join(f"{v:+.2f}" for v in sin_quiebre["caida_toa"])
        + ". No hay caída que segmentar: ningún método basado solo en NDVI los detectaría.",
        f"- **Deslizamientos con quiebre que B2 no detectó:** {len(rescatados)} "
        f"({', '.join(rescatados['id']) or '—'}).",
        f"- **Fechado:** los {len(fechas)} quiebres de deslizamientos caen entre "
        f"{meses[0]:%Y-%m} y {meses[-1]:%Y-%m} (mediana {fechas.median():.2f}). El hueco máximo "
        f"entre observaciones despejadas (mediana {tabla['hueco_max_dias_toa'].median():.0f} días) "
        "puede dejar la fecha incierta en varios meses cuando el cambio cae en un periodo nublado.",
        "",
    ]
    return lineas


def escribir_informe(
    dens: Mapping[str, pd.DataFrame],
    tabla: pd.DataFrame,
    ccdc_meta: Mapping[str, Mapping[str, Any]],
    reglas: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> None:
    texto = [
        "# Factibilidad: segmentación de trayectorias de NDVI",
        "",
        f"- **Muestra:** `{MUESTRA.relative_to(PROJECT_ROOT).as_posix()}` (160 puntos, 136 con "
        "etiqueta decisiva, 14 deslizamientos) · **par:** 2019→2020.",
        f"- **Método:** CCDC de Earth Engine sobre NDVI de Sentinel-2, {DESDE[:4]}–2025, "
        f"Cloud Score+ ≥ {CS_UMBRAL:g}. Parámetros fijados antes de ejecutar: "
        + ", ".join(f"{k}={v}" for k, v in CCDC.items())
        + ".",
        f"- **Ventana del par:** quiebre con fecha en [{VENTANA[0]:g}, {VENTANA[1]:g}).",
        f"- **Versión:** deslizamientos {__version__}, commit `{current_git_commit()}`.",
        "",
        "## 1. Densidad de observaciones",
        "",
        "| Fuente | Obs./punto/año (mediana) 2019 | 2020 | 2021–2025 | Obs. antes de 2019 (mediana) | Puntos con < 6 obs. antes de 2019 | Hueco máx. (mediana, días) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for fuente, d in dens.items():
        texto.append(
            f"| {fuente.upper()} | {d[2019].median():.0f} | {d[2020].median():.0f} | "
            f"{d[list(range(2021, 2026))].mean(axis=1).median():.1f} | "
            f"{d['obs_antes_2019'].median():.0f} | {(d['obs_antes_2019'] < 6).sum()} de {len(d)} | "
            f"{d['hueco_max_dias'].median():.0f} |"
        )
    texto += ["", "## 2. Quiebres en la ventana del par por grupo", ""]
    texto += [
        "| Grupo | n | "
        + " | ".join(f"Quiebre {f.upper()}" for f in dens)
        + " | Quiebres totales TOA (mediana) | Caída simple TOA (mediana) |",
        "|---|---:|" + "---:|" * (len(dens) + 2),
    ]
    orden = tabla.groupby("grupo").size().sort_values(ascending=False).index.tolist()
    orden = ["deslizamiento"] + [g for g in orden if g != "deslizamiento"]
    for g in orden:
        sub = tabla[tabla["grupo"] == g]
        celdas = [
            f"{int(sub[f'quiebre_en_ventana_{f}'].sum())} ({100 * sub[f'quiebre_en_ventana_{f}'].mean():.0f} %)"
            for f in dens
        ]
        texto.append(
            f"| {g} | {len(sub)} | "
            + " | ".join(celdas)
            + f" | {_f(sub['quiebres_total_toa'].median(), 0)} | {_f(sub['caida_toa'].median())} |"
        )
    texto += [
        "",
        "## 3. Forma de la trayectoria en los quiebres de la ventana (TOA)",
        "",
        "| Grupo | Quiebres en ventana | Magnitud (mediana) | Pendiente después, NDVI/año (mediana) |",
        "|---|---:|---:|---:|",
    ]
    for g in orden:
        sub = tabla[(tabla["grupo"] == g) & tabla["quiebre_en_ventana_toa"]]
        if sub.empty:
            continue
        texto.append(
            f"| {g} | {len(sub)} | {_f(sub['magnitud_quiebre_toa'].median())} | "
            f"{_f(sub['pendiente_despues_toa'].median(), 3)} |"
        )
    texto += [
        "",
        "## 4. Regla «B2 y quiebre CCDC en la ventana»",
        "",
        "Regla fijada antes de ejecutar. Se decide con calibración; la prueba se muestra una sola "
        "vez como control. Conteos de puntos.",
        "",
        "| Fuente | Partición | Regla | VP | FP | FN | Precisión | Sensibilidad (en la muestra) |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for fuente, por_split in reglas.items():
        for split, res in por_split.items():
            for nombre, r in res.items():
                texto.append(
                    f"| {fuente.upper()} | {split} | {nombre} | {r['tp']} | {r['fp']} | {r['fn']} | "
                    f"{_f(r['precision'])} | {_f(r['sensibilidad'])} |"
                )
    texto += [
        "",
        "## 5. Costo",
        "",
        *(
            f"- CCDC {f.upper()} en los 160 puntos: {m['segundos']:.0f} s en una petición interactiva."
            for f, m in ccdc_meta.items()
        ),
        "- Para todo el cantón (≈ 1 664 km² con evidencia, ≈ 17 millones de píxeles de 10 m) "
        "CCDC no cabe en una petición interactiva: habría que exportarlo como tarea por lotes "
        "de Earth Engine. No se midió ese tiempo.",
        "",
        *diagnostico(tabla),
        "## 7. Conclusión",
        "",
        "- **Datos:** con Sentinel-2 SR no es viable para cambios de 2019–2020, porque en "
        "Cotacachi apenas hay observaciones antes de 2019 y CCDC no tiene historia previa que "
        "modelar. Con Sentinel-2 L1C (TOA) sí: la serie empieza en 2016 y casi todos los puntos "
        "tienen más de 6 observaciones previas. Para pares posteriores (2021 en adelante) SR "
        "también tendría historia suficiente.",
        "- **Detección:** CCDC encuentra la caída en la mayoría de los deslizamientos, pero "
        "también en muchos puntos donde B2 ya veía un cambio sin causa visible. Con solo NDVI, "
        "ni la magnitud ni la recuperación posterior separan deslizamientos de las demás causas "
        "en esta muestra.",
        "- **Como filtro de B2:** la regla fijada no se adopta, porque en calibración pierde "
        "aciertos. La mejora que aparece en prueba no puede usarse para decidir; habría que "
        "comprobarla con la muestra de confirmación cuando tenga etiquetas.",
        "- **Lo que sí aporta:** fecha cada cambio dentro del par, lo que permite cruzar cada "
        "candidato con la lluvia de los días previos, y señala deslizamientos que los filtros de "
        "B2 descartan.",
        "- **Siguiente paso razonable:** CCDC con varias bandas (rojo, NIR, SWIR o BSI), que es "
        "como suele usarse, para ver si el suelo desnudo separa mejor las causas; y usar la fecha "
        "del quiebre como atributo de los candidatos.",
        "",
        "Con 14 deslizamientos de referencia, todas las proporciones son descriptivas.",
        "",
    ]
    (CARPETA / "factibilidad_trayectorias.md").write_text("\n".join(texto), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recalcular", action="store_true")
    args = parser.parse_args()

    muestras = samples_from_csv(MUESTRA.read_text(encoding="utf-8-sig"))
    ids = [s.id for s in muestras]
    preds = json.loads(PREDICCIONES.read_text(encoding="utf-8"))
    b2 = {sid: bool(p["b2_mask_b"]) for sid, p in preds.items()}

    aoi = None
    obs: dict[str, pd.DataFrame] = {}
    ccdc: dict[str, dict[str, Any]] = {}
    for fuente in FUENTES:
        ruta_obs = CARPETA / f"observaciones_{fuente}.csv"
        ruta_ccdc = CARPETA / f"ccdc_{fuente}.json"
        if args.recalcular or not (ruta_obs.exists() and ruta_ccdc.exists()):
            if aoi is None:
                from deslizamientos.gee import session
                from deslizamientos.gee.aoi import resolve_aoi

                settings = load_settings()
                session.initialize(settings.gee.project)
                aoi = resolve_aoi(settings.aoi).to_ee()
            print(f"Observaciones {fuente.upper()}…", flush=True)
            descargar_observaciones(fuente, aoi, muestras).to_csv(
                ruta_obs, index=False, float_format="%.4f"
            )
            print(f"CCDC {fuente.upper()}…", flush=True)
            ruta_ccdc.write_text(
                json.dumps(descargar_ccdc(fuente, aoi, muestras)), encoding="utf-8"
            )
        obs[fuente] = pd.read_csv(ruta_obs)
        ccdc[fuente] = json.loads(ruta_ccdc.read_text(encoding="utf-8"))

    dens = {f: densidad(o, ids) for f, o in obs.items()}
    base = pd.DataFrame(
        {
            "id": ids,
            "particion": [s.split for s in muestras],
            "estrato": [int(s.stratum) for s in muestras],
            "etiqueta": [s.label or "" for s in muestras],
            "causa": [s.cause for s in muestras],
            "grupo": [grupo(s) for s in muestras],
            "b2": [b2[s.id] for s in muestras],
        }
    )
    tabla = base
    for fuente in FUENTES:
        r = rasgos_ccdc(ccdc[fuente]["puntos"]).add_suffix(f"_{fuente}")
        r = r.rename(columns={f"id_{fuente}": "id"})
        c = (
            caida_simple(obs[fuente])
            .add_suffix(f"_{fuente}")
            .rename(columns={f"id_{fuente}": "id"})
        )
        d = dens[fuente][["obs_antes_2019", "hueco_max_dias"]].add_suffix(f"_{fuente}")
        tabla = tabla.merge(r, on="id", how="left").merge(c, on="id", how="left")
        tabla = tabla.merge(d, left_on="id", right_index=True, how="left")
        tabla[f"quiebre_en_ventana_{fuente}"] = (
            tabla[f"quiebre_en_ventana_{fuente}"].fillna(False).astype(bool)
        )
    tabla.to_csv(CARPETA / "trayectorias_puntos.csv", index=False, float_format="%.4f")

    decisivos = tabla[tabla["grupo"] != "incierto"]
    reglas = {
        f: {
            split: regla_b2_quiebre(
                muestras,
                b2,
                dict(zip(tabla["id"], tabla[f"quiebre_en_ventana_{f}"], strict=True)),
                split,
            )
            for split in (CALIBRATION, TEST)
        }
        for f in FUENTES
    }
    escribir_informe(dens, decisivos, ccdc, reglas)
    print("Informe escrito en", CARPETA / "factibilidad_trayectorias.md", flush=True)


if __name__ == "__main__":
    main()
