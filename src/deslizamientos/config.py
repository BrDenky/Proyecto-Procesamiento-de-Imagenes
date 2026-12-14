"""Parámetros del análisis.

Cada grupo de parámetros es una ``dataclass`` inmutable (``frozen``) que valida sus valores
al construirse. Al ser inmutables y hasheables sirven directamente como clave de caché en la
app y garantizan que un resultado corresponde exactamente a los parámetros que lo generaron.
"""

from __future__ import annotations

import hashlib
import os
import tomllib
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any, Self

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.toml"

# Sentinel-2 L2A (SR armonizado) está disponible desde marzo de 2017.
S2_FIRST_YEAR = 2017


class ConfigError(ValueError):
    """Valor de configuración inválido."""


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise ConfigError(message)


@dataclass(frozen=True)
class GeeConfig:
    project: str = "galapagossafe"

    def __post_init__(self) -> None:
        _check(bool(self.project.strip()), "El proyecto de Earth Engine no puede estar vacío.")


@dataclass(frozen=True)
class AoiConfig:
    shapefile: str = "data/aoi/Cotacachi.shp"
    gaul_name: str = "Cotacachi"
    gaul_province: str = "Imbabura"

    def shapefile_path(self) -> Path:
        path = Path(self.shapefile)
        return path if path.is_absolute() else PROJECT_ROOT / path


@dataclass(frozen=True)
class PeriodConfig:
    year_start: int = 2018
    year_end: int = 2025

    def __post_init__(self) -> None:
        _check(
            self.year_start >= S2_FIRST_YEAR,
            f"Sentinel-2 SR no tiene datos antes de {S2_FIRST_YEAR}.",
        )
        _check(self.year_end > self.year_start, "El periodo debe abarcar al menos dos años.")

    @property
    def years(self) -> tuple[int, ...]:
        return tuple(range(self.year_start, self.year_end + 1))


@dataclass(frozen=True)
class AppConfig:
    modo_avanzado: bool = False


@dataclass(frozen=True)
class Sentinel2Config:
    scene_cloud_max: float = 70
    cloud_prob_thresh: float = 40  # solo con cloud_mask = "s2cloudless"
    mask_shadows: bool = True
    cloud_mask: str = "cloudscore_plus"  # "cloudscore_plus" (recomendado) o "s2cloudless"
    cs_threshold: float = 0.60  # Cloud Score+: píxel limpio si cs_cdf >= umbral
    composite: str = "mediana"  # "mediana", "max_ndvi", "p75" o "p90"

    def __post_init__(self) -> None:
        _check(0 < self.scene_cloud_max <= 100, "scene_cloud_max debe estar en (0, 100].")
        _check(0 < self.cloud_prob_thresh <= 100, "cloud_prob_thresh debe estar en (0, 100].")
        _check(
            self.cloud_mask in ("cloudscore_plus", "s2cloudless"),
            "cloud_mask debe ser 'cloudscore_plus' o 's2cloudless'.",
        )
        _check(0 < self.cs_threshold < 1, "cs_threshold debe estar en (0, 1).")
        _check(
            self.composite in ("mediana", "max_ndvi", "p75", "p90"),
            "composite debe ser 'mediana', 'max_ndvi', 'p75' o 'p90'.",
        )


@dataclass(frozen=True)
class QualityConfig:
    min_obs: int = 3
    min_scenes: int = 10
    reliable_coverage: float = 0.80
    caution_coverage: float = 0.50

    def __post_init__(self) -> None:
        _check(self.min_obs >= 1, "min_obs debe ser >= 1.")
        _check(self.min_scenes >= 1, "min_scenes debe ser >= 1.")
        _check(
            0 <= self.caution_coverage <= self.reliable_coverage <= 1,
            "Se requiere 0 <= caution_coverage <= reliable_coverage <= 1.",
        )


