"""Contexto compartido de los servicios (Settings, AOI, conexión GEE y Analysis).

Las funciones internas siguen recibiendo ``Settings`` proyectado exactamente igual que
el servicio original para preservar al 100 % las huellas de ``resultados/precalculo/``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

from deslizamientos import __version__, store
from deslizamientos.config import PROJECT_ROOT, AoiConfig, Settings, load_settings
from deslizamientos.domain.runlog import read_method_differences
from deslizamientos.gee import session
from deslizamientos.gee.analysis import Analysis
from deslizamientos.gee.aoi import AoiSource, resolve_aoi

from . import CACHE_TTL_S, gee_slot, memo

log = logging.getLogger(__name__)

_AOIS: dict[str, AoiSource] = {}
_ANALYSIS_CACHE: dict[tuple[Settings, str], Analysis] = {}
_ANALYSIS_LOCK = threading.Lock()
_CONNECT_LOCK = threading.Lock()
_CONNECTED_PROJECTS: set[str] = set()

_PAIR_SECTIONS = ("sentinel2", "calidad", "deteccion")
_DEFAULT_SAMPLE_JSON = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json"


def only_sections(settings: Settings, *sections: str) -> Settings:
    """Copia de ``settings`` donde solo se conservan las secciones indicadas (+ ``gee``)."""
    keep = {"gee", *sections}
    return Settings(
        **{f.name: getattr(settings, f.name) for f in fields(Settings) if f.name in keep}
    )


def pair_settings(settings: Settings, variant_override: str | None = None) -> Settings:
    """Proyecta ``settings`` a las secciones de detección del par (preserva huellas de disco)."""
    if variant_override in ("B2", "B2Z") and settings.deteccion.variant_mode != variant_override:
        zc = (
            replace(settings.zonificacion, modo="zonas")
            if variant_override == "B2Z"
            else replace(settings.zonificacion, modo="ninguna")
        )
        settings = replace(
            settings,
            deteccion=replace(settings.deteccion, variant_mode=variant_override),
            zonificacion=zc,
        )
    if settings.deteccion.variant_mode == "B2Z" or settings.zonificacion.modo == "zonas":
        return only_sections(settings, *_PAIR_SECTIONS, "variante_b2", "zonificacion")
    if settings.deteccion.variant_mode == "B2":
        return only_sections(settings, *_PAIR_SECTIONS, "variante_b2")
    return only_sections(settings, *_PAIR_SECTIONS)


def connect(project: str) -> str:
    """Inicializa Earth Engine una vez por proyecto."""
    with _CONNECT_LOCK:
        if project in _CONNECTED_PROJECTS:
            return project
        with gee_slot():
            session.initialize(project)
        _CONNECTED_PROJECTS.add(project)
        return project


def register_aoi(aoi: AoiSource) -> str:
    _AOIS[aoi.key] = aoi
    return aoi.key


def get_aoi(key: str) -> AoiSource:
    return _AOIS[key]


@memo(ttl=CACHE_TTL_S, maxsize=16)
@store.disk_cached("aoi")
def _default_aoi(aoi_cfg: AoiConfig, project: str, shapefile_mtime: float | None) -> AoiSource:
    del project, shapefile_mtime
    with gee_slot():
        return resolve_aoi(aoi_cfg)


def default_aoi(aoi_cfg: AoiConfig, project: str) -> AoiSource:
    """AOI del cantón; la fecha del shapefile entra en la clave (igual que app/services.py)."""
    path = aoi_cfg.shapefile_path()
    stamp = path.stat().st_mtime if path.exists() else None
    aoi = _default_aoi(aoi_cfg, project, stamp)
    register_aoi(aoi)
    return aoi


def get_analysis(settings: Settings, aoi_key: str) -> Analysis:
    """Instancia ``Analysis`` cacheada por ``(settings, aoi_key)``."""
    key = (settings, aoi_key)
    with _ANALYSIS_LOCK:
        cached = _ANALYSIS_CACHE.get(key)
        if cached is not None:
            return cached
        if len(_ANALYSIS_CACHE) >= 32:
            _ANALYSIS_CACHE.pop(next(iter(_ANALYSIS_CACHE)))
        analysis = Analysis(settings, get_aoi(aoi_key))
        _ANALYSIS_CACHE[key] = analysis
        return analysis


def method_fingerprint(settings: Settings) -> str:
    """Huella SHA-256 corta del método congelado vigente."""
    payload = json.dumps(
        {
            "version": __version__,
            "sentinel2": settings.sentinel2.__dict__,
            "calidad": settings.calidad.__dict__,
            "deteccion": settings.deteccion.__dict__,
            "variante_b2": settings.variante_b2.__dict__,
            "zonificacion": {
                **settings.zonificacion.__dict__,
                "sha256": settings.zonificacion.file_sha256(),
            },
        },
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def method_status(
    settings: Settings, sample_json: Path = _DEFAULT_SAMPLE_JSON
) -> dict[str, Any]:
    """Ficha del método vigente y estado de congelamiento."""
    diffs = read_method_differences(sample_json, settings)
    locked = diffs is not None and len(diffs) == 0
    return {
        "version": __version__,
        "congelado": locked,
        "huella": method_fingerprint(settings),
        "diferencias": diffs or [],
        "variante_defecto": settings.deteccion.variant_mode,
        "parametros": settings.to_dict(),
    }


def is_demo_mode() -> bool:
    return os.environ.get("DESLIZAMIENTOS_DEMO") == "1"


class Contexto:
    """Estado compartido por la API FastAPI (cargado al arrancar)."""

    def __init__(self, settings: Settings | None = None, *, demo: bool | None = None) -> None:
        self.settings: Settings = settings or load_settings()
        self.demo_mode: bool = is_demo_mode() if demo is None else demo
        self.gee_ok: bool = False
        self.gee_error: str | None = None
        self._aoi: AoiSource | None = None
        self._lock = threading.Lock()

    def inicializar(self, *, conectar_gee: bool = True) -> None:
        """Resuelve el AOI y opcionalmente conecta a Earth Engine sin fallar al arrancar."""
        if self.demo_mode:
            from deslizamientos.api.demo import demo_aoi

            self._aoi = demo_aoi()
            register_aoi(self._aoi)
            self.gee_ok = True
            self.gee_error = None
            return

        if conectar_gee:
            try:
                connect(self.settings.gee.project)
                self.gee_ok = True
                self.gee_error = None
            except Exception as exc:
                self.gee_ok = False
                self.gee_error = str(exc)
                log.warning("Earth Engine no disponible al arrancar: %s", exc)

        # El shapefile local no requiere GEE; si está presente o en disco, lo resolvemos.
        try:
            self._aoi = default_aoi(self.settings.aoi, self.settings.gee.project)
        except Exception as exc:
            log.warning("No se pudo resolver el AOI al arrancar: %s", exc)

    @property
    def aoi(self) -> AoiSource:
        with self._lock:
            if self._aoi is None:
                if self.demo_mode:
                    from deslizamientos.api.demo import demo_aoi

                    self._aoi = demo_aoi()
                    register_aoi(self._aoi)
                else:
                    self._aoi = default_aoi(self.settings.aoi, self.settings.gee.project)
            return self._aoi

    @property
    def aoi_key(self) -> str:
        return self.aoi.key

    def ensure_gee(self) -> None:
        if self.demo_mode:
            self.gee_ok = True
            return
        if not self.gee_ok:
            connect(self.settings.gee.project)
            self.gee_ok = True
            self.gee_error = None


_CONTEXTO: Contexto | None = None
_CTX_LOCK = threading.Lock()


def get_contexto() -> Contexto:
    global _CONTEXTO
    with _CTX_LOCK:
        if _CONTEXTO is None:
            _CONTEXTO = Contexto()
            _CONTEXTO.inicializar(conectar_gee=False)
        return _CONTEXTO


def set_contexto(ctx: Contexto | None) -> None:
    global _CONTEXTO
    with _CTX_LOCK:
        _CONTEXTO = ctx
