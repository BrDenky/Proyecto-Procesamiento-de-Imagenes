"""Consulta fuera de línea del mapa de susceptibilidad IIGE 2013 (1:1 000 000)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer

from deslizamientos.config import PROJECT_ROOT

DEFAULT_IIGE_PNG = (
    PROJECT_ROOT / "data" / "externas" / "iige" / "susceptibilidad_iige_2013_cotacachi.png"
)

IIGE_COLORS: dict[tuple[int, int, int], int] = {
    (56, 168, 0): 1,
    (139, 209, 0): 2,
    (255, 255, 0): 3,
    (255, 128, 0): 4,
    (255, 0, 0): 5,
}
IIGE_NAMES: dict[int, str] = {
    1: "Muy baja",
    2: "Baja",
    3: "Media",
    4: "Alta",
    5: "Muy alta",
}

_CACHE: dict[Path, IigeSusceptibility] = {}


def class_name(cls_id: int | None) -> str:
    if cls_id is None:
        return "Sin dato"
    return IIGE_NAMES.get(int(cls_id), f"Clase {cls_id}")


@dataclass(frozen=True)
class IigeSusceptibility:
    """Ráster georreferenciado de clases de susceptibilidad IIGE (1..5) en EPSG:32617."""

    classes: np.ndarray
    x_left: float
    y_top: float
    px_w: float
    px_h: float

    def _coords_to_class(self, x: float, y: float) -> int | None:
        i = int((x - self.x_left) / self.px_w)
        j = int((self.y_top - y) / self.px_h)
        h, w = self.classes.shape
        if 0 <= i < w and 0 <= j < h:
            value = int(self.classes[j, i])
            return value if value > 0 else None
        return None

    def class_at(self, lat: float, lon: float) -> int | None:
        x, y = _to_utm().transform(lon, lat)
        return self._coords_to_class(float(x), float(y))

    def classes_at(self, coords: Sequence[tuple[float, float]]) -> list[int | None]:
        if not coords:
            return []
        lons = [lon for _, lon in coords]
        lats = [lat for lat, _ in coords]
        xs, ys = _to_utm().transform(lons, lats)
        return [self._coords_to_class(float(x), float(y)) for x, y in zip(xs, ys, strict=True)]

    @classmethod
    def load(cls, png_path: Path | None = None) -> IigeSusceptibility:
        path = (png_path or DEFAULT_IIGE_PNG).resolve()
        if path in _CACHE:
            return _CACHE[path]
        pgw_path = path.with_suffix(".pgw")
        if not path.exists() or not pgw_path.exists():
            raise FileNotFoundError(f"Falta el ráster IIGE o su archivo .pgw en {path.parent}.")

        lines = [float(line.strip()) for line in pgw_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if len(lines) < 6:
            raise ValueError(f"Archivo .pgw incompleto: {pgw_path}")
        px_w = abs(lines[0])
        px_h = abs(lines[3])
        x_center = lines[4]
        y_center = lines[5]
        x_left = x_center - px_w / 2.0
        y_top = y_center + px_h / 2.0

        with Image.open(path) as im:
            rgb = np.asarray(im.convert("RGBA"))[:, :, :3]
        grid = np.zeros(rgb.shape[:2], dtype=np.uint8)
        for color, value in IIGE_COLORS.items():
            grid[np.all(rgb == color, axis=2)] = value

        instance = cls(classes=grid, x_left=x_left, y_top=y_top, px_w=px_w, px_h=px_h)
        _CACHE[path] = instance
        return instance


_TRANSFORMER: Transformer | None = None


def _to_utm() -> Transformer:
    global _TRANSFORMER
    if _TRANSFORMER is None:
        _TRANSFORMER = Transformer.from_crs("EPSG:4326", "EPSG:32617", always_xy=True)
    return _TRANSFORMER
