"""Etiquetado rápido de las discrepancias B2 vs B2Z (dentro de la pestaña Validación).

Se etiqueta una muestra al azar de los lugares donde B2 y B2Z no coinciden, más algunos controles donde ambas
detectan. Quien etiqueta no ve de qué variante es cada objeto (etiquetado ciego). Teclas:
D / N / I etiquetan y pasan al siguiente · 1–9 causa · ← → moverse · Z deshacer.
"""

from __future__ import annotations

import hashlib
import json

import pandas as pd
import streamlit as st

from deslizamientos.config import PROJECT_ROOT
from deslizamientos.domain import zone_labels as zl
from deslizamientos.domain.quality import Quality, YearPair
from deslizamientos.domain.results import WORLDCOVER_NAMES
from deslizamientos.domain.validation import (
    LANDSLIDE,
    NOT_LANDSLIDE,
    UNCERTAIN,
    Stratum,
    ValidationSample,
)

from ..context import AppContext
from . import validation as val

VALIDATION_DIR = PROJECT_ROOT / "data" / "validacion"
LABEL_PATH = VALIDATION_DIR / "zonas_b2_b2z.csv"
KEY_PATH = VALIDATION_DIR / "zonas_b2_b2z_claves.csv"
META_PATH = VALIDATION_DIR / "zonas_b2_b2z.json"
CUR = "zb_current"
HIST = "zb_history"

VERDICT_TEXT = {
    "B2Z_mejor": "✅ **B2Z es mejor**: no pierde deslizamientos y tiene menos falsas alarmas (o encuentra más sin añadirlas).",
    "B2_mejor": "❌ **B2 es mejor**: B2Z pierde deslizamientos o añade falsas alarmas sin compensarlo.",
    "equivalentes": "➖ **Equivalentes**: en lo etiquetado, las diferencias se anulan.",
    "compromiso": "⚖️ **Compromiso**: B2Z gana en un aspecto y pierde en el otro (ver detalle).",
    "insuficiente": "⏳ **Aún insuficiente**: etiquete al menos 10 puntos.",
}


def available() -> bool:
    return LABEL_PATH.exists() and KEY_PATH.exists()


def _load() -> list[zl.LabelObject]:
    return zl.from_csv(LABEL_PATH.read_text(encoding="utf-8"), KEY_PATH.read_text(encoding="utf-8"))


def _save(objects: list[zl.LabelObject]) -> None:
    LABEL_PATH.write_text(zl.to_label_csv(objects), encoding="utf-8")


def _pair(obj: zl.LabelObject) -> YearPair:
    a, b = obj.pair_years
    return YearPair(a, b, Quality.RELIABLE)


def render(ctx: AppContext) -> None:
    st.markdown(
        "**¿Es B2Z (umbral por zonas) mejor que B2?** Las dos variantes detectan casi lo mismo; "
        "aquí se etiquetan **solo los lugares donde difieren** (y algunos controles). No se muestra "
        "qué variante detectó cada punto, para no sesgar la etiqueta."
    )
    if not available():
        st.info(
            "Aún no hay puntos para etiquetar. Genérelos con:\n\n"
            "`deslizamientos zonas discrepancias`"
        )
        return
    _label_fragment(ctx)
    _results_section()