@dataclass(frozen=True)
class DetectionConfig:
    ndvi_drop: float = -0.25
    slope_min_deg: float = 15
    ndvi_pre_min: float = 0.40
    bsi_increase_min: float = 0.05
    max_recovery: float = 0.50
    min_patch_pixels: int = 5
    exclude_water: bool = True
    exclude_builtup: bool = True
    exclude_cropland: bool = False
    exclude_burned: bool = False
    stats_scale: int = 30
    # Umbral de ΔNDVI: "fijo" (ndvi_drop en todo el cantón) o "adaptativo" (k desviaciones del
    # ruido de ΔNDVI en vegetación estable de cada clase de pendiente, medido en cada par).
    threshold_mode: str = "adaptativo"
    adaptive_k: float = 5.5
    adaptive_min_drop: float = -0.15  # caída mínima exigida aunque el ruido sea muy bajo
    require_persistence: bool = False
    variant_mode: str = "B"  # "B" (línea base v1), "B2" o "B2Z" (variante por zonas)

    def __post_init__(self) -> None:
        _check(-2 <= self.ndvi_drop < 0, "ndvi_drop debe ser negativo (caída de NDVI).")
        _check(
            self.threshold_mode in ("fijo", "adaptativo"),
            "threshold_mode debe ser 'fijo' o 'adaptativo'.",
        )
        _check(0 < self.adaptive_k <= 10, "adaptive_k debe estar en (0, 10].")
        _check(-1 <= self.adaptive_min_drop < 0, "adaptive_min_drop debe ser negativo.")
        _check(0 <= self.slope_min_deg < 90, "slope_min_deg debe estar en [0, 90).")
        _check(-1 <= self.ndvi_pre_min <= 1, "ndvi_pre_min debe estar en [-1, 1].")
        _check(-2 <= self.bsi_increase_min <= 2, "bsi_increase_min debe ser [-2, 2].")
        _check(0 < self.max_recovery <= 1, "max_recovery debe estar en (0, 1].")
        _check(0 <= self.min_patch_pixels <= 1024, "min_patch_pixels debe estar en [0, 1024].")
        _check(self.stats_scale in (10, 20, 30, 60, 100), "stats_scale debe ser 10/20/30/60/100.")
        _check(self.variant_mode in ("B", "B2", "B2Z"), "variant_mode debe ser 'B', 'B2' o 'B2Z'.")


@dataclass(frozen=True)
class VariantB2Config:
    """Parámetros de la variante mejorada B2 (calibrados en Fases 1 y 2)."""

    composite: str = "mediana"  # "mediana", "max_ndvi", "p75", "p90"
    cs_threshold: float = 0.70
    min_obs: int = 3
    threshold_mode: str = "adaptativo"  # "adaptativo", "fijo", "rdndvi"
    adaptive_k: float = 5.5
    adaptive_min_drop: float = -0.15
    ndvi_drop: float = -0.25
    rdndvi_drop: float = -0.15
    slope_min_deg: float = 17.0
    slope_mode: str = "p90_30m"  # "pixel", "p90_30m", "max_30m"
    ndvi_pre_min: float = 0.55
    hand_min_m: float = 0.0
    jrc_water_margin_m: float = 20.0  # < 0 desactivado; 0, 20, 30 m activo
    dw_crops_max: float = 0.30  # >= 1 desactivado; < 1 excluye dw_crops_pair > umbral
    exclude_burned: bool = True
    dnbr_burn_min: float = 0.15  # >= 1 desactivado; excluye si dNBR > umbral (& elev >= dnbr_elev_min)
    dnbr_elev_min: float = 2600.0
    elev_max: float = 9000.0  # >= 9000 desactivado
    require_persistence: bool = False
    max_recovery: float = 0.50
    min_patch_pixels: int = 8
    bsi_increase_min: float = 0.15
    exclude_water: bool = True
    exclude_builtup: bool = True
    exclude_cropland: bool = False
    stats_scale: int = 30

    def __post_init__(self) -> None:
        _check(
            self.composite in ("mediana", "max_ndvi", "p75", "p90"),
            "variante_b2.composite inválido.",
        )
        _check(0 < self.cs_threshold < 1, "variante_b2.cs_threshold debe estar en (0, 1).")
        _check(self.min_obs >= 1, "variante_b2.min_obs debe ser >= 1.")
        _check(
            self.threshold_mode in ("adaptativo", "fijo", "rdndvi"),
            "variante_b2.threshold_mode debe ser 'adaptativo', 'fijo' o 'rdndvi'.",
        )
        _check(0 < self.adaptive_k <= 10, "variante_b2.adaptive_k debe estar en (0, 10].")
        _check(-1 <= self.adaptive_min_drop < 0, "variante_b2.adaptive_min_drop debe ser negativo.")
        _check(-2 <= self.ndvi_drop < 0, "variante_b2.ndvi_drop debe ser negativo.")
        _check(-2 <= self.rdndvi_drop < 0, "variante_b2.rdndvi_drop debe ser negativo.")
        _check(0 <= self.slope_min_deg < 90, "variante_b2.slope_min_deg debe estar en [0, 90).")
        _check(
            self.slope_mode in ("pixel", "p90_30m", "max_30m"),
            "variante_b2.slope_mode debe ser 'pixel', 'p90_30m' o 'max_30m'.",
        )
        _check(-1 <= self.ndvi_pre_min <= 1, "variante_b2.ndvi_pre_min debe estar en [-1, 1].")
        _check(0 <= self.hand_min_m <= 1000, "variante_b2.hand_min_m debe estar en [0, 1000].")
        _check(0 < self.max_recovery <= 1, "variante_b2.max_recovery debe estar en (0, 1].")
        _check(0 <= self.min_patch_pixels <= 1024, "variante_b2.min_patch_pixels debe estar en [0, 1024].")
        _check(self.stats_scale in (10, 20, 30, 60, 100), "variante_b2.stats_scale inválido.")


