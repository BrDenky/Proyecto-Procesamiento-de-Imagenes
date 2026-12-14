"""Pruebas de contratos REST/SSE, códigos de error, modo demo y trabajos largos."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from deslizamientos.api.main import create_app
from deslizamientos.servicios import validacion


@pytest.fixture()
def client():
    validacion.reset_runtime_state()
    app = create_app(demo=True, conectar_gee=False)
    with TestClient(app) as tc:
        yield tc


def _small_polygon():
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [-78.72, 0.34],
                [-78.68, 0.34],
                [-78.68, 0.37],
                [-78.72, 0.37],
                [-78.72, 0.34],
            ]
        ],
    }


def _huge_polygon():
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [-79.2, 0.0],
                [-78.0, 0.0],
                [-78.0, 0.8],
                [-79.2, 0.8],
                [-79.2, 0.0],
            ]
        ],
    }


def test_estado_aoi_cobertura_pares(client: TestClient):
    r = client.get("/api/estado")
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "2.1.0"
    assert body["modo_demo"] is True
    assert body["conexion_gee_ok"] is True
    assert len(body["huella_metodo"]) == 16

    r_aoi = client.get("/api/aoi")
    assert r_aoi.status_code == 200
    aoi = r_aoi.json()
    assert len(aoi["limites"]) == 4
    assert aoi["geojson"]["type"] in ("Polygon", "MultiPolygon", "Feature", "FeatureCollection")
    assert aoi["velo_exterior"]["type"] == "Feature"

    r_cov = client.get("/api/cobertura")
    assert r_cov.status_code == 200
    covs = r_cov.json()
    assert len(covs) >= 6
    assert {"anio", "n_escenas", "cobertura_min_obs", "calidad"} <= set(covs[0])

    r_pares = client.get("/api/pares")
    assert r_pares.status_code == 200
    pares = r_pares.json()
    assert len(pares) >= 5
    assert pares[0]["id"] == "2019-2020"


def test_capas_estadisticas_candidatos_y_punto(client: TestClient):
    r_capas = client.get("/api/capas?par=2019-2020")
    assert r_capas.status_code == 200
    capas = r_capas.json()
    grupos = {c["grupo"] for c in capas}
    assert {"deteccion", "contexto", "imagen", "referencia"} <= grupos
    # Ninguna URL debe exponer tokens de Google Earth Engine
    for c in capas:
        if c["tiles"]:
            assert "earthengine.googleapis.com" not in c["tiles"]

    r_stats = client.get("/api/pares/2019-2020/estadisticas?variante=B2")
    assert r_stats.status_code == 200
    assert r_stats.json()["total_km2"] > 0

    r_cand = client.get("/api/pares/2019-2020/candidatos?variante=B2")
    assert r_cand.status_code == 200
    feats = r_cand.json()["features"]
    assert len(feats) > 10
    assert "prob_deslizamiento" in feats[0]["properties"]
    assert "zona" in feats[0]["properties"]

    r_serie = client.get("/api/punto/serie?lat=0.3517&lon=-78.7002")
    assert r_serie.status_code == 200
    assert len(r_serie.json()["anual"]) >= 6

    r_ctx = client.get("/api/punto/contexto?lat=0.3517&lon=-78.7002&par=2019-2020")
    assert r_ctx.status_code == 200
    ctx = r_ctx.json()
    assert ctx["umbral_aplicado"]["modo"] == "adaptativo"
    assert ctx["zona"] is not None

    r_wb = client.get("/api/imagenes/wayback?lat=0.3517&lon=-78.7002")
    assert r_wb.status_code == 200
    caps = r_wb.json()["capturas"]
    assert len(caps) >= 2
    r_crop = client.get(caps[0]["recorte_url"])
    assert r_crop.status_code == 200
    assert r_crop.headers["content-type"] == "image/jpeg"

    r_s2 = client.get("/api/imagenes/sentinel2?lat=0.3517&lon=-78.7002&par=2019-2020")
    assert r_s2.status_code == 200
    r_s2_img = client.get(r_s2.json()["antes_url"])
    assert r_s2_img.status_code == 200
    assert r_s2_img.headers["content-type"] == "image/png"


def test_region_resumen_analisis_sse_perfil_y_areas_guardadas(client: TestClient):
    poly = _small_polygon()
    r_res = client.post("/api/region/resumen", json={"geometria": poly, "par": "2019-2020"})
    assert r_res.status_code == 200
    res = r_res.json()
    assert 5.0 < res["area_km2"] < 40.0
    assert res["excede_limite_analisis"] is False
    assert len(res["histograma_pendiente"]) == 12
    assert len(res["cobertura"]) >= 3

    # Región > 150 km² -> error estable region_demasiado_grande
    r_big = client.post(
        "/api/region/analisis",
        json={"geometria": _huge_polygon(), "par": "2019-2020", "variante": "B2"},
    )
    assert r_big.status_code == 422
    assert r_big.json()["error"]["codigo"] == "region_demasiado_grande"

    # Análisis de región válido -> trabajo + SSE
    r_job = client.post(
        "/api/region/analisis",
        json={"geometria": poly, "par": "2019-2020", "variante": "B2"},
    )
    assert r_job.status_code == 200
    job_id = r_job.json()["id"]

    # Leer flujo SSE hasta terminar
    with client.stream("GET", f"/api/trabajos/{job_id}/eventos") as stream:
        text = "".join(stream.iter_text())
    assert "event: listo" in text

    r_done = client.get(f"/api/trabajos/{job_id}")
    assert r_done.status_code == 200
    assert r_done.json()["estado"] == "listo"
    assert r_done.json()["resultado"]["candidatos"]["type"] == "FeatureCollection"

    # Perfil topográfico
    line = {"type": "LineString", "coordinates": [[-78.71, 0.345], [-78.69, 0.365]]}
    r_prof = client.post("/api/region/perfil", json={"linea": line, "par": "2019-2020", "n": 32})
    assert r_prof.status_code == 200
    prof = r_prof.json()
    assert len(prof["puntos"]) == 32
    assert prof["longitud_m"] > 1000

    # Áreas guardadas CRUD
    r_save = client.post("/api/areas", json={"nombre": "Microcuenca Intag Prueba", "geometria": poly})
    assert r_save.status_code == 200
    aid = r_save.json()["id"]
    assert any(a["id"] == aid for a in client.get("/api/areas").json())
    assert client.delete(f"/api/areas/{aid}").status_code == 200
    assert client.delete(f"/api/areas/{aid}").status_code == 404


def test_sngr_lluvia_zonas_eventos_datos_y_errores(client: TestClient):
    assert client.get("/api/sngr/eventos?par=2019-2020").status_code == 200
    assert client.get("/api/sngr/aciertos?par=2019-2020&variante=B2").status_code == 200
    assert client.get("/api/sngr/resumen").status_code == 200
    assert client.get("/api/sngr/cruce-muestra?par=2019-2020").status_code == 200

    r_ctrl = client.post("/api/sngr/controles", json={"par": "2019-2020", "variante": "B2"})
    assert r_ctrl.status_code == 200
    jid = r_ctrl.json()["id"]
    for _ in range(30):
        st = client.get(f"/api/trabajos/{jid}").json()
        if st["estado"] == "listo":
            break
        time.sleep(0.05)
    assert st["estado"] == "listo"
    assert len(st["resultado"]["filas"]) == 2

    assert client.get("/api/lluvia/anual").status_code == 200
    assert client.get("/api/lluvia/episodios").status_code == 200
    assert client.get("/api/lluvia/climatologia").status_code == 200
    assert client.get("/api/lluvia/en-eventos?par=2019-2020").status_code == 200

    assert client.get("/api/zonas").status_code == 200
    assert client.get("/api/zonas/ranking").status_code == 200
    assert client.get("/api/zonas/coherencia").status_code == 200
    assert client.get("/api/pares/2019-2020/sigmas").status_code == 200
    assert len(client.get("/api/parroquias").json()) >= 8

    evs = client.get("/api/eventos").json()
    assert len(evs) > 0
    r_ev = client.post(f"/api/eventos/{evs[0]['id']}/analisis", json={})
    assert r_ev.status_code == 200

    r_aud = client.get("/api/datos/auditoria?inicio=2020-01-01&fin=2021-01-01")
    assert r_aud.status_code == 200
    assert r_aud.json()["total"] > 0
    assert len(client.get("/api/datos/fuentes").json()) >= 14
    assert len(client.get("/api/datos/metodologia").json()["formulas"]) >= 4

    # Error estable no_encontrado
    r_404 = client.get("/api/trabajos/inexistente")
    assert r_404.status_code == 404
    assert r_404.json()["error"]["codigo"] == "no_encontrado"
