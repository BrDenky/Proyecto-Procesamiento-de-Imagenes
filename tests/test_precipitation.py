"""Pruebas unitarias de precipitación (sin conexión a Earth Engine, §14.1)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from deslizamientos.config import PROJECT_ROOT, PrecipitationConfig
from deslizamientos.domain import precipitation as pr
from deslizamientos.domain import sngr
from deslizamientos.domain.events import KnownEvent

MINI_NPZ = PROJECT_ROOT / "tests" / "data" / "lluvia_mini.npz"


def _load_mini_grid() -> pr.RainGrid:
    data = np.load(MINI_NPZ)
    return pr.RainGrid(
        product="chirps",
        dates=data["dates"].astype("datetime64[D]"),
        lats=data["lats"],
        lons=data["lons"],
        values=data["values"],
        pixel_deg=float(data["pixel_deg"]),
        day_convention="Día sintético UTC−5",
        collection_id="TEST/CHIRPS",
        missing_days=("2019-06-15",),
    )


def _simple_grid(
    n_days: int = 120,
    ny: int = 3,
    nx: int = 4,
    fill: float = 0.0,
    start: str = "2020-01-01",
    product: str = "chirps",
) -> pr.RainGrid:
    d0 = date.fromisoformat(start)
    dates = np.array(
        [np.datetime64((d0 + timedelta(days=i)).isoformat(), "D") for i in range(n_days)]
    )
    lats = np.array([0.40 - 0.05 * i for i in range(ny)], dtype=np.float64)
    lons = np.array([-78.65 + 0.05 * j for j in range(nx)], dtype=np.float64)
    values = np.full((n_days, ny, nx), fill, dtype=np.float32)
    return pr.RainGrid(
        product=product,
        dates=dates,
        lats=lats,
        lons=lons,
        values=values,
        pixel_deg=0.05,
        day_convention="Día UTC−5",
        collection_id="TEST/GRID",
    )


def test_rain_grid_validates_shapes_and_order():
    d = np.array(["2020-01-01", "2020-01-02"], dtype="datetime64[D]")
    lats = np.array([0.40, 0.35])
    lons = np.array([-78.6, -78.55])
    vals = np.zeros((2, 2, 2), dtype=np.float32)

    with pytest.raises(ValueError, match="Forma incoherente"):
        pr.RainGrid("chirps", d, lats, lons, np.zeros((2, 3, 2)), 0.05, "d", "id")

    with pytest.raises(ValueError, match="latitudes"):
        pr.RainGrid("chirps", d, np.array([0.35, 0.40]), lons, vals, 0.05, "d", "id")

    with pytest.raises(ValueError, match="longitudes"):
        pr.RainGrid("chirps", d, lats, np.array([-78.55, -78.6]), vals, 0.05, "d", "id")

    gap_dates = np.array(["2020-01-01", "2020-01-03"], dtype="datetime64[D]")
    with pytest.raises(ValueError, match="continuas"):
        pr.RainGrid("chirps", gap_dates, lats, lons, vals, 0.05, "d", "id")


def test_pixel_index_inside_edge_outside():
    g = _load_mini_grid()
    assert g.pixel_index(0.40, -78.65) == (0, 0)
    assert g.pixel_index(0.30, -78.50) == (2, 3)
    # Borde exacto (centro + pixel_deg/2 = 0.40 + 0.025)
    assert g.pixel_index(0.425, -78.65) == (0, 0)
    # Fuera de grilla
    assert g.pixel_index(0.50, -78.65) is None
    assert g.pixel_index(0.40, -78.10) is None


def test_rolling_sum_matches_pandas():
    rng = np.random.default_rng(7)
    arr = rng.uniform(0.0, 25.0, size=150)
    for w in (3, 5, 10):
        got = pr.rolling_sum(arr, w)
        expected = pd.Series(arr).rolling(w).sum().to_numpy()
        assert np.allclose(got[w - 1 :], expected[w - 1 :], atol=1e-10)
        assert np.all(np.isnan(got[: w - 1]))


def test_rolling_sum_propagates_nan():
    arr = np.ones(12, dtype=np.float64)
    arr[5] = np.nan
    got = pr.rolling_sum(arr, 3)
    assert np.all(np.isnan(got[:2]))
    assert np.allclose(got[2:5], 3.0)
    assert np.all(np.isnan(got[5:8]))  # ventanas terminadas en 5, 6, 7 incluyen índice 5
    assert np.allclose(got[8:], 3.0)


def test_climatology_quantiles_monotonic():
    g = _load_mini_grid()
    clim = pr.climatology(g, (2018, 2020), (3, 5, 10))
    for wi, w in enumerate((3, 5, 10)):
        q = clim.quantiles[wi]
        assert np.all(np.diff(q, axis=0) >= -1e-6)
        acc = pr.rolling_sum(g.values, w)
        assert np.allclose(q[0], np.nanmin(acc, axis=0), atol=1e-4)
        assert np.allclose(q[100], np.nanmax(acc, axis=0), atol=1e-4)


def test_percentile_of_zero_with_ties():
    rng = np.random.default_rng(99)
    vals = np.zeros((200, 1, 1), dtype=np.float32)
    # 60% días secos en acumulados de 1 día -> 120 ceros, 80 > 0
    vals[120:, 0, 0] = rng.uniform(2.0, 30.0, size=80).astype(np.float32)
    dates = np.array(
        [np.datetime64((date(2020, 1, 1) + timedelta(days=i)).isoformat(), "D") for i in range(200)]
    )
    g = pr.RainGrid(
        "chirps",
        dates,
        np.array([0.35]),
        np.array([-78.6]),
        vals,
        0.05,
        "d",
        "TEST",
    )
    clim = pr.climatology(g, (2020, 2020), (1,))
    p_zero = pr.percentile_of(clim, 1, 0, 0, 0.0)
    assert 27.0 <= p_zero <= 33.0


def test_detect_episodes_finds_injected_episode():
    g = _load_mini_grid()
    clim = pr.climatology(g, (2018, 2020), (5,))
    eps = pr.detect_episodes(g, clim, window=5, percentile=95.0, min_pixels=2, merge_gap_days=3)
    target = [
        ep
        for ep in eps
        if ep.start <= date(2020, 3, 12) <= ep.end
        or abs((ep.peak_date - date(2020, 3, 12)).days) <= 4
    ]
    assert target, f"Episodio inyectado no encontrado; episodios={eps}"
    assert target[0].peak_mm >= 130.0
    assert target[0].n_pixels_max >= 4


def test_detect_episodes_merge_gap():
    g = _simple_grid(n_days=90, fill=1.0)
    vals = g.values.copy()
    # Pico 1 en días 20..22, pico 2 en días 25..27 -> exactamente 2 días inactivos (23, 24)
    vals[20:23, 0:2, 0:2] = 60.0
    vals[25:28, 0:2, 0:2] = 60.0
    g2 = pr.RainGrid(
        g.product, g.dates, g.lats, g.lons, vals, g.pixel_deg, g.day_convention, g.collection_id
    )
    clim = pr.climatology(g2, (2020, 2020), (3,))

    merged = pr.detect_episodes(g2, clim, window=3, percentile=90.0, min_pixels=2, merge_gap_days=3)
    split = pr.detect_episodes(g2, clim, window=3, percentile=90.0, min_pixels=2, merge_gap_days=1)
    assert len(merged) == 1
    assert len(split) == 2


def test_detect_episodes_min_pixels():
    g = _simple_grid(n_days=60, fill=0.0)
    vals = g.values.copy()
    vals[20:25, 0, 0] = 80.0  # solo 1 píxel
    g2 = pr.RainGrid(
        g.product, g.dates, g.lats, g.lons, vals, g.pixel_deg, g.day_convention, g.collection_id
    )
    clim = pr.climatology(g2, (2020, 2020), (5,))
    assert (
        pr.detect_episodes(g2, clim, window=5, percentile=90.0, min_pixels=2, merge_gap_days=3)
        == []
    )
    assert (
        len(pr.detect_episodes(g2, clim, window=5, percentile=90.0, min_pixels=1, merge_gap_days=3))
        == 1
    )


def test_rain_at_tolerance_picks_max():
    g = _simple_grid(n_days=40, fill=1.0)
    vals = g.values.copy()
    vals[21, 1, 1] = 50.0  # pico un día después de la fecha reporte (20)
    g2 = pr.RainGrid(
        g.product, g.dates, g.lats, g.lons, vals, g.pixel_deg, g.day_convention, g.collection_id
    )
    clim = pr.climatology(g2, (2020, 2020), (3, 5))

    when = _to_pydate(g2.dates[20])
    r0 = pr.rain_at(g2, clim, float(g2.lats[1]), float(g2.lons[1]), when, (3, 5), tolerance_days=0)
    r1 = pr.rain_at(g2, clim, float(g2.lats[1]), float(g2.lons[1]), when, (3, 5), tolerance_days=1)
    assert r0.used_date == when
    assert r1.used_date == _to_pydate(g2.dates[21])
    assert r1.acc_mm[3] > r0.acc_mm[3]


def test_rain_at_outside_grid_returns_nan():
    g = _load_mini_grid()
    clim = pr.climatology(g, (2018, 2020), (3, 5, 10))
    res = pr.rain_at(g, clim, 5.0, -70.0, date(2020, 3, 10), (3, 5, 10))
    assert res.pixel is None
    assert all(np.isnan(v) for v in res.acc_mm.values())
    assert all(np.isnan(v) for v in res.percentile.values())


def test_pair_rain_summary_period():
    g = _load_mini_grid()
    clim = pr.climatology(g, (2018, 2020), (5,))
    # Poner señal solo en 2020 para distinguir par 2019->2020 de 2018->2019
    lat, lon = float(g.lats[0]), float(g.lons[1])
    s1920 = pr.pair_rain_summary(g, clim, lat, lon, 2019, 2020, window=5)
    assert s1920["max_acc_mm"] >= 135.0
    assert s1920["days_over_p95"] >= 1
    assert s1920["anomaly_pct"] is not None

    # Fuera de grilla devuelve None sin lanzar error
    out = pr.pair_rain_summary(g, clim, 5.0, -70.0, 2019, 2020, window=5)
    assert out["max_acc_mm"] is None


def test_imerg_local_day_aggregation():
    base = datetime(2020, 3, 1, 5, 0, tzinfo=UTC)  # 2020-03-01 00:00 local (UTC-5)
    times = []
    vals = []
    # Día 1: exactamente 48 pasos de 2.0 mm/h -> 48 * 2.0 * 0.5 = 48.0 mm
    for k in range(48):
        times.append(base + timedelta(minutes=30 * k))
        vals.append(2.0)
    # Día 2: solo 47 pasos -> nan
    day2 = base + timedelta(days=1)
    for k in range(47):
        times.append(day2 + timedelta(minutes=30 * k))
        vals.append(4.0)

    agg = pr.aggregate_halfhourly(times, vals, utc_offset=-5)
    assert agg[date(2020, 3, 1)] == pytest.approx(48.0)
    assert np.isnan(agg[date(2020, 3, 2)])


def test_episode_to_event_valid():
    g = _load_mini_grid()
    clim = pr.climatology(g, (2018, 2020), (5,))
    eps = pr.detect_episodes(g, clim, 5, 95.0, 2, 3)
    ev = pr.episode_to_event(eps[0])
    assert isinstance(ev, KnownEvent)
    assert 5.0 <= (ev.radius_km or 0.0) <= 15.0
    assert ev.date == eps[0].end


def test_match_episodes_events():
    ep = pr.RainEpisode(
        id="EP-20200312-chirps",
        start=date(2020, 3, 10),
        end=date(2020, 3, 13),
        peak_date=date(2020, 3, 12),
        peak_mm=140.0,
        peak_percentile=99.0,
        n_pixels_max=4,
        area_km2=120.0,
        centroid_lat=0.35,
        centroid_lon=-78.60,
        bbox=(-78.65, 0.30, -78.55, 0.40),
        product="chirps",
        window=5,
        percentile=95.0,
    )
    near_ok = sngr.SngrRecord(
        "1", date(2020, 3, 14), "DESLIZAMIENTO", 0.35, -78.60, "", "", "", None, None, ""
    )
    too_late = sngr.SngrRecord(
        "2", date(2020, 3, 20), "DESLIZAMIENTO", 0.35, -78.60, "", "", "", None, None, ""
    )
    too_far = sngr.SngrRecord(
        "3", date(2020, 3, 12), "DESLIZAMIENTO", 0.80, -78.60, "", "", "", None, None, ""
    )

    rows = pr.match_episodes_events([ep], [near_ok, too_late, too_far], max_days=3, max_km=10.0)
    assert rows[0]["n_eventos_sngr"] == 1
    assert rows[0]["sngr_ids"] == "1"


def test_episodes_csv_roundtrip():
    g = _load_mini_grid()
    clim = pr.climatology(g, (2018, 2020), (5,))
    eps = pr.detect_episodes(g, clim, 5, 95.0, 2, 3)
    text = pr.episodes_to_csv(eps)
    loaded = pr.episodes_from_csv(text)
    assert loaded == eps


def test_provenance_fields():
    g = _load_mini_grid()
    clim = pr.climatology(g, (2018, 2020), (3, 5, 10))
    cfg = PrecipitationConfig(base_inicio=2018, base_fin=2020)
    meta = json.loads(json.dumps(pr.provenance(g, clim, cfg)))
    for key in (
        "producto",
        "coleccion",
        "periodo_base",
        "ventanas_dias",
        "percentil_episodio",
        "convencion_dia",
        "version_paquete",
    ):
        assert key in meta


def test_event_vs_control_auc_deterministic():
    g = _load_mini_grid()
    clim = pr.climatology(g, (2018, 2020), (5,))
    records = [
        sngr.SngrRecord(
            "101", date(2020, 3, 12), "DESLIZAMIENTO", 0.38, -78.58, "", "", "", None, None, ""
        ),
        sngr.SngrRecord(
            "102", date(2020, 3, 12), "DESLIZAMIENTO", 0.36, -78.55, "", "", "", None, None, ""
        ),
    ]
    a = pr.event_vs_control_auc(g, clim, records, window=5, n_controls=10, seed=42)
    b = pr.event_vs_control_auc(g, clim, records, window=5, n_controls=10, seed=42)
    assert a == b
    assert a["n_events"] == 2
    assert a["auc_global"] >= 0.9


def test_station_comparison_runs():
    g = _load_mini_grid()
    clim = pr.climatology(g, (2018, 2020), (5,))
    df = pd.DataFrame(
        [
            {
                "estacion": "Cotacachi",
                "fecha": str(d),
                "lat": 0.35,
                "lon": -78.60,
                "mm": float(v) * 1.1 if not np.isnan(v) else np.nan,
            }
            for d, v in zip(g.dates[:60], g.values[:60, 1, 1], strict=True)
        ]
    )
    cmp_df = pr.station_comparison(g, clim, df, window=5)
    assert len(cmp_df) == 1
    assert cmp_df.iloc[0]["corr_diaria"] == pytest.approx(1.0, abs=1e-2)


def _to_pydate(val: np.datetime64) -> date:
    return date.fromisoformat(str(np.datetime_as_string(val, unit="D")))


def test_cli_lluvia_eventos_episodios_y_muestra(monkeypatch, tmp_path):
    from deslizamientos import cli
    from deslizamientos.app import services
    from deslizamientos.domain.validation import samples_from_csv, samples_to_csv

    grid = _load_mini_grid()
    monkeypatch.setattr(services, "rain_grid", lambda *args, **kwargs: grid)

    out_dir = tmp_path / "lluvia"
    sngr_csv = PROJECT_ROOT / "data" / "sngr" / "sngr_cotacachi_2010_2023.csv"
    cfg_path = tmp_path / "test_config.toml"
    cfg_path.write_text(
        "[aoi]\n"
        f'shapefile = "{(PROJECT_ROOT / "data" / "aoi" / "Cotacachi.shp").as_posix()}"\n'
        "[sngr]\n"
        f'extract = "{sngr_csv.as_posix()}"\n'
        "[precipitacion]\n"
        'producto_principal = "chirps"\n'
        'producto_control = ""\n'
        "base_inicio = 2018\n"
        "base_fin = 2020\n",
        encoding="utf-8",
    )

    rc1 = cli.main(
        [
            "--config",
            str(cfg_path),
            "lluvia",
            "episodios",
            "--desde",
            "2018",
            "--carpeta",
            str(out_dir),
        ]
    )
    assert rc1 == 0
    ep_csv = out_dir / "episodios_chirps.csv"
    assert ep_csv.exists() and ep_csv.with_suffix(".json").exists()
    df_ep = pd.read_csv(ep_csv)
    assert {"episodio_id", "pico_fecha", "pico_mm", "n_eventos_sngr"} <= set(df_ep.columns)

    rc2 = cli.main(
        [
            "--config",
            str(cfg_path),
            "lluvia",
            "eventos",
            "--desde",
            "2018",
            "--hasta",
            "2020",
            "--carpeta",
            str(out_dir),
        ]
    )
    assert rc2 == 0
    ev_csv = out_dir / "lluvia_eventos_sngr.csv"
    assert ev_csv.exists() and ev_csv.with_suffix(".json").exists()
    df_ev = pd.read_csv(ev_csv)
    assert {"sngr_id", "chirps_3d_mm", "chirps_5d_mm", "chirps_10d_mm", "chirps_5d_pct"} <= set(
        df_ev.columns
    )

    orig_csv = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv"
    orig_samples = samples_from_csv(orig_csv.read_text(encoding="utf-8-sig"))
    sample_copy = tmp_path / "muestra_copy.csv"
    sample_copy.write_text(samples_to_csv(orig_samples), encoding="utf-8")

    rc3 = cli.main(
        [
            "--config",
            str(cfg_path),
            "lluvia",
            "muestra",
            "--muestra",
            str(sample_copy),
            "--desde",
            "2019",
            "--hasta",
            "2020",
        ]
    )
    assert rc3 == 0
    updated_samples = samples_from_csv(sample_copy.read_text(encoding="utf-8-sig"))
    assert len(updated_samples) == len(orig_samples)
    assert [s.id for s in updated_samples] == [s.id for s in orig_samples]
    assert [s.label for s in updated_samples] == [s.label for s in orig_samples]
    assert [s.split for s in updated_samples] == [s.split for s in orig_samples]
    assert all("rain5_max_pair" in s.attrs for s in updated_samples)
    assert any(s.attrs["rain5_max_pair"] is not None for s in updated_samples)
