"""Contratos Pydantic (OpenAPI) y errores estables de la API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ErrorCode = Literal[
    "gee_no_autenticado",
    "gee_timeout",
    "gee_cuota",
    "region_demasiado_grande",
    "no_encontrado",
    "conflicto_etiqueta",
    "entrada_invalida",
]

Variant = Literal["A", "B", "B2", "B2Z"]
LabelValue = Literal["deslizamiento", "no_deslizamiento", "incierto"]
ExportObject = Literal["candidatos", "region", "validacion"]
ExportFormat = Literal["gpkg", "geojson", "kml", "csv"]


class ApiError(Exception):
    """Excepción controlada que se serializa con el esquema estándar de error."""

    def __init__(
        self,
        codigo: ErrorCode,
        mensaje: str,
        *,
        status_code: int = 400,
        detalle: dict[str, Any] | None = None,
    ) -> None:
        self.codigo = codigo
        self.mensaje = mensaje
        self.status_code = status_code
        self.detalle = detalle or {}
        super().__init__(mensaje)


class ErrorBody(BaseModel):
    codigo: ErrorCode
    mensaje: str
    detalle: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorBody


# --- Estado, AOI, cobertura y pares -----------------------------------------------------------


class EstadoResponse(BaseModel):
    version: str
    metodo_congelado: bool
    huella_metodo: str
    diferencias_metodo: list[str]
    proyecto_gee: str
    conexion_gee_ok: bool
    gee_error: str | None = None
    modo_demo: bool = False
    variante_defecto: str
    parametros: dict[str, Any]


class AoiResponse(BaseModel):
    descripcion: str
    limites: list[float]  # [min_lon, min_lat, max_lon, max_lat]
    centro: list[float]  # [lat, lon]
    geojson: dict[str, Any]
    velo_exterior: dict[str, Any]


class CoberturaAnual(BaseModel):
    anio: int
    n_escenas: int
    cobertura_al_menos_1: float
    cobertura_min_obs: float
    mediana_obs: float | None = None
    calidad: str


class ParItem(BaseModel):
    id: str  # "2019-2020"
    etiqueta: str  # "2019→2020"
    anio_inicio: int
    anio_fin: int
    anio_persistencia: int | None = None
    calidad: str


# --- Mapa, capas y candidatos -----------------------------------------------------------------


class CapaCatalogo(BaseModel):
    id: str
    clave: str
    nombre: str
    grupo: str
    tipo: str
    tiles: str | None = None
    datos_url: str | None = None
    opacidad: float
    visible: bool
    leyenda: dict[str, Any]
    solo_investigador: bool = False


class EstadisticasParResponse(BaseModel):
    par: str
    variante: str
    total_km2: float
    variante_a_km2: float
    sin_evidencia_km2: float
    fraccion_filtrada: float | None = None
    persistencia_verificada: bool
    por_confianza_km2: dict[str, float]


# --- Región y áreas guardadas -----------------------------------------------------------------


class RegionResumenRequest(BaseModel):
    geometria: dict[str, Any]
    par: str


class RegionAnalisisRequest(BaseModel):
    geometria: dict[str, Any]
    par: str
    variante: Variant = "B2"
    parametros: dict[str, Any] | None = None


class RegionPerfilRequest(BaseModel):
    linea: dict[str, Any]
    par: str = "2019-2020"
    n: int = Field(default=128, ge=4, le=256)


class AreaGuardadaRequest(BaseModel):
    nombre: str = Field(min_length=1, max_length=120)
    geometria: dict[str, Any]


# --- Trabajos largos --------------------------------------------------------------------------


class TrabajoResponse(BaseModel):
    id: str
    tipo: str
    estado: Literal["en_cola", "ejecutando", "listo", "error", "cancelado"]
    progreso: float = Field(ge=0.0, le=1.0)
    mensaje: str = ""
    resultado: Any = None
    error: ErrorBody | None = None
    creado_utc: str
    actualizado_utc: str


# --- Validación -------------------------------------------------------------------------------


class GuardarEtiquetaRequest(BaseModel):
    etiqueta: LabelValue | None = None
    causa: str = ""
    interprete: str = ""
    notas: str = ""
    version: int | None = None


class DeshacerEtiquetaRequest(BaseModel):
    interprete: str = ""


class CrearCampanaRequest(BaseModel):
    par: str
    prefijo: str = "muestra_investigador"
    n_ambas: int = Field(default=60, ge=0, le=500)
    n_solo_a: int = Field(default=40, ge=0, le=500)
    n_ninguna: int = Field(default=60, ge=0, le=1000)
    semilla: int = Field(default=42, ge=0, le=1_000_000)
    bloque_km: float = Field(default=5.0, ge=1.0, le=50.0)
    fraccion_prueba: float = Field(default=0.5, ge=0.2, le=0.8)


class IouRequest(BaseModel):
    par: str
    referencia: dict[str, Any]


# --- SNGR, Eventos y Exportación --------------------------------------------------------------


class SngrControlesRequest(BaseModel):
    par: str
    variante: Variant = "B2"
    n_azar: int = Field(default=1000, ge=50, le=3000)
    n_anillo: int = Field(default=20, ge=5, le=50)


class EventoAnalisisRequest(BaseModel):
    pre_dias: int | None = Field(default=None, ge=15, le=365)
    post_dias: int | None = Field(default=None, ge=15, le=365)
    radio_km: float | None = Field(default=None, ge=0.5, le=50.0)
    orbita: Literal["DESCENDING", "ASCENDING"] | None = None


class NuevoEventoRequest(BaseModel):
    nombre: str = Field(min_length=1, max_length=200)
    fecha: str  # YYYY-MM-DD
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)
    radio_km: float = Field(default=3.0, ge=0.5, le=50.0)
    fuente: str = ""


class ExportarRequest(BaseModel):
    objeto: ExportObject
    formato: ExportFormat
    par: str | None = None
    variante: Variant = "B2"
    campana: str | None = None
    geometria: dict[str, Any] | None = None
    candidatos: list[dict[str, Any]] | None = None
    filtros: dict[str, Any] = Field(default_factory=dict)


class ExportarDriveRequest(BaseModel):
    tipo: Literal["vector", "raster"] = "vector"
    par: str
    variante: Variant = "B2"
    escala: int = Field(default=10, ge=10, le=30)
    area_minima_m2: float = Field(default=500.0, ge=0.0)
    carpeta: str = "deslizamientos_cotacachi"
    formato: Literal["SHP", "GeoJSON", "KML", "CSV"] = "SHP"
