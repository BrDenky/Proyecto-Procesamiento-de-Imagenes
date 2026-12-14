"""Pruebas de exportación SIG (GPKG, GeoJSON, KML, CSV), @memo thread-safe y Drive."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor

import geopandas as gpd
import pyogrio
import pytest
from fastapi.testclient import TestClient

from deslizamientos.api.main import create_app
from deslizamientos.servicios import memo, validacion


@pytest.fixture()
def client():
    validacion.reset_runtime_state()
    app = create_app(demo=True, conectar_gee=False)
    with TestClient(app) as tc:
        yield tc


def test_memo_bloqueo_por_clave_calcula_una_sola_vez():
    calls = {"n": 0}

    @memo(ttl=60, maxsize=16)
    def expensive(x: int) -> int:
        calls["n"] += 1
        time.sleep(0.08)
        return x * 2

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(expensive, [7, 7, 7, 7]))
    assert results == [14, 14, 14, 14]
    assert calls["n"] == 1


def test_exportar_gpkg_geojson_kml_csv(client: TestClient, tmp_path):
    area = {
        "type": "Polygon",
        "coordinates": [
            [
                [-78.75, 0.25],
                [-78.40, 0.25],
                [-78.40, 0.42],
                [-78.75, 0.42],
                [-78.75, 0.25],
            ]
        ],
    }

    # 1. GeoPackage multi-capa (verificable por pyogrio/QGIS)
    r_gpkg = client.post(
        "/api/exportar",
        json={
            "objeto": "region",
            "formato": "gpkg",
            "par": "2019-2020",
            "variante": "B2",
            "geometria": area,
            "filtros": {"area_min_m2": 500},
        },
    )
    assert r_gpkg.status_code == 200
    gpkg_file = tmp_path / "salida.gpkg"
    gpkg_file.write_bytes(r_gpkg.content)
    layers = [row[0] for row in pyogrio.list_layers(gpkg_file)]
    assert "candidatos" in layers
    assert "area_seleccionada" in layers
    assert "metadatos" in layers
    gdf = gpd.read_file(gpkg_file, layer="candidatos")
    assert len(gdf) > 0
    meta_gdf = gpd.read_file(gpkg_file, layer="metadatos")
    assert meta_gdf.iloc[0]["version_metodo"] == "2.1.0"

    # 2. GeoJSON con metadatos
    r_gj = client.post(
        "/api/exportar",
        json={"objeto": "candidatos", "formato": "geojson", "par": "2019-2020", "variante": "B2"},
    )
    assert r_gj.status_code == 200
    gj = json.loads(r_gj.content.decode("utf-8"))
    assert gj["metadata"]["version_metodo"] == "2.1.0"
    assert len(gj["features"]) > 0

    # 3. KML válido
    r_kml = client.post(
        "/api/exportar",
        json={"objeto": "candidatos", "formato": "kml", "par": "2019-2020", "variante": "B2"},
    )
    assert r_kml.status_code == 200
    kml_txt = r_kml.content.decode("utf-8")
    assert "<kml " in kml_txt and "<Placemark>" in kml_txt

    # 4. CSV con encabezado de metadatos
    r_csv = client.post(
        "/api/exportar",
        json={"objeto": "candidatos", "formato": "csv", "par": "2019-2020", "variante": "B2"},
    )
    assert r_csv.status_code == 200
    csv_txt = r_csv.content.decode("utf-8")
    assert csv_txt.startswith("# version_metodo=2.1.0")
    assert "area_ha" in csv_txt

    # 5. Exportar validación a CSV (ciego)
    r_val = client.post(
        "/api/exportar",
        json={"objeto": "validacion", "formato": "csv", "campana": "zonas_b2_b2z"},
    )
    assert r_val.status_code == 200
    assert "estrato" not in r_val.content.decode("utf-8")

    # 6. Exportar a Drive (modo investigador)
    r_drv = client.post(
        "/api/exportar/drive",
        json={"tipo": "vector", "par": "2019-2020", "variante": "B2", "formato": "SHP"},
    )
    assert r_drv.status_code == 200
    assert len(client.get("/api/exportar/drive").json()) >= 1
