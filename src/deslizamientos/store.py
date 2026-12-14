"""Resultados precalculados en disco (caché persistente entre sesiones de la app).

Casi todo el tiempo de espera de la app es Earth Engine: cobertura por año, estadísticas por
par, vectorización de polígonos, eventos SNGR... Esos resultados solo dependen de los
parámetros del método y del AOI, así que se guardan en ``resultados/precalculo/`` la primera
vez que se calculan (o con ``deslizamientos precalcular``) y luego se leen en milisegundos.

La clave de cada archivo es una **huella** (SHA-256) de:

- el tipo de resultado (``kind``),
- los argumentos de la función (configuración proyectada a las secciones que usa, AOI, par...),
- ``STORE_VERSION`` (no la versión del paquete: publicar una versión no invalida resultados).

Si cambia cualquier parámetro relevante, cambia la huella y se recalcula; nunca se sirve un
resultado de otro método. Si se cambia el código de cálculo sin cambiar parámetros, subir
``STORE_VERSION`` (o borrar la carpeta) invalida todo.

Formato: ``pickle`` comprimido con gzip (los resultados son dataclasses y GeoJSON). Solo se
leen archivos que la propia app escribió en esta carpeta; no cargue precálculos de terceros.
"""

from __future__ import annotations

import dataclasses
import functools
import gzip
import hashlib
import json
import logging
import os
import pickle
from collections.abc import Callable
from datetime import UTC, date, datetime
from enum import Enum
from pathlib import Path
from typing import Any, TypeVar

from deslizamientos import __version__
from deslizamientos.config import PROJECT_ROOT

STORE_VERSION = 1
STORE_DIR = Path(os.environ.get("DESLIZ_PRECALCULO", PROJECT_ROOT / "resultados" / "precalculo"))
DISABLED = os.environ.get("DESLIZ_SIN_PRECALCULO") == "1"

log = logging.getLogger(__name__)
T = TypeVar("T")


def _jsonable(value: Any) -> Any:
    """Representación estable (para la huella) de dataclasses, enums, fechas y colecciones.

    Mantiene compatibilidad retroactiva de huellas con la caché v1 cuando los parámetros
    nuevos (p. ej. ``app``, ``composite="mediana"``, ``variant_mode="B"``) conservan su valor
    original de la línea base.
    """
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        dc_name = type(value).__name__
        data: dict[str, Any] = {"__dc__": dc_name}
        for f in dataclasses.fields(value):
            field_val = getattr(value, f.name)
            if dc_name == "Settings":
                if f.name in ("app", "precipitacion"):
                    continue
                if f.name == "variante_b2" and value.deteccion.variant_mode == "B":
                    continue
                if (
                    f.name == "zonificacion"
                    and value.zonificacion.modo == "ninguna"
                    and value.deteccion.variant_mode != "B2Z"
                ):
                    continue
            elif dc_name == "Sentinel2Config" and f.name == "composite" and field_val == "mediana":
                continue
            elif dc_name == "DetectionConfig":
                if f.name == "require_persistence" and field_val is False:
                    continue
                if f.name == "variant_mode" and field_val == "B":
                    continue
            data[f.name] = _jsonable(field_val)
        if dc_name == "ZoningConfig":
            data["__file_sha256__"] = value.file_sha256()
        return data
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(_jsonable(k)): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        items = [_jsonable(v) for v in value]
        return sorted(items, key=repr) if isinstance(value, set | frozenset) else items
    if isinstance(value, float):
        return round(value, 10)
    return value


def fingerprint(kind: str, *parts: Any) -> str:
    payload = json.dumps(
        {"kind": kind, "store": STORE_VERSION, "parts": _jsonable(parts)},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def path_for(kind: str, *parts: Any) -> Path:
    return STORE_DIR / kind / f"{fingerprint(kind, *parts)}.pkl.gz"


_MISSING = object()


def load(kind: str, *parts: Any) -> Any:
    """Valor guardado o ``_MISSING``. Un archivo dañado se ignora (y se recalcula)."""
    if DISABLED:
        return _MISSING
    path = path_for(kind, *parts)
    if not path.exists():
        return _MISSING
    try:
        with gzip.open(path, "rb") as fh:
            return pickle.load(fh)  # archivos escritos por esta misma app
    except (OSError, EOFError, pickle.UnpicklingError, AttributeError, ImportError) as exc:
        log.warning("Precálculo ilegible (%s): %s; se recalcula.", path.name, exc)
        return _MISSING


def save(kind: str, value: Any, *parts: Any) -> Path | None:
    if DISABLED:
        return None
    path = path_for(kind, *parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wb") as fh:
        pickle.dump(value, fh, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(path)  # escritura atómica: nunca queda un archivo a medias
    meta = {
        "tipo": kind,
        "generado_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "version": __version__,
        "argumentos": _jsonable(parts),
    }
    path.with_name(path.name.replace(".pkl.gz", ".json")).write_text(
        json.dumps(meta, ensure_ascii=False, indent=1, default=str)[:20000], encoding="utf-8"
    )
    return path


def disk_cached(kind: str) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Decorador: lee el resultado de disco si existe; si no, lo calcula y lo guarda."""

    def decorate(fn: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> T:
            parts = (args, sorted(kwargs.items()))
            cached = load(kind, *parts)
            if cached is not _MISSING:
                return cached
            value = fn(*args, **kwargs)
            try:
                save(kind, value, *parts)
            except OSError as exc:  # disco lleno, permisos...: la app sigue sin caché
                log.warning("No se pudo guardar el precálculo %s: %s", kind, exc)
            return value

        return wrapper

    return decorate


def summary() -> dict[str, int]:
    """Archivos guardados por tipo."""
    if not STORE_DIR.exists():
        return {}
    return {
        d.name: sum(1 for _ in d.glob("*.pkl.gz"))
        for d in sorted(STORE_DIR.iterdir())
        if d.is_dir()
    }
