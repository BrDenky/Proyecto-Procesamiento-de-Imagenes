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
    "sentinel2_nubes": "COPERNICUS/S2_CLOUD_PROBABILITY",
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
