from datetime import date

import pytest

from deslizamientos.config import EventsConfig
from deslizamientos.domain.events import (
    EventError,
    KnownEvent,
    bracketing_pair,
    event_windows,
    events_to_csv,
    parse_events_csv,
)

EVENT = KnownEvent("Prueba", date(2023, 3, 15), 0.30, -78.50, 2.0, "ejemplo")


def test_windows_leave_gap_around_event():
    w = event_windows(
        EVENT, EventsConfig(pre_days=180, post_days=90, gap_days=5), today=date(2026, 1, 1)
    )
    assert w.pre_end == date(2023, 3, 10)
    assert (w.pre_end - w.pre_start).days == 180
    assert w.post_start == date(2023, 3, 21)
    assert (w.post_end - w.post_start).days == 90


def test_post_window_is_clipped_to_today():
    w = event_windows(EVENT, EventsConfig(post_days=365), today=date(2023, 6, 1))
    assert w.post_end == date(2023, 6, 1)


def test_too_recent_event_raises():
    with pytest.raises(EventError):
        event_windows(EVENT, EventsConfig(), today=date(2023, 3, 16))


def test_bracketing_pair_prefers_years_around_event():
    assert bracketing_pair(date(2021, 6, 1), range(2018, 2026)) == (2020, 2022)
    assert bracketing_pair(date(2025, 6, 1), range(2018, 2026)) == (2024, 2025)
    assert bracketing_pair(date(2030, 1, 1), range(2018, 2026)) is None


def test_csv_roundtrip():
    text = events_to_csv([EVENT])
    assert parse_events_csv(text) == [EVENT]


def test_csv_accepts_bom_decimal_comma_and_blank_rows():
    text = '﻿Nombre,Fecha,Lat,Lon\n"Vía Intag",2022-11-02,"0,35","-78,62"\n,,,\n'
    (event,) = parse_events_csv(text)
    assert event.lat == pytest.approx(0.35) and event.radius_km is None


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("nombre,fecha,lat\nx,2022-01-01,0\n", "Faltan columnas"),
        ("nombre,fecha,lat,lon\nx,01/02/2022,0,0\n", "Línea 2: fecha"),
        ("nombre,fecha,lat,lon\nx,2022-01-01,abc,0\n", "lat"),
        ("nombre,fecha,lat,lon\nx,2015-01-01,0,0\n", "Sentinel-2"),
        ("nombre,fecha,lat,lon\nx,2022-01-01,95,0\n", "fuera de rango"),
    ],
)
def test_csv_errors_are_explicit(text, match):
    with pytest.raises(EventError, match=match):
        parse_events_csv(text)
