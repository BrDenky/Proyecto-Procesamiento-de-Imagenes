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
