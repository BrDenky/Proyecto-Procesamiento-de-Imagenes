"""Compara umbrales de pendiente de B2 en calibración (paso 4 de ``plan_pendiente.md``).

Uso: python resultados/experimentos/pendiente_reglas.py [--recalcular]

Protocolo, fijado antes de ejecutar:

- **Alternativas:** el umbral mínimo de ``slope_p90_30m`` de B2 toma los valores de
  ``UMBRALES``; 17° es el vigente. El resto de B2 queda igual: umbral adaptativo de ΔNDVI,
  NDVI previo > 0,55 y demás filtros. B2 no usa lluvia, así que la lluvia también queda fija.
- **Cálculo:** cada alternativa se recalcula completa en Earth Engine (incluida la unidad
  mínima de mapeo) y se muestrea en los 160 puntos. Las máscaras se guardan en
  ``pendiente_reglas_muestra.json``; ``--recalcular`` las renueva.
- **Comparación:** solo con la partición de calibración. Para cada alternativa se registran los
  aciertos perdidos y ganados y las falsas alarmas evitadas y añadidas frente al vigente.
- **Elección (``elegir``):** entre las alternativas que no pierden aciertos de calibración, la
  de mayor precisión ponderada por área; los empates se resuelven a favor del vigente y luego
  del umbral más cercano a él.
- **Evaluación independiente:** la alternativa elegida y el vigente se evalúan una sola vez en
  la partición de prueba, que no interviene en la elección.

Escribe ``pendiente_reglas.csv``, ``pendiente_reglas_por_rango.csv`` y ``pendiente_reglas.md``
en esta carpeta, y añade las filas ``E16-pendiente-*`` y ``FINAL-E16-pendiente-prueba`` a ``registro.csv``.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd

from deslizamientos import __version__
from deslizamientos.config import PROJECT_ROOT, load_settings
from deslizamientos.domain.experiments import (
    current_git_commit,
    evaluate_experiment,
    upsert_registry_rows,
)
from deslizamientos.domain.quality import Quality, YearPair
from deslizamientos.domain.slope_ranges import PointOutcome, range_table, slope_range
from deslizamientos.domain.validation import (
    CALIBRATION,
    TEST,
    SampleDesign,
    Stratum,
    ValidationSample,
    evaluate,
    samples_from_csv,
)

CARPETA = Path(__file__).resolve().parent
MUESTRA = PROJECT_ROOT / "data/validacion/muestra_2019_2020.csv"
PREDICCIONES = CARPETA / "b2_muestra_2019_2020.json"
MASCARAS = CARPETA / "pendiente_reglas_muestra.json"
REGISTRO = CARPETA / "registro.csv"
UMBRALES = (15.0, 17.0, 20.0, 25.0, 30.0)
VIGENTE = 17.0


def _banda(umbral: float) -> str:
    return f"b2_p90_{umbral:g}"


def descargar_mascaras(muestras: Sequence[ValidationSample], destino: Path) -> dict[str, Any]:
    """Recalcula B2 con cada umbral y muestrea la máscara final en los puntos."""
    import ee

    from deslizamientos.gee import session
    from deslizamientos.gee import terrain as terrain_mod
    from deslizamientos.gee.analysis import Analysis
    from deslizamientos.gee.aoi import resolve_aoi

    settings = load_settings()
    if (
        settings.variante_b2.slope_min_deg != VIGENTE
        or settings.variante_b2.slope_mode != "p90_30m"
    ):
        raise SystemExit("config.toml no tiene el B2 congelado (p90_30m > 17°).")
    session.initialize(settings.gee.project)
    aoi = resolve_aoi(settings.aoi)
    pair = YearPair(2019, 2020, Quality.RELIABLE, persistence_year=2021)
    fc = ee.FeatureCollection(
        [ee.Feature(ee.Geometry.Point([s.lon, s.lat]), {"sid": s.id}) for s in muestras]
    )
    por_id: dict[str, dict[str, int]] = {s.id: {} for s in muestras}
    for umbral in UMBRALES:
        print(f"B2 con slope_p90_30m > {umbral:g}° en Earth Engine…", flush=True)
        cfg = replace(
            settings,
            deteccion=replace(settings.deteccion, variant_mode="B2"),
            variante_b2=replace(settings.variante_b2, slope_min_deg=umbral),
        )
        change = Analysis(cfg, aoi).pair_change_b2(pair)
        feats = (
            change.mask_b.unmask(0)
            .rename("m")
            .reduceRegions(
                collection=fc,
                reducer=ee.Reducer.first().setOutputs(["m"]),
                scale=10,
                crs=terrain_mod.WORKING_CRS,
                tileScale=4,
            )
            .getInfo()["features"]
        )
        for f in feats:
            por_id[str(f["properties"]["sid"])][_banda(umbral)] = int(f["properties"]["m"] or 0)
    salida = {
        "par": "2019→2020",
        "umbrales": list(UMBRALES),
        "vigente": VIGENTE,
        "version": __version__,
        "commit": current_git_commit(),
        "puntos": por_id,
    }
    destino.write_text(json.dumps(salida, indent=2, ensure_ascii=False), encoding="utf-8")
    return salida


def comprobar_vigente(
    mascaras: Mapping[str, Mapping[str, int]], guardadas: Mapping[str, Mapping[str, Any]]
) -> None:
    """El umbral vigente debe reproducir las predicciones B2 congeladas en cada punto."""
    distintos = [
        sid
        for sid, m in mascaras.items()
        if int(m[_banda(VIGENTE)]) != int(bool(guardadas[sid]["b2_mask_b"]))
    ]
    if distintos:
        raise SystemExit(
            f"El recálculo de B2 vigente no reproduce {len(distintos)} puntos: {distintos[:5]}"
        )


def _conteos(muestras: Sequence[ValidationSample], pred: Mapping[str, bool], split: str) -> dict:
    vp = fp = fn = vn = 0
    for s in muestras:
        if s.split != split or s.truth is None:
            continue
        p = pred[s.id]
        vp += p and s.truth
        fp += p and not s.truth
        fn += (not p) and s.truth
        vn += (not p) and (not s.truth)
    return {"vp": vp, "fp": fp, "fn": fn, "vn": vn}


def comparar(
    muestras: Sequence[ValidationSample],
    preds: Mapping[float, Mapping[str, bool]],
    areas: Mapping[Stratum, float],
    split: str,
    umbrales: Sequence[float],
) -> pd.DataFrame:
    """Métricas de cada umbral y cambios frente al vigente en una partición."""
    base = preds[VIGENTE]
    pool = [s for s in muestras if s.split == split and s.truth is not None]
    filas = []
    for umbral in umbrales:
        pred = preds[umbral]
        ev = evaluate(muestras, lambda s, p=pred: p[s.id], areas, split)
        w = ev.weighted
        if w is None or not ev.reliable:
            raise SystemExit(f"Faltan etiquetas en algún estrato de {split}.")
        perdidos = sum(1 for s in pool if s.truth and base[s.id] and not pred[s.id])
        ganados = sum(1 for s in pool if s.truth and pred[s.id] and not base[s.id])
        evitadas = sum(1 for s in pool if not s.truth and base[s.id] and not pred[s.id])
        anadidas = sum(1 for s in pool if not s.truth and pred[s.id] and not base[s.id])
        filas.append(
            {
                "umbral_p90": umbral,
                "vigente": umbral == VIGENTE,
                "particion": split,
                "n": ev.n_labeled,
                **_conteos(muestras, pred, split),
                "precision_ponderada": w.precision,
                "sensibilidad_ponderada": w.recall,
                "f1_ponderado": w.f1,
                "aciertos_perdidos": perdidos,
                "aciertos_ganados": ganados,
                "falsas_alarmas_evitadas": evitadas,
                "falsas_alarmas_anadidas": anadidas,
                "aciertos_perdidos_por_falsa_alarma_evitada": (
                    perdidos / evitadas if evitadas else None
                ),
            }
        )
    return pd.DataFrame(filas)


def elegir(calibracion: pd.DataFrame) -> float:
    """Regla fijada antes de ejecutar (ver docstring del módulo)."""
    candidatas = calibracion[calibracion["aciertos_perdidos"] == 0].copy()
    candidatas["_prec"] = candidatas["precision_ponderada"].fillna(-1).round(10)
    candidatas["_dist"] = (candidatas["umbral_p90"] - VIGENTE).abs()
    candidatas = candidatas.sort_values(
        ["_prec", "vigente", "_dist"], ascending=[False, False, True], kind="stable"
    )
    return float(candidatas.iloc[0]["umbral_p90"])


def por_rango(
    muestras: Sequence[ValidationSample],
    preds: Mapping[float, Mapping[str, bool]],
    filas_eval: Sequence[tuple[float, str]],
) -> pd.DataFrame:
    filas = []
    for umbral, split in filas_eval:
        sub = [s for s in muestras if s.split == split]
        tabla = range_table(
            PointOutcome(slope_range(s.attrs.get("slope")), s.label, preds[umbral][s.id])
            for s in sub
        )
        filas += [
            {"umbral_p90": umbral, "particion": split, "orden": i, **f} for i, f in enumerate(tabla)
        ]
    return pd.DataFrame(filas)


def _f(v: Any, d: int = 4) -> str:
    return "—" if v is None or pd.isna(v) else f"{v:.{d}f}"


def tabla_md(df: pd.DataFrame) -> list[str]:
    lineas = [
        "| Umbral p90 | VP | FP | FN | VN | Precisión pond. | Sensibilidad pond. | F1 pond. | Aciertos perdidos | Aciertos ganados | FA evitadas | FA añadidas | Perdidos por FA evitada |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for f in df.itertuples(index=False):
        marca = " (vigente)" if f.vigente else ""
        lineas.append(
            f"| > {f.umbral_p90:g}°{marca} | {f.vp} | {f.fp} | {f.fn} | {f.vn} | "
            f"{_f(f.precision_ponderada)} | {_f(f.sensibilidad_ponderada)} | "
            f"{_f(f.f1_ponderado)} | {f.aciertos_perdidos} | {f.aciertos_ganados} | "
            f"{f.falsas_alarmas_evitadas} | {f.falsas_alarmas_anadidas} | "
            f"{_f(f.aciertos_perdidos_por_falsa_alarma_evitada, 2)} |"
        )
    return lineas


def rango_md(df: pd.DataFrame, umbral: float, split: str) -> list[str]:
    sub = df[(df["umbral_p90"] == umbral) & (df["particion"] == split)].sort_values("orden")
    lineas = ["| Rango (`slope`) | Evaluados | VP | FP | FN |", "|---|---:|---:|---:|---:|"]
    lineas += [
        f"| {f.rango} | {f.n_evaluados} | {f.vp} | {f.fp} | {f.fn} |"
        for f in sub.itertuples()
        if f.n_puntos
    ]
    return lineas


def escribir_informe(
    carpeta: Path,
    calibracion: pd.DataFrame,
    prueba: pd.DataFrame,
    rangos: pd.DataFrame,
    elegido: float,
    meta: Mapping[str, Any],
) -> None:
    fila_cal = calibracion[calibracion["umbral_p90"] == elegido].iloc[0]
    if elegido == VIGENTE:
        decision = (
            "Ninguna alternativa mejora la precisión ponderada del vigente sin perder aciertos "
            f"de calibración, así que se **mantiene el umbral de {VIGENTE:g}°**."
        )
    else:
        decision = (
            f"La regla elige **slope_p90_30m > {elegido:g}°**: en calibración evita "
            f"{int(fila_cal['falsas_alarmas_evitadas'])} falsa(s) alarma(s), añade "
            f"{int(fila_cal['falsas_alarmas_anadidas'])} y no pierde aciertos."
        )
    texto = [
        "# Umbral de pendiente de B2: comparación en calibración",
        "",
        f"- **Par:** 2019→2020 · **versión:** deslizamientos {meta['version']}, commit "
        f"`{meta['commit']}` · máscaras en `{MASCARAS.name}`.",
        "- **Alternativas (fijadas antes de ejecutar):** umbral mínimo de `slope_p90_30m` en "
        + ", ".join(f"{u:g}°" for u in UMBRALES)
        + f". {VIGENTE:g}° es el vigente.",
        "- **Qué queda fijo:** todo lo demás de B2 (umbral adaptativo de ΔNDVI, NDVI previo "
        "> 0,55, agua, cultivos, quemas, unidad mínima de mapeo). B2 no usa lluvia.",
        "- **Cálculo:** cada alternativa se recalculó completa en Earth Engine y se muestreó en "
        f"los puntos. El umbral vigente reproduce las {len(meta['puntos'])} predicciones B2 "
        "congeladas sin diferencias.",
        "- **Regla de elección:** entre las alternativas sin aciertos perdidos en calibración, la "
        "de mayor precisión ponderada; los empates favorecen al vigente.",
        "",
        "VP, FP, FN y VN son conteos de puntos. Las métricas están ponderadas por el área de los "
        "estratos del diseño. «Perdidos por FA evitada» divide los aciertos perdidos entre las "
        "falsas alarmas evitadas; un guion indica que no se evitó ninguna.",
        "",
        "## Calibración",
        "",
        *tabla_md(calibracion),
        "",
        "## Decisión",
        "",
        decision,
        "",
        "## Evaluación independiente (prueba)",
        "",
        "Solo se evalúan el vigente y la alternativa elegida; la partición de prueba no "
        "intervino en la elección.",
        "",
        *tabla_md(prueba),
        "",
        "## Cambios por rango de pendiente (calibración)",
        "",
    ]
    for umbral in UMBRALES:
        texto += [f"`slope_p90_30m` > {umbral:g}°:", "", *rango_md(rangos, umbral, CALIBRATION), ""]
    texto += [
        "## Alcance",
        "",
        "- Hay 9 deslizamientos de referencia en calibración y 5 en prueba. Un acierto perdido "
        "o ganado cambia mucho las métricas; la comparación sirve para descartar cambios "
        "claramente perjudiciales, no para afinar el umbral grado a grado.",
        "- La muestra de confirmación v2 aún no tiene etiquetas. Cuando las tenga, debe repetirse "
        "la evaluación del umbral elegido con ella.",
        "- La búsqueda conjunta de pendiente, NDVI y lluvia queda para un protocolo separado.",
        "",
        "## Archivos",
        "",
        "- `pendiente_reglas.csv`: métricas y cambios frente al vigente por umbral y partición.",
        "- `pendiente_reglas_por_rango.csv`: conteos por rango de pendiente de cada umbral.",
        f"- `{MASCARAS.name}`: máscara B2 de cada umbral en cada punto (caché de Earth Engine).",
        "- Filas `E16-pendiente-*` (calibración) y `FINAL-E16-pendiente-prueba` de `registro.csv`.",
        "",
    ]
    (carpeta / "pendiente_reglas.md").write_text("\n".join(texto), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--recalcular", action="store_true", help="Volver a consultar Earth Engine."
    )
    parser.add_argument("--carpeta", type=Path, default=CARPETA)
    args = parser.parse_args()

    muestras = samples_from_csv(MUESTRA.read_text(encoding="utf-8-sig"))
    design = SampleDesign.from_json(MUESTRA.with_suffix(".json").read_text(encoding="utf-8"))
    guardadas = json.loads(PREDICCIONES.read_text(encoding="utf-8"))
    if args.recalcular or not MASCARAS.exists():
        meta = descargar_mascaras(muestras, MASCARAS)
    else:
        meta = json.loads(MASCARAS.read_text(encoding="utf-8"))
    if [float(u) for u in meta["umbrales"]] != list(UMBRALES):
        raise SystemExit("La caché tiene otros umbrales; ejecute con --recalcular.")
    mascaras = meta["puntos"]
    if set(mascaras) != {s.id for s in muestras}:
        raise SystemExit("La caché de máscaras no cubre exactamente los puntos de la muestra.")
    comprobar_vigente(mascaras, guardadas)
    preds = {u: {sid: bool(m[_banda(u)]) for sid, m in mascaras.items()} for u in UMBRALES}
    areas = design.stratum_area_km2

    calibracion = comparar(muestras, preds, areas, CALIBRATION, UMBRALES)
    elegido = elegir(calibracion)
    evaluados = sorted({VIGENTE, elegido})
    prueba = comparar(muestras, preds, areas, TEST, evaluados)
    calibracion["elegido"] = calibracion["umbral_p90"] == elegido
    prueba["elegido"] = prueba["umbral_p90"] == elegido
    resultados = pd.concat([calibracion, prueba], ignore_index=True)
    rangos = por_rango(
        muestras,
        preds,
        [(u, CALIBRATION) for u in UMBRALES] + [(u, TEST) for u in evaluados],
    )

    resultados.to_csv(args.carpeta / "pendiente_reglas.csv", index=False, float_format="%.6f")
    rangos.to_csv(args.carpeta / "pendiente_reglas_por_rango.csv", index=False, float_format="%.6f")
    escribir_informe(args.carpeta, calibracion, prueba, rangos, elegido, meta)

    filas_registro = []
    for umbral in UMBRALES:
        filas_registro.append(
            evaluate_experiment(
                exp_id=f"E16-pendiente-p90-{umbral:g}",
                hypothesis="Otro umbral de pendiente p90 reduce falsas alarmas de B2 sin perder aciertos",
                change_desc=f"B2 congelado con slope_p90_30m > {umbral:g}° (resto fijo)",
                samples=muestras,
                predictor=lambda s, p=preds[umbral]: p[s.id],
                stratum_area_km2=areas,
                split=CALIBRATION,
                decision="elegida_calibracion" if umbral == elegido else "explorado",
                note=f"pendiente_reglas.py; máscaras en {MASCARAS.name}",
            )
        )
    filas_registro.append(
        evaluate_experiment(
            exp_id="FINAL-E16-pendiente-prueba",
            hypothesis="El umbral de pendiente elegido en calibración se sostiene en prueba",
            change_desc=f"B2 congelado con slope_p90_30m > {elegido:g}° (elegido en calibración)",
            samples=muestras,
            predictor=lambda s, p=preds[elegido]: p[s.id],
            stratum_area_km2=areas,
            split=TEST,
            decision="evaluacion_independiente",
            note="Evaluación única en prueba; la prueba no intervino en la elección",
        )
    )
    upsert_registry_rows(REGISTRO, filas_registro)
    print(f"Umbral elegido en calibración: {elegido:g}°.", flush=True)


if __name__ == "__main__":
    main()
