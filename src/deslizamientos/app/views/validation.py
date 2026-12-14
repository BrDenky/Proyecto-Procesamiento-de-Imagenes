"""Pestaña: validación de las variantes A y B frente a una referencia independiente.

Flujo en tres pasos (revisión de literatura, secciones 6.2 y 6.4):

1. Generar una muestra estratificada de puntos (A∩B, solo A, ninguna).
2. Etiquetar cada punto por fotointerpretación (aquí o en Google Earth Pro con el KML).
3. Calcular precisión, exhaustividad, F1, MCC, IoU y calibrar umbrales con la partición de
   calibración, evaluando en la de prueba.
4. Contrastar con el registro oficial de eventos de la SNGR (fuente de verdad).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import streamlit as st

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain import agreement
from deslizamientos.domain.quality import YearPair
from deslizamientos.domain.results import WORLDCOVER_NAMES
from deslizamientos.domain.runlog import read_method_differences, write_run_metadata
from deslizamientos.domain.validation import (
    CALIBRATION,
    CAUSES,
    CHANGE_INDICES,
    LANDSLIDE,
    NOT_LANDSLIDE,
    TEST,
    UNCERTAIN,
    BinaryMetrics,
    Evaluation,
    SampleDesign,
    Stratum,
    ValidationError,
    ValidationSample,
    bootstrap_intervals,
    evaluate,
    labeling_progress,
    predict_a,
    predict_b,
    samples_from_csv,
    samples_to_csv,
    samples_to_kml,
    threshold_sweep,
)

from .. import charts, services
from ..context import AppContext

VALIDATION_DIR = PROJECT_ROOT / "data" / "validacion"
LABEL_TEXT = {
    "deslizamiento": "Deslizamiento",
    "no_deslizamiento": "No es deslizamiento",
    "incierto": "Incierto (no se puede saber)",
}


SAMPLE_KEY = "validation_sample"
DEFAULT_PREFIX = "muestra"


def _available_prefixes(pair: YearPair) -> list[str]:
    """Muestras guardadas para el par: ``muestra`` (v1) y otras como ``muestra_confirmacion_v2``."""
    suffix = f"_{pair.year_from}_{pair.year_to}"
    found = {
        p.stem.removesuffix(suffix)
        for p in VALIDATION_DIR.glob(f"muestra*{suffix}.csv")
        if p.stem.endswith(suffix)
    }
    return sorted(found | {DEFAULT_PREFIX}, key=lambda s: (s != DEFAULT_PREFIX, s))


def _stem(pair: YearPair) -> str:
    prefix = st.session_state.get(SAMPLE_KEY) or DEFAULT_PREFIX
    return f"{prefix}_{pair.year_from}_{pair.year_to}"


def _on_sample_change() -> None:
    for key in ("label_current", "label_history", "label_cause_for"):
        st.session_state.pop(key, None)


def _sample_selector(pair: YearPair) -> None:
    prefixes = _available_prefixes(pair)
    if st.session_state.get(SAMPLE_KEY) not in prefixes:
        st.session_state[SAMPLE_KEY] = DEFAULT_PREFIX
    if len(prefixes) < 2:
        return
    names = {
        DEFAULT_PREFIX: "Muestra v1 (calibración, 160 puntos)",
        "muestra_confirmacion_v2": "Muestra de confirmación v2 (evaluación final)",
    }
    st.selectbox(
        "Muestra",
        prefixes,
        format_func=lambda p: names.get(p, p),
        key=SAMPLE_KEY,
        on_change=_on_sample_change,
    )


def _paths(pair: YearPair) -> tuple[Path, Path]:
    stem = _stem(pair)
    return VALIDATION_DIR / f"{stem}.csv", VALIDATION_DIR / f"{stem}.json"


def _load(pair: YearPair) -> tuple[list[ValidationSample], SampleDesign | None]:
    csv_path, json_path = _paths(pair)
    if not csv_path.exists():
        return [], None
    samples = samples_from_csv(csv_path.read_text(encoding="utf-8"))
    design = (
        SampleDesign.from_json(json_path.read_text(encoding="utf-8"))
        if json_path.exists()
        else None
    )
    return samples, design


def _save_samples(pair: YearPair, samples: list[ValidationSample]) -> None:
    csv_path, _ = _paths(pair)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.write_text(samples_to_csv(samples), encoding="utf-8")


def render(ctx: AppContext) -> None:
    from . import zone_labeling

    if zone_labeling.available() or ctx.advanced_mode:
        what = st.radio(
            "Qué validar",
            ("Variantes A y B (muestra)", "B2 vs B2Z (zonas)"),
            index=1 if zone_labeling.available() else 0,
            horizontal=True,
            key="validation_target",
        )
        if what == "B2 vs B2Z (zonas)":
            zone_labeling.render(ctx)
            return

    pair = ctx.selected_pair
    if pair is None:
        st.info("Seleccione un par de años en la barra lateral.")
        return

    st.markdown(
        "Responde la pregunta: **¿cuántos candidatos son deslizamientos reales?** "
        "Se compara la **variante A** (solo cambio espectral) con la **variante B** "
        "(cambio + filtros de contexto) contra puntos etiquetados por fotointerpretación."
    )
    steps = (
        ("Generar muestra", "Etiquetar", "Resultados")
        if ctx.advanced_mode
        else ("Etiquetar", "Resultados")
    )
    current_step = st.session_state.get("validation_step")
    if current_step not in steps:
        st.session_state["validation_step"] = "Etiquetar"
    step = st.radio(
        "Paso", steps, horizontal=True, key="validation_step", label_visibility="collapsed"
    )
    _sample_selector(pair)
    samples, design = _load(pair)
    _method_check(ctx, pair, samples)
    if step == "Generar muestra":
        _step_sample(ctx, pair, samples)
    elif step == "Etiquetar":
        _step_label(ctx, pair, samples)
    else:
        _step_results(ctx, pair, samples, design)


def _method_check(ctx: AppContext, pair: YearPair, samples: list[ValidationSample]) -> None:
    """Advierte si el método cambió desde que se sorteó la muestra (método congelado)."""
    if not samples:
        return
    _, json_path = _paths(pair)
    diffs = read_method_differences(json_path, ctx.settings)
    if diffs is None:
        st.warning("La muestra no tiene registro de parámetros: no se puede verificar el método.")
    elif diffs:
        with st.expander(
            f"⚠️ El método cambió desde que se generó esta muestra ({len(diffs)} parámetros). "
            "Sus estratos corresponden al método anterior.",
            expanded=False,
        ):
            st.code("\n".join(diffs), language=None)
            st.caption(
                "Las etiquetas describen el terreno y siguen sirviendo, pero las métricas de A y B "
                "solo son válidas con el método con el que se sorteó la muestra. Restaure esos "
                "parámetros o genere una muestra nueva."
            )
    else:
        st.success(
            "Método congelado: los parámetros actuales coinciden con los de la muestra.", icon="🔒"
        )


# --- Paso 1 -----------------------------------------------------------------------------------


def _step_sample(ctx: AppContext, pair: YearPair, existing: list[ValidationSample]) -> None:
    st.subheader(f"Muestra estratificada — par {pair.label}")
    areas = services.stratum_areas(ctx.settings, ctx.aoi_key, pair)
    total = sum(areas.values()) or 1
    st.dataframe(
        pd.DataFrame(
            {
                "Estrato": [h.label for h in Stratum],
                "Área (km²)": [round(areas[h], 3) for h in Stratum],
                "% del área evaluable": [round(areas[h] / total * 100, 3) for h in Stratum],
            }
        ),
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "Los estratos detectados son una fracción mínima del cantón; por eso se sobremuestrean y "
        "luego cada punto se pondera por el área de su estrato (Olofsson et al., 2014). El estrato "
        "*ninguna variante* sirve para estimar los deslizamientos **no detectados** (omisión)."
    )

    c1, c2, c3 = st.columns(3)
    n_both = c1.number_input("Puntos en «variantes A y B»", 0, 500, 60, step=10)
    n_a = c2.number_input("Puntos en «solo variante A»", 0, 500, 40, step=10)
    n_none = c3.number_input("Puntos en «ninguna variante»", 0, 1000, 60, step=10)
    c4, c5, c6 = st.columns(3)
    seed = c4.number_input("Semilla aleatoria", 0, 10_000, 42)
    block_km = c5.number_input("Tamaño de bloque espacial (km)", 1.0, 50.0, 5.0, step=1.0)
    test_fraction = c6.slider("Fracción de bloques para prueba", 0.2, 0.8, 0.5, 0.1)
    st.caption(
        "Los puntos se agrupan en bloques de la grilla; cada bloque completo va a **calibración** "
        "(ajustar umbrales) o a **prueba** (medir el desempeño), para evitar fuga espacial."
    )

    progress = labeling_progress(existing)
    confirm = True
    if existing:
        st.warning(
            f"Ya existe una muestra de {progress['total']} puntos con {progress['etiquetados']} "
            "etiquetados. Generar otra **reemplaza** el archivo."
        )
        confirm = st.checkbox("Entiendo, reemplazar la muestra existente", key="val_confirm_replace")

    if st.button("Generar muestra", type="primary", disabled=not confirm, key="val_generate_sample_btn"):
        n = {Stratum.BOTH: int(n_both), Stratum.A_ONLY: int(n_a), Stratum.NONE: int(n_none)}
        with st.spinner("Sorteando puntos en Earth Engine (1–3 minutos)…"):
            samples, design = services.draw_sample(
                ctx.settings, ctx.aoi_key, pair, n, int(seed), float(block_km), float(test_fraction)
            )
        _save_samples(pair, samples)
        _, json_path = _paths(pair)
        write_run_metadata(
            json_path, ctx.settings, diseno=json.loads(design.to_json()), aoi=ctx.aoi.description
        )
        st.success(
            f"Muestra de {len(samples)} puntos guardada en `{_paths(pair)[0].relative_to(PROJECT_ROOT)}`."
        )
        existing = samples

    if existing:
        _downloads(pair, existing)


def _downloads(pair: YearPair, samples: list[ValidationSample]) -> None:
    stem = _stem(pair)
    d1, d2 = st.columns(2)
    d1.download_button(
        "Descargar CSV (para etiquetar en hoja de cálculo)",
        samples_to_csv(samples).encode("utf-8"),
        f"{stem}.csv",
        "text/csv",
    )
    d2.download_button(
        "Descargar KML (Google Earth Pro)",
        samples_to_kml(samples, f"Muestra {pair.label}").encode("utf-8"),
        f"{stem}.kml",
        "application/vnd.google-earth.kml+xml",
    )


# --- Paso 2 -----------------------------------------------------------------------------------


def _step_label(ctx: AppContext, pair: YearPair, samples: list[ValidationSample]) -> None:
    if not samples:
        st.info("No hay muestra cargada. Active *Herramientas avanzadas* para generarla.")
        return
    _label_fragment(ctx, pair)


@st.fragment
def _label_fragment(ctx: AppContext, pair: YearPair) -> None:
    """Etiquetado rápido: un clic (o una tecla) guarda la etiqueta y pasa al siguiente punto.

    Es un fragmento: los clics solo vuelven a ejecutar esta sección, no todas las pestañas.
    """
    samples, _ = _load(pair)
    if not samples:
        st.info("No hay muestra cargada. Active *Herramientas avanzadas* para generarla.")
        return
    progress = labeling_progress(samples)
    st.progress(
        progress["etiquetados"] / max(progress["total"], 1),
        text=f"{progress['etiquetados']} de {progress['total']} puntos etiquetados",
    )
    _import_labels(pair, samples)

    c1, c2, c3 = st.columns([2, 1, 1])
    interpreter = c1.text_input(
        "Intérprete", value=st.session_state.get("interpreter", ""), key="label_interpreter"
    )
    st.session_state["interpreter"] = interpreter  # se conserva entre pasos
    only_pending = c2.toggle("Solo pendientes", value=True, key="label_only_pending")
    show_model = c3.toggle(
        "Ver datos del modelo",
        value=False,
        help="Ocultos por defecto: la referencia debe ser independiente del modelo.",
    )

    # Orden barajado (fijo): el orden de la muestra agrupa los estratos y podría sesgar.
    ordered = sorted(samples, key=lambda s: hashlib.sha256(s.id.encode()).hexdigest())
    pool = [s for s in ordered if s.label is None] if only_pending else ordered
    if not pool:
        st.success("¡Todos los puntos están etiquetados! Revise el paso *Resultados*.")
        _downloads(pair, samples)
        _second_review(pair, samples)
        return
    ids = [s.id for s in pool]
    current = st.session_state.get("label_current")
    if current not in ids:
        current = ids[0]
    idx = ids.index(current)
    sample = pool[idx]

    left, right = st.columns([3, 1])
    with left:
        wayback_note = _images(ctx, pair, sample)
    with right:
        st.markdown(f"**{sample.id}** · {idx + 1} de {len(pool)}")
        st.caption(f"({sample.lat:.5f}, {sample.lon:.5f}) · partición *{sample.split}*")
        st.caption(
            f"Pendiente {_fmt(sample.attrs.get('slope'), 0)}° · "
            f"{_fmt(sample.attrs.get('elevation'), 0)} m · "
            f"{WORLDCOVER_NAMES.get(int(sample.attrs.get('landcover') or 0), '—')}"
        )
        if show_model:
            st.caption(
                f"Modelo: {sample.stratum.label} · ΔNDVI {_fmt(sample.attrs.get('dNDVI'), 3)} · "
                f"quema {'sí' if sample.attrs.get('burned') else 'no'}"
            )
        _cause_buttons(sample)
        st.text_input("Notas (opcional)", key=f"label_notes_{sample.id}")

        nav = {"pair": pair, "ids": ids, "idx": idx, "only_pending": only_pending}
        save_args = {**nav, "sample_id": sample.id, "wayback_note": wayback_note}
        st.markdown("**Etiqueta**")
        for text, label, kind, key in (
            ("Deslizamiento  [D]", LANDSLIDE, "primary", "D"),
            ("No es deslizamiento  [N]", NOT_LANDSLIDE, "secondary", "N"),
            ("Incierto  [I]", UNCERTAIN, "secondary", "I"),
        ):
            st.button(
                text,
                type=kind,
                width="stretch",
                shortcut=key,
                on_click=_on_label,
                kwargs={**save_args, "label": label},
            )
        n1, n2, n3 = st.columns(3)
        n1.button(
            "←",
            help="Anterior [←]",
            width="stretch",
            shortcut="Left",
            disabled=idx == 0,
            on_click=_go_to,
            args=(ids[idx - 1] if idx else None,),
        )
        n2.button(
            "→",
            help="Saltar [→]",
            width="stretch",
            shortcut="Right",
            disabled=idx + 1 >= len(ids),
            on_click=_go_to,
            args=(ids[idx + 1] if idx + 1 < len(ids) else None,),
        )
        n3.button(
            "↶",
            help="Deshacer la última etiqueta [Z]",
            width="stretch",
            shortcut="Z",
            disabled=not st.session_state.get("label_history"),
            on_click=_on_undo,
            args=(pair,),
        )
        if sample.label:
            st.caption(f"Etiqueta actual: **{LABEL_TEXT[sample.label]}** · {sample.cause}")
        st.caption(
            "Teclas: **D / N / I** etiquetan y pasan al siguiente · **1–9** causa · "
            "**← →** moverse · **Z** deshacer. (Fuera de los cuadros de texto.)"
        )

    with st.expander("¿Cómo etiquetar?"):
        st.markdown(
            "- **Deslizamiento**: cicatriz en ladera (suelo o roca expuestos, forma alargada "
            "pendiente abajo, depósito al pie) que aparece entre la imagen *antes* y la *después*.\n"
            "- **No es deslizamiento**: sin cambio, o el cambio es otra cosa: elija la **causa** "
            "(quema, tala, cultivo, vía…) antes de etiquetar.\n"
            "- **Incierto**: no se puede decidir (falta imagen posterior, nubes…). Mejor que adivinar."
        )
    _downloads(pair, samples)
    _second_review(pair, samples)


DEFAULT_CAUSE = "sin cambio visible"


def _cause_buttons(sample: ValidationSample) -> str:
    """Causa del cambio con botones 1–9 (por defecto, 'sin cambio visible')."""
    key = "label_cause"
    if st.session_state.get("label_cause_for") != sample.id:
        st.session_state["label_cause_for"] = sample.id
        st.session_state[key] = sample.cause or DEFAULT_CAUSE
    st.markdown("**Causa del cambio**")
    cols = st.columns(3)
    for i, cause in enumerate(CAUSES):
        selected = st.session_state[key] == cause
        cols[i % 3].button(
            f"{i + 1} · {cause}",
            key=f"cause_{i}",
            type="primary" if selected else "secondary",
            width="stretch",
            shortcut=str(i + 1),
            on_click=st.session_state.__setitem__,
            args=(key, cause),
        )
    return st.session_state[key]


# --- Callbacks del etiquetado (se ejecutan antes de redibujar el fragmento) --------------------


def _go_to(sample_id: str | None) -> None:
    if sample_id:
        st.session_state["label_current"] = sample_id


def _on_label(
    pair: YearPair,
    ids: list[str],
    idx: int,
    only_pending: bool,
    sample_id: str,
    wayback_note: str,
    label: str,
) -> None:
    """Guarda la etiqueta del punto y pasa al siguiente."""
    samples, _ = _load(pair)
    cause = st.session_state.get("label_cause", DEFAULT_CAUSE)
    if label == LANDSLIDE and cause == DEFAULT_CAUSE:
        cause = "deslizamiento"
    notes = st.session_state.get(f"label_notes_{sample_id}", "").strip()
    text = " | ".join(t for t in (notes, wayback_note) if t)
    interpreter = st.session_state.get("label_interpreter", "")
    _save_samples(
        pair,
        [s.labeled(label, cause, interpreter, text) if s.id == sample_id else s for s in samples],
    )
    st.session_state.setdefault("label_history", []).append(sample_id)
    if idx + 1 < len(ids):
        st.session_state["label_current"] = ids[idx + 1]
    elif only_pending and idx > 0:
        st.session_state["label_current"] = ids[idx - 1]


def _on_undo(pair: YearPair) -> None:
    history = st.session_state.get("label_history", [])
    if not history:
        return
    last = history.pop()
    samples, _ = _load(pair)
    _save_samples(pair, [s.labeled(None, "", "", "") if s.id == last else s for s in samples])
    st.session_state["label_current"] = last


def _images(ctx: AppContext, pair: YearPair, sample: ValidationSample) -> str:
    """Sentinel-2 y alta resolución (Wayback) antes/después como imágenes fijas."""
    from datetime import date

    from deslizamientos.imagery import wayback

    lat, lon = round(sample.lat, 6), round(sample.lon, 6)
    note = ""
    try:
        captures = [
            c
            for c in services.wayback_captures(lat, lon, pair.year_from - 3, date.today().year)
            if c.resolution_m <= 1.2
        ]
    except wayback.WaybackError:
        captures = []
    if captures:
        before, after = wayback.default_pair(captures, pair.year_from, pair.year_to)
        before = before or captures[0]
        after = after or captures[-1]
        with st.expander("Cambiar fechas de alta resolución", expanded=False):
            b, a = st.columns(2)
            before = b.selectbox(
                "Antes",
                captures,
                index=captures.index(before),
                format_func=_capture_text,
                key=f"wb_b_{sample.id}",
            )
            after = a.selectbox(
                "Después",
                captures,
                index=captures.index(after),
                format_func=_capture_text,
                key=f"wb_a_{sample.id}",
            )
        note = f"wayback antes={before.date.isoformat()} después={after.date.isoformat()}"
        cols = st.columns(2)
        for col, cap, label in ((cols[0], before, "ANTES"), (cols[1], after, "DESPUÉS")):
            try:
                col.image(
                    services.wayback_snapshot(cap.release.tile_url, lat, lon), width="stretch"
                )
                col.caption(f"**{label}** · {_capture_text(cap)}")
            except Exception as exc:
                col.warning(f"No se pudo cargar la imagen: {exc}")
        if after.date.year < pair.year_to:
            st.warning(
                f"No hay imagen de alta resolución posterior a {pair.year_to}: si no se ve el cambio, "
                "marque *Incierto*."
            )
    else:
        st.warning(
            "Sin imágenes de alta resolución (≤ 1 m) en este punto: use Sentinel-2 o *Incierto*."
        )

    s1, s2, links = st.columns([1, 1, 1])
    try:
        pre_png, post_png = services.thumbnail_images(ctx.settings, ctx.aoi_key, pair, lat, lon)
        s1.image(pre_png, caption=f"Sentinel-2 {pair.year_from}", width="stretch")
        s2.image(post_png, caption=f"Sentinel-2 {pair.year_to}", width="stretch")
    except Exception as exc:
        s1.warning(f"Sentinel-2 no disponible: {exc}")
    # /search/ deja un marcador en el punto; vista cenital (0t) a ~800 m, como las imágenes.
    links.markdown(
        f"**[Abrir en Google Earth ↗](https://earth.google.com/web/search/{lat},{lon}/"
        f"@{lat},{lon},0a,800d,35y,0h,0t,0r)**  \n"
        f"[Google Maps satélite ↗](https://www.google.com/maps/search/?api=1&query={lat},{lon})"
    )
    links.caption("Coordenadas para Google Earth Pro (copiar y pegar en la búsqueda):")
    links.code(f"{lat}, {lon}", language=None)
    links.caption(
        "En Google Earth use el reloj de *imágenes históricas* para ver otras fechas. "
        "Sentinel-2: composite anual, 600 m × 600 m."
    )
    return note


def _import_labels(pair: YearPair, samples: list[ValidationSample]) -> None:
    with st.expander("Importar etiquetas hechas en Google Earth Pro (CSV)"):
        upload = st.file_uploader("CSV de la muestra con etiquetas", type=["csv"], key="labels_csv")
        if upload is not None and st.button("Importar etiquetas"):
            try:
                imported = {
                    s.id: s for s in samples_from_csv(upload.getvalue().decode("utf-8-sig"))
                }
            except (ValidationError, UnicodeDecodeError) as exc:
                st.error(f"No se pudo importar: {exc}")
            else:
                merged = [
                    s.labeled(
                        imported[s.id].label,
                        imported[s.id].cause,
                        imported[s.id].interpreter,
                        imported[s.id].notes,
                    )
                    if s.id in imported and imported[s.id].label
                    else s
                    for s in samples
                ]
                _save_samples(pair, merged)
                st.success(f"Etiquetas importadas: {sum(1 for s in imported.values() if s.label)}.")
                st.rerun()


def _review_path(pair: YearPair) -> Path:
    return VALIDATION_DIR / f"{_stem(pair)}_revision2.csv"


def _second_review(pair: YearPair, samples: list[ValidationSample]) -> None:
    """Subconjunto (20 %) para un segundo intérprete, a ciegas, y carga de sus etiquetas."""
    ids = agreement.double_review_ids(samples)
    path = _review_path(pair)
    done = (
        len(agreement.parse_second_labels(path.read_text(encoding="utf-8"))) if path.exists() else 0
    )
    with st.expander(
        f"Segunda revisión: {len(ids)} puntos (20 %) · {done} etiquetados por el 2º intérprete"
    ):
        st.markdown(
            "Otra persona etiqueta estos puntos **sin ver** el modelo ni sus etiquetas. Con eso "
            "se calcula el **kappa de Cohen** (paso 3): sin él, la referencia es la opinión de "
            "una sola persona. El archivo no incluye estrato ni datos del modelo, y el orden está "
            "barajado."
        )
        stem = _stem(pair).replace("muestra", "revision2", 1)
        c1, c2 = st.columns(2)
        c1.download_button(
            "CSV para el 2º intérprete",
            agreement.blind_csv(samples, ids),
            file_name=f"{stem}.csv",
            mime="text/csv",
        )
        c2.download_button(
            "KML para Google Earth Pro",
            agreement.blind_kml(samples, ids, f"Revisión 2 · {pair.label}"),
            file_name=f"{stem}.kml",
            mime="application/vnd.google-earth.kml+xml",
        )
        upload = st.file_uploader(
            "CSV etiquetado por el 2º intérprete", type=["csv"], key="review2_csv"
        )
        if upload is not None and st.button("Guardar segunda revisión"):
            try:
                text = upload.getvalue().decode("utf-8-sig")
                parsed = agreement.parse_second_labels(text)
            except (ValidationError, UnicodeDecodeError) as exc:
                st.error(f"No se pudo leer: {exc}")
            else:
                outside = sorted(set(parsed) - set(ids))
                path.write_text(text, encoding="utf-8")
                st.success(f"Guardadas {len(parsed)} etiquetas en `{path.name}`.")
                if outside:
                    st.warning(
                        f"{len(outside)} ids no pertenecen al subconjunto de doble revisión."
                    )


def _agreement_section(pair: YearPair, samples: list[ValidationSample]) -> None:
    path = _review_path(pair)
    if not path.exists():
        return
    second = agreement.parse_second_labels(path.read_text(encoding="utf-8"))
    report = agreement.agreement_report(samples, second)
    st.subheader("Acuerdo entre intérpretes (kappa de Cohen)")
    rows = []
    for name, ag in (
        ("Tres clases", report["tres_clases"]),
        ("Deslizamiento / no", report["binario"]),
    ):
        rows.append(
            {
                "Comparación": name,
                "Puntos": ag.n,
                "Acuerdo observado (%)": None
                if ag.observed is None
                else round(100 * ag.observed, 1),
                "Kappa": None if ag.kappa is None else round(ag.kappa, 3),
                "Fuerza (Landis y Koch)": ag.strength,
            }
        )
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    binary = report["binario"]
    if binary.kappa is not None and binary.kappa < 0.6:
        st.warning(
            "Kappa < 0,60: los intérpretes no coinciden lo suficiente. Revise juntos los "
            "desacuerdos y precise el criterio antes de confiar en las métricas."
        )


def _capture_text(capture) -> str:
    return f"{capture.date.isoformat()} · {capture.resolution_m:g} m · {capture.provider}"


def _fmt(value: float | None, ndigits: int) -> str:
    return "—" if value is None else f"{value:.{ndigits}f}"


# --- Paso 3 -----------------------------------------------------------------------------------


def _metrics_row(name: str, ev: Evaluation, weighted: bool) -> dict[str, object]:
    m: BinaryMetrics | None = ev.weighted if weighted else ev.counts
    if m is None:
        m = ev.counts

    def pct(v: float | None) -> float | None:
        return None if v is None else round(v * 100, 1)

    return {
        "Variante": name,
        "Puntos etiquetados": ev.n_labeled,
        "Precisión (%)": pct(m.precision),
        "Exhaustividad (%)": pct(m.recall),
        "F1": None if m.f1 is None else round(m.f1, 3),
        "MCC": None if m.mcc is None else round(m.mcc, 3),
        "Exactitud global (%)": pct(m.overall_accuracy),
        "Comisión (%)": pct(m.commission),
        "Omisión (%)": pct(m.omission),
    }


def _ci_row(name: str, intervals: dict[str, tuple[float, float] | None]) -> dict[str, object]:
    def fmt(key: str, scale: float, digits: int) -> str:
        ci = intervals.get(key)
        return "n/d" if ci is None else f"{ci[0] * scale:.{digits}f} – {ci[1] * scale:.{digits}f}"

    return {
        "Variante": name,
        "Precisión (%)": fmt("precision", 100, 1),
        "Exhaustividad (%)": fmt("recall", 100, 1),
        "F1": fmt("f1", 1, 3),
        "MCC": fmt("mcc", 1, 3),
    }


@st.cache_data(show_spinner="Calculando intervalos de confianza (bootstrap)…")
def _intervals(
    samples: tuple[ValidationSample, ...], variant: str, areas: tuple | None, split: str | None
) -> dict[str, tuple[float, float] | None]:
    predictor = predict_a if variant == "A" else predict_b
    return bootstrap_intervals(list(samples), predictor, dict(areas) if areas else None, split)


def _step_results(
    ctx: AppContext, pair: YearPair, samples: list[ValidationSample], design: SampleDesign | None
) -> None:
    labeled = [s for s in samples if s.truth is not None]
    _agreement_section(pair, samples)
    if not labeled:
        st.info(
            "Aún no hay puntos etiquetados como *deslizamiento* o *no deslizamiento*. "
            "Las métricas aparecerán aquí al etiquetar (paso 2)."
        )
        _iou_section(ctx, pair)
        return

    split_choice = st.radio(
        "Puntos a evaluar",
        ("Prueba", "Calibración", "Todos"),
        horizontal=True,
        help="Las métricas finales deben reportarse sobre la partición de prueba.",
    )
    split = {"Prueba": TEST, "Calibración": CALIBRATION, "Todos": None}[split_choice]
    weighted = st.toggle(
        "Ponderar por área de estrato (recomendado)",
        value=design is not None,
        disabled=design is None,
        help="Corrige el sobremuestreo de los estratos detectados (Olofsson et al., 2014).",
    )
    areas = design.stratum_area_km2 if (design and weighted) else None
    ev_a = evaluate(samples, predict_a, areas, split)
    ev_b = evaluate(samples, predict_b, areas, split)

    if ev_b.n_labeled < 30:
        st.warning(
            f"Solo hay {ev_b.n_labeled} puntos etiquetados en esta selección: las métricas son muy "
            "inestables. Se recomiendan al menos 50 por estrato."
        )
    if ev_b.missing_strata:
        st.warning(
            "Estratos sin puntos etiquetados: "
            + ", ".join(h.label for h in ev_b.missing_strata)
            + ". La estimación ponderada queda incompleta."
        )

    table = pd.DataFrame(
        [
            _metrics_row("A · solo cambio espectral", ev_a, weighted),
            _metrics_row("B · cambio + filtros de contexto", ev_b, weighted),
        ]
    )
    st.dataframe(table, hide_index=True, width="stretch")
    area_key = tuple(sorted(areas.items())) if areas else None
    ci_table = pd.DataFrame(
        [
            _ci_row("A · solo cambio espectral", _intervals(tuple(samples), "A", area_key, split)),
            _ci_row(
                "B · cambio + filtros de contexto", _intervals(tuple(samples), "B", area_key, split)
            ),
        ]
    )
    st.markdown("**Intervalos de confianza al 95 %** (bootstrap estratificado, 1 000 réplicas)")
    st.dataframe(ci_table, hide_index=True, width="stretch")
    st.caption(
        "Precisión: de lo detectado, cuánto era deslizamiento. Exhaustividad: de los deslizamientos, "
        "cuántos se detectaron. MCC va de −1 a 1 (no es un porcentaje). Con ponderación, los "
        "valores son estimaciones sobre el área evaluable del cantón."
    )
    st.plotly_chart(charts.variant_comparison_chart(table), width="stretch")

    c1, c2 = st.columns(2)
    for col, name, ev in ((c1, "A", ev_a), (c2, "B", ev_b)):
        m = ev.weighted if weighted and ev.weighted else ev.counts
        unit = "km² estimados" if weighted and ev.weighted else "puntos"
        col.markdown(f"**Matriz de confusión — variante {name}** ({unit})")
        col.table(
            pd.DataFrame(
                {
                    "Referencia: deslizamiento": [round(m.tp, 3), round(m.fn, 3)],
                    "Referencia: no deslizamiento": [round(m.fp, 3), round(m.tn, 3)],
                },
                index=["Detectado", "No detectado"],
            )
        )

    false_positives = [
        s
        for s in labeled
        if (split is None or s.split == split) and s.pred_b and s.label == NOT_LANDSLIDE
    ]
    if false_positives:
        causes = pd.Series([s.cause or "sin causa" for s in false_positives]).value_counts()
        st.markdown("**¿Qué confunde a la variante B?** Causas de sus falsos positivos:")
        st.bar_chart(causes)

    st.download_button(
        "Descargar métricas (CSV)",
        table.to_csv(index=False).encode("utf-8"),
        f"metricas_{pair.year_from}_{pair.year_to}_{split_choice.lower()}.csv",
        "text/csv",
    )

    _calibration_section(ctx, samples, design)
    _iou_section(ctx, pair)


def _calibration_section(
    ctx: AppContext, samples: list[ValidationSample], design: SampleDesign | None
) -> None:
    st.subheader("Calibración de umbrales (partición de calibración)")
    st.caption(
        "Prueba otros umbrales e índices con los puntos de **calibración**; el umbral elegido "
        "se aplica luego en la barra lateral y se evalúa con los de **prueba**. Sin unidad "
        "mínima cartográfica (evaluación por punto)."
    )
    c1, c2 = st.columns(2)
    index = c1.selectbox(
        "Índice de cambio",
        CHANGE_INDICES,
        help="La revisión cita a MSAVI como más sensible en algunos estudios (Lee et al., 2025).",
    )
    with_context = c2.toggle("Con filtros de contexto (variante B)", value=True)
    thresholds = [round(-0.05 - 0.025 * i, 3) for i in range(24)]
    rows = threshold_sweep(
        samples,
        design.stratum_area_km2 if design else None,
        index,
        thresholds,
        with_context,
        ctx.settings.deteccion,
    )
    df = pd.DataFrame(rows)
    if df["n"].max() == 0:
        st.info("No hay puntos etiquetados en la partición de calibración.")
        return
    st.plotly_chart(charts.threshold_sweep_chart(df, index), width="stretch")
    best = df.dropna(subset=["f1"]).sort_values("f1", ascending=False).head(1)
    if not best.empty:
        b = best.iloc[0]
        st.success(
            f"Mejor F1 en calibración: **{b.f1:.3f}** con {index} < **{b.umbral}** "
            f"(precisión {b.precision:.0%}, exhaustividad {b.exhaustividad:.0%})."
        )


def _iou_section(ctx: AppContext, pair: YearPair) -> None:
    st.subheader("Delimitación: IoU con polígonos de referencia")
    st.caption(
        "Si dispone de deslizamientos **delimitados** (inventario oficial, digitalización sobre "
        "imagen de alta resolución o GPS en campo), cárguelos como GeoJSON (EPSG:4326) para medir "
        "cuánto coinciden sus límites con las detecciones: IoU = área común ÷ área total."
    )
    upload = st.file_uploader(
        "Polígonos de referencia (GeoJSON)", type=["geojson", "json"], key="iou_ref"
    )
    if upload is None:
        return
    try:
        reference = json.loads(upload.getvalue())
    except json.JSONDecodeError as exc:
        st.error(f"GeoJSON inválido: {exc}")
        return
    if st.button("Calcular IoU"):
        with st.spinner("Calculando intersecciones en Earth Engine…"):
            result = services.reference_iou(ctx.settings, ctx.aoi_key, pair, reference)
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Variante": v,
                        "IoU": None if r["iou"] is None else round(r["iou"], 3),
                        "Área referencia (ha)": round(r["area_referencia_ha"], 2),
                        "Área detectada (ha)": round(r["area_detectada_ha"], 2),
                        "Área común (ha)": round(r["area_comun_ha"], 2),
                    }
                    for v, r in result.items()
                ]
            ),
            hide_index=True,
            width="stretch",
        )
