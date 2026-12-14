"""Servicios de validación: 4 campañas, etiquetado ciego atómico con bloqueo, deshacer, kappa e IoU."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from filelock import FileLock

from deslizamientos.config import PROJECT_ROOT, Settings
from deslizamientos.domain import agreement
from deslizamientos.domain import zone_labels as zl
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
from deslizamientos.gee import validation as gee_validation

from . import gee_slot
from .contexto import get_analysis, pair_settings
from .deteccion import stratum_areas

VALIDATION_DIR = PROJECT_ROOT / "data" / "validacion"

# Títulos legibles de las campañas conocidas
_CAMPAIGN_TITLES = {
    "muestra_2019_2020": "Muestra A/B (2019→2020)",
    "muestra_confirmacion_v2_2019_2020": "Confirmación v2 (2019→2020)",
    "muestra_episodio_20240102": "Episodio 2024-01-02",
    "zonas_b2_b2z": "Discrepancias B2 vs B2Z (zonas)",
}

_VERSION_LOCK = threading.Lock()
_POINT_VERSIONS: dict[tuple[str, str], int] = {}
_UNDO_HISTORY: dict[tuple[str, str], list[dict[str, Any]]] = {}


class LabelConflictError(RuntimeError):
    """Conflicto de edición concurrente (HTTP 409 conflicto_etiqueta)."""

    def __init__(self, point_id: str, expected: int, actual: int) -> None:
        self.point_id = point_id
        self.expected = expected
        self.actual = actual
        super().__init__(
            f"El punto {point_id} fue modificado en otra pestaña (versión esperada {expected}, actual {actual})."
        )


class CampaignNotFoundError(FileNotFoundError):
    pass


def _version_key(campana: str, point_id: str) -> tuple[str, str]:
    return (campana, point_id)


def _get_version(campana: str, point_id: str, has_label: bool) -> int:
    with _VERSION_LOCK:
        k = _version_key(campana, point_id)
        if k not in _POINT_VERSIONS:
            _POINT_VERSIONS[k] = 1 if has_label else 0
        return _POINT_VERSIONS[k]


def _bump_version(campana: str, point_id: str, current: int) -> int:
    with _VERSION_LOCK:
        k = _version_key(campana, point_id)
        nxt = current + 1
        _POINT_VERSIONS[k] = nxt
        return nxt


def reset_runtime_state() -> None:
    """Reinicia contadores de versión e historial en memoria (útil en pruebas)."""
    with _VERSION_LOCK:
        _POINT_VERSIONS.clear()
        _UNDO_HISTORY.clear()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _pair_from_stem(stem: str) -> str:
    m = re.search(r"(\d{4})_(\d{4})$", stem)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    if "20240102" in stem:
        return "2023-2024"
    if stem == "zonas_b2_b2z":
        return "2019-2025"
    return "2019-2020"


def _campaign_files(campana: str, validation_dir: Path = VALIDATION_DIR) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", campana):
        raise CampaignNotFoundError(f"Campaña inválida: {campana}")
    if campana == "zonas_b2_b2z":
        csv_path = validation_dir / "zonas_b2_b2z.csv"
        key_path = validation_dir / "zonas_b2_b2z_claves.csv"
        json_path = validation_dir / "zonas_b2_b2z.json"
        if not csv_path.exists() or not key_path.exists():
            raise CampaignNotFoundError("Campaña zonas_b2_b2z no disponible.")
        return {
            "id": campana,
            "tipo": "zonas",
            "csv": csv_path,
            "claves": key_path,
            "json": json_path,
            "rev2": validation_dir / "zonas_b2_b2z_revision2.csv",
            "lock": validation_dir / ".zonas_b2_b2z.lock",
        }
    csv_path = validation_dir / f"{campana}.csv"
    if not csv_path.exists():
        raise CampaignNotFoundError(f"No existe la campaña {campana}.")
    return {
        "id": campana,
        "tipo": "muestra",
        "csv": csv_path,
        "claves": None,
        "json": validation_dir / f"{campana}.json",
        "rev2": validation_dir / f"{campana}_revision2.csv",
        "lock": validation_dir / f".{campana}.lock",
    }


def list_campaigns(
    settings: Settings, validation_dir: Path = VALIDATION_DIR
) -> list[dict[str, Any]]:
    """Lista todas las campañas disponibles en ``data/validacion/`` con su progreso."""
    if not validation_dir.exists():
        return []

    found_ids: list[str] = []
    for p in sorted(validation_dir.glob("*.csv")):
        stem = p.stem
        if stem.endswith(("_claves", "_revision2")):
            continue
        if stem == "zonas_b2_b2z" and not (validation_dir / "zonas_b2_b2z_claves.csv").exists():
            continue
        found_ids.append(stem)

    # Orden canónico: las 4 campañas conocidas primero
    order = list(_CAMPAIGN_TITLES.keys())
    found_ids.sort(key=lambda s: (order.index(s) if s in order else 999, s))

    out: list[dict[str, Any]] = []
    for cid in found_ids:
        info = _campaign_files(cid, validation_dir)
        meta: dict[str, Any] = {}
        if info["json"].exists():
            try:
                meta = json.loads(info["json"].read_text(encoding="utf-8"))
            except Exception:
                meta = {}

        if info["tipo"] == "zonas":
            objs = zl.from_csv(
                info["csv"].read_text(encoding="utf-8-sig"),
                info["claves"].read_text(encoding="utf-8-sig"),
            )
            prog = zl.progress(objs)
            interpretes = sorted({o.interpreter for o in objs if o.interpreter})
            par_str = "2019-2025"
            locked = True
            diffs: list[str] = []
        else:
            samples = samples_from_csv(info["csv"].read_text(encoding="utf-8-sig"))
            prog = labeling_progress(samples)
            interpretes = sorted({s.interpreter for s in samples if s.interpreter})
            par_raw = (meta.get("diseno") or {}).get("pair_label")
            par_str = par_raw.replace("→", "-") if par_raw else _pair_from_stem(cid)
            d = read_method_differences(info["json"], settings) if info["json"].exists() else None
            locked = d is not None and len(d) == 0
            diffs = d or []

        rev2_count = 0
        if info["rev2"].exists():
            try:
                rev2_count = len(agreement.parse_second_labels(info["rev2"].read_text(encoding="utf-8-sig")))
            except Exception:
                rev2_count = 0

        out.append(
            {
                "id": cid,
                "nombre": _CAMPAIGN_TITLES.get(cid, cid.replace("_", " ").capitalize()),
                "tipo": info["tipo"],
                "par": par_str,
                "total": prog["total"],
                "etiquetados": prog["etiquetados"],
                "pendientes": prog["pendientes"],
                "progreso_pct": round(100.0 * prog["etiquetados"] / max(prog["total"], 1), 1),
                "interpretes": interpretes,
                "fecha": meta.get("generado_utc"),
                "metodo_congelado": locked,
                "diferencias_metodo": diffs,
                "segunda_revision_etiquetados": rev2_count,
            }
        )
    return out


def _blind_order_key(point_id: str) -> str:
    return hashlib.sha256(point_id.encode("utf-8")).hexdigest()


def get_blind_points(
    campana: str,
    *,
    only_pending: bool = True,
    validation_dir: Path = VALIDATION_DIR,
) -> dict[str, Any]:
    """Devuelve los puntos en orden barajado **ciego**: NUNCA incluye estrato, zona ni variante."""
    info = _campaign_files(campana, validation_dir)
    items: list[dict[str, Any]] = []

    if info["tipo"] == "zonas":
        # Solo leemos el archivo ciego (nunca tocamos zonas_b2_b2z_claves.csv aquí)
        objs = zl.from_csv(
            info["csv"].read_text(encoding="utf-8-sig"),
            info["claves"].read_text(encoding="utf-8-sig"),
        )
        prog = zl.progress(objs)
        ordered = sorted(objs, key=lambda o: _blind_order_key(o.id))
        for o in ordered:
            if only_pending and o.label is not None:
                continue
            lc = o.landcover
            items.append(
                {
                    "id": o.id,
                    "par": o.pair.replace("→", "-"),
                    "lat": round(o.lat, 6),
                    "lon": round(o.lon, 6),
                    "pendiente_deg": o.slope,
                    "altitud_m": o.elevation,
                    "cobertura_codigo": lc,
                    "cobertura_nombre": WORLDCOVER_NAMES.get(int(lc or -1), "—"),
                    "etiqueta": o.label,
                    "causa": o.cause,
                    "interprete": o.interpreter,
                    "notas": o.notes,
                    "version": _get_version(campana, o.id, o.label is not None),
                }
            )
    else:
        samples = samples_from_csv(info["csv"].read_text(encoding="utf-8-sig"))
        prog = labeling_progress(samples)
        par_str = _pair_from_stem(campana)
        ordered = sorted(samples, key=lambda s: _blind_order_key(s.id))
        for s in ordered:
            if only_pending and s.label is not None:
                continue
            lc_raw = s.attrs.get("landcover")
            lc = round(float(lc_raw)) if lc_raw is not None else None
            slope_raw = s.attrs.get("slope")
            elev_raw = s.attrs.get("elevation")
            items.append(
                {
                    "id": s.id,
                    "par": (getattr(s, "pair", None) or getattr(s, "pair_label", None) or par_str).replace("→", "-"),
                    "lat": round(s.lat, 6),
                    "lon": round(s.lon, 6),
                    "pendiente_deg": None if slope_raw is None else round(float(slope_raw), 1),
                    "altitud_m": None if elev_raw is None else round(float(elev_raw), 0),
                    "cobertura_codigo": lc,
                    "cobertura_nombre": WORLDCOVER_NAMES.get(lc if lc is not None else -1, "—"),
                    "etiqueta": s.label,
                    "causa": s.cause,
                    "interprete": s.interpreter,
                    "notas": s.notes,
                    "version": _get_version(campana, s.id, s.label is not None),
                }
            )

    return {
        "campana": campana,
        "tipo": info["tipo"],
        "progreso": prog,
        "causas": list(CAUSES),
        "puntos": items,
    }


def save_label(
    campana: str,
    point_id: str,
    *,
    etiqueta: str | None,
    causa: str = "",
    interprete: str = "",
    notas: str = "",
    version: int | None = None,
    validation_dir: Path = VALIDATION_DIR,
) -> dict[str, Any]:
    """Guarda una etiqueta de forma atómica con bloqueo de archivo y control de concurrencia."""
    info = _campaign_files(campana, validation_dir)
    if etiqueta is not None and etiqueta not in (LANDSLIDE, NOT_LANDSLIDE, UNCERTAIN):
        raise ValueError(f"Etiqueta inválida: {etiqueta!r}")

    clean_cause = causa.strip()
    if etiqueta == LANDSLIDE and (not clean_cause or clean_cause == "sin cambio visible"):
        clean_cause = "deslizamiento"

    lock = FileLock(str(info["lock"]), timeout=15)
    with lock:
        if info["tipo"] == "zonas":
            objs = zl.from_csv(
                info["csv"].read_text(encoding="utf-8-sig"),
                info["claves"].read_text(encoding="utf-8-sig"),
            )
            target = next((o for o in objs if o.id == point_id), None)
            if target is None:
                raise KeyError(f"Punto {point_id} no encontrado en {campana}.")
            cur_ver = _get_version(campana, point_id, target.label is not None)
            if version is not None and version != cur_ver:
                raise LabelConflictError(point_id, version, cur_ver)

            prev = {
                "id": target.id,
                "etiqueta": target.label,
                "causa": target.cause,
                "interprete": target.interpreter,
                "notas": target.notes,
            }
            updated_objs = [
                o.labeled(etiqueta, clean_cause, interprete.strip(), notas.strip())
                if o.id == point_id
                else o
                for o in objs
            ]
            _atomic_write_text(info["csv"], zl.to_label_csv(updated_objs))
            new_ver = _bump_version(campana, point_id, cur_ver)
            prog = zl.progress(updated_objs)
            saved_obj = next(o for o in updated_objs if o.id == point_id)
            point_payload = {
                "id": saved_obj.id,
                "par": saved_obj.pair.replace("→", "-"),
                "lat": round(saved_obj.lat, 6),
                "lon": round(saved_obj.lon, 6),
                "pendiente_deg": saved_obj.slope,
                "altitud_m": saved_obj.elevation,
                "cobertura_codigo": saved_obj.landcover,
                "cobertura_nombre": WORLDCOVER_NAMES.get(int(saved_obj.landcover or -1), "—"),
                "etiqueta": saved_obj.label,
                "causa": saved_obj.cause,
                "interprete": saved_obj.interpreter,
                "notas": saved_obj.notes,
                "version": new_ver,
            }
        else:
            samples = samples_from_csv(info["csv"].read_text(encoding="utf-8-sig"))
            target_s = next((s for s in samples if s.id == point_id), None)
            if target_s is None:
                raise KeyError(f"Punto {point_id} no encontrado en {campana}.")
            cur_ver = _get_version(campana, point_id, target_s.label is not None)
            if version is not None and version != cur_ver:
                raise LabelConflictError(point_id, version, cur_ver)

            prev = {
                "id": target_s.id,
                "etiqueta": target_s.label,
                "causa": target_s.cause,
                "interprete": target_s.interpreter,
                "notas": target_s.notes,
            }
            updated_samples = [
                s.labeled(etiqueta, clean_cause, interprete.strip(), notas.strip())
                if s.id == point_id
                else s
                for s in samples
            ]
            _atomic_write_text(info["csv"], samples_to_csv(updated_samples))
            new_ver = _bump_version(campana, point_id, cur_ver)
            prog = labeling_progress(updated_samples)
            saved_s = next(s for s in updated_samples if s.id == point_id)
            lc_raw = saved_s.attrs.get("landcover")
            lc = round(float(lc_raw)) if lc_raw is not None else None
            slope_raw = saved_s.attrs.get("slope")
            elev_raw = saved_s.attrs.get("elevation")
            point_payload = {
                "id": saved_s.id,
                "par": (
                    getattr(saved_s, "pair", None)
                    or getattr(saved_s, "pair_label", None)
                    or _pair_from_stem(campana)
                ).replace("→", "-"),
                "lat": round(saved_s.lat, 6),
                "lon": round(saved_s.lon, 6),
                "pendiente_deg": None if slope_raw is None else round(float(slope_raw), 1),
                "altitud_m": None if elev_raw is None else round(float(elev_raw), 0),
                "cobertura_codigo": lc,
                "cobertura_nombre": WORLDCOVER_NAMES.get(lc if lc is not None else -1, "—"),
                "etiqueta": saved_s.label,
                "causa": saved_s.cause,
                "interprete": saved_s.interpreter,
                "notas": saved_s.notes,
                "version": new_ver,
            }

        with _VERSION_LOCK:
            _UNDO_HISTORY.setdefault((campana, interprete.strip()), []).append(prev)

    return {"punto": point_payload, "progreso": prog}


def undo_last_label(
    campana: str,
    *,
    interprete: str = "",
    validation_dir: Path = VALIDATION_DIR,
) -> dict[str, Any]:
    """Revierte la última etiqueta guardada por el intérprete en ``campana``."""
    with _VERSION_LOCK:
        stack = _UNDO_HISTORY.get((campana, interprete.strip()), [])
        if not stack:
            raise ValueError("No hay acciones recientes para deshacer.")
        prev = stack.pop()

    # Aplicar el estado previo sin registrar un nuevo elemento en el historial
    info = _campaign_files(campana, validation_dir)
    lock = FileLock(str(info["lock"]), timeout=15)
    with lock:
        pid = prev["id"]
        if info["tipo"] == "zonas":
            objs = zl.from_csv(
                info["csv"].read_text(encoding="utf-8-sig"),
                info["claves"].read_text(encoding="utf-8-sig"),
            )
            cur = next(o for o in objs if o.id == pid)
            cur_ver = _get_version(campana, pid, cur.label is not None)
            updated = [
                o.labeled(prev["etiqueta"], prev["causa"], prev["interprete"], prev["notas"])
                if o.id == pid
                else o
                for o in objs
            ]
            _atomic_write_text(info["csv"], zl.to_label_csv(updated))
            new_ver = _bump_version(campana, pid, cur_ver)
            prog = zl.progress(updated)
            restored = next(o for o in updated if o.id == pid)
            payload = {
                "id": restored.id,
                "par": restored.pair.replace("→", "-"),
                "lat": round(restored.lat, 6),
                "lon": round(restored.lon, 6),
                "pendiente_deg": restored.slope,
                "altitud_m": restored.elevation,
                "cobertura_codigo": restored.landcover,
                "cobertura_nombre": WORLDCOVER_NAMES.get(int(restored.landcover or -1), "—"),
                "etiqueta": restored.label,
                "causa": restored.cause,
                "interprete": restored.interpreter,
                "notas": restored.notes,
                "version": new_ver,
            }
        else:
            samples = samples_from_csv(info["csv"].read_text(encoding="utf-8-sig"))
            cur_s = next(s for s in samples if s.id == pid)
            cur_ver = _get_version(campana, pid, cur_s.label is not None)
            updated_s = [
                s.labeled(prev["etiqueta"], prev["causa"], prev["interprete"], prev["notas"])
                if s.id == pid
                else s
                for s in samples
            ]
            _atomic_write_text(info["csv"], samples_to_csv(updated_s))
            new_ver = _bump_version(campana, pid, cur_ver)
            prog = labeling_progress(updated_s)
            restored_s = next(s for s in updated_s if s.id == pid)
            lc_raw = restored_s.attrs.get("landcover")
            lc = round(float(lc_raw)) if lc_raw is not None else None
            payload = {
                "id": restored_s.id,
                "par": (
                    getattr(restored_s, "pair", None)
                    or getattr(restored_s, "pair_label", None)
                    or _pair_from_stem(campana)
                ).replace("→", "-"),
                "lat": round(restored_s.lat, 6),
                "lon": round(restored_s.lon, 6),
                "pendiente_deg": restored_s.attrs.get("slope"),
                "altitud_m": restored_s.attrs.get("elevation"),
                "cobertura_codigo": lc,
                "cobertura_nombre": WORLDCOVER_NAMES.get(lc if lc is not None else -1, "—"),
                "etiqueta": restored_s.label,
                "causa": restored_s.cause,
                "interprete": restored_s.interpreter,
                "notas": restored_s.notes,
                "version": new_ver,
            }
    return {"punto": payload, "progreso": prog}


def import_labels_csv(
    campana: str, csv_text: str, validation_dir: Path = VALIDATION_DIR
) -> dict[str, Any]:
    """Importa etiquetas desde un CSV (p. ej. Google Earth Pro) con bloqueo atómico."""
    info = _campaign_files(campana, validation_dir)
    if info["tipo"] != "muestra":
        raise ValidationError("La importación de CSV de Google Earth aplica a muestras A/B.")
    imported = {s.id: s for s in samples_from_csv(csv_text)}
    lock = FileLock(str(info["lock"]), timeout=15)
    with lock:
        samples = samples_from_csv(info["csv"].read_text(encoding="utf-8-sig"))
        merged = []
        n_updated = 0
        for s in samples:
            imp = imported.get(s.id)
            if imp and imp.label:
                merged.append(s.labeled(imp.label, imp.cause, imp.interpreter, imp.notes))
                cur_v = _get_version(campana, s.id, s.label is not None)
                _bump_version(campana, s.id, cur_v)
                n_updated += 1
            else:
                merged.append(s)
        _atomic_write_text(info["csv"], samples_to_csv(merged))
        prog = labeling_progress(merged)
    return {"importadas": n_updated, "progreso": prog}


def campaign_results(
    campana: str,
    settings: Settings,
    *,
    particion: str = "prueba",
    ponderado: bool = True,
    indice_calibracion: str = "dNDVI",
    con_contexto: bool = True,
    validation_dir: Path = VALIDATION_DIR,
) -> dict[str, Any]:
    """Calcula métricas completas de una campaña (A/B o B2 vs B2Z)."""
    info = _campaign_files(campana, validation_dir)
    if info["tipo"] == "zonas":
        objs = zl.from_csv(
            info["csv"].read_text(encoding="utf-8-sig"),
            info["claves"].read_text(encoding="utf-8-sig"),
        )
        prog = zl.progress(objs)
        raw_areas = (
            json.loads(info["json"].read_text(encoding="utf-8")).get("areas_m2", {})
            if info["json"].exists()
            else {}
        )
        areas = {
            p: {s: {int(z): float(v) for z, v in d.items()} for s, d in sd.items()}
            for p, sd in raw_areas.items()
        }
        comp = zl.compare(objs, areas)

        def _comp_dict(c: zl.Comparison) -> dict[str, Any]:
            return {
                "veredicto": c.verdict,
                "n_etiquetados": c.n_labeled,
                "n_inciertos": c.n_uncertain,
                "n_controles": c.n_controls,
                "precision_compartida": None
                if c.shared_precision is None
                else round(c.shared_precision, 4),
                "area_anadida_ha": round(c.area_added_m2 / 1e4, 3),
                "area_quitada_ha": round(c.area_removed_m2 / 1e4, 3),
                "ganados_tp_ha": round(c.gained_tp_m2 / 1e4, 3),
                "anadidos_fp_ha": round(c.added_fp_m2 / 1e4, 3),
                "perdidos_tp_ha": round(c.lost_tp_m2 / 1e4, 3),
                "eliminados_fp_ha": round(c.removed_fp_m2 / 1e4, 3),
                "delta_tp_ha": round(c.delta_tp_m2 / 1e4, 3),
                "delta_fp_ha": round(c.delta_fp_m2 / 1e4, 3),
                "delta_tp_ic95_ha": (
                    [round(c.delta_tp_ci[0] / 1e4, 3), round(c.delta_tp_ci[1] / 1e4, 3)]
                    if c.delta_tp_ci
                    else None
                ),
                "delta_fp_ic95_ha": (
                    [round(c.delta_fp_ci[0] / 1e4, 3), round(c.delta_fp_ci[1] / 1e4, 3)]
                    if c.delta_fp_ci
                    else None
                ),
            }

        por_par = [
            {"grupo": k, **_comp_dict(c)} for k, c in zl.by_group(objs, areas, "pair").items()
        ]
        por_zona = [
            {"grupo": str(k), **_comp_dict(c)} for k, c in zl.by_group(objs, areas, "zone").items()
        ]
        return {
            "campana": campana,
            "tipo": "zonas",
            "progreso": prog,
            "comparacion": _comp_dict(comp),
            "por_par": por_par,
            "por_zona": por_zona,
        }

    samples = samples_from_csv(info["csv"].read_text(encoding="utf-8-sig"))
    design = (
        SampleDesign.from_json(info["json"].read_text(encoding="utf-8"))
        if info["json"].exists()
        else None
    )
    prog = labeling_progress(samples)
    split = {"prueba": TEST, "calibracion": CALIBRATION, "todas": None}.get(particion, TEST)
    areas = design.stratum_area_km2 if (design and ponderado) else None

    variants_out = []
    for var_name, pred in (("A", predict_a), ("B", predict_b)):
        ev = evaluate(samples, pred, areas, split)
        m = (ev.weighted if (ponderado and ev.weighted) else ev.counts)
        ci = bootstrap_intervals(samples, pred, areas, split, n_boot=500) if ev.n_labeled >= 2 else {}
        variants_out.append(
            {
                "variante": var_name,
                "n": ev.n_labeled,
                "precision": None if m.precision is None else round(m.precision, 4),
                "exhaustividad": None if m.recall is None else round(m.recall, 4),
                "f1": None if m.f1 is None else round(m.f1, 4),
                "mcc": None if m.mcc is None else round(m.mcc, 4),
                "exactitud": None if m.overall_accuracy is None else round(m.overall_accuracy, 4),
                "comision": None if m.commission is None else round(m.commission, 4),
                "omision": None if m.omission is None else round(m.omission, 4),
                "ic95": {
                    k: ([round(v[0], 4), round(v[1], 4)] if v else None) for k, v in ci.items()
                },
                "matriz_confusion": {
                    "tp": round(m.tp, 4),
                    "fp": round(m.fp, 4),
                    "fn": round(m.fn, 4),
                    "tn": round(m.tn, 4),
                    "unidad": "km2" if (ponderado and ev.weighted) else "puntos",
                },
                "estratos_faltantes": [h.label for h in ev.missing_strata],
            }
        )

    # Causas de falsos positivos de variante B
    fp_causes: dict[str, int] = {}
    for s in samples:
        if (split is None or s.split == split) and s.pred_b and s.label == NOT_LANDSLIDE:
            c = s.cause or "sin causa"
            fp_causes[c] = fp_causes.get(c, 0) + 1
    causas_fp = [
        {"causa": k, "conteo": v}
        for k, v in sorted(fp_causes.items(), key=lambda kv: kv[1], reverse=True)
    ]

    # Barrido de calibración de umbrales (partición de calibración)
    idx_name = indice_calibracion if indice_calibracion in CHANGE_INDICES else "dNDVI"
    thresholds = [round(-0.05 - 0.025 * i, 3) for i in range(24)]
    calibracion = threshold_sweep(
        samples,
        design.stratum_area_km2 if design else None,
        idx_name,
        thresholds,
        con_contexto,
        settings.deteccion,
    )

    return {
        "campana": campana,
        "tipo": "muestra",
        "progreso": prog,
        "particion": particion,
        "ponderado": bool(ponderado and design is not None),
        "variantes": variants_out,
        "causas_fp": causas_fp,
        "calibracion": {
            "indice": idx_name,
            "indices_disponibles": list(CHANGE_INDICES),
            "con_contexto": con_contexto,
            "filas": calibracion,
        },
        "advertencia_muestra": (
            "La exhaustividad ponderada por área depende de pocos deslizamientos en el estrato "
            "'ninguna variante' (99,5 % del cantón); complemente con el contraste SNGR."
        ),
    }


def campaign_kappa(
    campana: str, validation_dir: Path = VALIDATION_DIR
) -> dict[str, Any]:
    """Acuerdo entre intérpretes (kappa de Cohen) y estado de la segunda revisión."""
    info = _campaign_files(campana, validation_dir)
    if info["tipo"] != "muestra":
        return {
            "campana": campana,
            "disponible": False,
            "n_objetivo": 0,
            "n_completados": 0,
            "reporte": None,
        }
    samples = samples_from_csv(info["csv"].read_text(encoding="utf-8-sig"))
    target_ids = agreement.double_review_ids(samples)
    rev_path: Path = info["rev2"]
    if not rev_path.exists():
        return {
            "campana": campana,
            "disponible": False,
            "n_objetivo": len(target_ids),
            "n_completados": 0,
            "reporte": None,
        }
    second = agreement.parse_second_labels(rev_path.read_text(encoding="utf-8-sig"))
    rep = agreement.agreement_report(samples, second)
    return {
        "campana": campana,
        "disponible": True,
        "n_objetivo": len(target_ids),
        "n_completados": len(second),
        "reporte": {
            k: {
                "n": ag.n,
                "acuerdo_observado": None if ag.observed is None else round(ag.observed, 4),
                "kappa": None if ag.kappa is None else round(ag.kappa, 4),
                "fuerza": ag.strength,
            }
            for k, ag in rep.items()
        },
    }


def save_second_review_csv(
    campana: str, csv_text: str, validation_dir: Path = VALIDATION_DIR
) -> dict[str, Any]:
    info = _campaign_files(campana, validation_dir)
    parsed = agreement.parse_second_labels(csv_text)
    _atomic_write_text(info["rev2"], csv_text)
    return {"guardadas": len(parsed), "kappa": campaign_kappa(campana, validation_dir)}


def blind_second_review_export(
    campana: str, fmt: str = "csv", validation_dir: Path = VALIDATION_DIR
) -> tuple[bytes, str, str]:
    info = _campaign_files(campana, validation_dir)
    samples = samples_from_csv(info["csv"].read_text(encoding="utf-8-sig"))
    ids = agreement.double_review_ids(samples)
    if fmt == "kml":
        return (
            agreement.blind_kml(samples, ids, f"Revisión 2 · {campana}").encode("utf-8"),
            "application/vnd.google-earth.kml+xml",
            f"revision2_{campana}.kml",
        )
    return (
        agreement.blind_csv(samples, ids).encode("utf-8"),
        "text/csv; charset=utf-8",
        f"revision2_{campana}.csv",
    )


def draw_sample(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    n_per_stratum: dict[Stratum, int],
    seed: int,
    block_km: float,
    test_fraction: float,
) -> tuple[list[ValidationSample], SampleDesign]:
    """Muestra estratificada nueva (modo investigador)."""
    s = pair_settings(settings)
    analysis = get_analysis(s, aoi_key)
    with gee_slot():
        samples = gee_validation.stratified_sample(
            analysis.pair_change(pair),
            analysis.terrain,
            analysis.pair_confounders(pair),
            analysis.aoi,
            n_per_stratum,
            pair.label,
            seed=seed,
            block_km=block_km,
            test_fraction=test_fraction,
        )
    design = SampleDesign(
        pair_label=pair.label,
        stratum_area_km2=stratum_areas(s, aoi_key, pair),
        n_requested=n_per_stratum,
        seed=seed,
        block_km=block_km,
        test_fraction=test_fraction,
    )
    return samples, design


def create_campaign(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    *,
    prefijo: str = "muestra_investigador",
    n_both: int = 60,
    n_a: int = 40,
    n_none: int = 60,
    seed: int = 42,
    block_km: float = 5.0,
    test_fraction: float = 0.5,
    validation_dir: Path = VALIDATION_DIR,
) -> dict[str, Any]:
    clean_prefix = re.sub(r"[^a-zA-Z0-9_-]+", "_", prefijo.strip()) or "muestra_nueva"
    stem = f"{clean_prefix}_{pair.year_from}_{pair.year_to}"
    n = {Stratum.BOTH: int(n_both), Stratum.A_ONLY: int(n_a), Stratum.NONE: int(n_none)}
    samples, design = draw_sample(settings, aoi_key, pair, n, seed, block_km, test_fraction)
    csv_path = validation_dir / f"{stem}.csv"
    kml_path = validation_dir / f"{stem}.kml"
    json_path = validation_dir / f"{stem}.json"
    _atomic_write_text(csv_path, samples_to_csv(samples))
    _atomic_write_text(kml_path, samples_to_kml(samples, f"Muestra {pair.label}"))
    write_run_metadata(json_path, settings, diseno=json.loads(design.to_json()))
    return {"id": stem, "total": len(samples), "creado_utc": datetime.now(UTC).isoformat(timespec="seconds")}


def reference_iou(
    settings: Settings, aoi_key: str, pair: YearPair, reference_geojson: dict[str, Any]
) -> dict[str, Any]:
    analysis = get_analysis(pair_settings(settings), aoi_key)
    with gee_slot():
        return gee_validation.reference_iou(analysis.pair_change(pair), reference_geojson)


# --- Desempeño por rango de pendiente (plan_pendiente.md) ------------------------------------

EXPERIMENTS_DIR = PROJECT_ROOT / "resultados" / "experimentos"


def _csv_records(path: Path) -> list[dict[str, Any]]:
    import pandas as pd

    if not path.exists():
        return []
    df = pd.read_csv(path, encoding="utf-8")
    return df.astype(object).where(pd.notna(df), None).to_dict(orient="records")


def slope_range_results(
    variante: str = "B2", results_dir: Path = EXPERIMENTS_DIR
) -> dict[str, Any]:
    """Tablas precalculadas por ``resultados/experimentos/pendiente_*.py``.

    Devuelve las filas por punto y por área de ``variante`` (todas las particiones y ambos
    campos de pendiente) y la comparación de umbrales. ``disponible`` es falso si aún no se
    ejecutó el script.
    """
    puntos = [r for r in _csv_records(results_dir / "pendiente_por_rango.csv") if r["variante"] == variante]
    area = [
        r for r in _csv_records(results_dir / "pendiente_por_rango_area.csv") if r["variante"] == variante
    ]
    reglas = _csv_records(results_dir / "pendiente_reglas.csv")
    reglas_rango = _csv_records(results_dir / "pendiente_reglas_por_rango.csv")
    elegido = next((r["umbral_p90"] for r in reglas if r.get("elegido")), None)
    return {
        "disponible": bool(puntos),
        "variante": variante,
        "par": "2019→2020",
        "campos": {
            "slope": "Pendiente en el punto (Copernicus DEM 30 m)",
            "slope_p90_30m": "Percentil 90 de la pendiente en 30 m (filtro de B2)",
        },
        "puntos": puntos,
        "area": area,
        "reglas": {
            "disponible": bool(reglas),
            "umbral_vigente": 17.0,
            "umbral_elegido": elegido,
            "filas": reglas,
            "por_rango": reglas_rango,
        },
        "nota": (
            "Conteos por punto con su soporte; las métricas por área ponderan cada cruce "
            "estrato × rango por su superficie con evidencia. Con 14 deslizamientos de "
            "referencia, las diferencias entre rangos son descriptivas."
        ),
    }
