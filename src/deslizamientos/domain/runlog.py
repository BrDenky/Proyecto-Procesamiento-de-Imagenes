"""Registro de ejecución (trazabilidad).

Cada producto exportado (muestra de validación, inventario, auditoría) se acompaña de un JSON
con los parámetros, los conjuntos de datos y las versiones usadas, para que cualquier
resultado pueda reproducirse y citarse (revisión de literatura, sección 6.3).
"""

from __future__ import annotations

import json
import platform
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

from deslizamientos import __version__
from deslizamientos.config import Settings

DATASETS = {
    "sentinel2_sr": "COPERNICUS/S2_SR_HARMONIZED",
    "sentinel2_nubes": "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED (o COPERNICUS/S2_CLOUD_PROBABILITY)",
    "sentinel1": "COPERNICUS/S1_GRD",
    "dem": "COPERNICUS/DEM/GLO30_2024_1",
    "cobertura": "ESA/WorldCover/v200",
    "quemas": "MODIS/061/MCD64A1",
    "perdida_bosque": "UMD/hansen/global_forest_change_2025_v1_13",
    "limite_respaldo": "FAO/GAUL/2025/level2",
}


def _package_version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def run_metadata(settings: Settings, **extra: Any) -> dict[str, Any]:
    """Metadatos de una ejecución: fecha UTC, versiones, datos, parámetros y extras."""
    return {
        "generado_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "version_deslizamientos": __version__,
        "version_earthengine_api": _package_version("earthengine-api"),
        "python": platform.python_version(),
        "conjuntos_de_datos": DATASETS,
        "parametros": settings.to_dict(),
        **extra,
    }


def write_run_metadata(path: Path, settings: Settings, **extra: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(run_metadata(settings, **extra), ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return path


# Secciones que definen el método de detección. Si cambian después de sortear una muestra,
# sus estratos ya no corresponden al método evaluado.
METHOD_SECTIONS = ("aoi", "sentinel2", "calidad", "deteccion")


def method_differences(saved: dict[str, Any], settings: Settings) -> list[str]:
    """Parámetros del método que difieren entre una ejecución guardada y la configuración actual.

    ``saved`` es el diccionario ``parametros`` de un JSON de ``run_metadata``. Las claves que la
    ejecución guardada no registró (versiones anteriores) se informan como "no registrado".
    """
    current = settings.to_dict()
    diffs = []
    for section in METHOD_SECTIONS:
        old, new = saved.get(section, {}), current.get(section, {})
        for key, value in new.items():
            if key not in old:
                diffs.append(f"{section}.{key}: no registrado → {value!r}")
            elif old[key] != value:
                diffs.append(f"{section}.{key}: {old[key]!r} → {value!r}")
    return diffs


def read_method_differences(json_path: Path, settings: Settings) -> list[str] | None:
    """Como ``method_differences`` leyendo el JSON; ``None`` si no existe o no tiene parámetros."""
    if not json_path.exists():
        return None
    saved = json.loads(json_path.read_text(encoding="utf-8")).get("parametros")
    return None if saved is None else method_differences(saved, settings)
