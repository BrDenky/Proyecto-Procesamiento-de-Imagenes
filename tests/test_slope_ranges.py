import math

import pytest

from deslizamientos.domain.slope_ranges import (
    ABOVE,
    BELOW,
    NO_DATA,
    RANGE_ORDER,
    PointOutcome,
    range_table,
    slope_range,
    totals,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (14.999, BELOW),
        (15.0, "15–20°"),
        (19.999, "15–20°"),
        (20.0, "20–25°"),
        (25.0, "25–30°"),
        (30.0, "30–35°"),
        (35.0, "35–40°"),
        (40.0, "40–45°"),
        (45.0, "40–45°"),
        (45.0001, ABOVE),
        (0.0, BELOW),
        (None, NO_DATA),
        ("", NO_DATA),
        (math.nan, NO_DATA),
    ],
)
def test_slope_range_limits(value, expected):
    assert slope_range(value) == expected


def test_each_value_falls_in_exactly_one_range():
    values = [i / 100 for i in range(0, 6001)]
    assigned = [slope_range(v) for v in values]
    assert set(assigned) <= set(RANGE_ORDER)
    assert len(assigned) == len(values)


def test_range_table_counts_and_undefined_metrics():
    points = [
        PointOutcome("15–20°", "deslizamiento", True),  # VP
        PointOutcome("15–20°", "no_deslizamiento", True),  # FP
        PointOutcome("15–20°", "incierto", True),  # fuera de la matriz
        PointOutcome("40–45°", "deslizamiento", False),  # FN
        PointOutcome("40–45°", "no_deslizamiento", False),  # VN
        PointOutcome(">45°", None, False),  # sin etiqueta
        PointOutcome(">45°", "no_deslizamiento", None),  # sin predicción
    ]
    table = {row["rango"]: row for row in range_table(points)}
    assert [row for row in table] == list(RANGE_ORDER)

    r = table["15–20°"]
    assert (r["n_puntos"], r["n_inciertos"], r["n_evaluados"]) == (3, 1, 2)
    assert (r["vp"], r["fp"], r["fn"], r["vn"]) == (1, 1, 0, 0)
    assert r["precision"] == 0.5 and r["sensibilidad"] == 1.0

    r = table["40–45°"]
    assert (r["vp"], r["fp"], r["fn"], r["vn"]) == (0, 0, 1, 1)
    assert r["precision"] is None and r["sensibilidad"] == 0.0 and r["f1"] is None

    r = table[">45°"]
    assert (r["n_sin_etiqueta"], r["n_sin_prediccion"], r["n_evaluados"]) == (1, 1, 0)
    assert r["precision"] is None and r["sensibilidad"] is None

    s = totals(table.values())
    assert s["n_puntos"] == len(points)
    assert (s["vp"], s["fp"], s["fn"], s["vn"]) == (1, 1, 1, 1)


def test_range_table_rejects_unknown_range():
    with pytest.raises(ValueError):
        range_table([PointOutcome("10–15°", "deslizamiento", True)])


def test_area_weighted_table_weights_and_non_estimable_crosses():
    from deslizamientos.domain.slope_ranges import StratifiedPoint, area_weighted_table

    points = [
        # Estrato 0, 15–20°: dos puntos evaluados reparten 10 km² (5 km² cada uno).
        StratifiedPoint(0, "15–20°", "deslizamiento", False),  # FN
        StratifiedPoint(0, "15–20°", "no_deslizamiento", False),  # VN
        StratifiedPoint(0, "15–20°", "incierto", True),  # no cuenta para el peso
        # Estrato 2, 15–20°: un punto representa 1 km².
        StratifiedPoint(2, "15–20°", "deslizamiento", True),  # VP
    ]
    areas = {(0, "15–20°"): 10.0, (2, "15–20°"): 1.0, (1, "15–20°"): 0.5, (0, "20–25°"): 4.0}
    by_range, crosses = area_weighted_table(points, areas)
    row = {r["rango"]: r for r in by_range}["15–20°"]
    assert row["area_km2"] == 11.5
    assert row["area_estimable_km2"] == 11.0
    assert row["estratos_no_estimables"] == "1"
    assert not row["completo"]
    assert (row["vp_km2"], row["fn_km2"], row["vn_km2"], row["fp_km2"]) == (1.0, 5.0, 5.0, 0.0)
    assert row["precision"] == 1.0
    assert row["sensibilidad"] == pytest.approx(1 / 6)

    empty = {r["rango"]: r for r in by_range}["20–25°"]
    assert empty["estratos_no_estimables"] == "0" and empty["precision"] is None

    cross = {(c["estrato"], c["rango"]): c for c in crosses}
    assert cross[(0, "15–20°")]["peso_km2_por_punto"] == 5.0
    assert cross[(1, "15–20°")]["estimable"] is False
