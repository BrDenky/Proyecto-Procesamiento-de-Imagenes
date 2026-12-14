"""Pestaña 1: resumen ejecutivo del desempeño actual del método (sin consultas a GEE)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from deslizamientos import __version__
from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain import agreement
from deslizamientos.domain.experiments import load_registry
from deslizamientos.domain.quality import Quality
from deslizamientos.domain.runlog import read_method_differences
from deslizamientos.domain.validation import (
    CALIBRATION,
    LANDSLIDE,
    TEST,
    UNCERTAIN,
    SampleDesign,
    bootstrap_intervals,
    evaluate,
    labeling_progress,
    predict_a,
    predict_b,
    samples_from_csv,
)

from .. import services
from ..context import AppContext

REGISTRY_PATH = PROJECT_ROOT / "resultados" / "experimentos" / "registro.csv"
VALIDATION_DIR = PROJECT_ROOT / "data" / "validacion"
RESULTS_DIR = PROJECT_ROOT / "resultados"


def _sample_paths(pair_from: int = 2019, pair_to: int = 2020) -> tuple[Path, Path, Path]:
    stem = f"muestra_{pair_from}_{pair_to}"
    return (
        VALIDATION_DIR / f"{stem}.csv",
        VALIDATION_DIR / f"{stem}.json",
        VALIDATION_DIR / f"{stem}_revision2.csv",
    )


def _method_status(ctx: AppContext, json_path: Path) -> tuple[bool, list[str] | None]:
    diffs = read_method_differences(json_path, ctx.settings)
    return (diffs is not None and len(diffs) == 0), diffs


def render(ctx: AppContext) -> None:
    d = ctx.settings.deteccion
    s2 = ctx.settings.sentinel2
    csv_path, json_path, rev2_path = _sample_paths()

    locked, diffs = _method_status(ctx, json_path)
    lock_icon = "🔒" if locked else "⚠️"
    variant_label = "Variante B2 (v2)" if d.variant_mode == "B2" else "Variante B (línea base v1)"

    st.markdown(
        f"**¿Qué tan bien funciona el método hoy?** · Versión `v{__version__}` · "
        f"{lock_icon} **{variant_label}** · compuesto `{s2.composite}`"
    )
    if locked:
        st.success(
            "Método congelado 🔒: la configuración vigente coincide con la muestra de validación 2019→2020.",
        )
    elif diffs:
        st.warning(
            f"⚠️ El método actual difiere en {len(diffs)} parámetros respecto a la muestra v1 "
            f"(`{', '.join(diffs[:4])}{'…' if len(diffs) > 4 else ''}`). "
            "Para evaluar el nuevo método sin sesgo hace falta la muestra de confirmación (Fase 4)."
        )

    _validation_summary(csv_path, json_path, rev2_path)
    _sngr_summary()
    _coverage_and_pairs_summary(ctx)
    _navigation_guide()


def _validation_summary(csv_path: Path, json_path: Path, rev2_path: Path) -> None:
    st.subheader("1. Validación por fotointerpretación (2019→2020)")
    if not csv_path.exists():
        st.info("No hay muestra de validación cargada en `data/validacion/muestra_2019_2020.csv`.")
        return

    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    design = SampleDesign.from_json(json_path.read_text(encoding="utf-8")) if json_path.exists() else None
    areas = design.stratum_area_km2 if design else None

    prog = labeling_progress(samples)
    pos_total = sum(1 for s in samples if s.label == LANDSLIDE)
    unc_total = sum(1 for s in samples if s.label == UNCERTAIN)
    rev2_done = (
        len(agreement.parse_second_labels(rev2_path.read_text(encoding="utf-8-sig")))
        if rev2_path.exists()
        else 0
    )
    rev2_target = len(agreement.double_review_ids(samples))

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Etiquetado (muestra)", f"{prog['etiquetados']} / {prog['total']}")
    k2.metric("Deslizamientos confirmados", pos_total)
    k3.metric("Puntos inciertos", unc_total)
    k4.metric("Segunda revisión (20 %)", f"{rev2_done} / {rev2_target}")

    reg_rows = load_registry(REGISTRY_PATH)
    if reg_rows:
        interesting = [
            r
            for r in reg_rows
            if r["id"].startswith(("V1-", "E09-", "E15-", "FINAL-"))
            or r.get("decision") in ("linea_base", "adoptar", "modelo_final")
        ]
        if interesting:
            df_reg = pd.DataFrame(interesting)[
                ["id", "particion", "n", "positivos", "P", "R", "F1", "IC95_P", "IC95_F1", "decision"]
            ]
            st.markdown("**Resumen del registro de experimentos (`registro.csv`)**")
            st.dataframe(df_reg, hide_index=True, width="stretch")
    else:
        rows = []
        for split_name, split_val in (("Todas", None), ("Prueba", TEST), ("Calibración", CALIBRATION)):
            for var_name, pred in (("A", predict_a), ("B", predict_b)):
                ev = evaluate(samples, pred, areas, split_val)
                m = ev.weighted or ev.counts
                ci = bootstrap_intervals(samples, pred, areas, split_val, n_boot=500)
                rows.append(
                    {
                        "Variante": var_name,
                        "Partición": split_name,
                        "n": ev.n_labeled,
                        "Precisión": None if m.precision is None else round(m.precision, 3),
                        "IC95 P": f"{ci['precision'][0]:.2f}–{ci['precision'][1]:.2f}" if ci["precision"] else "n/d",
                        "Exhaustividad": None if m.recall is None else round(m.recall, 3),
                        "F1": None if m.f1 is None else round(m.f1, 3),
                    }
                )
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    st.caption(
        "Nota: la exhaustividad ponderada por área depende de apenas 2 deslizamientos en el estrato "
        "'ninguna variante' (99,5 % del cantón); la detección sobre el registro SNGR complementa esa cifra."
    )


def _sngr_summary() -> None:
    st.subheader("2. Exhaustividad sobre eventos SNGR (2019–2023)")
    sngr_b2 = RESULTS_DIR / "sngr_resumen_B_vs_B2.csv"
    sngr_v1 = RESULTS_DIR / "sngr_resumen_pares.csv"
    if sngr_b2.exists():
        st.dataframe(pd.read_csv(sngr_b2), hide_index=True, width="stretch")
    elif sngr_v1.exists():
        df = pd.read_csv(sngr_v1)
        # Enriquecer con razón sobre azar desde sngr_linea_base_*.csv si existen
        lifts = {}
        for p in sorted(RESULTS_DIR.glob("sngr_linea_base_*.csv")):
            sub = pd.read_csv(p)
            b_ring = sub[(sub["variante"] == "B") & (sub["control"] == "anillo_1_3km")]
            b_cant = sub[(sub["variante"] == "B") & (sub["control"] == "azar_canton")]
            pair_key = p.stem.replace("sngr_linea_base_", "").replace("_", "→")
            if not b_cant.empty:
                lifts[pair_key] = {
                    "B vs cantón": f"×{b_cant.iloc[0]['veces_sobre_azar']} (p={b_cant.iloc[0]['p_fisher']})",
                    "B vs anillo 1–3 km": (
                        f"×{b_ring.iloc[0]['veces_sobre_azar']} (p={b_ring.iloc[0]['p_fisher']})"
                        if not b_ring.empty
                        else "—"
                    ),
                }
        if lifts:
            df["B vs azar cantón"] = df["Par"].map(lambda x: lifts.get(x, {}).get("B vs cantón", "—"))
            df["B vs anillo 1–3 km"] = df["Par"].map(lambda x: lifts.get(x, {}).get("B vs anillo 1–3 km", "—"))
        st.dataframe(df, hide_index=True, width="stretch")
    else:
        st.info("Ejecute `deslizamientos sngr` o revise la pestaña **Contraste SNGR** para ver la serie.")


def _coverage_and_pairs_summary(ctx: AppContext) -> None:
    b_vs_b2 = RESULTS_DIR / "variantes_B_vs_B2_por_par.csv"
    if b_vs_b2.exists():
        st.subheader("3. Comparación de área candidata por par (B vs B2)")
        df = pd.read_csv(b_vs_b2)
        years = tuple(sorted({p.year_to for p in ctx.pairs}) or ctx.settings.periodo.years)
        try:
            if services.rain_cache_ready(ctx.settings.precipitacion, ctx.aoi_key, years):
                rain_df = services.rain_annual(ctx.settings.precipitacion, ctx.aoi_key, years)
                by_yr = {
                    int(r["anio"]): r["anomalia_pct"]
                    for _, r in rain_df.iterrows()
                    if pd.notna(r.get("anomalia_pct"))
                }
                df["Lluvia (anomalía %)"] = [
                    by_yr.get(p.year_to) if idx < len(df) else None
                    for idx, p in enumerate(ctx.pairs[: len(df)])
                ]
        except Exception:
            pass
        st.dataframe(df, hide_index=True, width="stretch")

    reliable = sum(1 for q in ctx.qualities.values() if q is Quality.RELIABLE)
    caution = sum(1 for q in ctx.qualities.values() if q is Quality.CAUTION)
    excluded = sum(1 for q in ctx.qualities.values() if q is Quality.EXCLUDED)
    st.caption(
        f"Serie analizada: {len(ctx.coverages)} años ({reliable} confiables, {caution} precaución, "
        f"{excluded} excluidos) · {len(ctx.pairs)} pares consecutivos."
    )


def _navigation_guide() -> None:
    st.subheader("4. ¿Qué encuentra en cada pestaña?")
    st.dataframe(
        pd.DataFrame(
            [
                {"Pestaña": "1. Resumen", "Pregunta que responde": "¿Qué tan bien funciona el método hoy?"},
                {"Pestaña": "2. Detección", "Pregunta que responde": "¿Dónde están los candidatos del par y cómo descargarlos?"},
                {"Pestaña": "3. Validación", "Pregunta que responde": "¿Cuántos candidatos son deslizamientos reales (etiquetado, métricas, kappa, IoU)?"},
                {"Pestaña": "4. Contraste SNGR", "Pregunta que responde": "¿Encuentra los movimientos en masa registrados mejor que el azar?"},
                {"Pestaña": "5. Datos y método", "Pregunta que responde": "¿Con qué imágenes, cobertura y supuestos trabaja el modelo?"},
            ]
        ),
        hide_index=True,
        width="stretch",
    )