@dataclass(frozen=True)
class Sentinel1Config:
    orbit_pass: str = "DESCENDING"
    change_db: float = 3.0
    speckle_radius_m: float = 50

    def __post_init__(self) -> None:
        _check(
            self.orbit_pass in ("ASCENDING", "DESCENDING"),
            "orbit_pass debe ser ASCENDING o DESCENDING (no se deben mezclar geometrías).",
        )
        _check(self.change_db > 0, "change_db debe ser positivo.")
        _check(self.speckle_radius_m >= 0, "speckle_radius_m no puede ser negativo.")


@dataclass(frozen=True)
class EventsConfig:
    pre_days: int = 180
    post_days: int = 180
    gap_days: int = 5
    radius_km: float = 3.0

    def __post_init__(self) -> None:
        _check(self.pre_days > 0 and self.post_days > 0, "Las ventanas deben ser positivas.")
        _check(self.gap_days >= 0, "gap_days no puede ser negativo.")
        _check(0 < self.radius_km <= 50, "radius_km debe estar en (0, 50].")


@dataclass(frozen=True)
class SngrConfig:
    """Registro de eventos de la SNGR usado como fuente de verdad (ver ``domain/sngr.py``)."""

    extract: str = "data/sngr/sngr_cotacachi_2010_2023.csv"
    canton: str = "Cotacachi"
    buffer_m: float = 200  # tolerancia de posición de los puntos SNGR (sector de la vía)
    fire_buffer_m: float = 500  # incendios forestales: polígono grande, punto aproximado

    def __post_init__(self) -> None:
        _check(0 < self.buffer_m <= 2000, "buffer_m debe estar en (0, 2000].")
        _check(0 < self.fire_buffer_m <= 5000, "fire_buffer_m debe estar en (0, 5000].")

    def extract_path(self) -> Path:
        path = Path(self.extract)
        return path if path.is_absolute() else PROJECT_ROOT / path


PRECIP_PRODUCTS = ("chirps", "imerg", "era5")


@dataclass(frozen=True)
class PrecipitationConfig:
    """Parámetros de precipitación satelital (contexto, episodios e integración en muestras)."""

    producto_principal: str = "chirps"
    producto_control: str = "imerg"
    base_inicio: int = 2001
    base_fin: int = 2025
    ventanas_dias: tuple[int, ...] = (3, 5, 10)
    margen_grilla_km: float = 10.0
    ventana_episodio_dias: int = 5
    percentil_episodio: float = 95.0
    min_pixeles_episodio: int = 2
    separacion_episodios_dias: int = 3
    tolerancia_evento_dias: int = 1

    def __post_init__(self) -> None:
        # TOML entrega listas: normalizar a tupla para que sea hashable (st.cache_data y huella).
        object.__setattr__(self, "ventanas_dias", tuple(int(v) for v in self.ventanas_dias))
        _check(self.producto_principal in PRECIP_PRODUCTS, "producto_principal inválido.")
        _check(self.producto_control in (*PRECIP_PRODUCTS, ""), "producto_control inválido.")
        _check(self.producto_control != self.producto_principal, "producto_control = principal.")
        _check(2001 <= self.base_inicio < self.base_fin, "Periodo base inválido (desde 2001).")
        _check(
            bool(self.ventanas_dias) and all(1 <= v <= 60 for v in self.ventanas_dias),
            "ventanas_dias debe estar entre 1 y 60.",
        )
        _check(
            self.ventana_episodio_dias in self.ventanas_dias,
            "ventana_episodio_dias debe estar en ventanas_dias.",
        )
        _check(50 <= self.percentil_episodio < 100, "percentil_episodio debe estar en [50, 100).")
        _check(self.min_pixeles_episodio >= 1, "min_pixeles_episodio debe ser ≥ 1.")
        _check(
            0 <= self.separacion_episodios_dias <= 30,
            "separacion_episodios_dias debe estar en [0, 30].",
        )
        _check(
            0 <= self.tolerancia_evento_dias <= 3,
            "tolerancia_evento_dias debe estar en [0, 3].",
        )
        _check(0 <= self.margen_grilla_km <= 50, "margen_grilla_km debe estar en [0, 50].")


