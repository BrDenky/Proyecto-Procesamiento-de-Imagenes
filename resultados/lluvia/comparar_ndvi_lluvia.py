"""Compara cambios de NDVI entre ventanas secas y lluviosas, y explora filtros sobre B2.

Uso: python resultados/lluvia/comparar_ndvi_lluvia.py --proyecto MI_PROYECTO
La opción --solo-sensibilidad ejecuta la parte que usa los datos guardados.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import ee
import numpy as np
import pandas as pd

from deslizamientos import store
from deslizamientos.config import PROJECT_ROOT, Sentinel2Config, load_settings
from deslizamientos.domain.precipitation import RainGrid, rolling_sum
from deslizamientos.domain.validation import (
    CALIBRATION,
    SampleDesign,
    Stratum,
    ValidationSample,
    evaluate,
    samples_from_csv,
)
from deslizamientos.gee import sentinel2, session
from deslizamientos.gee.aoi import resolve_aoi
from deslizamientos.servicios.contexto import get_aoi, register_aoi
from deslizamientos.servicios.lluvia import rain_grid

MUESTRA = PROJECT_ROOT / "data/validacion/muestra_2019_2020.csv"
PREDICCIONES = PROJECT_ROOT / "resultados/experimentos/b2_muestra_2019_2020.json"
ANIOS = (2019, 2020)
DIAS_LLUVIA = 5
SECO_MM = 1.0
LLUVIOSO_MM = 25.0
CAIDAS = (None, 0.20, 0.25, 0.30)
PERCENTILES = (None, 99.1, 99.3)


@store.disk_cached("ndvi_lluvia_observaciones")
def descargar_ndvi(
    aoi_key: str,
    cfg: Sentinel2Config,
    puntos: tuple[tuple[str, float, float], ...],
    desde: str,
    hasta: str,
) -> list[list[str | float]]:
    aoi = get_aoi(aoi_key).to_ee()
    features = ee.FeatureCollection(
        [ee.Feature(ee.Geometry.Point([lon, lat]), {"sid": sid}) for sid, lat, lon in puntos]
    )
    observations = sentinel2.ndvi_observations_at_points(aoi, features, desde, hasta, cfg)
    return (
        observations.reduceColumns(ee.Reducer.toList(3), ["sid", "fecha", "ndvi"])
        .get("list")
        .getInfo()
    )


def comparar_ventanas(
    observaciones: pd.DataFrame, lluvia: RainGrid, muestras: Sequence[ValidationSample]
) -> pd.DataFrame:
    """Forma intervalos de NDVI y compara por punto, año-mes y duración similar."""
    datos = observaciones.copy()
    datos["fecha"] = pd.to_datetime(datos["fecha"], format="%Y-%m-%d")
    # Un punto situado en un solape de escenas tiene una sola observación por fecha.
    datos = datos.groupby(["id", "fecha"], as_index=False)["ndvi"].median()
    por_punto = datos.groupby("id", sort=False)
    datos["dias"] = por_punto["fecha"].diff().dt.days
    datos["delta_ndvi"] = por_punto["ndvi"].diff()
    datos = datos.loc[datos["dias"].between(5, 20)].copy()

    acumulado = rolling_sum(lluvia.values, DIAS_LLUVIA)
    pixeles = {s.id: lluvia.pixel_index(s.lat, s.lon) for s in muestras}
    inicio = pd.Timestamp(lluvia.dates[0])
    # La lluvia termina el día anterior a la segunda imagen, sin sumar el día de captura.
    indices = (datos["fecha"] - inicio).dt.days - 1
    mm = []
    for sid, indice in zip(datos["id"], indices, strict=True):
        pixel = pixeles[sid]
        mm.append(
            acumulado[indice, *pixel]
            if pixel is not None and 0 <= indice < len(acumulado)
            else np.nan
        )
    datos["lluvia_mm"] = mm
    datos["mes"] = datos["fecha"].dt.strftime("%Y-%m")
    datos["duracion"] = pd.cut(datos["dias"], [4, 9, 14, 20], labels=["5–9", "10–14", "15–20"])
    datos["tipo"] = np.select(
        [datos["lluvia_mm"].le(SECO_MM), datos["lluvia_mm"].ge(LLUVIOSO_MM)],
        ["seco", "lluvioso"],
        default="otro",
    )
    pares = (
        datos.groupby(["id", "mes", "duracion", "tipo"], observed=True)["delta_ndvi"]
        .agg(["size", "median"])
        .unstack("tipo")
        .reindex(columns=pd.MultiIndex.from_product([["size", "median"], ["seco", "lluvioso"]]))
        .dropna()
    )
    pares.columns = ["n_secos", "n_lluviosos", "dndvi_seco", "dndvi_lluvioso"]
    pares = pares.astype({"n_secos": int, "n_lluviosos": int}).reset_index()
    pares["dif_lluvioso_menos_seco"] = pares["dndvi_lluvioso"] - pares["dndvi_seco"]
    return pares


def sensibilidad(
    muestras: Sequence[ValidationSample],
    areas: Mapping[Stratum, float],
    predicciones: Mapping[str, Mapping[str, Any]],
) -> pd.DataFrame:
    """Evalúa reglas que solo pueden retirar detecciones del B2 congelado."""
    candidatas = [
        s
        for s in muestras
        if s.split == CALIBRATION and s.truth is not None and predicciones[s.id]["b2_mask_b"]
    ]
    for s in candidatas:
        dndvi = predicciones[s.id]["b2_dNDVI"]
        lluvia = s.attrs.get("rain5_pct_max_pair")
        if dndvi is None or lluvia is None or not all(map(math.isfinite, (dndvi, lluvia))):
            raise ValueError(f"Falta ΔNDVI B2 o lluvia en el candidato de calibración {s.id}.")

    filas = []
    for caida, percentil in itertools.product(CAIDAS, PERCENTILES):
        positivos = {
            s.id
            for s in candidatas
            if (caida is None or predicciones[s.id]["b2_dNDVI"] <= -caida)
            and (percentil is None or s.attrs["rain5_pct_max_pair"] >= percentil)
        }
        ev = evaluate(muestras, lambda s, ids=positivos: s.id in ids, areas, CALIBRATION)
        if not ev.reliable or ev.weighted is None:
            raise ValueError("La calibración necesita etiquetas válidas en todos los estratos.")
        filas.append(
            {
                "caida_minima_extra": caida,
                "percentil_lluvia_minimo": percentil,
                "n": ev.n_labeled,
                "vp": int(ev.counts.tp),
                "fp": int(ev.counts.fp),
                "fn": int(ev.counts.fn),
                "precision_ponderada": ev.weighted.precision,
                "sensibilidad_ponderada": ev.weighted.recall,
                "f1_ponderado": ev.weighted.f1,
            }
        )
    return pd.DataFrame(filas)


def escribir_informe(
    carpeta: Path,
    pares: pd.DataFrame,
    resultados: pd.DataFrame,
    cfg: Sentinel2Config,
    n_observaciones: int,
    n_puntos: int,
) -> None:
    base = resultados.iloc[0]
    conservan = resultados.loc[resultados["vp"].eq(base["vp"])]
    mejor = conservan.sort_values("precision_ponderada", ascending=False, kind="stable").iloc[0]
    tabla = [
        "| Caída mínima adicional | Percentil mínimo de lluvia | VP | FP | FN | Precisión | Sensibilidad | F1 |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for fila in resultados.itertuples(index=False):
        caida = f"{fila.caida_minima_extra:.2f}" if pd.notna(fila.caida_minima_extra) else "—"
        lluvia = (
            f"P{fila.percentil_lluvia_minimo:g}" if pd.notna(fila.percentil_lluvia_minimo) else "—"
        )
        metricas = [fila.precision_ponderada, fila.sensibilidad_ponderada, fila.f1_ponderado]
        metricas_texto = " | ".join(f"{v:.4f}" if pd.notna(v) else "—" for v in metricas)
        tabla.append(
            f"| {caida} | {lluvia} | {fila.vp} | {fila.fp} | {fila.fn} | {metricas_texto} |"
        )

    texto = ["# NDVI en periodos secos y lluviosos", "", "## Comparación temporal", ""]
    if pares.empty:
        texto += [
            "Sin grupos comparables con la cobertura disponible y las reglas de emparejamiento."
        ]
    else:
        por_punto = pares.groupby("id")["dif_lluvioso_menos_seco"].median()
        texto += [
            f"Se compararon **{len(pares)} grupos** en **{len(por_punto)} de {n_puntos} puntos**. "
            f"La mediana por punto de la diferencia (lluvioso menos seco) fue "
            f"**{por_punto.median():+.4f} unidades de NDVI** "
            f"(cuartiles {por_punto.quantile(0.25):+.4f} y {por_punto.quantile(0.75):+.4f})."
        ]
    texto += [
        "",
        f"Se recuperaron {n_observaciones} observaciones Sentinel-2 de 2019–2020 con "
        f"Cloud Score+ ≥ {cfg.cs_threshold:g}, antes de agrupar por fecha. Cada cambio "
        "se calculó entre observaciones despejadas consecutivas con 5–20 días de separación. "
        "La clasificación usa CHIRPS acumulado durante los cinco días completos previos a la "
        "segunda captura. Seco significa ≤ 1 mm y lluvioso, ≥ 25 mm. Son valores exploratorios.",
        "",
        "Se comparan medianas del mismo punto, año-mes de cierre y grupo de duración. Los días "
        "sin datos y los acumulados intermedios quedan fuera. El resultado describe los puntos "
        "con observaciones en ambas condiciones. Comparte píxeles de lluvia entre sitios cercanos "
        "y no estima un efecto causal ni el desempeño de detección de deslizamientos.",
        "",
        "## Sensibilidad sobre B2 en calibración",
        "",
        "Se mantienen el filtro de pendiente y las demás reglas de B2. Se aplican cortes "
        "adicionales al ΔNDVI de B2 y al percentil del máximo acumulado CHIRPS de cinco días "
        "en el par anual. La primera fila es B2 sin cortes adicionales. Esta medida anual "
        "de lluvia es distinta de la ventana ligada a cada captura de la sección anterior. "
        "Los cortes P99.1 y P99.3 exploran el intervalo de percentiles observado en los "
        "candidatos de calibración.",
        "",
        *tabla,
        "",
        f"Entre las reglas que conservaron los **{int(base['vp'])} aciertos** de B2, la mayor "
        f"precisión ponderada fue **{mejor['precision_ponderada']:.4f}**, con "
        f"**{int(mejor['fp'])} falsas alarmas** frente a {int(base['fp'])} en B2. "
        "Los resultados son exploratorios y se calcularon únicamente con etiquetas de calibración.",
        "",
        "VP, FP y FN son conteos de puntos. Las métricas están ponderadas por el área de los "
        "estratos de la muestra. El estrato sin detección abarca casi todo el cantón, por lo que "
        "las omisiones en ese estrato tienen mucho peso en la sensibilidad estimada.",
        "",
        "La tabla `sensibilidad_ndvi_lluvia.csv` conserva las métricas completas. Cada fila de "
        "`comparacion_ndvi_lluvia.csv` corresponde a un grupo con datos en ambas condiciones.",
        "",
    ]
    (carpeta / "comparacion_ndvi_lluvia.md").write_text("\n".join(texto), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--proyecto", help="Proyecto de Earth Engine. Por defecto se usa la configuración."
    )
    parser.add_argument("--carpeta", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument(
        "--solo-sensibilidad", action="store_true", help="Ejecutar solo la rejilla local."
    )
    args = parser.parse_args()
    args.carpeta.mkdir(parents=True, exist_ok=True)
    muestras = samples_from_csv(MUESTRA.read_text(encoding="utf-8-sig"))
    diseno = SampleDesign.from_json(MUESTRA.with_suffix(".json").read_text(encoding="utf-8"))
    predicciones = json.loads(PREDICCIONES.read_text(encoding="utf-8"))
    resultados = sensibilidad(muestras, diseno.stratum_area_km2, predicciones)
    resultados.to_csv(
        args.carpeta / "sensibilidad_ndvi_lluvia.csv", index=False, float_format="%.8f"
    )
    print(f"Sensibilidad calculada para {len(resultados)} reglas.", flush=True)
    if args.solo_sensibilidad:
        return

    settings = load_settings()
    project = args.proyecto or settings.gee.project
    session.initialize(project)
    aoi_key = register_aoi(resolve_aoi(settings.aoi))
    cfg = replace(
        settings.sentinel2,
        cloud_mask="cloudscore_plus",
        cs_threshold=settings.variante_b2.cs_threshold,
    )
    points = tuple((s.id, s.lat, s.lon) for s in muestras)
    fechas = [f"{y}-{m:02d}-01" for y in ANIOS for m in (1, 4, 7, 10)]
    fechas.append(f"{ANIOS[-1] + 1}-01-01")
    tramos = list(itertools.pairwise(fechas))
    with ThreadPoolExecutor(max_workers=3) as pool:
        lotes = list(pool.map(lambda tramo: descargar_ndvi(aoi_key, cfg, points, *tramo), tramos))
    observaciones = pd.DataFrame(
        itertools.chain.from_iterable(lotes), columns=["id", "fecha", "ndvi"]
    )
    print(f"Observaciones Sentinel-2 recuperadas: {len(observaciones)}.", flush=True)
    lluvia = rain_grid(settings.precipitacion, aoi_key, "chirps", ANIOS[0], ANIOS[-1])
    pares = comparar_ventanas(observaciones, lluvia, muestras)
    pares.to_csv(args.carpeta / "comparacion_ndvi_lluvia.csv", index=False, float_format="%.8f")
    escribir_informe(args.carpeta, pares, resultados, cfg, len(observaciones), len(muestras))
    print(f"Grupos comparados: {len(pares)} en {pares['id'].nunique()} puntos.", flush=True)


if __name__ == "__main__":
    main()
