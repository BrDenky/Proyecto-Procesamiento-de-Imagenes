"""Pruebas de interfaz Streamlit (AppTest), etiquetado rápido, candado y cobertura de precálculo."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from deslizamientos import store
from deslizamientos.config import PROJECT_ROOT, Settings, load_settings
from deslizamientos.domain import sngr
from deslizamientos.domain.quality import (
    Quality,
    YearCoverage,
    YearPair,
    classify_years,
    consecutive_pairs,
    usable_years,
)
from deslizamientos.domain.results import Confidence, PairStats
from deslizamientos.domain.validation import (
    LANDSLIDE,
    NOT_LANDSLIDE,
    UNCERTAIN,
    Stratum,
    ValidationSample,
    samples_from_csv,
    samples_to_csv,
)
from deslizamientos.gee.aoi import AoiSource, resolve_aoi
from deslizamientos.precompute import CONTROL_ARGS, POLYGON_ARGS, SNGR_LAST_YEAR


@pytest.fixture(autouse=True)
def _no_zone_labels(monkeypatch, tmp_path):
    """Aísla las pruebas del archivo real de etiquetas B2 vs B2Z (cambia el modo por defecto)."""
    from deslizamientos.app.views import zone_labeling

    for name in ("LABEL_PATH", "KEY_PATH", "META_PATH"):
        monkeypatch.setattr(zone_labeling, name, tmp_path / "zonas_ausente" / f"{name}.csv")


def _fake_services(monkeypatch):
    from deslizamientos.app import services

    square = {
        "type": "Polygon",
        "coordinates": [[[-78.9, 0.2], [-78.2, 0.2], [-78.2, 0.5], [-78.9, 0.5], [-78.9, 0.2]]],
    }
    aoi = AoiSource(geojson=square, description="Cotacachi fake")
    covs = [
        YearCoverage(2018, 4, 0.76, 0.30, 1.0),
        YearCoverage(2019, 65, 0.99, 0.95, 14.0),
        YearCoverage(2020, 58, 0.99, 0.97, 15.0),
        YearCoverage(2021, 55, 0.96, 0.70, 9.0),
    ]
    fake_feature = {
        "type": "Feature",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[-78.6, 0.31], [-78.599, 0.31], [-78.599, 0.311], [-78.6, 0.311], [-78.6, 0.31]]],
        },
        "properties": {
            "area_m2": 1200.0,
            "lat": 0.31,
            "lon": -78.6,
            "score_max": 2,
            "dNDVI": -0.28,
            "dBSI": 0.20,
            "slope": 26.0,
            "elevation": 1800.0,
            "burned": 0.0,
            "forest_loss": 0.0,
            "pair": "2019→2020",
        },
    }

    monkeypatch.setattr(services, "connect", lambda project: project)
    monkeypatch.setattr(services, "default_aoi", lambda cfg, project: aoi)
    monkeypatch.setattr(services, "register_aoi", lambda a: a.key)
    monkeypatch.setattr(services, "coverages", lambda settings, key: covs)
    monkeypatch.setattr(
        services,
        "pair_stats",
        lambda settings, key, pair: PairStats(
            pair.label,
            {Confidence.LOW: 0.1, Confidence.MEDIUM: 0.6, Confidence.HIGH: 0.7},
            200.0,
            pair.persistence_year is not None,
            variant_a_km2=3.1,
        ),
    )
    monkeypatch.setattr(
        services,
        "candidate_features",
        lambda settings, key, pair, scale, min_area, limit, variant="B": {
            "type": "FeatureCollection",
            "features": [dict(fake_feature, properties=dict(fake_feature["properties"]))],
        },
    )
    monkeypatch.setattr(
        services,
        "sngr_event_hits",
        lambda settings, key, pair, events, buf: [
            {
                "sngr_id": e.id,
                "fecha": e.date.isoformat(),
                "tipo": e.type,
                "parroquia": e.parish,
                "sector": e.sector,
                "lat": e.lat,
                "lon": e.lon,
                "metros_via": e.road_m,
                "evidencia_%": 95.0,
                "evaluable": True,
                "detectado_A": True,
                "detectado_B": True,
                "area_A_m2": 400,
                "area_B_m2": 400,
                "dNDVI_min": -0.31,
            }
            for e in events
        ],
    )
    monkeypatch.setattr(
        services,
        "sngr_controls",
        lambda settings, key, pair, events, nearby, n_azar, n_anillo, buf: {
            "azar_canton": [{"evaluable": True, "detectado_A": False, "detectado_B": False}] * 20,
            "anillo_1_3km": [{"evaluable": True, "detectado_A": False, "detectado_B": False}] * 20,
        },
    )

    import numpy as np

    from deslizamientos.domain import precipitation as pr

    npz = np.load(PROJECT_ROOT / "tests" / "data" / "lluvia_mini.npz")
    mini = pr.RainGrid(
        product="chirps",
        dates=npz["dates"].astype("datetime64[D]"),
        lats=npz["lats"],
        lons=npz["lons"],
        values=npz["values"],
        pixel_deg=float(npz["pixel_deg"]),
        day_convention="Día sintético UTC−5",
        collection_id="TEST/CHIRPS",
        missing_days=("2019-06-15",),
    )
    clim = pr.climatology(mini, (2018, 2020), (3, 5, 10))
    monkeypatch.setattr(services, "rain_grid", lambda cfg, key, product=None, start_year=None, end_year=None: mini)
    monkeypatch.setattr(services, "rain_climatology", lambda cfg, key, product=None: clim)
    monkeypatch.setattr(
        services,
        "rain_annual",
        lambda cfg, key, years, product=None: pr.annual_summary(
            mini, clim, pr.pixel_mask_for_aoi(mini, aoi.geojson), years, window=5
        ),
    )
    monkeypatch.setattr(
        services,
        "rain_episodes",
        lambda cfg, key, product=None, start_year=2017, end_year=None: pr.detect_episodes(
            mini, clim, 5, 95.0, 2, 3, pr.pixel_mask_for_aoi(mini, aoi.geojson)
        ),
    )
    monkeypatch.setattr(
        services,
        "rain_at_events",
        lambda cfg, key, records, tolerance_days=None, include_control=True: [],
    )
    monkeypatch.setattr(services, "rain_cache_ready", lambda cfg, key, years: False)


def test_app_normal_has_5_tabs_and_advanced_has_7_tabs(monkeypatch):
    _fake_services(monkeypatch)
    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=20)
    at.run()
    assert not at.exception
    assert [t.label for t in at.tabs] == [
        "Resumen",
        "Detección",
        "Validación",
        "Contraste SNGR",
        "Datos y método",
    ]
    # Candado del método visible en la barra lateral (v1 por defecto)
    assert any("🔒" in c.value for c in at.sidebar.caption)

    # Activar modo avanzado -> 7 pestañas
    adv_toggle = next(t for t in at.sidebar.toggle if t.label == "Herramientas avanzadas")
    adv_toggle.set_value(True)
    at.run()
    assert not at.exception
    assert [t.label for t in at.tabs] == [
        "Resumen",
        "Detección",
        "Validación",
        "Contraste SNGR",
        "Datos y método",
        "Eventos conocidos",
        "Radar Sentinel-1",
    ]


def test_generate_sample_requires_confirmation_when_labeled(monkeypatch, tmp_path):
    from deslizamientos.app.views import validation as val_view

    _fake_services(monkeypatch)
    val_dir = tmp_path / "validacion"
    val_dir.mkdir()
    shutil.copy(
        PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv",
        val_dir / "muestra_2019_2020.csv",
    )
    shutil.copy(
        PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json",
        val_dir / "muestra_2019_2020.json",
    )
    monkeypatch.setattr(val_view, "VALIDATION_DIR", val_dir)
    monkeypatch.setattr(
        "deslizamientos.app.services.stratum_areas",
        lambda settings, key, pair: {Stratum.BOTH: 5.5, Stratum.A_ONLY: 3.0, Stratum.NONE: 1655.0},
    )

    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=20)
    at.run()
    next(t for t in at.sidebar.toggle if t.label == "Herramientas avanzadas").set_value(True)
    at.run()
    step_radio = next(r for r in at.radio if r.key == "validation_step")
    step_radio.set_value("Generar muestra")
    at.run()
    assert not at.exception

    gen_btn = next(b for b in at.button if b.key == "val_generate_sample_btn")
    assert gen_btn.disabled is True

    confirm_chk = next(c for c in at.checkbox if c.key == "val_confirm_replace")
    confirm_chk.check()
    at.run()
    gen_btn = next(b for b in at.button if b.key == "val_generate_sample_btn")
    assert gen_btn.disabled is False


def test_method_lock_shows_warning_when_variant_b2_active(monkeypatch):
    from deslizamientos.app import sidebar

    _fake_services(monkeypatch)
    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=20)
    at.session_state[sidebar._APPLIED_KEY] = Settings.from_dict({"deteccion": {"variant_mode": "B2"}})
    at.run()
    assert not at.exception
    assert any("⚠️" in c.value for c in at.sidebar.caption)


def test_fast_labeling_callbacks_dni_cause_undo(monkeypatch, tmp_path):
    import streamlit as st

    from deslizamientos.app.views import validation as val_view

    val_dir = tmp_path / "validacion"
    val_dir.mkdir()
    pair = YearPair(2019, 2020, Quality.RELIABLE, 2021)
    samples = [
        ValidationSample("2019_2020-0001", 0.31, -78.6, Stratum.BOTH),
        ValidationSample("2019_2020-0002", 0.32, -78.6, Stratum.NONE),
    ]
    csv_path = val_dir / "muestra_2019_2020.csv"
    csv_path.write_text(samples_to_csv(samples), encoding="utf-8")
    monkeypatch.setattr(val_view, "VALIDATION_DIR", val_dir)

    state: dict = {"label_cause": "quema", "label_interpreter": "interprete_test", "label_notes_2019_2020-0001": "nota"}
    monkeypatch.setattr(st, "session_state", state)

    ids = ["2019_2020-0001", "2019_2020-0002"]
    val_view._on_label(pair, ids, 0, True, "2019_2020-0001", "wb", NOT_LANDSLIDE)
    loaded = samples_from_csv(csv_path.read_text(encoding="utf-8"))
    assert loaded[0].label == NOT_LANDSLIDE
    assert loaded[0].cause == "quema"
    assert loaded[0].interpreter == "interprete_test"
    assert state["label_current"] == "2019_2020-0002"

    # Etiquetar segundo como deslizamiento con causa por defecto -> cambia a "deslizamiento"
    state["label_cause"] = val_view.DEFAULT_CAUSE
    val_view._on_label(pair, ids, 1, True, "2019_2020-0002", "wb2", LANDSLIDE)
    loaded = samples_from_csv(csv_path.read_text(encoding="utf-8"))
    assert loaded[1].label == LANDSLIDE and loaded[1].cause == "deslizamiento"

    # Etiquetar como incierto y luego deshacer
    val_view._on_label(pair, ids, 0, True, "2019_2020-0001", "wb", UNCERTAIN)
    val_view._on_undo(pair)
    loaded = samples_from_csv(csv_path.read_text(encoding="utf-8"))
    assert loaded[0].label is None


def test_precompute_covers_normal_mode_without_new_files():
    from deslizamientos.app import services

    pre_dir = Path(store.STORE_DIR)
    if not pre_dir.exists() or not (pre_dir / "cobertura").exists():
        pytest.skip("Sin carpeta de precálculo local para probar cobertura.")

    before_files = sorted(str(p) for p in pre_dir.rglob("*") if p.is_file())
    t0 = time.perf_counter()

    settings = load_settings()
    aoi = resolve_aoi(settings.aoi)
    services.register_aoi(aoi)
    covs = services.coverages(settings, aoi.key)
    qualities = classify_years(covs, settings.calidad)
    default_years = usable_years(qualities, include_caution=True)
    series = consecutive_pairs(qualities, overrides={y: y in default_years for y in qualities})
    for pair in series:
        services.pair_stats(settings, aoi.key, pair)
    if series:
        services.candidate_features(settings, aoi.key, series[0], *POLYGON_ARGS, "B")
        records = sngr.load_extract_file(settings.sngr.extract_path())
        if series[0].year_from <= SNGR_LAST_YEAR:
            events = tuple(sngr.select(records, sngr.MASS_MOVEMENT, series[0].year_from, series[0].year_to))
            nearby = tuple(sngr.select(records, sngr.MASS_MOVEMENT, series[0].year_from - 1, series[0].year_to + 1))
            services.sngr_event_hits(settings, aoi.key, series[0], events, settings.sngr.buffer_m)
            services.sngr_controls(settings, aoi.key, series[0], events, nearby, *CONTROL_ARGS, settings.sngr.buffer_m)

    elapsed = time.perf_counter() - t0
    after_files = sorted(str(p) for p in pre_dir.rglob("*") if p.is_file())
    assert after_files == before_files
    assert elapsed <= 30.0


def test_sample_selector_opens_confirmation_sample(monkeypatch, tmp_path):
    from deslizamientos.app.views import validation as val_view

    _fake_services(monkeypatch)
    val_dir = tmp_path / "validacion"
    val_dir.mkdir()
    for stem in ("muestra_2019_2020", "muestra_confirmacion_v2_2019_2020"):
        for ext in (".csv", ".json"):
            src = PROJECT_ROOT / "data" / "validacion" / f"{stem}{ext}"
            if not src.exists():
                pytest.skip("Muestra de confirmación v2 aún no sorteada.")
            shutil.copy(src, val_dir / f"{stem}{ext}")
    monkeypatch.setattr(val_view, "VALIDATION_DIR", val_dir)

    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=60)
    at.run()
    assert not at.exception
    selector = next(s for s in at.selectbox if s.key == val_view.SAMPLE_KEY)
    assert selector.value == "muestra"
    assert len(selector.options) == 2
    selector.set_value("muestra_confirmacion_v2")
    at.run()
    assert not at.exception
    # Muestra B2 con el método B2 vigente: candado en verde, aunque la app muestre B.
    assert any("Método congelado" in s.value for s in at.success)
    assert any(" de 180 puntos etiquetados" in p.proto.text for p in at.get("progress"))


def test_data_method_shows_precipitation_and_handles_failure(monkeypatch):
    _fake_services(monkeypatch)
    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=20)
    at.run()
    assert not at.exception
    assert len(at.tabs) == 5
    data_tab = next(t for t in at.tabs if t.label == "Datos y método")
    assert any("Precipitación (contexto)" in h.value for h in data_tab.subheader)
    assert len(data_tab.get("plotly_chart")) >= 3  # cobertura + anual + mensual

    # Si rain_grid falla, la pestaña muestra aviso y no interrumpe la app.
    from deslizamientos.app import services

    def _boom(*args, **kwargs):
        raise RuntimeError("Sin red GEE")

    monkeypatch.setattr(services, "rain_grid", _boom)
    at2 = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=20)
    at2.run()
    assert not at2.exception
    data_tab2 = next(t for t in at2.tabs if t.label == "Datos y método")
    assert any("Lluvia no disponible" in info.value for info in data_tab2.info)


def test_data_method_shows_missing_zoning_info_and_loaded_map(monkeypatch, tmp_path):
    import pandas as pd

    from deslizamientos.app import services

    _fake_services(monkeypatch)
    # 1. Sin archivo de zonas congeladas: st.info visible, 5 pestañas y sin B2Z en detección normal
    monkeypatch.setattr(services, "zone_geojson", lambda cfg: None)
    monkeypatch.setattr(services, "zone_summary", lambda cfg: [])
    monkeypatch.setattr(services, "zone_ranking_rows", lambda folder=None: None)
    monkeypatch.setattr(services, "coherence_rows", lambda folder=None: None)

    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=25)
    at.run()
    assert not at.exception
    assert len(at.tabs) == 5
    data_tab = next(t for t in at.tabs if t.label == "Datos y método")
    assert any("zonificación congelada" in info.value.lower() for info in data_tab.info)
    det_tab = next(t for t in at.tabs if t.label == "Detección")
    det_radio = next(r for r in det_tab.radio if r.key == "det_variant")
    assert not any("B2Z" in opt for opt in det_radio.options)

    # 2. Con archivo de zonas congeladas real en tmp_path + servicios mockeados
    z_gj = tmp_path / "zonas_v1.geojson"
    fake_z_gj = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[-78.9, 0.2], [-78.55, 0.2], [-78.55, 0.5], [-78.9, 0.5], [-78.9, 0.2]]],
                },
                "properties": {"zona": 1, "nombre": "Intag húmedo", "area_km2": 900.0},
            },
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[-78.55, 0.2], [-78.2, 0.2], [-78.2, 0.5], [-78.55, 0.5], [-78.55, 0.2]]],
                },
                "properties": {"zona": 2, "nombre": "Valle y páramo", "area_km2": 850.0},
            },
        ],
    }
    import json

    z_gj.write_text(json.dumps(fake_z_gj), encoding="utf-8")
    monkeypatch.setattr(
        services,
        "zone_geojson",
        lambda cfg: fake_z_gj,
    )
    monkeypatch.setattr(
        services,
        "zone_summary",
        lambda cfg: [f["properties"] for f in fake_z_gj["features"]],
    )
    monkeypatch.setattr(
        services,
        "zone_ranking_rows",
        lambda folder=None: pd.DataFrame([{"run_id": "M3_1", "method": "M3", "rank": 1}]),
    )
    monkeypatch.setattr(
        services,
        "coherence_rows",
        lambda folder=None: pd.DataFrame(
            [
                {"par": "2023→2024", "variante": "B2", "iqr_k_ef": 1.8, "decision": "coherente"},
                {"par": "2023→2024", "variante": "B2Z", "iqr_k_ef": 0.9, "decision": "coherente"},
            ]
        ),
    )

    from deslizamientos.config import ZoningConfig

    monkeypatch.setattr(ZoningConfig, "path", lambda self: z_gj)

    at2 = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=25)
    at2.run()
    assert not at2.exception
    assert len(at2.tabs) == 5
    data_tab2 = next(t for t in at2.tabs if t.label == "Datos y método")
    assert any("Zonificación del cantón" in h.value for h in data_tab2.subheader)
    assert any("Precisión no verificada" in w.value for w in data_tab2.warning)
    # Normal mode keeps B/A without B2Z
    det_radio2 = next(r for r in next(t for t in at2.tabs if t.label == "Detección").radio if r.key == "det_variant")
    assert not any("B2Z" in opt for opt in det_radio2.options)

    # Activar modo avanzado: B2Z aparece en selector
    adv_toggle = next(t for t in at2.sidebar.toggle if t.key == "modo_avanzado")
    adv_toggle.set_value(True)
    at2.run()
    assert not at2.exception
    det_radio3 = next(r for r in next(t for t in at2.tabs if t.label == "Detección").radio if r.key == "det_variant")
    assert any("B2Z" in opt for opt in det_radio3.options)
