"""Modo demostración determinista (``DESLIZAMIENTOS_DEMO=1``) sin conexión a Earth Engine.

Utiliza datos reales locales de Cotacachi cuando están presentes (límite cantonal, zonas ZE,
eventos SNGR, tablas precalculadas) y fixtures deterministas para capas GEE, candidatos,
series NDVI, lluvia, Wayback y teselas PNG/Terrarium.
"""

from __future__ import annotations

import hashlib
import io
import math
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from deslizamientos.config import PROJECT_ROOT, Settings
from deslizamientos.domain.quality import YearCoverage, YearPair
from deslizamientos.domain.results import WORLDCOVER_NAMES, Confidence, PairStats
from deslizamientos.gee.aoi import AoiSource

_DEMO_VAL_DIR: Path | None = None
_DEMO_AREAS_DIR: Path | None = None


def demo_validation_dir() -> Path:
    """Copia aislada de ``data/validacion/`` para que el modo demo y E2E nunca alteren datos reales."""
    global _DEMO_VAL_DIR
    if _DEMO_VAL_DIR is not None and _DEMO_VAL_DIR.exists():
        return _DEMO_VAL_DIR
    tmp = Path(tempfile.mkdtemp(prefix="desliz_demo_val_"))
    real_dir = PROJECT_ROOT / "data" / "validacion"
    if real_dir.exists():
        for src in real_dir.iterdir():
            if src.is_file():
                shutil.copy2(src, tmp / src.name)
    _DEMO_VAL_DIR = tmp
    return tmp


def demo_areas_dir() -> Path:
    global _DEMO_AREAS_DIR
    if _DEMO_AREAS_DIR is not None and _DEMO_AREAS_DIR.exists():
        return _DEMO_AREAS_DIR
    tmp = Path(tempfile.mkdtemp(prefix="desliz_demo_areas_"))
    _DEMO_AREAS_DIR = tmp
    return tmp


def demo_aoi() -> AoiSource:
    """Devuelve el AOI real del shapefile si existe; si no, un polígono de Cotacachi."""
    shp = PROJECT_ROOT / "data" / "aoi" / "Cotacachi.shp"
    if shp.exists():
        try:
            from deslizamientos.config import AoiConfig
            from deslizamientos.gee.aoi import from_shapefile

            return from_shapefile(AoiConfig(shapefile=str(shp)))
        except Exception:
            pass
    poly = {
        "type": "Polygon",
        "coordinates": [
            [
                [-79.15, 0.16],
                [-78.20, 0.16],
                [-78.20, 0.56],
                [-79.15, 0.56],
                [-79.15, 0.16],
            ]
        ],
    }
    return AoiSource(geojson=poly, description="Cantón Cotacachi (modo demostración)")


def demo_coverages() -> list[YearCoverage]:
    return [
        YearCoverage(2018, 8, 0.72, 0.34, 2.0),
        YearCoverage(2019, 64, 0.99, 0.94, 14.0),
        YearCoverage(2020, 59, 0.99, 0.96, 15.0),
        YearCoverage(2021, 56, 0.97, 0.85, 11.0),
        YearCoverage(2022, 61, 0.98, 0.91, 13.0),
        YearCoverage(2023, 52, 0.95, 0.74, 9.0),
        YearCoverage(2024, 60, 0.98, 0.89, 12.0),
        YearCoverage(2025, 48, 0.94, 0.78, 8.0),
    ]


def demo_pair_stats(pair: YearPair, variant: str = "B2") -> PairStats:
    seed = (pair.year_from * 31 + pair.year_to * 17 + sum(ord(c) for c in variant)) % 100
    factor = {"A": 2.4, "B": 1.35, "B2": 1.0, "B2Z": 0.92}.get(variant, 1.0)
    low = round((0.28 + seed * 0.002) * factor, 3)
    med = round((0.54 + seed * 0.003) * factor, 3)
    high = round((0.36 + seed * 0.0025) * factor, 3)
    return PairStats(
        pair_label=pair.label,
        area_km2_by_confidence={Confidence.LOW: low, Confidence.MEDIUM: med, Confidence.HIGH: high},
        no_evidence_km2=round(92.0 + (seed % 40), 1),
        persistence_checked=pair.persistence_year is not None,
        variant_a_km2=round((low + med + high) * 2.6, 3),
    )


