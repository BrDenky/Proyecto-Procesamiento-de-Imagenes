"""Lógica pura de zonificación del cantón (sin dependencia de Earth Engine).

Incluye construcción de malla UTM, vecindad torre/reina con reparación de islas,
interpolación bilineal de lluvia CHIRPS, preprocesamiento con pesos por grupo y PCA,
posprocesamiento común (contigüidad y área mínima), histogramas de ruido ΔNDVI estable,
criterios C1–C7 y reglas de selección y pre-registro (``plan_zonificacion.md`` §§4–10).

Regla de independencia: ninguna función de este módulo acepta columnas derivadas de
etiquetas de la muestra, detecciones A/B/B2, inventario SNGR o susceptibilidad IIGE.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy import sparse
from scipy.interpolate import RegularGridInterpolator
from scipy.optimize import linear_sum_assignment
from scipy.sparse import csgraph
from shapely.geometry import box, shape

from deslizamientos.domain.geometry import geometry_of
from deslizamientos.domain.precipitation import RainClimatology, RainGrid

WORKING_CRS = "EPSG:32617"
DEFAULT_SEED = 20261209
RESERVE_PAIRS: tuple[str, ...] = ("2023→2024", "2024→2025")
METHOD_COMPLEXITY_ORDER: tuple[str, ...] = ("R0", "M3", "M1", "M2", "M4", "M5", "M7", "M6", "R1")

FORBIDDEN_COLUMNS: frozenset[str] = frozenset(
    {
        "estrato",
        "pred_a",
        "pred_b",
        "etiqueta",
        "causa",
        "interprete",
        "notas",
        "particion",
        "score",
        "score_max",
        "dndvi",
        "dndmi",
        "dmsavi",
        "dbsi",
        "dnbr",
        "rdndvi",
        "recurrence_a",
        "recurrence_b",
        "iige_class",
        "sngr_id",
        "sigma_celda",
        "n_estables",
        "prob_deslizamiento",
    }
)
_FORBIDDEN_PREFIXES: tuple[str, ...] = ("prob_", "b2_", "sngr_")


def check_no_forbidden_columns(columns: Sequence[str], context: str = "zonificacion") -> None:
    """Rechaza columnas que violen la regla de independencia o filtren detección/etiquetas."""
    bad: list[str] = []
    for col in columns:
        low = str(col).strip().lower()
        if low in FORBIDDEN_COLUMNS or any(low.startswith(p) for p in _FORBIDDEN_PREFIXES):
            bad.append(str(col))
    if bad:
        raise ValueError(
            f"Regla de independencia violada en {context}: columnas prohibidas {sorted(bad)}."
        )


def _pair_slug(pair: str) -> str:
    return pair.replace("→", "_").replace("->", "_").replace(" ", "")


def _slug_to_pair(slug: str) -> str:
    if "_" in slug:
        parts = slug.split("_")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            return f"{parts[0]}→{parts[1]}"
    return slug


# ---------------------------------------------------------------------------
# Protocolo pre-registrado (§3.3)
# ---------------------------------------------------------------------------


def default_protocol(
    usable_pairs: Sequence[str] | None = None,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Construye el protocolo pre-registrado completo según ``plan_zonificacion.md``."""
    train = ["2019→2020", "2020→2021"]
    val = ["2021→2022", "2022→2023"]
    reserve = list(RESERVE_PAIRS)
    if usable_pairs is not None:
        usable_set = set(usable_pairs)
        train = [p for p in train if p in usable_set]
        val = [p for p in val if p in usable_set]
        reserve = [p for p in reserve if p in usable_set]

    return {
        "version_protocolo": 1,
        "fecha_creacion_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "semilla_maestra": int(seed),
        "pares": {
            "entrenamiento": train,
            "validacion": val,
            "reserva": reserve,
            "nota_2018": "Año 2018 excluido por cobertura (coverage_min_obs=0.030 < 0.50).",
        },
        "malla": {
            "principal_m": 1000,
            "sensibilidad_m": 500,
            "frac_aoi_min": 0.25,
            "vecindad_principal": "rook",
            "vecindad_sensibilidad": "queen",
            "umbral_agua": 0.5,
        },
        "variables": {
            "grupos": {
                "terreno": [
                    "elev_med",
                    "elev_rango",
                    "pend_media",
                    "pend_p90",
                    "rugosidad",
                    "northness",
                    "eastness",
                    "tpi_med",
                    "hand_med",
                ],
                "clima": ["lluvia_anual", "lluvia_estac", "lluvia_p95_5d"],
                "nubosidad": ["frac_limpia", "nobs_med"],
                "vegetacion": ["ndvi_med", "ndvi_amp"],
                "cobertura": ["dw_trees", "dw_crops", "dw_grass", "dw_bare", "dw_built"],
                "hidrografia": ["vertiente"],
            },
            "log_vars": ["hand_med", "lluvia_p95_5d", "rugosidad"],
            "logit_vars": ["dw_trees", "dw_crops", "dw_grass", "dw_bare", "dw_built", "frac_limpia"],
            "conjuntos": {
                "F1": ["terreno", "clima", "hidrografia"],
                "F2": ["terreno", "clima", "hidrografia", "vegetacion", "cobertura"],
                "F3": ["terreno", "clima", "hidrografia", "vegetacion", "cobertura", "nubosidad"],
            },
        },
        "preprocesamiento": {
            "winsor": [1.0, 99.0],
            "scaling": "robust",
            "pca_variance": 0.90,
        },
        "metodos": {
            "R0": {"params": [{}]},
            "R1": {"params": [{}]},
            "M1": {"k": [2, 3, 4, 5, 6, 7, 8], "features": ["F1", "F2", "F3"], "n_seeds": 20},
            "M2": {
                "k": [2, 3, 4, 5, 6, 7, 8],
                "covariance_type": ["full", "diag"],
                "features": ["F1", "F2", "F3"],
                "n_seeds": 20,
            },
            "M3": {
                "k": [2, 3, 4, 5, 6, 7, 8],
                "features": ["F1", "F2", "F3"],
                "connectivity": ["rook", "queen"],
                "vertiente_hard": [False, True],
            },
            "M4": {
                "k": [2, 3, 4, 5, 6, 7, 8],
                "min_area_km2": [100.0, 200.0, 300.0],
                "features": ["F1", "F2", "F3"],
            },
            "M5": {
                "k": [2, 3, 4, 5, 6, 7, 8],
                "linkage": ["fullorder-wardlinkage", "fullorder-completelinkage"],
                "min_area_km2": [100.0, 200.0, 300.0],
                "features": ["F1", "F2", "F3"],
            },
            "M6": {
                "min_area_km2": [100.0, 200.0, 300.0, 400.0],
                "features": ["F1", "F2", "F3"],
                "n_seeds": 20,
            },
            "M7": {
                "snic_size": [10, 20],
                "k": [2, 3, 4, 5, 6, 7, 8],
                "features": ["F2", "F3"],
            },
        },
        "seleccion": {
            "min_area_km2": 100.0,
            "k_min": 3,
            "k_max": 6,
            "max_reassigned_frac": 0.25,
            "min_stability_ari": 0.70,
            "require_beat_r1": True,
            "pesos": {
                "c4_transferencia": 0.25,
                "c4_uniformidad": 0.20,
                "c3_estabilidad": 0.20,
                "c5_interpretabilidad": 0.15,
                "c1_r2": 0.10,
                "c2_compacidad": 0.10,
            },
            "bootstrap_ranking_n": 200,
            "orden_simplicidad": list(METHOD_COMPLEXITY_ORDER[:-1]),
        },
        "ruido_y_coherencia": {
            "k_adaptativo": 5.5,
            "adaptive_min_drop": -0.15,
            "sigma_min_pixeles": 2000,
            "min_pixels_cell": 500,
            "block_km": 5.0,
            "bootstrap_coherencia_n": 1000,
            "regla_decision": {
                "ic_iqr_max_sup": 0.0,
                "ic_cv_max_sup": 0.05,
                "max_densidad_borde_ratio": 1.50,
                "max_caida_sngr_pp": 10.0,
            },
        },
    }


