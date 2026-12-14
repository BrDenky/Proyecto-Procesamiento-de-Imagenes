"""Evalúa el detector B2 congelado por rangos de pendiente (pasos 1–3 de ``plan_pendiente.md``).

Uso: python resultados/experimentos/pendiente_por_rango.py [--recalcular-areas]

Une por ID la muestra 2019→2020, sus etiquetas y las máscaras B2/A2 guardadas en
``b2_muestra_2019_2020.json``. Las áreas de cada cruce ``estrato × rango de pendiente`` se
calculan una vez en Earth Engine y se guardan en ``pendiente_areas_cruce.json``; las siguientes
ejecuciones las leen de ese archivo. Escribe en esta carpeta:

- ``pendiente_por_rango.csv``: conteos y métricas por punto, por variante, partición, campo y rango.
- ``pendiente_por_rango_area.csv``: métricas ponderadas por el área de cada cruce.
- ``pendiente_cruces_area.csv``: área, puntos evaluados y estimabilidad de cada cruce.
- ``pendiente_por_rango_puntos.csv``: la asignación de cada punto, para auditar la tabla.
- ``pendiente_por_rango.md``: informe con las tablas y la reconciliación con la evaluación original.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from deslizamientos import __version__
from deslizamientos.config import PROJECT_ROOT, load_settings
from deslizamientos.domain.quality import Quality, YearPair
from deslizamientos.domain.slope_ranges import (
    RANGE_CODES,
    RANGE_ORDER,
    REQUESTED_RANGES,
    PointOutcome,
    StratifiedPoint,
    area_weighted_table,
    range_table,
    slope_range,
    totals,
)
from deslizamientos.domain.validation import (
    CALIBRATION,
    LANDSLIDE,
    NOT_LANDSLIDE,
    TEST,
    UNCERTAIN,
    SampleDesign,
    Stratum,
    ValidationSample,
    samples_from_csv,
)

PAR = "2019→2020"
MUESTRA = PROJECT_ROOT / "data/validacion/muestra_2019_2020.csv"
CONFIRMACION = PROJECT_ROOT / "data/validacion/muestra_confirmacion_v2_2019_2020.csv"
PREDICCIONES = PROJECT_ROOT / "resultados/experimentos/b2_muestra_2019_2020.json"
AREAS = PROJECT_ROOT / "resultados/experimentos/pendiente_areas_cruce.json"
# Variante -> banda guardada. A2 es la máscara amplia (variante A) de la configuración B2; B2 ⊆ A2.
VARIANTES = {"B2": "b2_mask_b", "A2": "b2_mask_a"}
CAMPOS = {
    "slope": "pendiente en el punto (Copernicus DEM 30 m)",
    "slope_p90_30m": "percentil 90 de la pendiente en 30 m (variable del filtro de B2)",
}
PARTICIONES = (CALIBRATION, TEST, "todas")
# Evaluación original (registro.csv: E13-B2-congelado, FINAL-B2-prueba y FINAL-B2-todas).
ORIGINAL_B2 = {
    CALIBRATION: {"vp": 7, "fp": 6, "fn": 2, "vn": 65},
    TEST: {"vp": 4, "fp": 8, "fn": 1, "vn": 43},
    "todas": {"vp": 11, "fp": 14, "fn": 3, "vn": 108},
}


def cargar_predicciones(
    muestras: Sequence[ValidationSample], predicciones: Mapping[str, Mapping[str, Any]]
) -> dict[str, dict[str, bool | None]]:
    """Predicción por ID y variante; ``None`` si el ID o la banda faltan en el JSON."""
    ids = [s.id for s in muestras]
    if len(ids) != len(set(ids)):
        raise ValueError("La muestra tiene IDs repetidos.")
    sobrantes = sorted(set(predicciones) - set(ids))
    if sobrantes:
        raise ValueError(f"Hay predicciones sin punto en la muestra: {sobrantes[:5]}")
    out: dict[str, dict[str, bool | None]] = {}
    for sid in ids:
        props = predicciones.get(sid, {})
        out[sid] = {
            variante: None if props.get(banda) is None else bool(props[banda])
            for variante, banda in VARIANTES.items()
        }
    return out


def tabla_puntos(
    muestras: Sequence[ValidationSample], preds: Mapping[str, Mapping[str, bool | None]]
) -> pd.DataFrame:
    filas = []
    for s in muestras:
        fila: dict[str, Any] = {
            "id": s.id,
            "particion": s.split,
            "estrato": int(s.stratum),
            "etiqueta": s.label or "",
            "causa": s.cause,
        }
        for campo in CAMPOS:
            fila[campo] = s.attrs.get(campo)
            fila[f"rango_{campo}"] = slope_range(s.attrs.get(campo))
        for variante in VARIANTES:
            pred = preds[s.id][variante]
            fila[f"pred_{variante}"] = "" if pred is None else int(pred)
        filas.append(fila)
    return pd.DataFrame(filas)


def tabla_rangos(puntos: pd.DataFrame) -> pd.DataFrame:
    filas = []
    for variante in VARIANTES:
        for campo in CAMPOS:
            for particion in PARTICIONES:
                sub = puntos if particion == "todas" else puntos[puntos["particion"] == particion]
                resultados = range_table(
                    PointOutcome(
                        range_name=rango,
                        label=etiqueta or None,
                        predicted=None if pred == "" else bool(pred),
                    )
                    for rango, etiqueta, pred in zip(
                        sub[f"rango_{campo}"], sub["etiqueta"], sub[f"pred_{variante}"], strict=True
                    )
                )
                for orden, fila in enumerate(resultados):
                    filas.append(
                        {
                            "par": PAR,
                            "variante": variante,
                            "particion": particion,
                            "campo_pendiente": campo,
                            "orden": orden,
                            **fila,
                        }
                    )
    return pd.DataFrame(filas)


def descargar_areas(design: SampleDesign, destino: Path) -> dict[str, Any]:
    """Calcula en Earth Engine el área con evidencia de cada cruce y la guarda en ``destino``.

    Los estratos son los del diseño de la muestra (variante B v1, ``deteccion.stats_scale``).
    El cruce se reduce en UTM 17N para que ``slope_p90_30m`` se evalúe como en B2; el área del
    diseño se calculó sin CRS explícita, así que los cruces de cada estrato se reescalan para
    sumar exactamente ``stratum_area_km2``. ``area_km2_utm`` conserva el valor sin reescalar.
    """
    from deslizamientos.gee import session
    from deslizamientos.gee import terrain as terrain_mod
    from deslizamientos.gee import validation as gee_validation
    from deslizamientos.gee.analysis import Analysis
    from deslizamientos.gee.aoi import resolve_aoi

    settings = load_settings()
    if settings.deteccion.variant_mode != "B":
        raise SystemExit(
            "Los estratos de la muestra son de la variante B (v1); revise config.toml."
        )
    session.initialize(settings.gee.project)
    analysis = Analysis(settings, resolve_aoi(settings.aoi))
    pair = YearPair(2019, 2020, Quality.RELIABLE, persistence_year=2021)
    change = analysis.pair_change(pair)
    capas = {
        "slope": analysis.terrain.slope,
        "slope_p90_30m": terrain_mod.slope_p90(analysis.terrain.slope, 30),
    }
    escala = settings.deteccion.stats_scale
    salida: dict[str, Any] = {
        "par": PAR,
        "escala_m": escala,
        "estratos": "variante B v1 (0 = ninguna, 1 = solo A, 2 = A y B)",
        "dem": "COPERNICUS/DEM/GLO30",
        "version": __version__,
        "commit": _commit(),
        "campos": {},
    }
    for campo, capa in capas.items():
        print(f"Áreas por cruce estrato × rango de {campo} en Earth Engine…", flush=True)
        areas = gee_validation.stratum_slope_areas(change, capa, analysis.aoi, escala)
        suma_utm = {h: sum(a for (k, _), a in areas.items() if k == int(h)) for h in Stratum}
        factor = {
            int(h): (design.stratum_area_km2.get(h, 0.0) / suma_utm[h]) if suma_utm[h] else 0.0
            for h in Stratum
        }
        salida["campos"][campo] = [
            {
                "estrato": h,
                "codigo": c,
                "rango": RANGE_CODES[c],
                "area_km2_utm": a,
                "area_km2": a * factor[h],
            }
            for (h, c), a in sorted(areas.items())
        ]
        salida.setdefault("factor_reescalado", {})[campo] = {
            Stratum(h).name: f for h, f in factor.items()
        }
    destino.write_text(json.dumps(salida, indent=2, ensure_ascii=False), encoding="utf-8")
    comprobar_areas(salida, design)
    return salida


def comprobar_areas(areas: Mapping[str, Any], design: SampleDesign) -> None:
    """La suma de los cruces de cada estrato debe reproducir el área del diseño."""
    for campo, filas in areas["campos"].items():
        for h in Stratum:
            suma = sum(f["area_km2"] for f in filas if f["estrato"] == int(h))
            esperado = float(design.stratum_area_km2.get(h, 0.0))
            if abs(suma - esperado) > max(1e-6, 1e-6 * esperado):
                raise SystemExit(
                    f"Áreas de {campo}: estrato {h.name} suma {suma:.6f} km², "
                    f"el diseño tiene {esperado:.6f} km²."
                )


def areas_por_cruce(areas: Mapping[str, Any], campo: str) -> dict[tuple[int, str], float]:
    return {(f["estrato"], f["rango"]): float(f["area_km2"]) for f in areas["campos"][campo]}


def tabla_area(puntos: pd.DataFrame, areas: Mapping[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame]:
    filas, cruces = [], []
    for variante in VARIANTES:
        for campo in CAMPOS:
            area_cruce = areas_por_cruce(areas, campo)
            for particion in PARTICIONES:
                sub = puntos if particion == "todas" else puntos[puntos["particion"] == particion]
                por_rango, por_cruce = area_weighted_table(
                    (
                        StratifiedPoint(
                            stratum=int(estrato),
                            range_name=rango,
                            label=etiqueta or None,
                            predicted=None if pred == "" else bool(pred),
                        )
                        for estrato, rango, etiqueta, pred in zip(
                            sub["estrato"],
                            sub[f"rango_{campo}"],
                            sub["etiqueta"],
                            sub[f"pred_{variante}"],
                            strict=True,
                        )
                    ),
                    area_cruce,
                )
                clave = {
                    "par": PAR,
                    "variante": variante,
                    "particion": particion,
                    "campo_pendiente": campo,
                }
                filas += [{**clave, "orden": i, **f} for i, f in enumerate(por_rango)]
                if variante == "B2":
                    cruces += [{**clave, **c} for c in por_cruce]
    cruces_df = pd.DataFrame(cruces).drop(columns="variante")
    return pd.DataFrame(filas), cruces_df


def reconciliar(tabla: pd.DataFrame, n_muestra: int) -> list[str]:
    """Comprueba que cada punto cae en un solo rango y que los totales cuadran con B2."""
    errores = []
    for (variante, campo, particion), grupo in tabla.groupby(
        ["variante", "campo_pendiente", "particion"]
    ):
        suma = totals(grupo.to_dict("records"))
        if particion == "todas" and suma["n_puntos"] != n_muestra:
            errores.append(f"{variante}/{campo}: {suma['n_puntos']} puntos de {n_muestra}.")
        if variante == "B2":
            esperado = ORIGINAL_B2[particion]
            obtenido = {k: suma[k] for k in esperado}
            if obtenido != esperado:
                errores.append(f"B2/{campo}/{particion}: {obtenido} ≠ original {esperado}.")
    return errores


def _fmt(valor: Any) -> str:
    return "—" if valor is None or pd.isna(valor) else f"{valor:.2f}"


def tabla_md(tabla: pd.DataFrame, variante: str, campo: str, particion: str) -> list[str]:
    sub = tabla[
        (tabla["variante"] == variante)
        & (tabla["campo_pendiente"] == campo)
        & (tabla["particion"] == particion)
    ].sort_values("orden")
    lineas = [
        "| Rango | Puntos | Inciertos | Evaluados | Deslizamientos ref. | VP | FP | FN | VN | Precisión (VP+FP) | Sensibilidad (VP+FN) | F1 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for f in sub.itertuples(index=False):
        if f.n_puntos == 0:
            continue
        lineas.append(
            f"| {f.rango} | {f.n_puntos} | {f.n_inciertos} | {f.n_evaluados} | "
            f"{f.positivos_ref} | {f.vp} | {f.fp} | {f.fn} | {f.vn} | "
            f"{_fmt(f.precision)} ({f.vp + f.fp}) | {_fmt(f.sensibilidad)} ({f.vp + f.fn}) | "
            f"{_fmt(f.f1)} |"
        )
    s = totals(sub.to_dict("records"))
    lineas.append(
        f"| **Total** | {s['n_puntos']} | {s['n_inciertos']} | {s['n_evaluados']} | "
        f"{s['positivos_ref']} | {s['vp']} | {s['fp']} | {s['fn']} | {s['vn']} | | | |"
    )
    return lineas


def resumen_concentracion(tabla: pd.DataFrame, campo: str) -> list[str]:
    sub = tabla[
        (tabla["variante"] == "B2")
        & (tabla["campo_pendiente"] == campo)
        & (tabla["particion"] == "todas")
    ].sort_values("orden")
    lineas = []
    for columna, nombre in (("vp", "aciertos"), ("fp", "falsas alarmas"), ("fn", "omisiones")):
        total = int(sub[columna].sum())
        partes = [
            f"{r.rango}: {getattr(r, columna)}" for r in sub.itertuples() if getattr(r, columna)
        ]
        lineas.append(
            f"- **{nombre.capitalize()} ({total}):** " + ("; ".join(partes) or "ninguno") + "."
        )
    return lineas


def resumen_no_estimables(cruces: pd.DataFrame) -> list[str]:
    lineas = []
    for campo in CAMPOS:
        sub = cruces[
            (cruces["campo_pendiente"] == campo)
            & (cruces["particion"] == "todas")
            & ~cruces["estimable"]
        ]
        if sub.empty:
            lineas.append(f"- `{campo}`: todos los cruces con área tienen puntos evaluados.")
            continue
        partes = [
            f"{NOMBRES_ESTRATO[int(f.estrato)]} × {f.rango} ({f.area_km2:.3f} km²)"
            for f in sub.itertuples()
        ]
        lineas.append(f"- Cruces no estimables con `{campo}`: " + "; ".join(partes) + ".")
    return lineas


def cobertura_confirmacion(ruta: Path) -> tuple[pd.DataFrame, int]:
    muestras = samples_from_csv(ruta.read_text(encoding="utf-8-sig"))
    filas = [
        {
            "rango": slope_range(s.attrs.get("slope")),
            "decisivo": s.label in (LANDSLIDE, NOT_LANDSLIDE),
            "incierto": s.label == UNCERTAIN,
        }
        for s in muestras
    ]
    df = pd.DataFrame(filas)
    resumen = df.groupby("rango", sort=False).agg(
        puntos=("rango", "size"), etiquetados=("decisivo", "sum"), inciertos=("incierto", "sum")
    )
    resumen = resumen.reindex([r for r in RANGE_ORDER if r in resumen.index])
    return resumen, int(df["decisivo"].sum())


def _commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "desconocido"


NOMBRES_ESTRATO = {0: "ninguna", 1: "solo A", 2: "A y B"}


def tabla_area_md(ponderada: pd.DataFrame, campo: str, particion: str) -> list[str]:
    sub = ponderada[
        (ponderada["variante"] == "B2")
        & (ponderada["campo_pendiente"] == campo)
        & (ponderada["particion"] == particion)
    ].sort_values("orden")
    lineas = [
        "| Rango | Área (km²) | Área estimable | Estratos no estimables | VP (km²) | FP (km²) | FN (km²) | Precisión | Sensibilidad | F1 |",
        "|---|---:|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for f in sub.itertuples(index=False):
        if f.area_km2 <= 0:
            continue
        faltan = (
            ", ".join(NOMBRES_ESTRATO[int(h)] for h in str(f.estratos_no_estimables).split(";"))
            if isinstance(f.estratos_no_estimables, str) and f.estratos_no_estimables
            else "—"
        )
        lineas.append(
            f"| {f.rango} | {f.area_km2:.2f} | {100 * f.area_estimable_km2 / f.area_km2:.2f} % | "
            f"{faltan} | {f.vp_km2:.3f} | {f.fp_km2:.3f} | {f.fn_km2:.2f} | "
            f"{_fmt(f.precision)} | {_fmt(f.sensibilidad)} | {_fmt(f.f1)} |"
        )
    return lineas


def escribir_informe(
    carpeta: Path,
    tabla: pd.DataFrame,
    ponderada: pd.DataFrame,
    cruces: pd.DataFrame,
    areas: Mapping[str, Any],
    puntos: pd.DataFrame,
    confirmacion: pd.DataFrame,
    n_confirmacion_etiquetados: int,
) -> None:
    n = len(puntos)
    etiquetas = puntos["etiqueta"].replace("", "sin etiqueta").value_counts()
    por_particion = puntos[puntos["etiqueta"].isin([LANDSLIDE, NOT_LANDSLIDE])][
        "particion"
    ].value_counts()
    rangos = ", ".join(
        f"{nombre} ({lo:g}° ≤ p {'≤' if cerrado else '<'} {hi:g}°)"
        for nombre, lo, hi, cerrado in REQUESTED_RANGES
    )
    texto = [
        "# Detección de B2 por rangos de pendiente",
        "",
        f"- **Par:** {PAR} · **detector:** B2 congelado (máscara `b2_mask_b`) · "
        f"**versión:** deslizamientos {__version__}, commit `{_commit()}`.",
        f"- **Muestra:** `{MUESTRA.relative_to(PROJECT_ROOT).as_posix()}`, {n} puntos: "
        + ", ".join(f"{v} {k}" for k, v in etiquetas.items())
        + f". Evaluados (etiqueta decisiva): {por_particion.get(CALIBRATION, 0)} en calibración "
        f"y {por_particion.get(TEST, 0)} en prueba.",
        f"- **Predicciones:** `{PREDICCIONES.relative_to(PROJECT_ROOT).as_posix()}`, unidas por ID "
        "(IDs únicos, sin predicciones faltantes ni sobrantes).",
        f"- **Rangos:** {rangos}. `<15°`, `>45°` y `sin dato` completan la asignación.",
        "- **Unidad:** conteos de puntos en las tablas principales; la sección «Métricas por "
        "área» pondera por el área de cada cruce `estrato × rango`.",
        "",
        "Entre paréntesis junto a cada métrica va su denominador. Un guion indica una métrica "
        "indeterminada (denominador cero). Los inciertos se cuentan pero no entran en la "
        "matriz de clasificación.",
        "",
        "## Tabla principal: `slope`, todas las particiones",
        "",
        *tabla_md(tabla, "B2", "slope", "todas"),
        "",
        "Dónde se concentran los resultados de B2 (`slope`, todas las particiones):",
        "",
        *resumen_concentracion(tabla, "slope"),
        "",
        "### Por partición",
        "",
        "Calibración:",
        "",
        *tabla_md(tabla, "B2", "slope", CALIBRATION),
        "",
        "Prueba:",
        "",
        *tabla_md(tabla, "B2", "slope", TEST),
        "",
        "## Sensibilidad: `slope_p90_30m`",
        "",
        "B2 exige `slope_p90_30m` > 17°, así que esta variable describe el filtro tal como se "
        "aplica. Un punto con p90 por debajo de 17° no puede ser detectado por B2: sus "
        "deslizamientos de referencia aparecen siempre como omisiones.",
        "",
        *tabla_md(tabla, "B2", "slope_p90_30m", "todas"),
        "",
        *resumen_concentracion(tabla, "slope_p90_30m"),
        "",
        "## Métricas por área",
        "",
        f"El área con evidencia de cada cruce `estrato de muestreo × rango de pendiente` se calculó "
        f"en Earth Engine a {areas['escala_m']} m (UTM 17N) con los estratos de la muestra "
        "(variante B v1). Cada punto evaluado del cruce representa el área del cruce dividida "
        "por el número de puntos evaluados en él. Un cruce con área y sin puntos evaluados es "
        "**no estimable**: su área queda fuera de la estimación y el rango se marca como "
        "incompleto. «Área estimable» es la parte del rango cubierta por cruces con etiquetas.",
        "",
        "Las áreas de cada estrato se reescalaron para sumar exactamente el área del diseño "
        "(factores entre "
        + f"{min(min(v.values()) for v in areas['factor_reescalado'].values()):.4f} y "
        + f"{max(max(v.values()) for v in areas['factor_reescalado'].values()):.4f}"
        + "): el diseño se calculó sin una CRS métrica explícita y aquí hace falta para que "
        "el percentil 90 se evalúe como en B2. VP, FP y FN están en km².",
        "",
        "`slope`, todas las particiones:",
        "",
        *tabla_area_md(ponderada, "slope", "todas"),
        "",
        "`slope_p90_30m`, todas las particiones:",
        "",
        *tabla_area_md(ponderada, "slope_p90_30m", "todas"),
        "",
        *resumen_no_estimables(cruces),
        "",
        "La sensibilidad por área se ve dominada por el estrato «ninguna», que ocupa el 99,5 % "
        "del cantón: un solo deslizamiento omitido en ese estrato pesa decenas de km². Por "
        "eso un rango sin omisiones en ese estrato puede mostrar una sensibilidad alta con muy "
        "pocos puntos detrás.",
        "",
        "## Reconciliación",
        "",
        "Cada punto se asigna a un solo rango con ambos campos. La suma de los rangos reproduce "
        "la evaluación original de B2 en `registro.csv`:",
        "",
        "| Partición | Registro | VP | FP | FN | VN |",
        "|---|---|---:|---:|---:|---:|",
    ]
    nombres = {
        CALIBRATION: "E13-B2-congelado",
        TEST: "FINAL-B2-prueba",
        "todas": "FINAL-B2-todas",
    }
    for particion, esperado in ORIGINAL_B2.items():
        texto.append(
            f"| {particion} | `{nombres[particion]}` | {esperado['vp']} | {esperado['fp']} | "
            f"{esperado['fn']} | {esperado['vn']} |"
        )
    conf = [
        "| Rango (`slope`) | Puntos | Etiquetados |",
        "|---|---:|---:|",
        *(
            f"| {rango} | {fila.puntos} | {fila.etiquetados} |"
            for rango, fila in confirmacion.iterrows()
        ),
    ]
    texto += [
        "",
        "## Alcance y pendientes",
        "",
        "- **Pocos casos por rango.** Hay 14 deslizamientos de referencia en total, repartidos "
        "en varios rangos. Las métricas por rango describen esta muestra y no permiten afirmar "
        "diferencias entre rangos. Por eso se muestran siempre con su soporte.",
        "- **Uso de la partición de prueba.** La tabla de prueba es descriptiva: no se ajustó "
        "ningún umbral con ella.",
        f"- **Muestra de confirmación v2.** Tiene {n_confirmacion_etiquetados} punto(s) con "
        "etiqueta decisiva de 180 y no tiene predicciones B2 guardadas por punto, así que no "
        "entra en la evaluación. Su reparto por rango sirve para planificar el etiquetado:",
        "",
        *conf,
        "",
        "- **Cambios de regla.** La comparación de umbrales de pendiente (paso 4) está en "
        "`pendiente_reglas.md`.",
        "",
        "## Archivos",
        "",
        "- `pendiente_por_rango.csv`: una fila por variante (B2 y A2), partición, campo de "
        "pendiente y rango, con conteos y métricas. A2 es la máscara amplia (variante A) "
        "de la configuración B2, que contiene a B2; se incluye como referencia.",
        "- `pendiente_por_rango_area.csv`: métricas ponderadas por área, con el área estimable "
        "y los estratos no estimables de cada rango.",
        "- `pendiente_cruces_area.csv`: área, puntos evaluados y estimabilidad de cada cruce "
        "`estrato × rango`, por partición y campo.",
        "- `pendiente_areas_cruce.json`: áreas de Earth Engine (caché; `--recalcular-areas` la "
        "renueva).",
        "- `pendiente_por_rango_puntos.csv`: rango, etiqueta y predicción de cada punto.",
        "- `pendiente_por_rango.py`: genera estos archivos.",
        "",
    ]
    (carpeta / "pendiente_por_rango.md").write_text("\n".join(texto), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carpeta", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument(
        "--recalcular-areas",
        action="store_true",
        help="Volver a calcular en Earth Engine las áreas por cruce aunque exista la caché.",
    )
    args = parser.parse_args()
    args.carpeta.mkdir(parents=True, exist_ok=True)

    muestras = samples_from_csv(MUESTRA.read_text(encoding="utf-8-sig"))
    design = SampleDesign.from_json(MUESTRA.with_suffix(".json").read_text(encoding="utf-8"))
    predicciones = json.loads(PREDICCIONES.read_text(encoding="utf-8"))
    preds = cargar_predicciones(muestras, predicciones)
    puntos = tabla_puntos(muestras, preds)
    tabla = tabla_rangos(puntos)

    errores = reconciliar(tabla, len(muestras))
    if errores:
        raise SystemExit(
            "La tabla no reconcilia con la evaluación original:\n" + "\n".join(errores)
        )

    if args.recalcular_areas or not AREAS.exists():
        areas = descargar_areas(design, AREAS)
    else:
        areas = json.loads(AREAS.read_text(encoding="utf-8"))
        comprobar_areas(areas, design)
    tabla_ponderada, cruces = tabla_area(puntos, areas)

    puntos.to_csv(args.carpeta / "pendiente_por_rango_puntos.csv", index=False, float_format="%.4f")
    tabla.to_csv(args.carpeta / "pendiente_por_rango.csv", index=False, float_format="%.6f")
    tabla_ponderada.to_csv(
        args.carpeta / "pendiente_por_rango_area.csv", index=False, float_format="%.6f"
    )
    cruces.to_csv(args.carpeta / "pendiente_cruces_area.csv", index=False, float_format="%.6f")
    confirmacion, n_conf = cobertura_confirmacion(CONFIRMACION)
    escribir_informe(
        args.carpeta, tabla, tabla_ponderada, cruces, areas, puntos, confirmacion, n_conf
    )
    print(f"Tabla por rango escrita en {args.carpeta} ({len(tabla)} filas).", flush=True)


if __name__ == "__main__":
    main()
