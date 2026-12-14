from dataclasses import replace
from datetime import date

import pytest

from deslizamientos import store
from deslizamientos.config import Settings
from deslizamientos.domain.quality import Quality, YearPair


@pytest.fixture(autouse=True)
def tmp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "STORE_DIR", tmp_path)
    monkeypatch.setattr(store, "DISABLED", False)
    return tmp_path


def test_fingerprint_depends_on_parameters():
    s = Settings()
    pair = YearPair(2019, 2020, Quality.RELIABLE, 2021)
    base = store.fingerprint("x", s, "aoi", pair)
    assert base == store.fingerprint(
        "x", Settings(), "aoi", YearPair(2019, 2020, Quality.RELIABLE, 2021)
    )
    changed = replace(s, deteccion=replace(s.deteccion, adaptive_k=4.0))
    assert store.fingerprint("x", changed, "aoi", pair) != base
    assert store.fingerprint("y", s, "aoi", pair) != base
    assert store.fingerprint("x", s, "otro", pair) != base
    assert store.fingerprint("x", s, "aoi", replace(pair, persistence_year=None)) != base


def test_precipitation_config_preserves_existing_fingerprints(monkeypatch):
    from deslizamientos.config import DEFAULT_CONFIG_PATH, PrecipitationConfig, load_settings

    monkeypatch.delenv("EE_PROJECT", raising=False)
    s_default = Settings()
    s_file = load_settings(DEFAULT_CONFIG_PATH)

    # Huellas fijadas antes de añadir [precipitacion] (plan_precipitacion.md §4.4).
    assert store.fingerprint("cobertura", s_default) == "dfd31238c236e009d7098fda"
    assert store.fingerprint("cobertura", s_file) == "2f34920cfaeadb228d715c28"

    modified = replace(
        s_file,
        precipitacion=PrecipitationConfig(
            producto_principal="imerg",
            producto_control="era5",
            percentil_episodio=90.0,
        ),
    )
    assert store.fingerprint("cobertura", modified) == "2f34920cfaeadb228d715c28"

    # Las funciones propias de lluvia sí cambian su huella al cambiar PrecipitationConfig.
    fp_rain_a = store.fingerprint("lluvia_climatologia", s_file.precipitacion, "aoi")
    fp_rain_b = store.fingerprint("lluvia_climatologia", modified.precipitacion, "aoi")
    assert fp_rain_a != fp_rain_b


def test_store_fingerprint_unchanged_when_mode_none(monkeypatch):
    from deslizamientos.config import DEFAULT_CONFIG_PATH, ZoningConfig, load_settings

    monkeypatch.delenv("EE_PROJECT", raising=False)
    s_default = Settings()
    s_file = load_settings(DEFAULT_CONFIG_PATH)

    assert store.fingerprint("cobertura", s_default) == "dfd31238c236e009d7098fda"
    assert store.fingerprint("cobertura", s_file) == "2f34920cfaeadb228d715c28"

    altered_zone_cfg = replace(
        s_file,
        zonificacion=ZoningConfig(modo="ninguna", transicion_m=0.0, sigma_min_pixeles=1000),
    )
    assert store.fingerprint("cobertura", altered_zone_cfg) == "2f34920cfaeadb228d715c28"


def test_fingerprint_changes_with_zone_file(tmp_path):
    from deslizamientos.config import ZoningConfig

    zfile = tmp_path / "zonas_v1.geojson"
    zfile.write_text('{"type": "FeatureCollection", "features": [{"id": 1}]}', encoding="utf-8")
    base_z = ZoningConfig(modo="zonas", archivo=str(zfile))
    s1 = replace(
        Settings(),
        deteccion=replace(Settings().deteccion, variant_mode="B2Z"),
        zonificacion=base_z,
    )
    fp1 = store.fingerprint("estadisticas_par", s1, "aoi", YearPair(2019, 2020, Quality.RELIABLE))

    zfile.write_text('{"type": "FeatureCollection", "features": [{"id": 2}]}', encoding="utf-8")
    fp2 = store.fingerprint("estadisticas_par", s1, "aoi", YearPair(2019, 2020, Quality.RELIABLE))
    assert fp1 != fp2


def test_disk_cached_computes_once(tmp_store):
    calls = []

    @store.disk_cached("prueba")
    def compute(a, b=1):
        calls.append((a, b))
        return {"a": a, "fecha": date(2020, 1, 1)}

    assert compute(1, b=2) == {"a": 1, "fecha": date(2020, 1, 1)}
    assert compute(1, b=2)["a"] == 1
    assert calls == [(1, 2)]
    compute(1, b=3)
    assert len(calls) == 2
    assert store.summary() == {"prueba": 2}
    assert list((tmp_store / "prueba").glob("*.json"))  # metadatos legibles


def test_corrupt_file_is_recomputed(tmp_store):
    calls = []

    @store.disk_cached("prueba")
    def compute(a):
        calls.append(a)
        return a * 2

    compute(5)
    store.path_for("prueba", (5,), []).write_bytes(b"basura")
    assert compute(5) == 10
    assert calls == [5, 5]


def test_disabled(monkeypatch):
    monkeypatch.setattr(store, "DISABLED", True)
    calls = []

    @store.disk_cached("prueba")
    def compute():
        calls.append(1)
        return 1

    compute()
    compute()
    assert len(calls) == 2