@st.fragment
def _label_fragment(ctx: AppContext) -> None:
    objects = _load()
    prog = zl.progress(objects)
    st.progress(
        prog["etiquetados"] / max(prog["total"], 1),
        text=f"{prog['etiquetados']} de {prog['total']} puntos etiquetados",
    )
    c1, c2 = st.columns([2, 1])
    interpreter = c1.text_input(
        "Intérprete", value=st.session_state.get("interpreter", ""), key="zb_interpreter"
    )
    st.session_state["interpreter"] = interpreter
    only_pending = c2.toggle("Solo pendientes", value=True, key="zb_only_pending")

    ordered = sorted(objects, key=lambda o: hashlib.sha256(o.id.encode()).hexdigest())
    pool = [o for o in ordered if o.label is None] if only_pending else ordered
    if not pool:
        st.success("¡Todo etiquetado! Abra *Resultados B2 vs B2Z* abajo.")
        return
    ids = [o.id for o in pool]
    current = st.session_state.get(CUR)
    if current not in ids:
        current = ids[0]
    idx = ids.index(current)
    obj = pool[idx]
    pair = _pair(obj)
    sample = ValidationSample(id=obj.id, lat=obj.lat, lon=obj.lon, stratum=Stratum.NONE)

    left, right = st.columns([3, 1])
    with left:
        st.caption(
            f"Par **{pair.label}**: busque un cambio en el **centro** de las imágenes entre "
            f"{pair.year_from} y {pair.year_to}. El punto marca un píxel de 10 m: fíjese en lo que hay justo ahí."
        )
        wayback_note = val._images(ctx, pair, sample)
    with right:
        st.markdown(f"**{obj.id}** · {idx + 1} de {len(pool)}")
        st.caption(f"({obj.lat:.5f}, {obj.lon:.5f})")
        lc = WORLDCOVER_NAMES.get(int(obj.landcover or 0), "—")
        st.caption(f"Pendiente {val._fmt(obj.slope, 0)}° · {val._fmt(obj.elevation, 0)} m · {lc}")
        val._cause_buttons(sample)
        st.text_input("Notas (opcional)", key=f"zb_notes_{obj.id}")
        nav = {"ids": ids, "idx": idx, "only_pending": only_pending}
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
                key=f"zb_btn_{key}",
                on_click=_on_label,
                kwargs={**nav, "obj_id": obj.id, "wayback_note": wayback_note, "label": label},
            )
        n1, n2, n3 = st.columns(3)
        n1.button(
            "←",
            help="Anterior [←]",
            width="stretch",
            shortcut="Left",
            key="zb_prev",
            disabled=idx == 0,
            on_click=_go_to,
            args=(ids[idx - 1] if idx else None,),
        )
        n2.button(
            "→",
            help="Saltar [→]",
            width="stretch",
            shortcut="Right",
            key="zb_next",
            disabled=idx + 1 >= len(ids),
            on_click=_go_to,
            args=(ids[idx + 1] if idx + 1 < len(ids) else None,),
        )
        n3.button(
            "↶",
            help="Deshacer la última etiqueta [Z]",
            width="stretch",
            shortcut="Z",
            key="zb_undo",
            disabled=not st.session_state.get(HIST),
            on_click=_on_undo,
        )
        if obj.label:
            st.caption(f"Etiqueta actual: **{val.LABEL_TEXT[obj.label]}** · {obj.cause}")
        st.caption(
            "Teclas: **D / N / I** etiquetan y pasan al siguiente · **1–9** causa · "
            "**← →** moverse · **Z** deshacer. (Fuera de los cuadros de texto.)"
        )
    with st.expander("¿Cómo etiquetar?"):
        st.markdown(
            "- **Deslizamiento**: en el centro aparece una cicatriz en ladera (suelo o roca "
            "expuestos, forma alargada pendiente abajo) que no estaba *antes*.\n"
            "- **No es deslizamiento**: no hay cambio, o es otra cosa (cultivo, tala, quema, vía, "
            "nube, sombra…): elija la **causa** antes de etiquetar.\n"
            "- **Incierto**: no se puede decidir (sin imagen posterior, nubes…). Mejor que adivinar."
        )


def _go_to(obj_id: str | None) -> None:
    if obj_id:
        st.session_state[CUR] = obj_id


def _on_label(
    ids: list[str], idx: int, only_pending: bool, obj_id: str, wayback_note: str, label: str
) -> None:
    objects = _load()
    cause = st.session_state.get("label_cause", val.DEFAULT_CAUSE)
    if label == LANDSLIDE and cause == val.DEFAULT_CAUSE:
        cause = "deslizamiento"
    notes = st.session_state.get(f"zb_notes_{obj_id}", "").strip()
    text = " | ".join(t for t in (notes, wayback_note) if t)
    interpreter = st.session_state.get("zb_interpreter", "")
    _save([o.labeled(label, cause, interpreter, text) if o.id == obj_id else o for o in objects])
    st.session_state.setdefault(HIST, []).append(obj_id)
    if idx + 1 < len(ids):
        st.session_state[CUR] = ids[idx + 1]
    elif only_pending and idx > 0:
        st.session_state[CUR] = ids[idx - 1]


