"""Pruebas adicionales: campañas nuevas, importación CSV, 2ª revisión/kappa, IoU, cancelación y errores."""

from __future__ import annotations

import io
import time
import urllib.error

import pytest
from fastapi.testclient import TestClient

from deslizamientos.api import teselas
from deslizamientos.api.main import create_app
from deslizamientos.api.trabajos import JOB_MANAGER
from deslizamientos.servicios import capas, validacion


@pytest.fixture()
def client():
    validacion.reset_runtime_state()
    app = create_app(demo=True, conectar_gee=False)
    with TestClient(app) as tc:
        yield tc


def test_crear_campana_importar_revision2_e_iou(client: TestClient):
    # Crear campaña (trabajo)
    r_new = client.post(
        "/api/validacion/campanas",
        json={"par": "2019-2020", "prefijo": "muestra_test_api", "n_ambas": 4, "n_solo_a": 4, "n_ninguna": 4},
    )
    assert r_new.status_code == 200
    jid = r_new.json()["id"]
    for _ in range(30):
        st = client.get(f"/api/trabajos/{jid}").json()
        if st["estado"] == "listo":
            break
        time.sleep(0.05)
    assert st["estado"] == "listo"
    cid = st["resultado"]["id"]

    # Descargar CSV y KML de 2ª revisión (ciegos)
    r_csv = client.get(f"/api/validacion/{cid}/revision2?formato=csv")
    assert r_csv.status_code == 200
    assert "estrato" not in r_csv.text
    r_kml = client.get(f"/api/validacion/{cid}/revision2?formato=kml")
    assert r_kml.status_code == 200
    assert "<kml" in r_kml.text

    # Subir segunda revisión y verificar kappa
    lines = r_csv.text.strip().splitlines()
    filled = [lines[0]]
    for line in lines[1:]:
        parts = line.split(",")
        parts[3] = "deslizamiento"
        filled.append(",".join(parts))
    r_k = client.post(
        f"/api/validacion/{cid}/kappa",
        files={"archivo": ("rev2.csv", "\n".join(filled).encode("utf-8"), "text/csv")},
    )
    assert r_k.status_code == 200
    assert r_k.json()["guardadas"] > 0

    # Importar CSV de etiquetas en campaña existente
    pts = client.get(f"/api/validacion/{cid}/puntos?pendientes=0").json()["puntos"]
    assert len(pts) > 0
    # Etiquetar un punto de muestra y deshacer
    p0 = pts[0]
    r_put = client.put(
        f"/api/validacion/{cid}/puntos/{p0['id']}",
        json={"etiqueta": "deslizamiento", "causa": "sin cambio visible", "interprete": "bob", "version": p0["version"]},
    )
    assert r_put.status_code == 200
    assert r_put.json()["punto"]["causa"] == "deslizamiento"
    r_undo = client.post(f"/api/validacion/{cid}/deshacer", json={"interprete": "bob"})
    assert r_undo.status_code == 200
    assert r_undo.json()["punto"]["etiqueta"] is None

    # IoU GET + POST
    assert client.get(f"/api/validacion/{cid}/iou").status_code == 200
    r_iou = client.post(
        f"/api/validacion/{cid}/iou",
        json={
            "par": "2019-2020",
            "referencia": {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[-78.7, 0.35], [-78.69, 0.35], [-78.69, 0.36], [-78.7, 0.36], [-78.7, 0.35]]],
                        },
                    }
                ],
            },
        },
    )
    assert r_iou.status_code == 200
    assert "B" in r_iou.json()["variantes"]


def test_eventos_custom_trabajos_cancelacion_y_validaciones_error(client: TestClient):
    # Crear evento nuevo
    r_ev = client.post(
        "/api/eventos",
        json={
            "nombre": "Deslizamiento prueba API",
            "fecha": "2022-04-12",
            "lat": 0.352,
            "lon": -78.612,
            "radio_km": 2.5,
            "fuente": "Informe técnico",
        },
    )
    assert r_ev.status_code == 200
    assert r_ev.json()["creado"] is True

    # Cancelación de trabajo
    def _slow(progress, is_cancelled):
        for i in range(20):
            if is_cancelled():
                raise RuntimeError("cancelado")
            progress(i / 20.0, f"Paso {i}")
            time.sleep(0.05)
        return {"ok": True}

    job = JOB_MANAGER.submit("prueba_cancelar", _slow)
    r_del = client.delete(f"/api/trabajos/{job.id}")
    assert r_del.status_code == 200
    assert client.delete("/api/trabajos/no_existe").status_code == 404

    # Errores de entrada inválidos
    assert client.get("/api/capas?par=invalido").status_code == 400
    assert client.get("/api/capas?par=2019-2020&vis={malo").status_code == 400
    assert client.get("/api/imagenes/sentinel2/invalido?lat=0.3&lon=-78.5").status_code == 400
    assert client.post("/api/region/resumen", json={"geometria": {"type": "Point", "coordinates": [0, 0]}, "par": "2019-2020"}).status_code == 400
    assert client.post("/api/region/perfil", json={"linea": {"type": "Point", "coordinates": [0, 0]}, "par": "2019-2020"}).status_code == 400
    assert client.get("/api/validacion/no_existe/puntos").status_code == 404
    assert client.post("/api/exportar", json={"objeto": "validacion", "formato": "csv"}).status_code == 400


