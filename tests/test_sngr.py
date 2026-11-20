from datetime import date

import pytest

from deslizamientos.domain import sngr
from deslizamientos.domain.validation import Stratum, ValidationSample

HEADER = (
    "ID,PROVINCIA,CANTON,PARROQUIAS,COMUNIDAD/BARRIO/SECTOR,LATITUD,LONGITUD,EVENTO,CAUSA,"
    "FECHA DEL EVENTO,VIVIENDAS AFECTADAS,METROS LINEALES DE VÍAS AFECTADAS,"
    "DESCRIPCIÓN GENERAL DEL EVENTO\n"
)


def _base() -> bytes:
    utf8 = HEADER + (
        "1,Imbabura,Cotacachi,Apuela,La Paz,0.3922,-78.5217,DESLIZAMIENTO,Lluvias,02/25/2020,0,20,ok\n"
        "2,Imbabura,Cotacachi,Imantag,X,0.35,-78.27,INCENDIO FORESTAL,Antrópico,09/09/2019,0,0,f\n"
        "3,Azuay,Cuenca,Molleturo,Y,-2.7,-79.4,DESLIZAMIENTO,Lluvias,03/18/2020,0,0,otro\n"
    )
    # Línea en Windows-1252, como en la base real.
    cp1252 = "4,Imbabura,Cotacachi,Peñaherrera,Vía,0.33,-78.54,Aluvión,Lluvias,04/19/2020,1,30,d\n"
    return utf8.encode("utf-8") + cp1252.encode("cp1252")


def test_extract_filters_canton_and_normalizes():
    text, counts = sngr.extract_from_base(_base(), "Cotacachi")
    assert counts == {"total": 4, "canton": 3, "sin_coordenadas": 0, "sin_fecha": 0}
    records = sngr.load_extract(text)
    assert {r.id for r in records} == {"1", "2", "4"}
    aluvion = next(r for r in records if r.id == "4")
    assert aluvion.type == "ALUVION"
    assert aluvion.parish == "Peñaherrera"
    assert aluvion.date == date(2020, 4, 19)
    assert aluvion.road_m == 30


def test_extract_rejects_other_files():
    with pytest.raises(sngr.SngrError):
        sngr.extract_from_base(b"a,b\n1,2\n")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Deslizamiento", "DESLIZAMIENTO"),
        ("ALUVI\ufffdN", "ALUVION"),
        ("Incendio Forestal", sngr.FOREST_FIRE),
        ("Inundación", "INUNDACION"),
    ],
)
def test_canonical_type(raw, expected):
    assert sngr.canonical_type(raw) == expected


def test_select_and_known_events():
    records = sngr.load_extract(sngr.extract_from_base(_base())[0])
    mm = sngr.select(records, sngr.MASS_MOVEMENT, 2020, 2020)
    assert [r.id for r in mm] == ["1", "4"]
    events = sngr.known_events(mm)
    assert events[0].source.endswith("ID 1")
    assert events[0].date == date(2020, 2, 25)


def test_haversine():
    # 0.001° de latitud ≈ 111 m
    assert sngr.haversine_m(0, 0, 0.001, 0) == pytest.approx(111.2, abs=0.5)


def _sample(i, lat, lon, stratum):
    return ValidationSample(id=f"p{i}", lat=lat, lon=lon, stratum=stratum)


def test_match_samples_one_to_one():
    records = sngr.load_extract(sngr.extract_from_base(_base())[0])
    samples = [
        _sample(1, 0.3923, -78.5217, Stratum.BOTH),  # ~11 m del deslizamiento 1
        _sample(2, 0.3520, -78.2700, Stratum.A_ONLY),  # ~220 m del incendio 2
        _sample(3, 0.10, -78.90, Stratum.NONE),  # lejos de todo
    ]
    rows = sngr.match_samples(samples, records, 2019, 2020, buffer_m=200, fire_buffer_m=500)
    assert [r["referencia_sngr"] for r in rows] == ["deslizamiento", "incendio", "sin_registro"]
    assert rows[0]["sngr_id"] == "1" and rows[0]["sngr_dist_m"] < 20
    assert rows[0]["pred_A"] == 1 and rows[0]["pred_B"] == 1
    assert set(rows[0]) == set(sngr.MATCH_COLUMNS)


