"""Pruebas de la validación B2 vs B2Z por discrepancias (domain/zone_labels.py)."""

from __future__ import annotations

import pytest

from deslizamientos.domain import zone_labels as zl

STEP = 10 / 111_320  # ~10 m en grados cerca del ecuador
P1, P2 = "2019→2020", "2020→2021"


def _px(lat: float, lon: float, c: int, zona: int = 1) -> dict:
    return {
        "lat": lat,
        "lon": lon,
        "c": c,
        "zona": zona,
        "slope": 20.0,
        "elevation": 1500.0,
        "landcover": 10,
    }


def _census() -> dict[str, list[dict]]:
    # P1: 30 px solo_B2Z (zona 2) en fila contigua, 10 px solo_B2 (zona 1), 5 controles
    p1 = [_px(0.30, -78.50 + i * STEP, 2, zona=2) for i in range(30)]
    p1 += [_px(0.35, -78.40 + i * STEP, 1) for i in range(10)]
    p1 += [_px(0.25, -78.20 + i * 0.01, 3) for i in range(5)]
    # P2: 20 px solo_B2 (zona 1)
    p2 = [_px(0.40, -78.30 + i * STEP, 1) for i in range(20)]
    return {P1: p1, P2: p2}


def test_stratum_areas_from_census():
    a = zl.stratum_areas(_census())
    assert a[P1][zl.SOLO_B2Z] == {2: 3000.0}
    assert a[P1][zl.SOLO_B2] == {1: 1000.0}
    assert a[P2][zl.SOLO_B2] == {1: 2000.0}
    assert zl.total_area(a, zl.SOLO_B2) == 3000.0
    assert zl.total_area(a, zl.SOLO_B2Z, zone=1) == 0.0


def test_sample_points_spacing_counts_and_blind_ids():
    pts = zl.sample_points(
        _census(), {zl.SOLO_B2Z: 50, zl.SOLO_B2: 50, zl.AMBAS: 3}, min_distance_m=30
    )
    by = {s: [o for o in pts if o.stratum == s] for s in (zl.SOLO_B2Z, zl.SOLO_B2, zl.AMBAS)}
    # 30 px contiguos a 10 m con separación mínima de 30 m → como mucho 10 puntos
    assert 1 <= len(by[zl.SOLO_B2Z]) <= 10
    assert len(by[zl.AMBAS]) == 3
    ids = [o.id for o in pts]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert all(i.startswith("zb-") for i in ids)
    # determinista
    again = zl.sample_points(
        _census(), {zl.SOLO_B2Z: 50, zl.SOLO_B2: 50, zl.AMBAS: 3}, min_distance_m=30
    )
    assert again == pts


def test_label_csv_is_blind_and_roundtrips():
    pts = zl.sample_points(_census(), {zl.SOLO_B2Z: 3, zl.SOLO_B2: 3, zl.AMBAS: 2})
    pts = [pts[0].labeled("d", "deslizamiento", "yo", "nota"), *pts[1:]]
    label_csv, key_csv = zl.to_label_csv(pts), zl.to_key_csv(pts)
    header = label_csv.splitlines()[0]
    for forbidden in ("estrato", "zona", "area", "pred"):
        assert forbidden not in header
    assert zl.from_csv(label_csv, key_csv) == pts


def _obj(
    stratum: str, label: str | None, zone: int = 1, pair: str = P1, i: int = 0
) -> zl.LabelObject:
    return zl.LabelObject(
        id=f"{stratum}-{label}-{zone}-{pair}-{i}",
        pair=pair,
        lat=0.3,
        lon=-78.5,
        stratum=stratum,
        zone=zone,
        label=label,
    )


AREAS = {P1: {zl.SOLO_B2Z: {1: 1000.0}, zl.SOLO_B2: {1: 4000.0}}}


def test_compare_area_weighted_estimator():
    # Lo que B2Z añade: 50 % deslizamiento; lo que quita: 0 % (todo falsas alarmas)
    objs = [_obj(zl.SOLO_B2Z, zl.LANDSLIDE, i=i) for i in range(5)]
    objs += [_obj(zl.SOLO_B2Z, zl.NOT_LANDSLIDE, i=i) for i in range(5)]
    objs += [_obj(zl.SOLO_B2, zl.NOT_LANDSLIDE, i=i) for i in range(10)]
    c = zl.compare(objs, AREAS, n_boot=300)
    assert c.p_added == pytest.approx(0.5) and c.p_removed == pytest.approx(0.0)
    assert c.delta_tp_m2 == pytest.approx(500.0)
    assert c.delta_fp_m2 == pytest.approx(500.0 - 4000.0)
    assert c.verdict == "B2Z_mejor"
    assert c.delta_fp_ci[1] < 0


def test_compare_verdicts_and_uncertain_and_controls():
    worse = [_obj(zl.SOLO_B2, zl.LANDSLIDE, i=i) for i in range(6)]
    worse += [_obj(zl.SOLO_B2Z, zl.NOT_LANDSLIDE, i=i) for i in range(6)]
    assert zl.compare(worse, AREAS, n_boot=0).verdict == "B2_mejor"
    trade = [_obj(zl.SOLO_B2, zl.LANDSLIDE, i=i) for i in range(3)]
    trade += [_obj(zl.SOLO_B2, zl.NOT_LANDSLIDE, i=i) for i in range(9)]
    assert zl.compare(trade, AREAS, n_boot=0).verdict == "compromiso"
    assert zl.compare(worse[:3], AREAS, n_boot=0).verdict == "insuficiente"
    mixed = worse + [_obj(zl.SOLO_B2Z, zl.UNCERTAIN, i=i) for i in range(2)]
    mixed += [_obj(zl.AMBAS, zl.LANDSLIDE, i=1), _obj(zl.AMBAS, zl.NOT_LANDSLIDE, i=2)]
    c = zl.compare(mixed, AREAS, n_boot=0)
    assert c.n_uncertain == 2 and c.n_controls == 2 and c.shared_precision == pytest.approx(0.5)


def test_by_group_pair_and_zone():
    areas = {
        P1: {zl.SOLO_B2Z: {2: 1000.0}, zl.SOLO_B2: {1: 1000.0}},
        P2: {zl.SOLO_B2Z: {}, zl.SOLO_B2: {1: 3000.0}},
    }
    objs = [
        _obj(zl.SOLO_B2, zl.NOT_LANDSLIDE, zone=1, pair=P1),
        _obj(zl.SOLO_B2, zl.NOT_LANDSLIDE, zone=1, pair=P2),
    ]
    objs += [_obj(zl.SOLO_B2Z, zl.LANDSLIDE, zone=2, pair=P1)]
    gp = zl.by_group(objs, areas, "pair")
    assert gp[P2].delta_fp_m2 == pytest.approx(-3000.0)
    gz = zl.by_group(objs, areas, "zone")
    assert gz[1].delta_fp_m2 == pytest.approx(-4000.0)
    assert gz[2].delta_tp_m2 == pytest.approx(1000.0)