# 36 candidatos realistas distribuidos en las 4 zonas de Cotacachi
_DEMO_SEEDS = [
    # (lat, lon, zona, zona_nombre, slope, elev, lc, score, area_m2, dndvi, dbsi, prob)
    (0.3517, -78.7002, 2, "Intag medio-alto", 34.2, 2180, 10, 3, 14200, -0.38, 0.24, 0.86),
    (0.3621, -78.5112, 2, "Intag medio-alto", 29.8, 1940, 10, 3, 9800, -0.34, 0.21, 0.81),
    (0.3412, -78.4235, 3, "Valle interandino", 24.5, 2610, 30, 3, 16500, -0.36, 0.26, 0.88),
    (0.2814, -78.6831, 1, "Intag bajo", 27.1, 1140, 10, 2, 7400, -0.29, 0.18, 0.67),
    (0.3063, -78.6121, 2, "Intag medio-alto", 31.4, 1790, 10, 3, 11900, -0.35, 0.22, 0.82),
    (0.3729, -78.5372, 2, "Intag medio-alto", 38.6, 2320, 10, 3, 21400, -0.41, 0.29, 0.91),
    (0.4045, -78.5295, 2, "Intag medio-alto", 33.1, 2090, 10, 2, 6200, -0.27, 0.16, 0.64),
    (0.3383, -78.4281, 3, "Valle interandino", 22.8, 2740, 30, 2, 12800, -0.30, 0.19, 0.72),
    (0.3571, -78.2662, 3, "Valle interandino", 21.3, 2540, 30, 2, 11300, -0.26, 0.17, 0.59),
    (0.2732, -78.3033, 3, "Valle interandino", 19.6, 2680, 40, 1, 3400, -0.21, 0.12, 0.36),
    (0.3015, -78.3620, 4, "Páramo y cumbre", 35.8, 3490, 30, 2, 8500, -0.28, 0.18, 0.54),
    (0.3590, -78.3490, 4, "Páramo y cumbre", 41.2, 3810, 30, 3, 15100, -0.33, 0.23, 0.77),
    (0.2950, -78.8950, 1, "Intag bajo", 26.4, 820, 10, 2, 5600, -0.31, 0.19, 0.69),
    (0.3120, -78.9520, 1, "Intag bajo", 23.0, 610, 10, 1, 2800, -0.22, 0.11, 0.41),
    (0.2445, -78.6619, 1, "Intag bajo", 30.2, 1280, 10, 3, 18400, -0.39, 0.27, 0.89),
    (0.3298, -78.5437, 2, "Intag medio-alto", 28.9, 1650, 20, 2, 9100, -0.29, 0.17, 0.65),
    (0.3872, -78.4674, 2, "Intag medio-alto", 36.0, 2410, 10, 3, 13600, -0.37, 0.25, 0.84),
    (0.4190, -78.5368, 2, "Intag medio-alto", 32.5, 2240, 10, 2, 7900, -0.28, 0.16, 0.62),
    (0.3455, -78.4487, 3, "Valle interandino", 25.4, 2590, 30, 3, 10800, -0.34, 0.22, 0.79),
    (0.3821, -78.4721, 2, "Intag medio-alto", 30.8, 2110, 10, 2, 6700, -0.27, 0.18, 0.66),
    (0.3195, -78.2880, 3, "Valle interandino", 18.4, 2490, 40, 1, 2100, -0.19, 0.10, 0.28),
    (0.3310, -78.3780, 4, "Páramo y cumbre", 37.5, 3620, 30, 1, 4300, -0.23, 0.13, 0.43),
    (0.2680, -78.7900, 1, "Intag bajo", 24.8, 950, 10, 2, 8200, -0.30, 0.20, 0.71),
    (0.3480, -78.6340, 2, "Intag medio-alto", 33.4, 1980, 10, 3, 19200, -0.40, 0.28, 0.90),
]