def _on_undo() -> None:
    hist = st.session_state.get(HIST, [])
    if not hist:
        return
    last = hist.pop()
    _save([o.labeled(None) if o.id == last else o for o in _load()])
    st.session_state[CUR] = last


def _m2(v: float) -> str:
    return f"{v / 10_000:.2f} ha"


def _ci(ci: tuple[float, float] | None) -> str:
    return "—" if ci is None else f"[{ci[0] / 10_000:+.2f}; {ci[1] / 10_000:+.2f}] ha"


def _areas() -> dict[str, dict[str, dict[int, float]]]:
    if not META_PATH.exists():
        return {}
    raw = json.loads(META_PATH.read_text(encoding="utf-8")).get("areas_m2", {})
    return {
        p: {s: {int(z): float(v) for z, v in d.items()} for s, d in sd.items()}
        for p, sd in raw.items()
    }


def _results_section() -> None:
    objects = _load()
    prog = zl.progress(objects)
    areas = _areas()
    with st.expander("Resultados B2 vs B2Z", expanded=prog["pendientes"] == 0):
        if prog["pendientes"] and not st.toggle(
            "Ver resultados parciales (mejor al terminar, para no sesgar el etiquetado)",
            value=False,
            key="zb_show_partial",
        ):
            return
        comp = zl.compare(objects, areas)
        st.markdown(VERDICT_TEXT[comp.verdict])
        c1, c2 = st.columns(2)
        c1.metric(
            "Deslizamientos netos que gana B2Z",
            _m2(comp.delta_tp_m2),
            help="Positivo = B2Z encuentra más.",
        )
        c1.caption(f"IC95 {_ci(comp.delta_tp_ci)}")
        c2.metric(
            "Falsas alarmas netas que añade B2Z",
            _m2(comp.delta_fp_m2),
            delta_color="inverse",
            help="Negativo = B2Z tiene menos falsas alarmas.",
        )
        c2.caption(f"IC95 {_ci(comp.delta_fp_ci)}")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Lo que B2Z…": "añade (solo B2Z)",
                        "es deslizamiento": _m2(comp.gained_tp_m2),
                        "no es deslizamiento": _m2(comp.added_fp_m2),
                    },
                    {
                        "Lo que B2Z…": "quita (solo B2)",
                        "es deslizamiento": _m2(comp.lost_tp_m2),
                        "no es deslizamiento": _m2(comp.removed_fp_m2),
                    },
                ]
            ),
            hide_index=True,
            width="stretch",
        )
        shared = "—" if comp.shared_precision is None else f"{comp.shared_precision:.0%}"
        st.caption(
            f"{comp.n_labeled} puntos en discrepancia etiquetados · {comp.n_uncertain} inciertos "
            f"(excluidos) · precisión en los controles donde ambas detectan: {shared} "
            f"({comp.n_controls} controles). Área donde B2Z añade: {_m2(comp.area_added_m2)}; "
            f"donde quita: {_m2(comp.area_removed_m2)}. Cada valor es área × fracción de puntos "
            "etiquetados como deslizamiento en ese grupo (Olofsson et al., 2014)."
        )
        rows = []
        for key, name in (("pair", "Par"), ("zone", "Zona")):
            for k, c in zl.by_group(objects, areas, key).items():
                rows.append(
                    {
                        "Grupo": f"{name} {k}",
                        "Etiquetados": c.n_labeled,
                        "ΔTP (gana B2Z)": _m2(c.delta_tp_m2),
                        "ΔFP (añade B2Z)": _m2(c.delta_fp_m2),
                        "Veredicto": c.verdict,
                    }
                )
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        if META_PATH.exists():
            meta = json.loads(META_PATH.read_text(encoding="utf-8"))
            st.caption(
                f"Puntos generados el {meta.get('generado_utc', '—')} · pares {', '.join(meta.get('pares', []))}."
            )