@dataclass(frozen=True)
class ZoningConfig:
    """Parámetros de zonificación del cantón y variante B2Z."""

    modo: str = "ninguna"
    archivo: str = "data/zonas/zonas_v1.geojson"
    campo_zona: str = "zona"
    sigma_min_pixeles: int = 2000
    transicion_m: float = 1000.0

    def __post_init__(self) -> None:
        _check(self.modo in ("ninguna", "zonas"), "zonificacion.modo debe ser 'ninguna' o 'zonas'.")
        _check(bool(self.campo_zona.strip()), "zonificacion.campo_zona no puede estar vacío.")
        _check(self.sigma_min_pixeles >= 100, "zonificacion.sigma_min_pixeles debe ser >= 100.")
        _check(0 <= self.transicion_m <= 5000, "zonificacion.transicion_m debe estar en [0, 5000].")

    def path(self) -> Path:
        p = Path(self.archivo)
        return p if p.is_absolute() else PROJECT_ROOT / p

    def file_sha256(self) -> str | None:
        p = self.path()
        if not p.is_file():
            return None
        return hashlib.sha256(p.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Settings:
    app: AppConfig = field(default_factory=AppConfig)
    gee: GeeConfig = field(default_factory=GeeConfig)
    aoi: AoiConfig = field(default_factory=AoiConfig)
    periodo: PeriodConfig = field(default_factory=PeriodConfig)
    sentinel2: Sentinel2Config = field(default_factory=Sentinel2Config)
    calidad: QualityConfig = field(default_factory=QualityConfig)
    deteccion: DetectionConfig = field(default_factory=DetectionConfig)
    variante_b2: VariantB2Config = field(default_factory=VariantB2Config)
    sentinel1: Sentinel1Config = field(default_factory=Sentinel1Config)
    eventos: EventsConfig = field(default_factory=EventsConfig)
    sngr: SngrConfig = field(default_factory=SngrConfig)
    precipitacion: PrecipitationConfig = field(default_factory=PrecipitationConfig)
    zonificacion: ZoningConfig = field(default_factory=ZoningConfig)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Construye la configuración a partir de un diccionario (p. ej. un TOML parseado).

        Las secciones o claves ausentes toman su valor por defecto; las claves desconocidas
        producen un error explícito para detectar errores tipográficos en el archivo.
        """
        sections: dict[str, Any] = {}
        for section in fields(cls):
            section_type = section.default_factory  # type: ignore[misc]
            raw = data.get(section.name, {})
            valid = {f.name for f in fields(section_type)}
            unknown = set(raw) - valid
            _check(not unknown, f"Claves desconocidas en [{section.name}]: {sorted(unknown)}")
            sections[section.name] = section_type(**raw)
        unknown_sections = set(data) - {f.name for f in fields(cls)}
        _check(not unknown_sections, f"Secciones desconocidas: {sorted(unknown_sections)}")
        return cls(**sections)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def with_project(self, project: str) -> Settings:
        return replace(self, gee=GeeConfig(project=project))


def load_settings(path: str | Path | None = None) -> Settings:
    """Carga la configuración.

    Prioridad: argumento ``path`` > variable ``DESLIZ_CONFIG`` > ``config.toml`` del proyecto.
    La variable ``EE_PROJECT`` sobrescribe el proyecto de Earth Engine.
    """
    config_path = Path(path or os.environ.get("DESLIZ_CONFIG") or DEFAULT_CONFIG_PATH)
    if config_path.exists():
        with config_path.open("rb") as fh:
            settings = Settings.from_dict(tomllib.load(fh))
    else:
        settings = Settings()

    env_project = os.environ.get("EE_PROJECT")
    return settings.with_project(env_project) if env_project else settings