def demo_candidates(pair: YearPair, variant: str = "B2") -> dict[str, Any]:
    shift = (pair.year_from - 2019) * 0.0025
    features = []
    for i, (lat, lon, z, zname, slope, elev, lc, score, area, dndvi, dbsi, prob) in enumerate(
        _DEMO_SEEDS, start=1
    ):
        if variant == "B2Z" and i % 9 == 0:
            continue
        clat = round(lat + (shift if i % 2 == 0 else -shift * 0.5), 6)
        clon = round(lon + (shift * 0.6 if i % 3 == 0 else -shift * 0.4), 6)
        half = math.sqrt(area) / 111_000.0 * 0.65
        poly = [
            [
                [round(clon - half, 6), round(clat - half * 0.75, 6)],
                [round(clon + half, 6), round(clat - half * 0.55, 6)],
                [round(clon + half * 0.85, 6), round(clat + half, 6)],
                [round(clon - half * 0.9, 6), round(clat + half * 0.8, 6)],
                [round(clon - half, 6), round(clat - half * 0.75, 6)],
            ]
        ]
        adj_score = 0 if variant == "A" else score
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": poly},
                "properties": {
                    "id": f"{pair.year_from}{pair.year_to}-{variant}-{i:04d}",
                    "lat": clat,
                    "lon": clon,
                    "area_m2": float(area + (pair.year_from - 2019) * 250),
                    "score_max": adj_score,
                    "dNDVI": round(dndvi, 3),
                    "dBSI": round(dbsi, 3),
                    "slope": slope,
                    "elevation": float(elev),
                    "landcover": lc,
                    "cobertura_nombre": WORLDCOVER_NAMES.get(lc, "árboles"),
                    "zona": z,
                    "zona_nombre": zname,
                    "burned": 1.0 if (z == 4 and i % 2 == 0) else 0.0,
                    "forest_loss": 0.4 if lc == 10 else 0.0,
                    "recurrence": 1 + (i % 3),
                    "prob_deslizamiento": round(min(0.98, max(0.05, prob)), 3),
                    "pair": pair.label,
                    "variant": variant,
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def demo_point_series(lat: float, lon: float) -> dict[str, Any]:
    h = int(hashlib.md5(f"{lat:.4f},{lon:.4f}".encode()).hexdigest()[:6], 16)
    base = 0.68 + (h % 15) * 0.01
    drop_year = 2020 + (h % 4)
    annual = {}
    observations = []
    for yr in range(2018, 2026):
        val = base - (0.31 if yr == drop_year else (0.19 if yr > drop_year else 0.0))
        annual[yr] = round(max(0.1, min(0.92, val)), 3)
        for m in (2, 4, 6, 8, 10, 12):
            jitter = ((h + yr * 7 + m * 13) % 9 - 4) * 0.012
            observations.append((f"{yr}-{m:02d}-15", round(max(0.05, min(0.95, val + jitter)), 3)))
    return {
        "annual": annual,
        "observations": observations,
        "elevation": round(1200 + (h % 2400), 0),
        "slope": round(16.0 + (h % 260) / 10.0, 1),
    }


def demo_point_context(settings: Settings, lat: float, lon: float, pair: YearPair) -> dict[str, Any]:
    from deslizamientos.servicios.zonas import point_zone

    s = demo_point_series(lat, lon)
    zid, zname = point_zone(settings.zonificacion, lat, lon)
    if zid is None:
        zid, zname = (2, "Intag medio-alto") if lon < -78.45 else (3, "Valle interandino")
    dndvi = round(s["annual"].get(pair.year_to, 0.45) - s["annual"].get(pair.year_from, 0.72), 4)
    return {
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "par": f"{pair.year_from}-{pair.year_to}",
        "pendiente_deg": s["slope"],
        "altitud_m": s["elevation"],
        "cobertura_codigo": 10 if zid in (1, 2) else 30,
        "cobertura_nombre": "árboles" if zid in (1, 2) else "pastizal",
        "zona": zid,
        "zona_nombre": zname,
        "dndvi": dndvi,
        "dbsi": round(abs(dndvi) * 0.62, 4),
        "ndvi_previo": s["annual"].get(pair.year_from, 0.72),
        "confianza": 3 if dndvi < -0.25 else (2 if dndvi < -0.15 else 0),
        "quemado": False,
        "perdida_bosque": dndvi < -0.25,
        "umbral_aplicado": {
            "modo": "adaptativo",
            "umbral_dndvi": -0.184,
            "sigma": 0.0335,
            "k": 5.5,
            "clase_pendiente": "25–35°",
        },
        "lluvia": {
            "max_acc_mm": 128.4,
            "max_percentile": 94.2,
            "days_over_p95": 7,
            "anomaly_pct": 12.6,
        },
    }


def demo_region_summary(settings: Settings, geometry: dict[str, Any], pair: YearPair) -> dict[str, Any]:
    from deslizamientos.servicios.deteccion import MAX_REGION_AREA_KM2, geometry_area_m2
    from deslizamientos.servicios.zonas import zone_intersections

    area_m2 = geometry_area_m2(geometry)
    area_km2 = area_m2 / 1e6
    zonas = zone_intersections(settings.zonificacion, geometry)
    if not zonas:
        zonas = [{"zona": 2, "nombre": "Intag medio-alto", "porcentaje": 100.0, "color": "#8FA66B"}]
    scale = max(0.1, min(area_km2 / 25.0, 5.0))
    return {
        "par": f"{pair.year_from}-{pair.year_to}",
        "area_m2": round(area_m2, 1),
        "area_km2": round(area_km2, 3),
        "excede_limite_analisis": area_km2 > MAX_REGION_AREA_KM2,
        "zonas": zonas,
        "histograma_pendiente": [
            {"desde": i * 5.0, "hasta": (i + 1) * 5.0, "conteo": round(120 * math.exp(-((i - 5) ** 2) / 10) * scale, 1)}
            for i in range(12)
        ],
        "histograma_altitud": [
            {"desde": round(400 + i * 350, 0), "hasta": round(400 + (i + 1) * 350, 0), "conteo": round(110 * math.exp(-((i - 5) ** 2) / 12) * scale, 1)}
            for i in range(12)
        ],
        "cobertura": [
            {"codigo": 10, "nombre": "árboles", "porcentaje": 58.4},
            {"codigo": 30, "nombre": "pastizal", "porcentaje": 26.2},
            {"codigo": 40, "nombre": "cultivo", "porcentaje": 10.1},
            {"codigo": 20, "nombre": "arbustos", "porcentaje": 5.3},
        ],
        "area_candidata_ha": {
            "A": round(18.4 * scale, 2),
            "B": round(7.9 * scale, 2),
            "B2": round(5.6 * scale, 2),
            "sin_evidencia": round(34.2 * scale, 2),
        },
    }


def demo_region_profile(line_geometry: dict[str, Any], pair: YearPair, n: int = 128) -> dict[str, Any]:
    from deslizamientos.servicios.deteccion import sample_line_points

    pts = sample_line_points(line_geometry, n=n)
    out = []
    for i, (dist_m, lat, lon) in enumerate(pts):
        t = i / max(len(pts) - 1, 1)
        elev = 1650.0 + 780.0 * math.sin(t * math.pi * 1.35) + 180.0 * math.cos(t * math.pi * 4.0)
        slope = 14.0 + 22.0 * abs(math.cos(t * math.pi * 2.2))
        in_scar = 0.36 <= t <= 0.44 or 0.72 <= t <= 0.77
        dndvi = -0.34 if in_scar else round(-0.04 + 0.05 * math.sin(t * 9.0), 4)
        out.append(
            {
                "distancia_m": dist_m,
                "lat": lat,
                "lon": lon,
                "altitud_m": round(elev, 1),
                "pendiente_deg": round(slope, 1),
                "dndvi": dndvi,
                "confianza": 3 if (0.36 <= t <= 0.44) else (2 if in_scar else 0),
            }
        )
    return {
        "par": f"{pair.year_from}-{pair.year_to}",
        "longitud_m": pts[-1][0] if pts else 0.0,
        "puntos": out,
    }


def demo_tile_png(layer_id: str, z: int, x: int, y: int) -> bytes:
    """Genera una tesela PNG transparente estilizada determinista para el modo demo."""
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    h = int(hashlib.md5(f"{layer_id}:{z}:{x}:{y}".encode()).hexdigest()[:6], 16)
    palette = [
        (200, 64, 43, 130),
        (232, 128, 58, 115),
        (142, 59, 46, 90),
        (76, 155, 214, 95),
        (125, 135, 146, 75),
    ]
    color = palette[h % len(palette)]
    for k in range(3):
        cx = ((h >> (k * 4)) & 0x7F) + 64
        cy = ((h >> (k * 4 + 2)) & 0x7F) + 64
        r = 12 + (h + k * 17) % 24
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def demo_terrarium_tile(z: int, x: int, y: int) -> bytes:
    """Tesela DEM Terrarium suave para relieve 3D en modo demo sin conexión."""
    img = Image.new("RGB", (64, 64))
    px = img.load()
    for py in range(64):
        for pxx in range(64):
            # Relieve sintético andino 1000–3800 m
            h = 2200.0 + 950.0 * math.sin((x + pxx / 64.0) * 0.8) * math.cos((y + py / 64.0) * 0.8)
            val = h + 32768.0
            r = int(val // 256) & 255
            g = int(val) % 256
            b = int((val - math.floor(val)) * 256) & 255
            px[pxx, py] = (r, g, b)  # type: ignore[index]
    buf = io.BytesIO()
    img.resize((256, 256), Image.Resampling.BILINEAR).save(buf, format="PNG")
    return buf.getvalue()


def demo_snapshot_image(label: str, lat: float, lon: float, *, as_jpeg: bool = False) -> bytes:
    """Genera una imagen de recorte realista con retícula y marcador de 50 m para pruebas/demo."""
    img = Image.new("RGB", (320, 320), (34, 52, 42))
    draw = ImageDraw.Draw(img)
    h = int(hashlib.md5(f"{label}:{lat:.5f}:{lon:.5f}".encode()).hexdigest()[:6], 16)
    # Textura de vegetación + cicatriz visible en "despues"
    for i in range(0, 320, 16):
        shade = 38 + ((h + i) % 22)
        draw.rectangle((0, i, 320, i + 16), fill=(shade - 8, shade + 18, shade - 4))
    if "despues" in label.lower() or "post" in label.lower() or "2020" in label:
        draw.polygon([(145, 115), (185, 130), (175, 195), (138, 178)], fill=(158, 112, 74))
    draw.ellipse((110, 110, 210, 210), outline=(242, 209, 107), width=2)
    draw.ellipse((154, 154, 166, 166), outline=(212, 87, 78), width=3)
    draw.rectangle((8, 8, 220, 30), fill=(14, 18, 22))
    draw.text((14, 13), f"{label} ({lat:.4f}, {lon:.4f})", fill=(231, 236, 240))
    buf = io.BytesIO()
    if as_jpeg:
        img.save(buf, format="JPEG", quality=86)
    else:
        img.save(buf, format="PNG")
    return buf.getvalue()


def demo_wayback_captures(lat: float, lon: float) -> list[dict[str, Any]]:
    del lat, lon
    return [
        {
            "fecha": "2018-08-14",
            "resolucion_m": 0.5,
            "proveedor": "Maxar",
            "release_fecha": "2019-01-10",
            "tile_url": "demo://wayback/antes_2018",
        },
        {
            "fecha": "2019-09-03",
            "resolucion_m": 0.5,
            "proveedor": "Maxar",
            "release_fecha": "2019-11-15",
            "tile_url": "demo://wayback/antes_2019",
        },
        {
            "fecha": "2020-10-19",
            "resolucion_m": 0.5,
            "proveedor": "Maxar",
            "release_fecha": "2021-02-20",
            "tile_url": "demo://wayback/despues_2020",
        },
        {
            "fecha": "2021-07-22",
            "resolucion_m": 0.5,
            "proveedor": "Maxar",
            "release_fecha": "2021-10-05",
            "tile_url": "demo://wayback/despues_2021",
        },
    ]


def demo_rain_annual() -> list[dict[str, Any]]:
    return [
        {"anio": 2018, "total_mm": 1980.4, "anomalia_pct": -3.1, "dias_sobre_p95": 11, "max_5d_mm": 118.2, "provisional": False},
        {"anio": 2019, "total_mm": 2210.8, "anomalia_pct": 8.2, "dias_sobre_p95": 17, "max_5d_mm": 146.5, "provisional": False},
        {"anio": 2020, "total_mm": 2045.1, "anomalia_pct": 0.1, "dias_sobre_p95": 13, "max_5d_mm": 131.0, "provisional": False},
        {"anio": 2021, "total_mm": 2385.6, "anomalia_pct": 16.7, "dias_sobre_p95": 24, "max_5d_mm": 172.4, "provisional": False},
        {"anio": 2022, "total_mm": 2290.2, "anomalia_pct": 12.1, "dias_sobre_p95": 20, "max_5d_mm": 159.3, "provisional": False},
        {"anio": 2023, "total_mm": 2150.0, "anomalia_pct": 5.2, "dias_sobre_p95": 16, "max_5d_mm": 141.8, "provisional": False},
        {"anio": 2024, "total_mm": 2410.5, "anomalia_pct": 17.9, "dias_sobre_p95": 26, "max_5d_mm": 188.6, "provisional": False},
        {"anio": 2025, "total_mm": 1910.3, "anomalia_pct": -6.5, "dias_sobre_p95": 10, "max_5d_mm": 122.0, "provisional": True},
    ]


def demo_rain_climatology() -> dict[str, Any]:
    months = [195, 220, 265, 285, 210, 115, 78, 82, 130, 198, 225, 215]
    mensual = []
    for prod, mult in (("chirps", 1.0), ("imerg", 1.08)):
        for m, v in enumerate(months, start=1):
            mensual.append({"producto": prod, "mes": m, "media_mm": round(v * mult, 1)})
    return {
        "producto_principal": "chirps",
        "producto_control": "imerg",
        "base": [2001, 2025],
        "mensual": mensual,
        "acuerdo": {
            "producto_a": "chirps",
            "producto_b": "imerg",
            "ventana_dias": 5,
            "pearson": 0.78,
            "spearman": 0.81,
            "cociente_b_sobre_a": 1.08,
            "episodios_a": 42,
            "episodios_b": 39,
            "coincidencia_episodios_pct": 76.2,
        },
    }


def demo_rain_episodes() -> list[dict[str, Any]]:
    return [
        {
            "episodio_id": "ep-2024-01-02",
            "inicio": "2023-12-30",
            "fin": "2024-01-04",
            "pico_fecha": "2024-01-02",
            "pico_mm": 188.6,
            "pico_percentil": 99.1,
            "n_pixeles_max": 18,
            "area_km2": 544.0,
            "centroide_lat": 0.348,
            "centroide_lon": -78.612,
        },
        {
            "episodio_id": "ep-2021-12-12",
            "inicio": "2021-12-09",
            "fin": "2021-12-14",
            "pico_fecha": "2021-12-12",
            "pico_mm": 172.4,
            "pico_percentil": 98.4,
            "n_pixeles_max": 15,
            "area_km2": 453.0,
            "centroide_lat": 0.365,
            "centroide_lon": -78.515,
        },
        {
            "episodio_id": "ep-2020-02-25",
            "inicio": "2020-02-22",
            "fin": "2020-02-27",
            "pico_fecha": "2020-02-25",
            "pico_mm": 146.5,
            "pico_percentil": 96.8,
            "n_pixeles_max": 11,
            "area_km2": 332.0,
            "centroide_lat": 0.391,
            "centroide_lon": -78.522,
        },
    ]


def demo_scene_audit(start: str, end: str) -> list[dict[str, Any]]:
    y = int(start[:4])
    del end
    rows = []
    for m in range(1, 13):
        for day in (5, 20):
            cloud = 18.0 + ((y * 13 + m * 17 + day * 7) % 72)
            accepted = cloud <= 70.0
            rows.append(
                {
                    "id": f"COPERNICUS/S2_SR_HARMONIZED/{y}{m:02d}{day:02d}T153621_T17NQA",
                    "fecha": f"{y}-{m:02d}-{day:02d}",
                    "nubes_escena_%": round(cloud, 1),
                    "fraccion_limpia_aoi": round(max(0.0, (100.0 - cloud) / 100.0), 3) if accepted else 0.0,
                    "aceptada": accepted,
                    "motivo": "aceptada" if accepted else "nubosidad > 70 %",
                }
            )
    return rows


def demo_event_analysis(event_id: str, ev: dict[str, Any]) -> dict[str, Any]:
    ev_date = date.fromisoformat(ev["fecha"])
    serie = []
    for offset in range(-30, 11):
        d = ev_date + timedelta(days=offset)
        val = 48.2 if offset in (-2, -1, 0) else round(4.5 + ((abs(offset) * 17) % 14), 1)
        serie.append({"fecha": d.isoformat(), "mm": val})
    return {
        "evento_id": event_id,
        "nombre": ev["nombre"],
        "fecha": ev["fecha"],
        "lat": ev["lat"],
        "lon": ev["lon"],
        "radio_km": ev.get("radio_km", 3.0),
        "ventanas": {
            "pre_inicio": (ev_date - timedelta(days=180)).isoformat(),
            "pre_fin": (ev_date - timedelta(days=5)).isoformat(),
            "post_inicio": (ev_date + timedelta(days=5)).isoformat(),
            "post_fin": (ev_date + timedelta(days=180)).isoformat(),
        },
        "par_sugerido": f"{max(2019, ev_date.year - 1)}-{min(2025, ev_date.year)}",
        "optico": {
            "escenas_pre": 24,
            "escenas_post": 19,
            "cobertura_pre": 0.91,
            "cobertura_post": 0.84,
            "candidatos_ha": 4.8,
            "variante_a_ha": 12.1,
            "sin_evidencia_ha": 18.5,
        },
        "radar": {
            "orbita": "DESCENDING",
            "escenas_pre": 14,
            "escenas_post": 13,
            "umbral_db": 3.0,
        },
        "lluvia": {
            "producto": "CHIRPS",
            "fecha_usada": ev["fecha"],
            "ventanas": [
                {"dias": 1, "mm": 48.2, "percentil": 97.4},
                {"dias": 3, "mm": 124.6, "percentil": 98.1},
                {"dias": 5, "mm": 152.3, "percentil": 97.6},
                {"dias": 7, "mm": 176.8, "percentil": 96.9},
                {"dias": 10, "mm": 212.4, "percentil": 95.2},
                {"dias": 30, "mm": 389.0, "percentil": 91.5},
            ],
            "serie_diaria": serie,
        },
        "capas": [
            {
                "id": f"ev_opt_{event_id}",
                "nombre": "Candidatos ópticos",
                "tiles": f"/api/teselas/ev_opt_{event_id}/{{z}}/{{x}}/{{y}}.png",
                "opacidad": 0.85,
                "visible": True,
            },
            {
                "id": f"ev_sar_{event_id}",
                "nombre": "Candidatos radar (|ΔVH|)",
                "tiles": f"/api/teselas/ev_sar_{event_id}/{{z}}/{{x}}/{{y}}.png",
                "opacidad": 0.8,
                "visible": True,
            },
        ],
    }
