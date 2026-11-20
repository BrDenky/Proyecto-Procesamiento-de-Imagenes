"""Auditoría de disponibilidad de imágenes Sentinel-2.

La revisión de literatura (sección 6.3) pide registrar "identificadores de imagen, fechas,
parámetros y número de observaciones válidas", y lista la auditoría de disponibilidad como el
primer producto esperado (sección 6.4). Este módulo devuelve, para un periodo, todas las
escenas Sentinel-2 L2A que tocan el área: las aceptadas por el filtro de nubosidad de escena y
las descartadas, con la fracción del área que quedó limpia tras la máscara por píxel.
"""

from __future__ import annotations

from typing import Any

import ee

from deslizamientos.config import Sentinel2Config
from deslizamientos.gee import sentinel2

AUDIT_SCALE_M = 200  # para la fracción limpia basta una escala gruesa


def scene_audit(
    aoi: ee.Geometry, start: str, end: str, cfg: Sentinel2Config, scale: int = AUDIT_SCALE_M
) -> list[dict[str, Any]]:
    """Una fila por escena: id, fecha, satélite, tesela MGRS, nubosidad y fracción limpia.

    ``clear_fraction`` es la fracción del AOI con píxeles válidos en esa escena después de
    la máscara de nubes/sombras (``None`` para escenas descartadas por nubosidad de escena).
    """
    all_scenes = ee.ImageCollection(sentinel2.S2_SR).filterBounds(aoi).filterDate(start, end)
    accepted = sentinel2.cloud_masked_collection(aoi, start, end, cfg)

    def clear_fraction(img: ee.Image) -> ee.Feature:
        img = ee.Image(img)
        valid = img.select("B4").mask().gt(0).rename("clear")
        # Fracción respecto al AOI completo: los píxeles fuera de la huella cuentan como 0.
        frac = (
            valid.unmask(0)
            .clip(aoi)
            .reduceRegion(ee.Reducer.mean(), aoi, scale, maxPixels=1e9, tileScale=4)
            .get("clear")
        )
        return ee.Feature(None, {"id": img.get("system:index"), "clear": frac})

    def metadata(img: ee.Image) -> ee.Feature:
        img = ee.Image(img)
        return ee.Feature(
            None,
            {
                "id": img.get("system:index"),
                "fecha": img.date().format("YYYY-MM-dd"),
                "satelite": img.get("SPACECRAFT_NAME"),
                "tesela": img.get("MGRS_TILE"),
                "nubes_escena": img.get("CLOUDY_PIXEL_PERCENTAGE"),
            },
        )

    raw = ee.Dictionary(
        {
            "meta": all_scenes.map(metadata)
            .toList(5000)
            .map(lambda f: ee.Feature(f).toDictionary()),
            "clear": accepted.map(clear_fraction)
            .toList(5000)
            .map(lambda f: ee.Feature(f).toDictionary()),
        }
    ).getInfo()

    clear_by_id = {row["id"]: row.get("clear") for row in raw["clear"]}
    rows = []
    for meta in sorted(raw["meta"], key=lambda r: (r["fecha"], r["id"])):
        accepted_scene = meta["id"] in clear_by_id
        clear = clear_by_id.get(meta["id"])
        rows.append(
            {
                "id": meta["id"],
                "fecha": meta["fecha"],
                "satelite": meta.get("satelite"),
                "tesela": meta.get("tesela"),
                "nubes_escena_pct": round(float(meta.get("nubes_escena") or 0), 1),
                "aceptada": accepted_scene,
                "motivo": "" if accepted_scene else _rejection_reason(meta, cfg),
                "fraccion_limpia_aoi": None if clear is None else round(float(clear), 3),
            }
        )
    return rows


def _rejection_reason(meta: dict[str, Any], cfg: Sentinel2Config) -> str:
    clouds = float(meta.get("nubes_escena") or 0)
    if clouds >= cfg.scene_cloud_max:
        return f"nubosidad de escena ≥ {cfg.scene_cloud_max:.0f} %"
    return "sin probabilidad de nubes (s2cloudless) para la escena"