def test_teselas_renovacion_en_403_y_tiles_for_bounds(monkeypatch, tmp_path):
    aoi_bounds = (-79.15, 0.16, -78.20, 0.56)
    coords = teselas.tiles_for_bounds(aoi_bounds, 10)
    assert len(coords) >= 4
    assert all(z == 10 for z, _, _ in coords)

    calls = {"resolve": 0, "download": 0}

    def _resolve(lid, force_refresh=False):
        calls["resolve"] += 1
        return f"https://example.com/v{2 if force_refresh else 1}/{{z}}/{{x}}/{{y}}"

    def _download(url_fmt, z, x, y, timeout=20.0):
        calls["download"] += 1
        if "/v1/" in url_fmt:
            raise urllib.error.HTTPError(url_fmt, 403, "Forbidden", {}, io.BytesIO(b""))
        return b"\x89PNG\r\n\x1a\nREFRESHED"

    monkeypatch.setattr(capas.REGISTRY, "resolve_url", _resolve)
    monkeypatch.setattr(teselas, "_download_tile", _download)

    out = teselas.fetch_or_cached_tile("capa_renew", 10, 288, 510, aoi_bounds, cache_root=tmp_path)
    assert out == b"\x89PNG\r\n\x1a\nREFRESHED"
    assert calls["resolve"] == 2
    assert calls["download"] == 2


def test_importar_csv_filtros_export_y_errores_gee(client: TestClient, monkeypatch):
    # Importar CSV válido e inválido
    r_bad = client.post(
        "/api/validacion/muestra_2019_2020/importar",
        files={"archivo": ("bad.csv", b"no_son_columnas_validas\n1,2\n", "text/csv")},
    )
    assert r_bad.status_code == 400
    assert r_bad.json()["error"]["codigo"] == "entrada_invalida"

    # Filtros completos en /api/exportar
    r_exp = client.post(
        "/api/exportar",
        json={
            "objeto": "candidatos",
            "formato": "geojson",
            "par": "2019-2020",
            "variante": "B2",
            "filtros": {
                "area_min_m2": 5000,
                "pendiente_min": 20,
                "confianzas": [2, 3],
                "zonas": [1, 2, 3],
            },
        },
    )
    assert r_exp.status_code == 200

    # RequestValidationError -> código estable entrada_invalida
    r_422 = client.post("/api/areas", json={"nombre": ""})
    assert r_422.status_code == 422
    assert r_422.json()["error"]["codigo"] == "entrada_invalida"

    # Error controlado en trabajo -> estado error + evento SSE error
    from deslizamientos.api.esquemas import ApiError

    def _fail(_prog, _cancel):
        raise ApiError("gee_timeout", "Tiempo agotado en Earth Engine", status_code=504)

    j_err = JOB_MANAGER.submit("prueba_error", _fail)
    with client.stream("GET", f"/api/trabajos/{j_err.id}/eventos") as stream:
        txt = "".join(stream.iter_text())
    assert "event: error" in txt
    assert client.get(f"/api/trabajos/{j_err.id}").json()["error"]["codigo"] == "gee_timeout"

    # Non-demo mocked path (cubre ramas no-demo de routers y error handlers)
    from deslizamientos.gee.session import GeeAuthError
    from deslizamientos.servicios import deteccion as det_svc

    app_nd = create_app(demo=False, conectar_gee=False)
    with TestClient(app_nd, raise_server_exceptions=False) as tc_nd:
        monkeypatch.setattr(det_svc, "coverages", lambda *a, **k: (_ for _ in ()).throw(GeeAuthError("sin auth")))
        r_auth = tc_nd.get("/api/cobertura")
        assert r_auth.status_code == 503
        assert r_auth.json()["error"]["codigo"] == "gee_no_autenticado"

        monkeypatch.setattr(det_svc, "coverages", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Earth Engine quota exceeded 429")))
        r_quota = tc_nd.get("/api/cobertura")
        assert r_quota.status_code == 429
        assert r_quota.json()["error"]["codigo"] == "gee_cuota"

        monkeypatch.setattr(det_svc, "coverages", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("request timed out")))
        r_to = tc_nd.get("/api/cobertura")
        assert r_to.status_code == 504
        assert r_to.json()["error"]["codigo"] == "gee_timeout"


def test_spa_y_api_404(client: TestClient):
    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "text/html" in r_root.headers.get("content-type", "")
    assert "Deslizamientos" in r_root.text

    r_route = client.get("/explorar")
    assert r_route.status_code == 200
    assert "text/html" in r_route.headers.get("content-type", "")

    r_missing = client.get("/api/no-existe-esta-ruta")
    assert r_missing.status_code == 404
    assert r_missing.json()["error"]["codigo"] == "no_encontrado"


