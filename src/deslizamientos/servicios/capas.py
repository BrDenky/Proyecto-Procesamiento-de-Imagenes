"""Catálogo de capas, paletas unificadas (sección 10.4) y publicación de teselas GEE sin folium."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import ee

from deslizamientos import __version__
from deslizamientos.config import Settings
from deslizamientos.domain.quality import YearPair
from deslizamientos.gee.detection import first_detection_year, recurrence

from . import TILE_TTL_S, gee_slot, memo
from .contexto import get_analysis, method_fingerprint, only_sections, pair_settings

# --- Paletas unificadas del sistema de diseño (sección 10.4) ----------------------------------

PALETTE_CONFIDENCE = ["#F6C177", "#E8803A", "#C8402B"]
PALETTE_VARIANT_A = ["#9B7FD1"]
PALETTE_NO_EVIDENCE = ["#7D8792"]
PALETTE_DNDVI = ["#8E3B2E", "#D08A5C", "#EFE6D8", "#7FB08A", "#2E6B4F"]
PALETTE_SLOPE = ["#F3EEE4", "#C9A27A", "#7A4B2A"]
PALETTE_RECURRENCE = ["#F3D9C6", "#E3A07D", "#C9603F", "#8E2F22"]
PALETTE_ZONES = ["#5E8C6A", "#8FA66B", "#C4A266", "#8FA0B3"]
PALETTE_RAIN = ["#E8F1F8", "#6FA3CF", "#1D4E89"]
PALETTE_NOBS = ["#D4574E", "#EFE6D8", "#4C9BD6"]
PALETTE_BURNED = ["#3B4A57"]
PALETTE_DVH = ["#4C9BD6", "#EFE6D8", "#C8402B"]
PALETTE_SAR_CANDIDATE = ["#6AAEE0"]
PALETTE_FIRST_YEAR = ["#4C9BD6", "#3FA37F", "#D9A33E", "#E8803A", "#C8402B"]

VIS_RGB: dict[str, Any] = {"bands": ["B4", "B3", "B2"], "min": 0, "max": 0.3, "gamma": 1.2}
VIS_SCORE: dict[str, Any] = {"min": 1, "max": 3, "palette": PALETTE_CONFIDENCE}
VIS_VARIANT_A: dict[str, Any] = {"palette": PALETTE_VARIANT_A}
VIS_NO_EVIDENCE: dict[str, Any] = {"palette": PALETTE_NO_EVIDENCE}
VIS_DNDVI: dict[str, Any] = {"min": -0.5, "max": 0.5, "palette": PALETTE_DNDVI}
VIS_SLOPE: dict[str, Any] = {"min": 0, "max": 45, "palette": PALETTE_SLOPE}
VIS_HILLSHADE: dict[str, Any] = {"min": 0, "max": 255}
VIS_BURNED: dict[str, Any] = {"palette": PALETTE_BURNED}
VIS_NOBS: dict[str, Any] = {"bands": ["n_obs"], "min": 0, "max": 30, "palette": PALETTE_NOBS}
VIS_RECURRENCE: dict[str, Any] = {"min": 1, "max": 4, "palette": PALETTE_RECURRENCE}
VIS_DVH: dict[str, Any] = {"min": -6, "max": 6, "palette": PALETTE_DVH}
VIS_SAR_CANDIDATE: dict[str, Any] = {"palette": PALETTE_SAR_CANDIDATE}
VIS_WORLDCOVER: dict[str, Any] = {
    "min": 10,
    "max": 100,
    "palette": [
        "#2E6B4F",
        "#5E8C6A",
        "#8FA66B",
        "#C4A266",
        "#9AA5AF",
        "#C9A27A",
        "#E7ECF0",
        "#4C9BD6",
        "#7FB08A",
        "#3FA37F",
        "#8FA0B3",
    ],
}


def vis_first_year(year_min: int, year_max: int) -> dict[str, Any]:
    return {"min": year_min, "max": year_max, "palette": PALETTE_FIRST_YEAR}


@dataclass(frozen=True)
class TileLayerSpec:
    """Capa publicada en Earth Engine (compatible con la transición Streamlit)."""

    name: str
    url: str
    shown: bool = True
    opacity: float = 1.0


def publicar(image: ee.Image, vis: dict[str, Any]) -> str:
    """Publica ``image`` con ``vis`` en Earth Engine y devuelve el ``url_format``."""
    with gee_slot():
        map_id = ee.Image(image).getMapId(vis)
    return str(map_id["tile_fetcher"].url_format)


def ee_layer(
    image: ee.Image, vis: dict[str, Any], name: str, shown: bool = True, opacity: float = 1.0
) -> TileLayerSpec:
    return TileLayerSpec(name, publicar(image, vis), shown, opacity)


# --- Registro de capas para el proxy de teselas (/api/teselas/{id}/{z}/{x}/{y}.png) -----------


@dataclass
class RegisteredLayer:
    id: str
    clave: str
    nombre: str
    grupo: str
    par: str
    vis: dict[str, Any]
    opacidad: float
    visible: bool
    leyenda: dict[str, Any]
    builder: Callable[[], ee.Image] | None = None
    url_format: str | None = None
    published_at: float = 0.0
    tipo: str = "raster"
    solo_investigador: bool = False


class LayerRegistry:
    """Mantiene la correspondencia id estable -> constructor de imagen EE y URL vigente."""

    def __init__(self, ttl_s: float = TILE_TTL_S) -> None:
        self._ttl_s = ttl_s
        self._layers: dict[str, RegisteredLayer] = {}
        self._lock = threading.Lock()

    def register(self, entry: RegisteredLayer) -> RegisteredLayer:
        with self._lock:
            existing = self._layers.get(entry.id)
            if (
                existing is not None
                and existing.url_format
                and (time.monotonic() - existing.published_at) < self._ttl_s
            ):
                entry.url_format = existing.url_format
                entry.published_at = existing.published_at
            self._layers[entry.id] = entry
            return entry

    def get(self, layer_id: str) -> RegisteredLayer | None:
        with self._lock:
            return self._layers.get(layer_id)

    def resolve_url(self, layer_id: str, *, force_refresh: bool = False) -> str | None:
        entry = self.get(layer_id)
        if entry is None:
            return None
        now = time.monotonic()
        if (
            not force_refresh
            and entry.url_format
            and (now - entry.published_at) < self._ttl_s
        ):
            return entry.url_format
        if entry.builder is None:
            return entry.url_format
        url = publicar(entry.builder(), entry.vis)
        with self._lock:
            entry.url_format = url
            entry.published_at = time.monotonic()
        return url

    def clear(self) -> None:
        with self._lock:
            self._layers.clear()


REGISTRY = LayerRegistry()


def stable_layer_id(par: str, clave: str, vis: dict[str, Any], method_tag: str) -> str:
    payload = json.dumps(
        {"par": par, "capa": clave, "vis": vis, "metodo": method_tag, "v": __version__},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def dem_terrarium_image(settings: Settings, aoi_key: str) -> ee.Image:
    """Codifica Copernicus DEM GLO-30 al formato RGB Terrarium para MapLibre 3D."""
    analysis = get_analysis(only_sections(settings, "aoi"), aoi_key)
    h = analysis.terrain.elevation.unmask(0).add(32768.0)
    r = h.divide(256.0).floor().clamp(0, 255).toUint8()
    g = h.floor().mod(256).clamp(0, 255).toUint8()
    b = h.subtract(h.floor()).multiply(256.0).floor().clamp(0, 255).toUint8()
    return ee.Image.rgb(r, g, b)


def register_terrain_layer(settings: Settings, aoi_key: str) -> RegisteredLayer:
    vis = {"min": 0, "max": 255}
    layer_id = stable_layer_id("dem", "terreno_glo30", vis, "glo30")
    entry = RegisteredLayer(
        id=layer_id,
        clave="terreno_glo30",
        nombre="Copernicus DEM GLO-30 (Terrarium)",
        grupo="contexto",
        par="dem",
        vis=vis,
        opacidad=1.0,
        visible=False,
        leyenda={"tipo": "continua", "unidad": "m", "items": []},
        builder=lambda s=settings, k=aoi_key: dem_terrarium_image(s, k),
    )
    return REGISTRY.register(entry)


def _legend_confidence() -> dict[str, Any]:
    return {
        "tipo": "ordinal",
        "items": [
            {"etiqueta": "Baja (1)", "color": PALETTE_CONFIDENCE[0]},
            {"etiqueta": "Media (2)", "color": PALETTE_CONFIDENCE[1]},
            {"etiqueta": "Alta (3)", "color": PALETTE_CONFIDENCE[2]},
        ],
    }


def _legend_dndvi() -> dict[str, Any]:
    return {
        "tipo": "divergente",
        "unidad": "ΔNDVI",
        "min": -0.5,
        "max": 0.5,
        "colores": PALETTE_DNDVI,
        "items": [
            {"etiqueta": "−0,5 (pérdida)", "color": PALETTE_DNDVI[0]},
            {"etiqueta": "0,0", "color": PALETTE_DNDVI[2]},
            {"etiqueta": "+0,5 (ganancia)", "color": PALETTE_DNDVI[4]},
        ],
    }


def _legend_slope() -> dict[str, Any]:
    return {
        "tipo": "secuencial",
        "unidad": "°",
        "min": 0,
        "max": 45,
        "colores": PALETTE_SLOPE,
        "items": [
            {"etiqueta": "0°", "color": PALETTE_SLOPE[0]},
            {"etiqueta": "22°", "color": PALETTE_SLOPE[1]},
            {"etiqueta": "45°+", "color": PALETTE_SLOPE[2]},
        ],
    }


def _legend_recurrence() -> dict[str, Any]:
    return {
        "tipo": "ordinal",
        "unidad": "pares",
        "items": [
            {"etiqueta": "1 par", "color": PALETTE_RECURRENCE[0]},
            {"etiqueta": "2 pares", "color": PALETTE_RECURRENCE[1]},
            {"etiqueta": "3 pares", "color": PALETTE_RECURRENCE[2]},
            {"etiqueta": "4+ pares", "color": PALETTE_RECURRENCE[3]},
        ],
    }


def _legend_nobs() -> dict[str, Any]:
    return {
        "tipo": "secuencial",
        "unidad": "obs.",
        "min": 0,
        "max": 30,
        "colores": PALETTE_NOBS,
        "items": [
            {"etiqueta": "0 obs.", "color": PALETTE_NOBS[0]},
            {"etiqueta": "15 obs.", "color": PALETTE_NOBS[1]},
            {"etiqueta": "30+ obs.", "color": PALETTE_NOBS[2]},
        ],
    }


def _legend_zones() -> dict[str, Any]:
    return {
        "tipo": "categorica",
        "items": [
            {"etiqueta": "1 · Intag bajo", "color": PALETTE_ZONES[0]},
            {"etiqueta": "2 · Intag medio-alto", "color": PALETTE_ZONES[1]},
            {"etiqueta": "3 · Valle interandino", "color": PALETTE_ZONES[2]},
            {"etiqueta": "4 · Páramo y cumbre", "color": PALETTE_ZONES[3]},
        ],
    }


def _legend_rain() -> dict[str, Any]:
    return {
        "tipo": "secuencial",
        "unidad": "mm",
        "min": 500,
        "max": 3500,
        "colores": PALETTE_RAIN,
        "items": [
            {"etiqueta": "500 mm", "color": PALETTE_RAIN[0]},
            {"etiqueta": "2 000 mm", "color": PALETTE_RAIN[1]},
            {"etiqueta": "3 500+ mm", "color": PALETTE_RAIN[2]},
        ],
    }


def _legend_landcover() -> dict[str, Any]:
    return {
        "tipo": "categorica",
        "items": [
            {"etiqueta": "Árboles", "color": "#2E6B4F"},
            {"etiqueta": "Arbustos", "color": "#5E8C6A"},
            {"etiqueta": "Pastizal", "color": "#8FA66B"},
            {"etiqueta": "Cultivo", "color": "#C4A266"},
            {"etiqueta": "Urbano", "color": "#9AA5AF"},
            {"etiqueta": "Agua", "color": "#4C9BD6"},
        ],
    }


def build_pair_catalog(
    settings: Settings,
    aoi_key: str,
    pair: YearPair,
    all_pairs: tuple[YearPair, ...] = (),
    *,
    vis_overrides: dict[str, dict[str, Any]] | None = None,
    demo: bool = False,
) -> list[dict[str, Any]]:
    """Construye y registra el catálogo completo de capas (4 grupos de la sección 8.2)."""
    mtag = method_fingerprint(settings)
    par_id = f"{pair.year_from}-{pair.year_to}"
    overrides = vis_overrides or {}

    def _vis(clave: str, default: dict[str, Any]) -> dict[str, Any]:
        return overrides.get(clave, default)

    def _make_raster(
        clave: str,
        nombre: str,
        grupo: str,
        vis: dict[str, Any],
        leyenda: dict[str, Any],
        opacidad: float,
        visible: bool,
        builder: Callable[[], ee.Image] | None,
        *,
        solo_investigador: bool = False,
    ) -> dict[str, Any]:
        layer_id = stable_layer_id(par_id, clave, vis, mtag)
        entry = RegisteredLayer(
            id=layer_id,
            clave=clave,
            nombre=nombre,
            grupo=grupo,
            par=par_id,
            vis=vis,
            opacidad=opacidad,
            visible=visible,
            leyenda=leyenda,
            builder=None if demo else builder,
            tipo="raster",
            solo_investigador=solo_investigador,
        )
        REGISTRY.register(entry)
        return {
            "id": entry.id,
            "clave": entry.clave,
            "nombre": entry.nombre,
            "grupo": entry.grupo,
            "tipo": "raster",
            "tiles": f"/api/teselas/{entry.id}/{{z}}/{{x}}/{{y}}.png",
            "opacidad": entry.opacidad,
            "visible": entry.visible,
            "leyenda": entry.leyenda,
            "solo_investigador": entry.solo_investigador,
        }

    def _make_vector(
        clave: str,
        nombre: str,
        grupo: str,
        leyenda: dict[str, Any],
        opacidad: float,
        visible: bool,
        endpoint: str,
        *,
        solo_investigador: bool = False,
    ) -> dict[str, Any]:
        return {
            "id": clave,
            "clave": clave,
            "nombre": nombre,
            "grupo": grupo,
            "tipo": "vector",
            "tiles": None,
            "datos_url": endpoint,
            "opacidad": opacidad,
            "visible": visible,
            "leyenda": leyenda,
            "solo_investigador": solo_investigador,
        }

    s_b2 = pair_settings(settings, "B2")
    s_b2z = pair_settings(settings, "B2Z")
    s_b = pair_settings(settings)

    def _rain_period_image() -> ee.Image:
        col = ee.ImageCollection("UCSB-CHG/CHIRPS/DAILY").filterDate(
            f"{pair.year_to}-01-01", f"{pair.year_to + 1}-01-01"
        )
        return col.sum().clip(get_analysis(s_b, aoi_key).aoi)

    def _worldcover_image() -> ee.Image:
        return (
            ee.ImageCollection("ESA/WorldCover/v200")
            .first()
            .select("Map")
            .clip(get_analysis(s_b, aoi_key).aoi)
        )

    def _recurrence_image() -> ee.Image:
        analysis = get_analysis(s_b2, aoi_key)
        use_pairs = all_pairs or (pair,)
        scores = [analysis.pair_change(p, variant="B2").score for p in use_pairs]
        return recurrence(scores)

    y0, y1 = pair.year_from, pair.year_to
    catalog: list[dict[str, Any]] = [
        # --- Grupo 1: Detección ---
        _make_vector(
            "b2",
            f"Candidatos B2 ({pair.label})",
            "deteccion",
            _legend_confidence(),
            0.85,
            True,
            f"/api/pares/{par_id}/candidatos?variante=B2",
        ),
        _make_vector(
            "b2z",
            f"Variante B2Z · zonas × pendiente ({pair.label})",
            "deteccion",
            _legend_confidence(),
            0.85,
            False,
            f"/api/pares/{par_id}/candidatos?variante=B2Z",
        ),
        _make_raster(
            "b2_raster",
            f"Ráster candidatos B2 ({pair.label})",
            "deteccion",
            _vis("b2_raster", VIS_SCORE),
            _legend_confidence(),
            0.75,
            False,
            lambda: get_analysis(s_b2, aoi_key).pair_change(pair, variant="B2").score,
            solo_investigador=True,
        ),
        _make_raster(
            "variante_a",
            f"Variante A · solo espectral ({pair.label})",
            "deteccion",
            _vis("variante_a", VIS_VARIANT_A),
            {"tipo": "categorica", "items": [{"etiqueta": "Solo espectral (A)", "color": PALETTE_VARIANT_A[0]}]},
            0.75,
            False,
            lambda: get_analysis(s_b, aoi_key).pair_change(pair).mask_a.selfMask(),
        ),
        _make_raster(
            "sin_evidencia",
            f"Sin evidencia · nubes ({pair.label})",
            "deteccion",
            _vis("sin_evidencia", VIS_NO_EVIDENCE),
            {
                "tipo": "categorica",
                "trama": "diagonal",
                "items": [{"etiqueta": "Sin datos válidos", "color": PALETTE_NO_EVIDENCE[0], "trama": True}],
            },
            0.45,
            True,
            lambda: get_analysis(s_b2, aoi_key).pair_change(pair, variant="B2").no_evidence,
        ),
        _make_raster(
            "dndvi",
            f"ΔNDVI ({pair.label})",
            "deteccion",
            _vis("dndvi", VIS_DNDVI),
            _legend_dndvi(),
            0.8,
            False,
            lambda: get_analysis(s_b2, aoi_key).pair_change(pair, variant="B2").d_ndvi,
        ),
        _make_raster(
            "recurrencia",
            "Recurrencia en la serie",
            "deteccion",
            _vis("recurrencia", VIS_RECURRENCE),
            _legend_recurrence(),
            0.8,
            False,
            _recurrence_image,
        ),
        # --- Grupo 2: Contexto ---
        _make_vector(
            "zonas",
            "Zonas ZE (4 zonas físicas)",
            "contexto",
            _legend_zones(),
            0.5,
            False,
            "/api/zonas",
        ),
        _make_raster(
            "pendiente",
            "Pendiente (DEM 30 m)",
            "contexto",
            _vis("pendiente", VIS_SLOPE),
            _legend_slope(),
            0.65,
            False,
            lambda: get_analysis(s_b, aoi_key).terrain.slope,
        ),
        _make_raster(
            "sombreado",
            "Sombreado del relieve",
            "contexto",
            _vis("sombreado", VIS_HILLSHADE),
            {"tipo": "continua", "items": [{"etiqueta": "Relieve GLO-30", "color": "#8694A2"}]},
            0.5,
            False,
            lambda: get_analysis(s_b, aoi_key).terrain.hillshade,
        ),
        _make_raster(
            "quemas",
            "Quemas MODIS en el periodo",
            "contexto",
            _vis("quemas", VIS_BURNED),
            {"tipo": "categorica", "items": [{"etiqueta": "Área quemada (MODIS)", "color": PALETTE_BURNED[0]}]},
            0.6,
            False,
            lambda: get_analysis(s_b, aoi_key).pair_burned(pair).selfMask(),
        ),
        _make_raster(
            "lluvia",
            f"Lluvia acumulada {y1} (CHIRPS)",
            "contexto",
            _vis("lluvia", {"min": 500, "max": 3500, "palette": PALETTE_RAIN}),
            _legend_rain(),
            0.55,
            False,
            _rain_period_image,
        ),
        _make_raster(
            "cobertura",
            "Cobertura del suelo (WorldCover)",
            "contexto",
            _vis("cobertura", VIS_WORLDCOVER),
            _legend_landcover(),
            0.55,
            False,
            _worldcover_image,
        ),
        # --- Grupo 3: Imagen ---
        _make_raster(
            "rgb_inicio",
            f"Sentinel-2 RGB {y0}",
            "imagen",
            _vis("rgb_inicio", VIS_RGB),
            {"tipo": "rgb", "items": [{"etiqueta": f"Compuesto {y0}", "color": "#5E8C6A"}]},
            1.0,
            False,
            lambda: get_analysis(s_b2, aoi_key).annual_b2(y0),
        ),
        _make_raster(
            "rgb_fin",
            f"Sentinel-2 RGB {y1}",
            "imagen",
            _vis("rgb_fin", VIS_RGB),
            {"tipo": "rgb", "items": [{"etiqueta": f"Compuesto {y1}", "color": "#5E8C6A"}]},
            1.0,
            False,
            lambda: get_analysis(s_b2, aoi_key).annual_b2(y1),
        ),
        {
            "id": "wayback_hr",
            "clave": "wayback_hr",
            "nombre": "Alta resolución (Esri World Imagery)",
            "grupo": "imagen",
            "tipo": "raster",
            "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
            "opacidad": 1.0,
            "visible": False,
            "leyenda": {"tipo": "rgb", "items": [{"etiqueta": "Satélite ≤ 1 m", "color": "#7A9CC6"}]},
            "solo_investigador": False,
        },
        _make_raster(
            "n_obs",
            f"Observaciones limpias {y1} (n_obs)",
            "imagen",
            _vis("n_obs", VIS_NOBS),
            _legend_nobs(),
            0.7,
            False,
            lambda: get_analysis(only_sections(settings, "sentinel2"), aoi_key).annual(y1),
        ),
        # --- Grupo 4: Referencia ---
        _make_vector(
            "sngr",
            f"Eventos SNGR ({pair.label})",
            "referencia",
            {
                "tipo": "simbolo",
                "items": [{"etiqueta": "Movimiento en masa SNGR", "color": "#F2D16B"}],
            },
            1.0,
            True,
            f"/api/sngr/eventos?par={par_id}",
        ),
        _make_vector(
            "eventos_conocidos",
            "Eventos conocidos",
            "referencia",
            {
                "tipo": "simbolo",
                "items": [{"etiqueta": "Evento reportado", "color": "#6AAEE0"}],
            },
            1.0,
            False,
            "/api/eventos",
        ),
        _make_vector(
            "validacion",
            "Puntos de validación (etiquetados)",
            "referencia",
            {
                "tipo": "categorica",
                "items": [
                    {"etiqueta": "Deslizamiento", "color": "#D4574E"},
                    {"etiqueta": "No deslizamiento", "color": "#4C9BD6"},
                    {"etiqueta": "Incierto", "color": "#9AA5AF"},
                ],
            },
            1.0,
            False,
            "/api/validacion/muestra_2019_2020/puntos?pendientes=0",
        ),
    ]
    # Registrar también capa ráster B2Z en modo investigador si existe zonificación
    if settings.zonificacion.path().exists():
        catalog.insert(
            3,
            _make_raster(
                "b2z_raster",
                f"Ráster B2Z ({pair.label})",
                "deteccion",
                _vis("b2z_raster", VIS_SCORE),
                _legend_confidence(),
                0.75,
                False,
                lambda: get_analysis(s_b2z, aoi_key).pair_change(pair, variant="B2Z").score,
                solo_investigador=True,
            ),
        )
    return catalog


# --- Funciones compatibles con la transición de app/services.py -------------------------------


@memo(ttl=TILE_TTL_S, maxsize=32)
def _year_layers(settings: Settings, aoi_key: str, year: int) -> list[TileLayerSpec]:
    comp = get_analysis(settings, aoi_key).annual(year)
    return [
        ee_layer(comp, VIS_RGB, f"RGB {year}"),
        ee_layer(comp, VIS_NOBS, f"Observaciones limpias {year}", opacity=0.75),
    ]


def year_layers(settings: Settings, aoi_key: str, year: int) -> list[TileLayerSpec]:
    return _year_layers(only_sections(settings, "sentinel2"), aoi_key, year)


@memo(ttl=TILE_TTL_S, maxsize=32)
def _pair_layers(settings: Settings, aoi_key: str, pair: YearPair) -> list[TileLayerSpec]:
    analysis = get_analysis(settings, aoi_key)
    change = analysis.pair_change(pair)
    terrain = analysis.terrain
    y0, y1 = pair.year_from, pair.year_to
    label_b = {
        "B2Z": f"Variante B2Z (zonas × pendiente) {pair.label}",
        "B2": f"Variante B2 (candidatos v2) {pair.label}",
    }.get(settings.deteccion.variant_mode, f"Variante B (candidatos) {pair.label}")
    return [
        ee_layer(terrain.hillshade, VIS_HILLSHADE, "Sombreado (DEM)", shown=False),
        ee_layer(terrain.slope, VIS_SLOPE, "Pendiente (°)", shown=False, opacity=0.7),
        ee_layer(analysis.annual(y0), VIS_RGB, f"RGB {y0}", shown=False),
        ee_layer(analysis.annual(y1), VIS_RGB, f"RGB {y1}", shown=False),
        ee_layer(change.d_ndvi, VIS_DNDVI, f"ΔNDVI {pair.label}", shown=False, opacity=0.8),
        ee_layer(change.no_evidence, VIS_NO_EVIDENCE, f"Sin evidencia {pair.label}", opacity=0.5),
        ee_layer(
            change.mask_a.selfMask(),
            VIS_VARIANT_A,
            f"Variante A (solo cambio espectral) {pair.label}",
            shown=False,
            opacity=0.8,
        ),
        ee_layer(
            analysis.pair_burned(pair).selfMask(),
            VIS_BURNED,
            "Quemas MODIS en el periodo",
            shown=False,
            opacity=0.6,
        ),
        ee_layer(change.score, VIS_SCORE, label_b),
    ]


def pair_layers(settings: Settings, aoi_key: str, pair: YearPair) -> list[TileLayerSpec]:
    return _pair_layers(pair_settings(settings), aoi_key, pair)


@memo(ttl=TILE_TTL_S, maxsize=16)
def _series_layers(
    settings: Settings, aoi_key: str, pairs: tuple[YearPair, ...]
) -> list[TileLayerSpec]:
    if not pairs:
        return []
    analysis = get_analysis(settings, aoi_key)
    scores = {p.year_to: analysis.pair_change(p).score for p in pairs}
    years = [p.year_to for p in pairs]
    return [
        ee_layer(
            first_detection_year(scores),
            vis_first_year(min(years), max(years)),
            "Año de primera detección",
            shown=False,
        ),
        ee_layer(
            recurrence(list(scores.values())),
            VIS_RECURRENCE,
            "Recurrencia (n.º de pares)",
            shown=False,
        ),
    ]


def series_layers(
    settings: Settings, aoi_key: str, pairs: tuple[YearPair, ...]
) -> list[TileLayerSpec]:
    return _series_layers(pair_settings(settings), aoi_key, pairs)