def write_protocol(protocol_path: Path, protocol: Mapping[str, Any]) -> tuple[Path, str]:
    """Escribe ``protocolo.json`` (falla si ya existe) y ``protocolo.sha256``."""
    if protocol_path.exists():
        raise FileExistsError(
            f"{protocol_path} ya existe: el protocolo pre-registrado no se sobrescribe."
        )
    protocol_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(protocol, ensure_ascii=False, indent=2) + "\n"
    protocol_path.write_text(text, encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    sha_path = protocol_path.with_suffix(".sha256")
    sha_path.write_text(f"{digest}  {protocol_path.name}\n", encoding="utf-8")
    return sha_path, digest


def load_protocol(protocol_path: Path) -> tuple[dict[str, Any], str]:
    """Carga ``protocolo.json`` y devuelve ``(dict, sha256)`` verificando ``.sha256`` si existe."""
    text = protocol_path.read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    sha_path = protocol_path.with_suffix(".sha256")
    if sha_path.exists():
        expected = sha_path.read_text(encoding="utf-8").strip().split()[0]
        if expected != digest:
            raise ValueError(
                f"Hash de {protocol_path.name} alterado ({digest[:12]} != {expected[:12]})."
            )
    return json.loads(text), digest


# ---------------------------------------------------------------------------
# Malla y vecindad (Fase Z1)
# ---------------------------------------------------------------------------


def _connect_components(
    rows_idx: list[int],
    cols_idx: list[int],
    xs: np.ndarray,
    ys: np.ndarray,
    mask: np.ndarray | None = None,
) -> tuple[sparse.csr_matrix, tuple[tuple[int, int], ...]]:
    """Construye matriz simétrica binaria conectando componentes aislados por centroide cercano."""
    n = len(xs)
    mat = sparse.csr_matrix((np.ones(len(rows_idx), dtype=np.int8), (rows_idx, cols_idx)), shape=(n, n))
    mat = (mat + mat.T).astype(bool).astype(np.int8).tocsr()
    if n <= 1:
        return mat, ()

    active = np.ones(n, dtype=bool) if mask is None else np.asarray(mask, dtype=bool)
    act_idx = np.flatnonzero(active)
    if len(act_idx) <= 1:
        return mat, ()

    links: list[tuple[int, int]] = []
    while True:
        sub = mat[act_idx][:, act_idx]
        n_comp, comp = csgraph.connected_components(sub, directed=False)
        if n_comp <= 1:
            break
        sizes = np.bincount(comp)
        main_comp = int(np.argmax(sizes))
        main_nodes = act_idx[comp == main_comp]
        other_nodes = act_idx[comp != main_comp]

        d2 = (xs[other_nodes, None] - xs[main_nodes, None].T) ** 2 + (
            ys[other_nodes, None] - ys[main_nodes, None].T
        ) ** 2
        best_o, best_m = np.unravel_index(int(np.argmin(d2)), d2.shape)
        u, v = int(other_nodes[best_o]), int(main_nodes[best_m])
        rows_idx.extend([u, v])
        cols_idx.extend([v, u])
        links.append((min(u, v), max(u, v)))
        mat = sparse.csr_matrix(
            (np.ones(len(rows_idx), dtype=np.int8), (rows_idx, cols_idx)), shape=(n, n)
        )
        mat = (mat + mat.T).astype(bool).astype(np.int8).tocsr()
    return mat, tuple(links)


@dataclass(frozen=True)
class Grid:
    """Malla regular en EPSG:32617 con área útil en el AOI y vecindad conexa."""

    cells: gpd.GeoDataFrame
    size_m: int
    island_links: tuple[tuple[str, str], ...] = ()

    def adjacency(self, kind: str = "rook", exclude_water: bool = False) -> sparse.csr_matrix:
        if kind not in ("rook", "queen"):
            raise ValueError(f"kind debe ser 'rook' o 'queen' (recibido {kind!r}).")
        rows = self.cells["row"].to_numpy(dtype=int)
        cols = self.cells["col"].to_numpy(dtype=int)
        coord_to_idx = {(int(r), int(c)): i for i, (r, c) in enumerate(zip(rows, cols, strict=True))}

        offsets = (
            ((-1, 0), (1, 0), (0, -1), (0, 1))
            if kind == "rook"
            else (
                (-1, 0),
                (1, 0),
                (0, -1),
                (0, 1),
                (-1, -1),
                (-1, 1),
                (1, -1),
                (1, 1),
            )
        )
        edge_r: list[int] = []
        edge_c: list[int] = []
        for idx, (r, c) in enumerate(zip(rows, cols, strict=True)):
            for dr, dc in offsets:
                j = coord_to_idx.get((int(r) + dr, int(c) + dc))
                if j is not None and j != idx:
                    edge_r.append(idx)
                    edge_c.append(j)

        centroids = self.cells.geometry.centroid
        xs = centroids.x.to_numpy(dtype=float)
        ys = centroids.y.to_numpy(dtype=float)
        mask = None
        if exclude_water and "es_agua" in self.cells.columns:
            mask = ~self.cells["es_agua"].to_numpy(dtype=bool)
        W, _ = _connect_components(edge_r, edge_c, xs, ys, mask=mask)
        return W


def build_grid(
    aoi_geojson: Mapping[str, Any], size_m: int = 1000, min_frac: float = 0.25
) -> Grid:
    """Genera malla cuadrada en ``EPSG:32617`` manteniendo celdas con ``frac_aoi >= min_frac``."""
    if size_m <= 0 or not (0.0 < min_frac <= 1.0):
        raise ValueError("size_m debe ser > 0 y min_frac estar en (0, 1].")

    geom_raw = shape(geometry_of(dict(aoi_geojson)))
    aoi_utm = gpd.GeoSeries([geom_raw], crs="EPSG:4326").to_crs(WORKING_CRS).iloc[0]
    minx, miny, maxx, maxy = aoi_utm.bounds
    x_start = math.floor(minx / size_m) * size_m
    y_start = math.floor(miny / size_m) * size_m
    x_end = math.ceil(maxx / size_m) * size_m
    y_end = math.ceil(maxy / size_m) * size_m

    cell_area = float(size_m * size_m)
    records: list[dict[str, Any]] = []
    n_cols = round((x_end - x_start) / size_m)
    n_rows = round((y_end - y_start) / size_m)

    for r in range(n_rows):
        y0 = y_start + r * size_m
        y1 = y0 + size_m
        for c in range(n_cols):
            x0 = x_start + c * size_m
            x1 = x0 + size_m
            sq = box(x0, y0, x1, y1)
            if not sq.intersects(aoi_utm):
                continue
            inter = sq.intersection(aoi_utm)
            frac = float(inter.area / cell_area)
            if frac + 1e-12 < min_frac:
                continue
            records.append(
                {
                    "cell_id": f"{r}_{c}",
                    "row": r,
                    "col": c,
                    "area_km2_aoi": round(float(inter.area) / 1e6, 6),
                    "frac_aoi": round(frac, 6),
                    "es_agua": False,
                    "_clipped": inter,
                    "geometry": sq,
                }
            )

    if not records:
        raise ValueError("Ninguna celda cumplió min_frac dentro del AOI.")

    gdf = gpd.GeoDataFrame(records, geometry="geometry", crs=WORKING_CRS)
    clipped_centroids_wgs = (
        gpd.GeoSeries([r["_clipped"] for r in records], crs=WORKING_CRS)
        .centroid.to_crs("EPSG:4326")
    )
    gdf["centroid_lat"] = clipped_centroids_wgs.y.round(6).to_numpy()
    gdf["centroid_lon"] = clipped_centroids_wgs.x.round(6).to_numpy()
    gdf = gdf.drop(columns=["_clipped"]).reset_index(drop=True)

    # Detectar y registrar posibles enlaces de islas en la vecindad torre
    rows = gdf["row"].to_numpy(dtype=int)
    cols = gdf["col"].to_numpy(dtype=int)
    coord_to_idx = {(int(r), int(c)): i for i, (r, c) in enumerate(zip(rows, cols, strict=True))}
    edge_r: list[int] = []
    edge_c: list[int] = []
    for idx, (r, c) in enumerate(zip(rows, cols, strict=True)):
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            j = coord_to_idx.get((int(r) + dr, int(c) + dc))
            if j is not None:
                edge_r.append(idx)
                edge_c.append(j)
    cent = gdf.geometry.centroid
    _, raw_links = _connect_components(edge_r, edge_c, cent.x.to_numpy(), cent.y.to_numpy())
    id_list = gdf["cell_id"].tolist()
    island_links = tuple((id_list[u], id_list[v]) for u, v in raw_links)
    return Grid(cells=gdf, size_m=int(size_m), island_links=island_links)


def flag_water(grid: Grid, water_frac: Mapping[str, float], threshold: float = 0.5) -> Grid:
    """Marca ``es_agua = True`` donde la fracción de agua supera ``threshold``."""
    cells = grid.cells.copy()
    cells["es_agua"] = [float(water_frac.get(cid, 0.0) or 0.0) > threshold for cid in cells["cell_id"]]
    return replace(grid, cells=cells)


def grid_from_geojson(geojson: Mapping[str, Any], size_m: int = 1000) -> Grid:
    """Reconstruye un ``Grid`` a partir de ``malla_<tam>.geojson``."""
    gdf = gpd.GeoDataFrame.from_features(geojson["features"], crs="EPSG:4326").to_crs(WORKING_CRS)
    if "es_agua" not in gdf.columns:
        gdf["es_agua"] = False
    if "row" not in gdf.columns or "col" not in gdf.columns:
        parts = gdf["cell_id"].astype(str).str.split("_", expand=True)
        gdf["row"] = parts[0].astype(int)
        gdf["col"] = parts[1].astype(int)
    return Grid(cells=gdf.sort_values(["row", "col"]).reset_index(drop=True), size_m=int(size_m))


def grid_to_geojson(grid: Grid) -> dict[str, Any]:
    """Serializa el ``Grid`` a GeoJSON WGS84 con metadatos esenciales."""
    out = grid.cells.to_crs("EPSG:4326")
    return json.loads(out.to_json())


# ---------------------------------------------------------------------------
# Variables climáticas y controles de calidad (§5)
# ---------------------------------------------------------------------------


def _bilinear_on_grid(
    lats: np.ndarray, lons: np.ndarray, field: np.ndarray, q_lats: np.ndarray, q_lons: np.ndarray
) -> np.ndarray:
    lat_arr = np.asarray(lats, dtype=np.float64)
    lon_arr = np.asarray(lons, dtype=np.float64)
    val = np.asarray(field, dtype=np.float64).copy()
    if lat_arr[0] > lat_arr[-1]:
        lat_arr = lat_arr[::-1]
        val = val[::-1, :]
    if lon_arr[0] > lon_arr[-1]:
        lon_arr = lon_arr[::-1]
        val = val[:, ::-1]
    if np.any(np.isnan(val)):
        fill = float(np.nanmedian(val)) if np.any(np.isfinite(val)) else 0.0
        val = np.where(np.isfinite(val), val, fill)
    interp = RegularGridInterpolator(
        (lat_arr, lon_arr), val, method="linear", bounds_error=False, fill_value=None
    )
    pts = np.column_stack([q_lats, q_lons])
    return interp(pts)


def interpolate_rain(grid: Grid, rain: RainGrid, clim: RainClimatology) -> pd.DataFrame:
    """Interpolación bilineal de variables climáticas base al centroide de cada celda."""
    q_lats = grid.cells["centroid_lat"].to_numpy(dtype=np.float64)
    q_lons = grid.cells["centroid_lon"].to_numpy(dtype=np.float64)

    ann = _bilinear_on_grid(rain.lats, rain.lons, clim.annual_mean, q_lats, q_lons)
    win = 5 if 5 in clim.windows else clim.windows[0]
    p95_field = clim.quantile_for(win, 95.0)
    p95 = _bilinear_on_grid(rain.lats, rain.lons, p95_field, q_lats, q_lons)

    months = np.stack(
        [_bilinear_on_grid(rain.lats, rain.lons, clim.monthly_mean[m], q_lats, q_lons) for m in range(12)],
        axis=0,
    )
    m_mean = np.mean(months, axis=0)
    m_std = np.std(months, axis=0)
    estac = np.where(m_mean > 1e-6, m_std / np.maximum(m_mean, 1e-6), 0.0)

    return pd.DataFrame(
        {
            "cell_id": grid.cells["cell_id"].to_numpy(),
            "lluvia_anual": np.round(ann, 2),
            "lluvia_estac": np.round(estac, 4),
            "lluvia_p95_5d": np.round(p95, 2),
        }
    )


def impute_missing_by_neighbors(
    df: pd.DataFrame, W: sparse.csr_matrix, cols: Sequence[str], frac_limit: float = 0.02
) -> pd.DataFrame:
    """Verifica <= 2 % de nulos por columna e imputa con mediana de celdas vecinas en ``W``."""
    out = df.copy()
    n = len(out)
    for col in cols:
        if col not in out.columns:
            continue
        vals = pd.to_numeric(out[col], errors="coerce").to_numpy(dtype=np.float64)
        missing = np.isnan(vals)
        frac = float(np.mean(missing)) if n > 0 else 0.0
        if frac > frac_limit:
            raise ValueError(
                f"La variable '{col}' supera el límite de faltantes ({frac:.1%} > {frac_limit:.0%})."
            )
        if not np.any(missing):
            out[col] = vals
            continue
        for _ in range(5):
            still = np.flatnonzero(np.isnan(vals))
            if len(still) == 0:
                break
            new_vals = vals.copy()
            for idx in still:
                nbrs = W[idx].indices
                nv = vals[nbrs]
                nv = nv[np.isfinite(nv)]
                if len(nv) > 0:
                    new_vals[idx] = float(np.median(nv))
            vals = new_vals
        if np.any(np.isnan(vals)):
            raise ValueError(f"No se pudieron imputar todas las celdas faltantes en '{col}'.")
        out[col] = vals
    return out


def validate_physical_ranges(df: pd.DataFrame) -> list[str]:
    """Comprueba rangos físicos esperados en §5.4."""
    bounds: dict[str, tuple[float, float]] = {
        "elev_med": (0.0, 5000.0),
        "pend_media": (0.0, 60.0),
        "frac_limpia": (0.0, 1.0),
        "lluvia_anual": (300.0, 5000.0),
        "dw_trees": (0.0, 1.0),
        "dw_crops": (0.0, 1.0),
        "dw_grass": (0.0, 1.0),
        "dw_bare": (0.0, 1.0),
        "dw_built": (0.0, 1.0),
    }
    issues: list[str] = []
    for col, (lo, hi) in bounds.items():
        if col not in df.columns:
            continue
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        if s.empty:
            issues.append(f"{col}: sin valores válidos")
            continue
        cmin, cmax = float(s.min()), float(s.max())
        if cmin < lo - 1e-6 or cmax > hi + 1e-6:
            issues.append(f"{col}: fuera de [{lo}, {hi}] (min={cmin:.3f}, max={cmax:.3f})")
    return issues


# ---------------------------------------------------------------------------
# Preprocesamiento por grupos y PCA (Fase Z3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FeatureSpec:
    """Especificación de grupos de variables, transformaciones, escalado y PCA."""

    groups: Mapping[str, tuple[str, ...]]
    log_vars: tuple[str, ...] = ("hand_med", "lluvia_p95_5d", "rugosidad")
    logit_vars: tuple[str, ...] = (
        "dw_trees",
        "dw_crops",
        "dw_grass",
        "dw_bare",
        "dw_built",
        "frac_limpia",
    )
    winsor: tuple[float, float] = (1.0, 99.0)
    scaling: str = "robust"
    pca_variance: float | None = 0.90

    def ordered_columns(self) -> tuple[str, ...]:
        return tuple(c for cols in self.groups.values() for c in cols)


@dataclass(frozen=True)
class FeatureMatrix:
    """Matriz preprocesada y parámetros guardados para transferir entre mallas."""

    X: np.ndarray
    cell_ids: tuple[str, ...]
    columns: tuple[str, ...]
    transform: dict[str, Any]
    spec: FeatureSpec


def default_feature_specs(protocol: Mapping[str, Any] | None = None) -> dict[str, FeatureSpec]:
    """Devuelve los conjuntos F1, F2 y F3 definidos en §6."""
    proto = protocol or default_protocol()
    vars_cfg = proto["variables"]
    all_groups = {k: tuple(v) for k, v in vars_cfg["grupos"].items()}
    log_vars = tuple(vars_cfg["log_vars"])
    logit_vars = tuple(vars_cfg["logit_vars"])
    prep = proto["preprocesamiento"]

    specs: dict[str, FeatureSpec] = {}
    for name, grp_names in vars_cfg["conjuntos"].items():
        specs[name] = FeatureSpec(
            groups={g: all_groups[g] for g in grp_names},
            log_vars=tuple(c for c in log_vars if any(c in all_groups[g] for g in grp_names)),
            logit_vars=tuple(c for c in logit_vars if any(c in all_groups[g] for g in grp_names)),
            winsor=tuple(prep["winsor"]),
            scaling=str(prep["scaling"]),
            pca_variance=float(prep["pca_variance"]),
        )
    return specs


def _transform_raw_table(df: pd.DataFrame, spec: FeatureSpec) -> np.ndarray:
    check_no_forbidden_columns(list(df.columns), context="prepare_features(df)")
    cols = spec.ordered_columns()
    check_no_forbidden_columns(cols, context="FeatureSpec")
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise KeyError(f"Faltan columnas requeridas en df: {missing}")

    arr = df[list(cols)].to_numpy(dtype=np.float64, copy=True)
    eps = 0.01
    log_set = set(spec.log_vars)
    logit_set = set(spec.logit_vars)
    for j, c in enumerate(cols):
        v = arr[:, j]
        if c in log_set:
            arr[:, j] = np.log1p(np.clip(v, 0.0, None))
        elif c in logit_set:
            p = np.clip(v, eps, 1.0 - eps)
            arr[:, j] = np.log(p / (1.0 - p))
    if np.any(~np.isfinite(arr)):
        raise ValueError("La matriz contiene NaN o infinitos tras las transformaciones.")
    return arr


def prepare_features(df: pd.DataFrame, spec: FeatureSpec) -> FeatureMatrix:
    """Preprocesamiento Z3: log/logit, recorte P1–P99, escalado, pesos por grupo y PCA."""
    arr = _transform_raw_table(df, spec)
    cols = spec.ordered_columns()
    q_lo, q_hi = spec.winsor

    winsor_bounds: list[tuple[float, float]] = []
    for j in range(arr.shape[1]):
        lo = float(np.percentile(arr[:, j], q_lo))
        hi = float(np.percentile(arr[:, j], q_hi))
        arr[:, j] = np.clip(arr[:, j], lo, hi)
        winsor_bounds.append((lo, hi))

    centers: list[float] = []
    scales: list[float] = []
    for j in range(arr.shape[1]):
        col = arr[:, j]
        if spec.scaling == "robust":
            ctr = float(np.median(col))
            iqr = float(np.percentile(col, 75.0) - np.percentile(col, 25.0))
            sc = iqr if iqr > 1e-9 else (float(np.std(col)) if float(np.std(col)) > 1e-9 else 1.0)
        elif spec.scaling == "zscore":
            ctr = float(np.mean(col))
            std = float(np.std(col))
            sc = std if std > 1e-9 else 1.0
        else:
            raise ValueError(f"scaling inválido: {spec.scaling!r}")
        arr[:, j] = (col - ctr) / sc
        centers.append(ctr)
        scales.append(sc)

    group_weights: list[float] = []
    for grp_cols in spec.groups.values():
        w = 1.0 / math.sqrt(max(1, len(grp_cols)))
        group_weights.extend([w] * len(grp_cols))
    w_vec = np.asarray(group_weights, dtype=np.float64)
    arr = arr * w_vec[None, :]

    pca_mean: np.ndarray | None = None
    pca_components: np.ndarray | None = None
    pca_ratio: list[float] | None = None
    X_out = arr

    if spec.pca_variance is not None and 0.0 < float(spec.pca_variance) < 1.0 and arr.shape[1] > 1:
        pca_mean = np.mean(arr, axis=0)
        centered = arr - pca_mean[None, :]
        _, s_vals, vt = np.linalg.svd(centered, full_matrices=False)
        var = (s_vals**2) / max(1, len(arr) - 1)
        tot = float(np.sum(var))
        ratios = (var / tot) if tot > 0 else np.ones_like(var) / len(var)
        cum = np.cumsum(ratios)
        n_comp = int(np.searchsorted(cum, float(spec.pca_variance)) + 1)
        n_comp = min(max(1, n_comp), len(ratios))
        pca_components = vt[:n_comp]
        X_out = centered @ pca_components.T
        pca_ratio = [round(float(r), 6) for r in ratios[:n_comp]]

    cell_ids = (
        tuple(df["cell_id"].astype(str).tolist())
        if "cell_id" in df.columns
        else tuple(str(i) for i in range(len(df)))
    )
    transform = {
        "winsor_bounds": winsor_bounds,
        "centers": centers,
        "scales": scales,
        "group_weights": group_weights,
        "pca_mean": None if pca_mean is None else pca_mean.tolist(),
        "pca_components": None if pca_components is None else pca_components.tolist(),
        "pca_explained_variance_ratio": pca_ratio,
    }
    return FeatureMatrix(X=X_out, cell_ids=cell_ids, columns=cols, transform=transform, spec=spec)


def apply_features(df: pd.DataFrame, fm: FeatureMatrix, spec: FeatureSpec) -> np.ndarray:
    """Aplica a otra malla los parámetros de transformación guardados en ``fm``."""
    arr = _transform_raw_table(df, spec)
    tr = fm.transform
    for j, (lo, hi) in enumerate(tr["winsor_bounds"]):
        arr[:, j] = (np.clip(arr[:, j], lo, hi) - tr["centers"][j]) / tr["scales"][j]
    arr = arr * np.asarray(tr["group_weights"], dtype=np.float64)[None, :]
    if tr.get("pca_components") is not None:
        mean = np.asarray(tr["pca_mean"], dtype=np.float64)
        comps = np.asarray(tr["pca_components"], dtype=np.float64)
        arr = (arr - mean[None, :]) @ comps.T
    return arr


# ---------------------------------------------------------------------------
# Posprocesamiento común (Fase Z5)
# ---------------------------------------------------------------------------


def _shared_border_lengths(grid: Grid, W: sparse.csr_matrix) -> dict[tuple[int, int], float]:
    geoms = grid.cells.geometry.tolist()
    coo = W.tocoo()
    lengths: dict[tuple[int, int], float] = {}
    for i, j in zip(coo.row, coo.col, strict=True):
        if i >= j:
            continue
        length = float(geoms[i].boundary.intersection(geoms[j].boundary).length)
        if length <= 1e-6:
            length = 1e-3  # puente de isla: prioridad menor que fronteras reales
        lengths[(int(i), int(j))] = length
        lengths[(int(j), int(i))] = length
    return lengths


def renumber_by_elevation(labels: np.ndarray, elev: np.ndarray) -> np.ndarray:
    """Renumera las zonas 1..K en orden creciente de elevación mediana."""
    arr = np.asarray(labels, dtype=int)
    el = np.asarray(elev, dtype=np.float64)
    uniq = sorted({int(z) for z in arr if z >= 0})
    ordered = sorted(uniq, key=lambda z: (float(np.nanmedian(el[arr == z])), z))
    mapping = {old: new for new, old in enumerate(ordered, start=1)}
    return np.array([mapping.get(int(z), 0) for z in arr], dtype=int)


def _optimal_reassigned_fraction(raw: np.ndarray, final: np.ndarray) -> float:
    """Fracción mínima reasignada tras emparejar IDs de zonas con asignación húngara."""
    if len(raw) == 0:
        return 0.0
    u_raw = sorted(set(raw.tolist()))
    u_fin = sorted(set(final.tolist()))
    r_idx = {z: i for i, z in enumerate(u_raw)}
    f_idx = {z: j for j, z in enumerate(u_fin)}
    conf = np.zeros((len(u_raw), len(u_fin)), dtype=int)
    for r, f in zip(raw.tolist(), final.tolist(), strict=True):
        conf[r_idx[r], f_idx[f]] += 1
    ri, ci = linear_sum_assignment(-conf)
    matched = int(conf[ri, ci].sum())
    return float(1.0 - matched / len(raw))


def postprocess(
    labels: np.ndarray,
    grid: Grid,
    W: sparse.csr_matrix,
    min_area_km2: float,
    X: np.ndarray | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Separa componentes conexos, fusiona fragmentos < ``min_area_km2`` y asigna agua."""
    raw = np.asarray(labels, dtype=int).copy()
    n = len(raw)
    areas = grid.cells["area_km2_aoi"].to_numpy(dtype=np.float64)
    water = (
        grid.cells["es_agua"].to_numpy(dtype=bool)
        if "es_agua" in grid.cells.columns
        else np.zeros(n, dtype=bool)
    )
    active = ~water
    act_idx = np.flatnonzero(active)
    if len(act_idx) == 0:
        raise ValueError("Todas las celdas están marcadas como agua.")

    # Asegurar subgrafo activo conexo (si el agua partió un puente, conectar por centroide)
    cent = grid.cells.geometry.centroid
    W_coo = W.tocoo()
    mask_edges = active[W_coo.row] & active[W_coo.col]
    W_conn, _ = _connect_components(
        W_coo.row[mask_edges].tolist(),
        W_coo.col[mask_edges].tolist(),
        cent.x.to_numpy(),
        cent.y.to_numpy(),
        mask=active,
    )
    borders = _shared_border_lengths(grid, W_conn)

    # 1. Componentes conexos dentro de cada etiqueta inicial (solo celdas no-agua)
    comp_ids = np.full(n, -1, dtype=int)
    next_cid = 0
    W_act_sub = W_conn[act_idx][:, act_idx]
    for z in sorted(set(raw[active].tolist())):
        local_mask = raw[act_idx] == z
        sub_nodes = np.flatnonzero(local_mask)
        sub_w = W_act_sub[sub_nodes][:, sub_nodes]
        n_c, c_lbl = csgraph.connected_components(sub_w, directed=False)
        for ci in range(n_c):
            cells_c = act_idx[sub_nodes[c_lbl == ci]]
            comp_ids[cells_c] = next_cid
            next_cid += 1

    # 2. Fusión iterativa de fragmentos < min_area_km2 por mayor frontera común
    n_merges = 0
    while True:
        reg_cells: dict[int, list[int]] = defaultdict(list)
        for i in act_idx:
            reg_cells[int(comp_ids[i])].append(int(i))
        if len(reg_cells) <= 1:
            break
        reg_area = {r: float(np.sum(areas[cs])) for r, cs in reg_cells.items()}
        small = [(a, r) for r, a in reg_area.items() if a < min_area_km2 - 1e-9]
        if not small:
            break
        small.sort()
        _, target_r = small[0]
        t_cells = reg_cells[target_r]

        nbr_border: dict[int, float] = defaultdict(float)
        for u in t_cells:
            for v in W_conn[u].indices:
                if not active[v]:
                    continue
                vr = int(comp_ids[v])
                if vr != target_r:
                    nbr_border[vr] += borders.get((u, int(v)), 1e-3)
        if not nbr_border:
            break

        max_b = max(nbr_border.values())
        tied = [r for r, b in nbr_border.items() if abs(b - max_b) <= 1e-6]
        if len(tied) > 1 and X is not None:
            t_cent = np.mean(X[t_cells], axis=0)
            best_r = min(
                tied,
                key=lambda r: (float(np.linalg.norm(np.mean(X[reg_cells[r]], axis=0) - t_cent)), r),
            )
        else:
            best_r = min(tied)

        comp_ids[t_cells] = best_r
        n_merges += 1

    # Renumeración determinista 1..K (por elevación si está disponible en grid.cells)
    out = comp_ids.copy()
    if "elev_med" in grid.cells.columns and np.all(np.isfinite(grid.cells["elev_med"].to_numpy())):
        out[active] = renumber_by_elevation(out[active], grid.cells["elev_med"].to_numpy()[active])
    else:
        uniq = sorted(set(out[active].tolist()))
        remap = {old: new for new, old in enumerate(uniq, start=1)}
        out[active] = np.array([remap[int(z)] for z in out[active]], dtype=int)

    # 3. Celdas de agua heredan la zona vecina con más frontera común
    water_idx = np.flatnonzero(water)
    if len(water_idx) > 0:
        full_borders = _shared_border_lengths(grid, W)
        xs = cent.x.to_numpy(dtype=float)
        ys = cent.y.to_numpy(dtype=float)
        for _ in range(len(water_idx) + 1):
            pending = [int(i) for i in water_idx if out[i] < 0]
            if not pending:
                break
            progressed = False
            for wi in pending:
                z_border: dict[int, float] = defaultdict(float)
                for vj in W[wi].indices:
                    vz = int(out[vj])
                    if vz > 0:
                        z_border[vz] += full_borders.get((wi, int(vj)), 1e-3)
                if z_border:
                    out[wi] = max(z_border.items(), key=lambda kv: (kv[1], -kv[0]))[0]
                    progressed = True
            if not progressed:
                for wi in pending:
                    d2 = (xs[act_idx] - xs[wi]) ** 2 + (ys[act_idx] - ys[wi]) ** 2
                    out[wi] = int(out[act_idx[int(np.argmin(d2))]])
                break

    info = {
        "n_zones_before": len(set(raw[active].tolist())),
        "n_zones_after": len(set(out[active].tolist())),
        "n_merges": int(n_merges),
        "frac_reassigned": round(_optimal_reassigned_fraction(raw[active], out[active]), 6),
        "n_water_cells": int(np.sum(water)),
    }
    return out, info


# ---------------------------------------------------------------------------
# Histogramas de ruido ΔNDVI estable (§9.4)
# ---------------------------------------------------------------------------


def _hist_quantile(counts_1d: np.ndarray, edges: np.ndarray, q: float) -> float:
    total = float(np.sum(counts_1d))
    if total <= 0.0:
        return float("nan")
    target = float(q) * total
    cdf = np.cumsum(counts_1d, dtype=np.float64)
    idx = int(np.searchsorted(cdf, target, side="left"))
    idx = min(max(0, idx), len(counts_1d) - 1)
    prev = float(cdf[idx - 1]) if idx > 0 else 0.0
    in_bin = float(counts_1d[idx])
    frac = 0.0 if in_bin <= 0.0 else (target - prev) / in_bin
    frac = min(max(0.0, frac), 1.0)
    return float(edges[idx] + frac * (edges[idx + 1] - edges[idx]))


@dataclass(frozen=True)
class NoiseHistograms:
    """Histogramas diarios/anuales de ΔNDVI estable por par, celda y clase de pendiente."""

    pairs: tuple[str, ...]
    cell_ids: tuple[str, ...]
    slope_classes: tuple[int, ...]
    edges: np.ndarray
    counts: np.ndarray  # [par, celda, clase_pendiente, bin]
    reserve_pairs: tuple[str, ...] = ()

    def sigma(self, mask_cells: np.ndarray, pair_idx: int, slope_cls: int) -> float:
        m = np.asarray(mask_cells, dtype=bool)
        if not np.any(m):
            return float("nan")
        s_idx = self.slope_classes.index(int(slope_cls))
        comb = np.sum(self.counts[pair_idx, m, s_idx, :], axis=0)
        tot = float(np.sum(comb))
        if tot < 4.0:
            return float("nan")
        q25 = _hist_quantile(comb, self.edges, 0.25)
        q75 = _hist_quantile(comb, self.edges, 0.75)
        return float((q75 - q25) / 1.349)

    def exceed_rate(self, cell_idx: int, pair_idx: int, slope_cls: int, threshold: float) -> float:
        s_idx = self.slope_classes.index(int(slope_cls))
        c1d = self.counts[pair_idx, cell_idx, s_idx, :].astype(np.float64)
        tot = float(np.sum(c1d))
        if tot <= 0.0:
            return float("nan")
        thr = float(threshold)
        if thr <= float(self.edges[0]):
            return 0.0
        if thr >= float(self.edges[-1]):
            return 1.0
        b = int(np.searchsorted(self.edges, thr, side="right")) - 1
        b = min(max(0, b), len(c1d) - 1)
        below = float(np.sum(c1d[:b]))
        width = float(self.edges[b + 1] - self.edges[b])
        part = ((thr - float(self.edges[b])) / width) * float(c1d[b]) if width > 0 else 0.0
        return float((below + max(0.0, part)) / tot)


def save_noise_histograms(
    folder: Path,
    pair: str,
    cell_ids: Sequence[str],
    counts_3d: np.ndarray,
    edges: np.ndarray | None = None,
    *,
    is_reserve: bool = False,
) -> Path:
    """Guarda histogramas ``[n_cells, n_slope, n_bins]`` en ``ruido/`` o ``ruido/reserva/``."""
    target_dir = folder / "reserva" if is_reserve else folder
    target_dir.mkdir(parents=True, exist_ok=True)
    edges_arr = np.linspace(-0.6, 0.6, 121) if edges is None else np.asarray(edges, dtype=float)
    _n_cells, n_slopes, n_bins = counts_3d.shape
    rows: list[dict[str, Any]] = []
    bin_cols = [f"b{i:03d}" for i in range(n_bins)]
    for ci, cid in enumerate(cell_ids):
        for s_cls in range(n_slopes):
            rec: dict[str, Any] = {
                "pair": pair,
                "cell_id": str(cid),
                "slope_class": int(s_cls),
                "n_edges_hash": f"{edges_arr[0]:.2f}:{edges_arr[-1]:.2f}:{len(edges_arr)}",
            }
            for bi, bc in enumerate(bin_cols):
                rec[bc] = int(counts_3d[ci, s_cls, bi])
            rows.append(rec)
    out_path = target_dir / f"hist_{_pair_slug(pair)}.parquet"
    pd.DataFrame(rows).to_parquet(out_path, index=False)
    return out_path


def load_noise_histograms(folder: Path, include_reserve: bool = False) -> NoiseHistograms:
    """Carga ``hist_<par>.parquet``; por defecto excluye estrictamente ``reserva/`` (§9.4)."""
    if not folder.exists():
        raise FileNotFoundError(f"No existe la carpeta de histogramas {folder}.")
    files = sorted(folder.glob("hist_*.parquet"))
    reserve_files = sorted((folder / "reserva").glob("hist_*.parquet")) if include_reserve else []

    by_pair: dict[str, pd.DataFrame] = {}
    reserve_names: list[str] = []
    for path, is_res in [*((p, False) for p in files), *((p, True) for p in reserve_files)]:
        df = pd.read_parquet(path)
        if df.empty:
            continue
        pair = str(df["pair"].iloc[0]) if "pair" in df.columns else _slug_to_pair(path.stem[5:])
        if not is_res and not include_reserve and pair in RESERVE_PAIRS:
            continue
        if is_res:
            reserve_names.append(pair)
        by_pair[pair] = df

    if not by_pair:
        raise ValueError(f"No se encontraron histogramas en {folder} (include_reserve={include_reserve}).")

    pairs = tuple(sorted(by_pair))
    first = next(iter(by_pair.values()))
    cell_ids = tuple(dict.fromkeys(first["cell_id"].astype(str).tolist()))
    slope_classes = tuple(sorted(int(s) for s in first["slope_class"].unique()))
    bin_cols = sorted(c for c in first.columns if c.startswith("b") and c[1:].isdigit())
    n_bins = len(bin_cols)
    edges = np.linspace(-0.6, 0.6, n_bins + 1, dtype=np.float64)
    cid_idx = {cid: i for i, cid in enumerate(cell_ids)}
    s_idx_map = {s: i for i, s in enumerate(slope_classes)}

    counts = np.zeros((len(pairs), len(cell_ids), len(slope_classes), n_bins), dtype=np.int64)
    for pi, pair in enumerate(pairs):
        df_p = by_pair[pair]
        bin_mat = df_p[bin_cols].to_numpy(dtype=np.int64)
        cids = df_p["cell_id"].astype(str).tolist()
        scls = df_p["slope_class"].astype(int).tolist()
        for row_i, (cid, sc) in enumerate(zip(cids, scls, strict=True)):
            ci = cid_idx.get(cid)
            si = s_idx_map.get(sc)
            if ci is not None and si is not None:
                counts[pi, ci, si, :] = bin_mat[row_i]

    return NoiseHistograms(
        pairs=pairs,
        cell_ids=cell_ids,
        slope_classes=slope_classes,
        edges=edges,
        counts=counts,
        reserve_pairs=tuple(reserve_names),
    )


# ---------------------------------------------------------------------------
# Criterios de comparación C1–C4 y selección (§9–§10)
# ---------------------------------------------------------------------------


def homogeneity(X: np.ndarray, labels: np.ndarray) -> dict[str, float | None]:
    """C1: R², silueta, Calinski-Harabasz y Davies-Bouldin."""
    from sklearn.metrics import calinski_harabasz_score, davies_bouldin_score, silhouette_score

    arr = np.asarray(X, dtype=np.float64)
    lbl = np.asarray(labels, dtype=int)
    mu = np.mean(arr, axis=0)
    sst = float(np.sum((arr - mu) ** 2))
    ssw = 0.0
    for z in set(lbl.tolist()):
        sub = arr[lbl == z]
        ssw += float(np.sum((sub - np.mean(sub, axis=0)) ** 2))
    r2 = float(1.0 - ssw / sst) if sst > 0 else 1.0
    n_u = len(set(lbl.tolist()))
    if n_u <= 1 or n_u >= len(lbl):
        return {"r2": round(r2, 6), "silhouette": None, "ch": None, "db": None}
    return {
        "r2": round(r2, 6),
        "silhouette": round(float(silhouette_score(arr, lbl)), 6),
        "ch": round(float(calinski_harabasz_score(arr, lbl)), 4),
        "db": round(float(davies_bouldin_score(arr, lbl)), 6),
    }


def shape_metrics(grid: Grid, labels: np.ndarray) -> dict[str, float]:
    """C2: compacidad media de Polsby-Popper y cociente de área menor/mayor."""
    lbl = np.asarray(labels, dtype=int)
    areas_col = grid.cells["area_km2_aoi"].to_numpy(dtype=np.float64)
    geoms = grid.cells.geometry
    pp_vals: list[float] = []
    zone_areas: list[float] = []
    for z in sorted(set(lbl.tolist())):
        m = lbl == z
        z_area = float(np.sum(areas_col[m]))
        zone_areas.append(z_area)
        union = geoms[m].union_all()
        perim = float(union.length)
        g_area = float(union.area)
        pp = (4.0 * math.pi * g_area / (perim**2)) if perim > 0 else 0.0
        pp_vals.append(min(1.0, pp))
    size_ratio = (min(zone_areas) / max(zone_areas)) if zone_areas and max(zone_areas) > 0 else 0.0
    min_zone_km2 = min(zone_areas) if zone_areas else 0.0
    return {
        "polsby_popper": round(float(np.mean(pp_vals)), 6),
        "size_ratio": round(float(size_ratio), 6),
        "min_zone_km2": round(float(min_zone_km2), 3),
        "k_eff": len(zone_areas),
    }


def stability(runs: Sequence[np.ndarray]) -> float:
    """C3: ARI medio entre todos los pares de particiones (devuelve 1.0 si hay < 2)."""
    from sklearn.metrics import adjusted_rand_score

    if len(runs) <= 1:
        return 1.0
    aris: list[float] = []
    for i in range(len(runs)):
        for j in range(i + 1, len(runs)):
            aris.append(float(adjusted_rand_score(runs[i], runs[j])))
    return round(float(np.mean(aris)), 6)


def medoid_run_index(runs: Sequence[np.ndarray]) -> int:
    """Índice de la corrida con mayor ARI medio frente al resto."""
    from sklearn.metrics import adjusted_rand_score

    if len(runs) <= 1:
        return 0
    scores: list[float] = []
    for i, ri in enumerate(runs):
        mean_ari = float(
            np.mean([adjusted_rand_score(ri, rj) for j, rj in enumerate(runs) if j != i])
        )
        scores.append(mean_ari)
    return int(np.argmax(scores))


def _vec_hist_sigma(counts_2d: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Calcula ``(P75 - P25) / 1.349`` vectorizado sobre filas ``[M, B]`` con interpolación lineal."""
    cdf = np.cumsum(counts_2d.astype(np.float64), axis=1)
    tot = cdf[:, -1]
    rows_idx = np.arange(len(counts_2d))

    def _q(q: float) -> np.ndarray:
        target = q * tot
        idx = np.argmax(cdf >= target[:, None], axis=1)
        prev = np.where(idx > 0, cdf[rows_idx, np.maximum(0, idx - 1)], 0.0)
        in_bin = counts_2d[rows_idx, idx].astype(np.float64)
        frac = np.where(
            in_bin > 0.0,
            np.clip((target - prev) / np.maximum(in_bin, 1e-15), 0.0, 1.0),
            0.0,
        )
        return edges[idx] + frac * (edges[idx + 1] - edges[idx])

    return (_q(0.75) - _q(0.25)) / 1.349


def noise_utility(
    hist: NoiseHistograms,
    labels: np.ndarray,
    train_pairs: Sequence[str],
    validation_pairs: Sequence[str],
    k: float = 5.5,
    min_drop: float = -0.15,
    min_pixels: int = 2000,
    min_pixels_cell: int = 200,
) -> dict[str, float]:
    """C4: ganancia de R², RMSE de transferencia en log(σ), uniformidad de excedencia y respaldo."""
    bad = set(train_pairs) | set(validation_pairs)
    forbidden = (bad & set(RESERVE_PAIRS)) | (bad & set(hist.reserve_pairs))
    if forbidden:
        raise ValueError(
            f"Los pares de reserva {sorted(forbidden)} están prohibidos en noise_utility."
        )

    lbl = np.asarray(labels, dtype=int)
    zones = sorted(set(lbl.tolist()))
    z_to_idx = {z: i for i, z in enumerate(zones)}
    lbl_idx = np.array([z_to_idx[int(z)] for z in lbl], dtype=int)

    train_idx = [hist.pairs.index(p) for p in train_pairs]
    val_idx = [hist.pairs.index(p) for p in validation_pairs]
    n_cells = len(hist.cell_ids)
    n_slopes = len(hist.slope_classes)
    n_zones = len(zones)

    def _combine_sigma(cell_mask: np.ndarray, p_indices: Sequence[int], s_idx: int | None) -> tuple[float, int]:
        if s_idx is None:
            comb = np.sum(hist.counts[np.ix_(p_indices, np.flatnonzero(cell_mask))], axis=(0, 1, 2))
        else:
            comb = np.sum(hist.counts[np.ix_(p_indices, np.flatnonzero(cell_mask))][:, :, s_idx, :], axis=(0, 1))
        tot = int(np.sum(comb))
        if tot < 4:
            return float("nan"), tot
        q25 = _hist_quantile(comb, hist.edges, 0.25)
        q75 = _hist_quantile(comb, hist.edges, 0.75)
        return float((q75 - q25) / 1.349), tot

    # 1. Estimar σ(zona, pendiente) y R1(pendiente) en entrenamiento con respaldo jerárquico
    all_mask = np.ones(n_cells, dtype=bool)
    global_sig, _ = _combine_sigma(all_mask, train_idx, None)
    if not np.isfinite(global_sig) or global_sig <= 1e-6:
        global_sig = 0.03

    r1_sigma_arr = np.empty(n_slopes, dtype=np.float64)
    for si in range(n_slopes):
        sig, cnt = _combine_sigma(all_mask, train_idx, si)
        r1_sigma_arr[si] = sig if (cnt >= min_pixels and np.isfinite(sig) and sig > 1e-6) else global_sig

    # Acumular por zona sumando directamente sobre train_counts `[n_tr, C, S, B]` -> `[n_z, S, B]`
    tr_counts = hist.counts[train_idx]  # [n_tr, C, S, B]
    tr_sum_by_cell = np.sum(tr_counts, axis=0)  # [C, S, B]
    z_comb = np.zeros((n_zones, n_slopes, len(hist.edges) - 1), dtype=np.int64)
    np.add.at(z_comb, lbl_idx, tr_sum_by_cell)
    z_tot = np.sum(z_comb, axis=2)  # [n_zones, n_slopes]
    z_sig_flat = _vec_hist_sigma(z_comb.reshape(-1, len(hist.edges) - 1), hist.edges).reshape(n_zones, n_slopes)
    valid_z = (z_tot >= min_pixels) & np.isfinite(z_sig_flat) & (z_sig_flat > 1e-6)
    zone_sigma_mat = np.where(valid_z, z_sig_flat, r1_sigma_arr[None, :])
    fallback_count = int(n_zones * n_slopes - int(np.sum(valid_z)))
    fallback_frac = float(fallback_count / max(1, n_zones * n_slopes))

    # 2. ΔR² ponderado en entrenamiento: log(σ_celda) ~ slope + zone vs slope
    tr_tot = np.sum(tr_counts, axis=3)  # [n_tr, C, S]
    pi_t, ci_t, si_t = np.nonzero(tr_tot >= min_pixels_cell)
    delta_r2 = 0.0
    if len(pi_t) >= 5 and n_zones > 1:
        sigs_t = _vec_hist_sigma(tr_counts[pi_t, ci_t, si_t], hist.edges)
        ok_t = np.isfinite(sigs_t) & (sigs_t > 1e-5)
        if int(np.sum(ok_t)) >= 5:
            y = np.log(sigs_t[ok_t])
            w = tr_tot[pi_t[ok_t], ci_t[ok_t], si_t[ok_t]].astype(np.float64)
            si_k = si_t[ok_t]
            zi_k = lbl_idx[ci_t[ok_t]]
            ybar = float(np.average(y, weights=w))
            tss = float(np.sum(w * (y - ybar) ** 2))
            if tss > 0:
                def _group_r2_idx(g_idx: np.ndarray, n_g: int) -> float:
                    sw = np.bincount(g_idx, weights=w, minlength=n_g)
                    swy = np.bincount(g_idx, weights=w * y, minlength=n_g)
                    gm = np.where(sw > 0, swy / np.maximum(sw, 1e-15), 0.0)
                    rss = float(np.sum(w * (y - gm[g_idx]) ** 2))
                    return 1.0 - rss / tss

                r2_s = _group_r2_idx(si_k, n_slopes)
                r2_zs = _group_r2_idx(zi_k * n_slopes + si_k, n_zones * n_slopes)
                delta_r2 = float(r2_zs - r2_s)

    # 3. Transferencia temporal y uniformidad de falsas alarmas en validación
    val_counts = hist.counts[val_idx]  # [n_val, C, S, B]
    val_tot = np.sum(val_counts, axis=3)  # [n_val, C, S]
    thr_cs = np.minimum(min_drop, -k * zone_sigma_mat[lbl_idx, :])  # [C, S]

    n_bins = len(hist.edges) - 1
    b_idx = np.clip(np.searchsorted(hist.edges, thr_cs, side="right") - 1, 0, n_bins - 1)  # [C, S]
    c_grid = np.arange(n_cells)[:, None]
    s_grid = np.arange(n_slopes)[None, :]
    val_cdf = np.cumsum(val_counts, axis=3)
    b_prev = np.maximum(0, b_idx - 1)
    below = np.where(b_idx[None, :, :] > 0, val_cdf[:, c_grid, s_grid, b_prev], 0.0)
    in_bin = val_counts[:, c_grid, s_grid, b_idx].astype(np.float64)
    width = (hist.edges[b_idx + 1] - hist.edges[b_idx])[None, :, :]
    part = np.where(width > 0.0, np.maximum(0.0, ((thr_cs[None, :, :] - hist.edges[b_idx][None, :, :]) / np.maximum(width, 1e-15)) * in_bin), 0.0)
    raw_rate = (below + part) / np.maximum(val_tot.astype(np.float64), 1.0)
    rate_mat = np.where(
        thr_cs[None, :, :] <= float(hist.edges[0]),
        0.0,
        np.where(thr_cs[None, :, :] >= float(hist.edges[-1]), 1.0, raw_rate),
    )
    ok_exc = (val_tot >= 10) & np.isfinite(rate_mat)
    cell_exc_num = np.sum(np.where(ok_exc, rate_mat * val_tot, 0.0), axis=(0, 2))
    cell_exc_den = np.sum(np.where(ok_exc, val_tot, 0), axis=(0, 2)).astype(np.float64)

    pi_v, ci_v, si_v = np.nonzero(val_tot >= min_pixels_cell)
    rmse_z = float("nan")
    rmse_r1 = float("nan")
    if len(pi_v) > 0:
        sigs_v = _vec_hist_sigma(val_counts[pi_v, ci_v, si_v], hist.edges)
        ok_v = np.isfinite(sigs_v) & (sigs_v > 1e-5)
        if np.any(ok_v):
            ls_v = np.log(sigs_v[ok_v])
            wv = val_tot[pi_v[ok_v], ci_v[ok_v], si_v[ok_v]].astype(np.float64)
            z_pred = np.log(zone_sigma_mat[lbl_idx[ci_v[ok_v]], si_v[ok_v]])
            r1_pred = np.log(r1_sigma_arr[si_v[ok_v]])
            rmse_z = math.sqrt(float(np.average((ls_v - z_pred) ** 2, weights=wv)))
            rmse_r1 = math.sqrt(float(np.average((ls_v - r1_pred) ** 2, weights=wv)))

    valid_c = cell_exc_den > 0
    cv_cells = float("nan")
    frac_3x = float("nan")
    if np.any(valid_c):
        rates = cell_exc_num[valid_c] / cell_exc_den[valid_c]
        weights_c = cell_exc_den[valid_c]
        mean_r = float(np.average(rates, weights=weights_c))
        var_r = float(np.average((rates - mean_r) ** 2, weights=weights_c))
        cv_cells = math.sqrt(var_r) / mean_r if mean_r > 1e-9 else 0.0
        med_r = float(np.median(rates))
        frac_3x = float(np.mean(rates > 3.0 * med_r)) if med_r > 0 else float(np.mean(rates > 0))

    return {
        "delta_r2": round(float(delta_r2), 6),
        "rmse_log_sigma_val": round(float(rmse_z), 6) if np.isfinite(rmse_z) else float("nan"),
        "rmse_log_sigma_r1_val": round(float(rmse_r1), 6) if np.isfinite(rmse_r1) else float("nan"),
        "mejora_vs_r1": round(float(rmse_r1 - rmse_z), 6)
        if (np.isfinite(rmse_z) and np.isfinite(rmse_r1))
        else float("nan"),
        "cv_excedencia_val": round(float(cv_cells), 6) if np.isfinite(cv_cells) else float("nan"),
        "frac_celdas_3x_val": round(float(frac_3x), 6) if np.isfinite(frac_3x) else float("nan"),
        "fallback_frac": round(fallback_frac, 4),
    }


def score_and_rank(metrics: pd.DataFrame, protocol: Mapping[str, Any]) -> pd.DataFrame:
    """Aplica filtros eliminatorios (§10.1), puntaje por rangos (§10.2) y desempate (§10.3)."""
    sel = protocol["seleccion"]
    min_area = float(sel["min_area_km2"])
    k_min, k_max = int(sel["k_min"]), int(sel["k_max"])
    max_reass = float(sel["max_reassigned_frac"])
    min_stab = float(sel["min_stability_ari"])
    req_beat_r1 = bool(sel.get("require_beat_r1", True))
    weights = sel["pesos"]
    simplicity = {m: i for i, m in enumerate(sel.get("orden_simplicidad", METHOD_COMPLEXITY_ORDER))}

    df = metrics.copy()
    reasons: list[str] = []
    passed: list[bool] = []
    for _, row in df.iterrows():
        if str(row.get("method")) == "R1":
            reasons.append("linea_base_R1")
            passed.append(False)
            continue
        r: list[str] = []
        k_eff = int(row.get("k_eff", 0))
        if float(row.get("min_zone_km2", 0.0)) < min_area or not (k_min <= k_eff <= k_max):
            r.append("tamano_o_k")
        if float(row.get("frac_reassigned", 0.0)) > max_reass:
            r.append("reasignacion>25%")
        if float(row.get("stability_ari", 1.0)) < min_stab:
            r.append("estabilidad<0.70")
        rmse_z = row.get("rmse_log_sigma_val")
        rmse_r1 = row.get("rmse_log_sigma_r1_val")
        if req_beat_r1 and (
            pd.isna(rmse_z) or pd.isna(rmse_r1) or float(rmse_z) >= float(rmse_r1)
        ):
            r.append("no_mejora_R1")
        passed.append(len(r) == 0)
        reasons.append("ok" if not r else ";".join(r))

    df["pasa_filtros"] = passed
    df["motivo_descarte"] = reasons

    elig = df[df["pasa_filtros"]].copy()
    if elig.empty:
        df["puntaje"] = np.nan
        df["rank"] = np.nan
        return df.sort_values(["pasa_filtros", "rmse_log_sigma_val"], ascending=[False, True]).reset_index(
            drop=True
        )

    # Rangos (1 = mejor): menor mejor en error y CV; mayor mejor en estabilidad, R² y compacidad
    elig["_r_transf"] = elig["rmse_log_sigma_val"].rank(method="min", ascending=True)
    elig["_r_unif"] = elig["cv_excedencia_val"].rank(method="min", ascending=True)
    stab_col = "estabilidad_media" if "estabilidad_media" in elig.columns else "stability_ari"
    elig["_r_stab"] = elig[stab_col].rank(method="min", ascending=False)
    elig["_r_r2"] = elig["r2"].rank(method="min", ascending=False)
    elig["_r_comp"] = elig["polsby_popper"].rank(method="min", ascending=False)
    if "interpretabilidad" in elig.columns and elig["interpretabilidad"].notna().any():
        elig["_r_interp"] = elig["interpretabilidad"].rank(method="min", ascending=False)
        w_sum = sum(float(weights[k]) for k in weights)
        score = (
            float(weights["c4_transferencia"]) * elig["_r_transf"]
            + float(weights["c4_uniformidad"]) * elig["_r_unif"]
            + float(weights["c3_estabilidad"]) * elig["_r_stab"]
            + float(weights["c1_r2"]) * elig["_r_r2"]
            + float(weights["c2_compacidad"]) * elig["_r_comp"]
            + float(weights["c5_interpretabilidad"]) * elig["_r_interp"]
        ) / max(w_sum, 1e-9)
    else:
        w_keys = ("c4_transferencia", "c4_uniformidad", "c3_estabilidad", "c1_r2", "c2_compacidad")
        w_sum = sum(float(weights[k]) for k in w_keys)
        score = (
            float(weights["c4_transferencia"]) * elig["_r_transf"]
            + float(weights["c4_uniformidad"]) * elig["_r_unif"]
            + float(weights["c3_estabilidad"]) * elig["_r_stab"]
            + float(weights["c1_r2"]) * elig["_r_r2"]
            + float(weights["c2_compacidad"]) * elig["_r_comp"]
        ) / max(w_sum, 1e-9)

    elig["puntaje"] = score.round(6)
    elig["_simp"] = elig["method"].map(lambda m: simplicity.get(str(m), 99))
    elig_ranked = elig.sort_values(["puntaje", "_simp", "rmse_log_sigma_val"])

    df["puntaje"] = np.nan
    df["rank"] = np.nan
    df.loc[elig_ranked.index, "puntaje"] = elig_ranked["puntaje"]
    df.loc[elig_ranked.index, "rank"] = np.arange(1, len(elig_ranked) + 1)
    return df.sort_values(
        ["pasa_filtros", "rank", "rmse_log_sigma_val"], ascending=[False, True, True]
    ).reset_index(drop=True)


def bootstrap_cell_stability(
    X: np.ndarray,
    full_labels: np.ndarray,
    fit_fn: Any,
    n_reps: int = 30,
    sample_frac: float = 0.8,
    seed: int = DEFAULT_SEED,
) -> float:
    """C3: bootstrap con ``sample_frac`` de celdas; las omitidas toman su vecino más cercano en ``X``."""
    from scipy.spatial import cKDTree
    from sklearn.metrics import adjusted_rand_score

    n = len(X)
    if n < 5 or len(set(np.asarray(full_labels).tolist())) <= 1:
        return 1.0
    rng = np.random.default_rng(seed)
    aris: list[float] = []
    for _ in range(n_reps):
        keep = np.sort(rng.choice(n, size=max(2, round(sample_frac * n)), replace=False))
        sub_lbl = np.asarray(fit_fn(keep), dtype=int)
        full_pred = np.empty(n, dtype=int)
        full_pred[keep] = sub_lbl
        miss_mask = np.ones(n, dtype=bool)
        miss_mask[keep] = False
        miss = np.flatnonzero(miss_mask)
        if len(miss) > 0:
            _, nn = cKDTree(X[keep]).query(X[miss], k=1)
            full_pred[miss] = sub_lbl[np.asarray(nn, dtype=int)]
        aris.append(float(adjusted_rand_score(full_labels, full_pred)))
    return round(float(np.mean(aris)), 6) if aris else 1.0
