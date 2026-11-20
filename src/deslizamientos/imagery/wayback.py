"""Imágenes históricas de alta resolución de Esri World Imagery Wayback.

Wayback publica cada versión ("release") del mosaico World Imagery desde 2014. Cada versión
mezcla imágenes de distintas fechas, así que **la fecha de la versión no es la fecha de la
imagen**: para cada punto se consulta el servicio de metadatos de la versión, que devuelve la
fecha de captura (``SRC_DATE2``), la resolución (``SRC_RES``) y el proveedor.

Uso en la validación: elegir una imagen capturada antes del cambio y otra después, ambas de
≤ 1 m, para fotointerpretar el punto sin depender de Google Earth Pro.

Sustituye a los mosaicos Planet NICFI propuestos inicialmente: el programa gratuito NICFI
terminó el 23 de enero de 2025 y no admite registros nuevos.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime

CONFIG_URL = "https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json"
USER_AGENT = "deslizamientos-cotacachi"
TIMEOUT_S = 20


class WaybackError(RuntimeError):
    """No se pudo consultar Wayback (red, formato)."""


@dataclass(frozen=True, order=True)
class Release:
    date: date
    number: int
    tile_url: str  # plantilla Leaflet con {z}/{y}/{x}
    metadata_url: str


@dataclass(frozen=True, order=True)
class Capture:
    """Imagen visible en un punto para una versión de Wayback."""

    date: date  # fecha de captura de la imagen
    resolution_m: float
    provider: str
    release: Release


def parse_config(data: dict) -> list[Release]:
    """Lista de versiones (de la más antigua a la más reciente) desde ``waybackconfig.json``."""
    releases = []
    for number, item in data.items():
        title = item.get("itemTitle", "")
        try:
            released = date.fromisoformat(title.split("Wayback ")[1].rstrip(")"))
        except (IndexError, ValueError):
            continue
        tile = (
            item["itemURL"]
            .replace("{level}", "{z}")
            .replace("{row}", "{y}")
            .replace("{col}", "{x}")
        )
        releases.append(Release(released, int(number), tile, item.get("metadataLayerUrl", "")))
    return sorted(releases)


def periodic(
    releases: Sequence[Release], year_from: int, year_to: int, months: int = 6
) -> list[Release]:
    """La última versión de cada periodo de ``months`` meses entre ``year_from`` y ``year_to``.

    Las versiones son casi mensuales y comparten imágenes (en Intag hay una captura nueva cada
    1–2 años): una por semestre basta para encontrar las capturas distintas con pocas consultas.
    """
    by_quarter: dict[tuple[int, int], Release] = {}
    for r in releases:
        if year_from <= r.date.year <= year_to:
            key = (r.date.year, (r.date.month - 1) // months)
            if key not in by_quarter or r.date > by_quarter[key].date:
                by_quarter[key] = r
    return sorted(by_quarter.values())


def _parse_capture_date(value: object) -> date | None:
    if value in (None, "", "Null"):
        return None
    if isinstance(value, int | float):  # milisegundos desde 1970 (consultas /query)
        return datetime.fromtimestamp(value / 1000, tz=UTC).date()
    try:  # "8/27/2022" (consultas /identify)
        return datetime.strptime(str(value), "%m/%d/%Y").date()
    except ValueError:
        return None


def parse_identify(data: dict, release: Release) -> Capture | None:
    """Captura más fina con fecha conocida entre los resultados de ``/identify``."""
    best = None
    for result in data.get("results", []):
        attrs = result.get("attributes", {})
        captured = _parse_capture_date(attrs.get("SRC_DATE2"))
        try:
            res = float(attrs.get("SRC_RES"))
        except (TypeError, ValueError):
            continue
        if captured is None:
            continue
        cap = Capture(captured, res, str(attrs.get("NICE_DESC") or ""), release)
        if best is None or cap.resolution_m < best.resolution_m:
            best = cap
    return best


def distinct_captures(captures: Iterable[Capture | None]) -> list[Capture]:
    """Una entrada por fecha de captura (la versión más antigua que la muestra), ordenadas.

    El proveedor no entra en la clave: la misma imagen aparece como "Maxar" o "Vantor" según la
    versión (cambio de nombre comercial).
    """
    seen: dict[date, Capture] = {}
    for c in captures:
        if c is None:
            continue
        key = c.date
        if key not in seen or c.release.date < seen[key].release.date:
            seen[key] = c
    return sorted(seen.values())


def default_pair(
    captures: Sequence[Capture], year_from: int, year_to: int
) -> tuple[Capture | None, Capture | None]:
    """Imagen "antes" (última capturada hasta fin de ``year_from``) y "después" (primera
    capturada desde inicio de ``year_to``). Cualquiera puede faltar."""
    before = [c for c in captures if c.date < date(year_from + 1, 1, 1)]
    after = [c for c in captures if c.date >= date(year_to, 1, 1)]
    return (before[-1] if before else None, after[0] if after else None)


# --- Red ---------------------------------------------------------------------------------------


def _get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            return json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise WaybackError(f"No se pudo consultar {url.split('?')[0]}: {exc}") from exc


def fetch_releases() -> list[Release]:
    return parse_config(_get_json(CONFIG_URL))


def fetch_capture(release: Release, lat: float, lon: float) -> Capture | None:
    """Fecha, resolución y proveedor de la imagen de ``release`` en el punto."""
    d = 0.01
    params = {
        "geometry": f"{lon},{lat}",
        "geometryType": "esriGeometryPoint",
        "sr": "4326",
        "layers": "all",
        "tolerance": "0",
        "mapExtent": f"{lon - d},{lat - d},{lon + d},{lat + d}",
        "imageDisplay": "400,400,96",
        "returnGeometry": "false",
        "f": "json",
    }
    url = f"{release.metadata_url}/identify?{urllib.parse.urlencode(params)}"
    return parse_identify(_get_json(url), release)


def captures_at(
    lat: float, lon: float, year_from: int, year_to: int, releases: Sequence[Release]
) -> list[Capture]:
    """Capturas distintas visibles en el punto en las versiones de [year_from, year_to]."""
    picked = periodic(releases, year_from, year_to)
    with ThreadPoolExecutor(max_workers=16) as pool:
        found = list(pool.map(lambda r: _safe_capture(r, lat, lon), picked))
    return distinct_captures(found)


def _safe_capture(release: Release, lat: float, lon: float) -> Capture | None:
    try:
        return fetch_capture(release, lat, lon)
    except WaybackError:
        return None  # una versión caída no impide usar las demás
