"""Pruebas de validación (ceguera estricta, concurrencia, deshacer, kappa) y proxy de teselas."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from deslizamientos.api import teselas
from deslizamientos.api.main import create_app
from deslizamientos.servicios import capas, validacion

FORBIDDEN_BLIND_KEYS = {
    "stratum",
    "estrato",
    "zone",
    "zona",
    "pred_a",
    "pred_b",
    "dNDVI",
    "dndvi",
    "burned",
    "variante",
}


@pytest.fixture()
def client():
    validacion.reset_runtime_state()
    app = create_app(demo=True, conectar_gee=False)
    with TestClient(app) as tc:
        yield tc


def test_validacion_ceguera_estricta_en_todas_las_campanas(client: TestClient):
    campanas = client.get("/api/validacion/campanas").json()
    assert len(campanas) >= 3
    ids = {c["id"] for c in campanas}
    assert "muestra_2019_2020" in ids
    assert "zonas_b2_b2z" in ids

    for camp in campanas:
        r = client.get(f"/api/validacion/{camp['id']}/puntos?pendientes=0")
        assert r.status_code == 200
        pts = r.json()["puntos"]
        assert len(pts) > 0
        for pt in pts:
            leaked = FORBIDDEN_BLIND_KEYS & set(pt.keys())
            assert not leaked, f"Campaña {camp['id']} filtró claves del modelo: {leaked}"


def test_validacion_escritura_concurrente_y_deshacer(client: TestClient):
    # Usar zonas_b2_b2z que tiene puntos pendientes
    pts = client.get("/api/validacion/zonas_b2_b2z/puntos?pendientes=1").json()["puntos"]
    target = pts[0]
    pid = target["id"]
    ver = target["version"]

    # Dos hilos intentan guardar sobre la misma versión simultáneamente
    def _save(label: str):
        return client.put(
            f"/api/validacion/zonas_b2_b2z/puntos/{pid}",
            json={
                "etiqueta": label,
                "causa": "deslizamiento" if label == "deslizamiento" else "quema",
                "interprete": "ana",
                "notas": "prueba concurrente",
                "version": ver,
            },
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_save, "deslizamiento")
        f2 = pool.submit(_save, "no_deslizamiento")
        res1, res2 = f1.result(), f2.result()

    statuses = sorted([res1.status_code, res2.status_code])
    assert statuses == [200, 409]
    conflict = res1 if res1.status_code == 409 else res2
    assert conflict.json()["error"]["codigo"] == "conflicto_etiqueta"

    # Deshacer la etiqueta guardada
    r_undo = client.post("/api/validacion/zonas_b2_b2z/deshacer", json={"interprete": "ana"})
    assert r_undo.status_code == 200
    assert r_undo.json()["punto"]["id"] == pid
    assert r_undo.json()["punto"]["etiqueta"] is None

    # Resultados y kappa responden correctamente
    assert client.get("/api/validacion/zonas_b2_b2z/resultados").status_code == 200
    assert client.get("/api/validacion/muestra_2019_2020/resultados").status_code == 200
    assert client.get("/api/validacion/muestra_2019_2020/kappa").status_code == 200


def test_proxy_teselas_fuera_de_aoi_no_llama_gee(monkeypatch, tmp_path):
    called = {"count": 0}

    def _boom(*args, **kwargs):
        called["count"] += 1
        raise AssertionError("No debe llamar a GEE para teselas fuera del AOI")

    monkeypatch.setattr(capas.REGISTRY, "resolve_url", _boom)
    aoi_bounds = (-79.15, 0.16, -78.20, 0.56)

    # Tesela en Europa (z=10, x=512, y=340) -> fuera de Cotacachi
    res = teselas.fetch_or_cached_tile("capa_test", 10, 512, 340, aoi_bounds, cache_root=tmp_path)
    assert res is None
    assert called["count"] == 0

    # Vía HTTP también devuelve 204 sin tocar GEE
    app = create_app(demo=True, conectar_gee=False)
    with TestClient(app) as tc:
        r_out = tc.get("/api/teselas/capa_demo/10/512/340.png")
        assert r_out.status_code == 204
        # Tesela dentro de Cotacachi (lon ~ -78.6, lat ~ 0.35 -> z=10, x=288, y=510)
        r_in = tc.get("/api/teselas/capa_demo/10/288/510.png")
        assert r_in.status_code == 200
        assert r_in.headers["content-type"] == "image/png"
        assert "immutable" in r_in.headers["cache-control"]
        r_dem = tc.get("/api/terreno/10/288/510.png")
        assert r_dem.status_code == 200
        assert r_dem.headers["content-type"] == "image/png"


def test_proxy_teselas_cache_en_disco_y_renovacion(monkeypatch, tmp_path):
    downloads = {"n": 0}
    png_sample = b"\x89PNG\r\n\x1a\nFAKEPNG"

    monkeypatch.setattr(capas.REGISTRY, "resolve_url", lambda lid, force_refresh=False: "https://example.com/{z}/{x}/{y}")

    def _fake_download(url_fmt, z, x, y, timeout=20.0):
        downloads["n"] += 1
        return png_sample

    monkeypatch.setattr(teselas, "_download_tile", _fake_download)
    aoi_bounds = (-79.15, 0.16, -78.20, 0.56)

    first = teselas.fetch_or_cached_tile("capa_cache", 10, 288, 510, aoi_bounds, cache_root=tmp_path)
    second = teselas.fetch_or_cached_tile("capa_cache", 10, 288, 510, aoi_bounds, cache_root=tmp_path)
    assert first == png_sample
    assert second == png_sample
    assert downloads["n"] == 1  # segunda lectura servida desde disco


def test_rendimiento_por_pendiente_reconcilia_con_b2(client: TestClient):
    res = client.get("/api/validacion/pendiente")
    assert res.status_code == 200
    data = res.json()
    assert data["disponible"] is True
    for particion, esperado in {
        "calibracion": (7, 6, 2, 65),
        "prueba": (4, 8, 1, 43),
        "todas": (11, 14, 3, 108),
    }.items():
        for campo in ("slope", "slope_p90_30m"):
            filas = [
                r
                for r in data["puntos"]
                if r["particion"] == particion and r["campo_pendiente"] == campo
            ]
            assert len(filas) == 9
            assert tuple(sum(r[k] for r in filas) for k in ("vp", "fp", "fn", "vn")) == esperado
    assert {r["campo_pendiente"] for r in data["area"]} == {"slope", "slope_p90_30m"}
    assert data["reglas"]["umbral_vigente"] == 17.0
    assert client.get("/api/validacion/pendiente?variante=X").status_code in (400, 422)