def test_match_respects_period():
    records = sngr.load_extract(sngr.extract_from_base(_base())[0])
    rows = sngr.match_samples(
        [_sample(1, 0.3923, -78.5217, Stratum.BOTH)], records, 2021, 2022, 200, 500
    )
    assert rows[0]["sngr_id"] == "" and rows[0]["referencia_sngr"] == "sin_registro"


def test_event_recall():
    hits = [
        {"evaluable": True, "detectado_A": True, "detectado_B": False},
        {"evaluable": True, "detectado_A": True, "detectado_B": True},
        {"evaluable": False, "detectado_A": True, "detectado_B": True},  # sin datos: no cuenta
        {"evaluable": True, "detectado_A": False, "detectado_B": False},
    ]
    rec = sngr.event_recall(hits)
    assert (rec.n_events, rec.n_evaluable, rec.hits_a, rec.hits_b) == (4, 3, 2, 1)
    assert rec.recall_a == pytest.approx(2 / 3)
    assert sngr.event_recall([]).recall_a is None


def _rec(i, lat, lon):
    return sngr.SngrRecord(id=str(i), date=date(2020, 1, 1), type="DESLIZAMIENTO", lat=lat, lon=lon)


def test_ring_points_distance_and_exclusion():
    ev = _rec(1, 0.35, -78.5)
    other = _rec(2, 0.35 + 2000 / 111_320, -78.5)  # otro evento a 2 km al norte
    pts = sngr.ring_points([ev], [ev, other], n_per_event=30, seed=1)
    assert len(pts) == 30
    for _, lat, lon in pts:
        d = sngr.haversine_m(ev.lat, ev.lon, lat, lon)
        assert 990 <= d <= 3010
        assert sngr.haversine_m(other.lat, other.lon, lat, lon) >= 500
    assert pts == sngr.ring_points([ev], [ev, other], n_per_event=30, seed=1)  # reproducible


def test_fisher_greater():
    # Tabla 3/3 frente a 0/3: P = 1 / C(6,3) = 0.05
    assert sngr.fisher_greater(3, 3, 0, 3) == pytest.approx(0.05)
    # Misma tasa: p alto
    assert sngr.fisher_greater(1, 10, 10, 100) > 0.5
    assert sngr.fisher_greater(0, 0, 1, 10) == 1.0


def test_compare_with_baseline():
    events = [{"evaluable": True, "detectado_A": True, "detectado_B": False}] * 6 + [
        {"evaluable": True, "detectado_A": False, "detectado_B": False}
    ] * 4
    ctrl = (
        [{"evaluable": True, "detectado_A": True, "detectado_B": False}] * 10
        + [{"evaluable": True, "detectado_A": False, "detectado_B": False}] * 90
        + [{"evaluable": False, "detectado_A": True, "detectado_B": True}] * 5
    )
    rows = {(r.variant, r.control): r for r in sngr.compare_with_baseline(events, {"azar": ctrl})}
    a = rows[("A", "azar")]
    assert (a.hits_events, a.n_events, a.hits_control, a.n_control) == (6, 10, 10, 100)
    assert a.lift == pytest.approx(6.0)
    assert a.p_value < 0.01
    assert rows[("B", "azar")].lift is None  # 0 en controles
    assert a.as_dict()["tasa_azar_%"] == 10.0


def test_nearest_candidates_and_near_count():
    ev = _rec(1, 0.35, -78.5)
    far = _rec(2, 0.45, -78.5)
    cands = [
        {"lat": 0.3501, "lon": -78.5, "confianza": "solo variante A"},  # ~11 m
        {"lat": 0.3530, "lon": -78.5, "confianza": "alta"},  # ~334 m
        {"lat": None, "lon": None, "confianza": "alta"},
    ]
    near = sngr.nearest_candidates([ev, far], cands)
    assert near["1"][0] is cands[0] and near["1"][1] == pytest.approx(11.1, abs=0.5)
    near_b = sngr.nearest_candidates([ev], cands, variant_b_only=True)
    assert near_b["1"][0] is cands[1] and near_b["1"][1] == pytest.approx(334, abs=2)
    assert sngr.nearest_candidates([ev], [])["1"] == (None, None)
    assert sngr.candidates_near_events(cands, [ev, far], 200) == 1
    assert sngr.candidates_near_events(cands, [ev, far], 500) == 2
