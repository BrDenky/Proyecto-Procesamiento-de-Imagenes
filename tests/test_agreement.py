import pytest

from deslizamientos.domain import agreement as ag
from deslizamientos.domain.validation import Stratum, ValidationError, ValidationSample


def _samples():
    out = []
    for i in range(100):
        stratum = (Stratum.BOTH, Stratum.A_ONLY, Stratum.NONE)[i % 3 if i < 90 else 2]
        out.append(ValidationSample(id=f"p{i:03d}", lat=0.3 + i / 1000, lon=-78.5, stratum=stratum))
    return out


def test_double_review_is_stratified_and_reproducible():
    samples = _samples()
    ids = ag.double_review_ids(samples, 0.2, seed=1)
    by_id = {s.id: s for s in samples}
    counts = {h: sum(1 for i in ids if by_id[i].stratum == h) for h in Stratum}
    assert counts == {Stratum.BOTH: 6, Stratum.A_ONLY: 6, Stratum.NONE: 8}
    assert ids == ag.double_review_ids(samples, 0.2, seed=1)
    assert ids != ag.double_review_ids(samples, 0.2, seed=2)
    with pytest.raises(ValidationError):
        ag.double_review_ids(samples, 0)


def test_blind_exports_hide_model_information():
    samples = _samples()
    ids = ag.double_review_ids(samples)
    text = ag.blind_csv(samples, ids)
    header, *rows = text.strip().splitlines()
    assert header.split(",") == list(ag.BLIND_COLUMNS)
    assert len(rows) == len(ids)
    assert "estrato" not in text and "pred" not in text
    assert [r.split(",")[0] for r in rows] != sorted(ids)  # orden barajado
    kml = ag.blind_kml(samples, ids, "Revisión 2")
    assert kml.count("<Placemark>") == len(ids) and "Estrato" not in kml


def test_parse_second_labels():
    text = (
        "id,lat,lon,etiqueta,causa,interprete,notas\na,0,0,sí,vía,Ana,\nb,0,0,,,,\nc,0,0,no,,Ana,\n"
    )
    parsed = ag.parse_second_labels(text)
    assert set(parsed) == {"a", "c"}
    assert parsed["a"]["etiqueta"] == "deslizamiento"
    with pytest.raises(ValidationError, match="Línea 2"):
        ag.parse_second_labels("id,etiqueta\na,quizás\n")
    with pytest.raises(ValidationError):
        ag.parse_second_labels("x,y\n1,2\n")


def test_cohen_kappa_known_values():
    d, n = "deslizamiento", "no_deslizamiento"
    perfect = ag.cohen_kappa([(d, d), (n, n), (d, d), (n, n)], (d, n))
    assert perfect.kappa == pytest.approx(1.0) and perfect.strength == "casi perfecto"
    # Ejemplo clásico: 20 sí-sí, 5 sí-no, 10 no-sí, 15 no-no → kappa = 0,40
    pairs = [(d, d)] * 20 + [(d, n)] * 5 + [(n, d)] * 10 + [(n, n)] * 15
    res = ag.cohen_kappa(pairs, (d, n))
    assert res.n == 50 and res.observed == pytest.approx(0.7)
    assert res.kappa == pytest.approx(0.4) and res.strength == "débil"
    assert ag.cohen_kappa([], (d, n)).kappa is None


def test_agreement_report_binary_excludes_uncertain():
    samples = [
        ValidationSample(id="a", lat=0, lon=0, stratum=Stratum.BOTH, label="deslizamiento"),
        ValidationSample(id="b", lat=0, lon=0, stratum=Stratum.NONE, label="no_deslizamiento"),
        ValidationSample(id="c", lat=0, lon=0, stratum=Stratum.NONE, label="incierto"),
        ValidationSample(id="d", lat=0, lon=0, stratum=Stratum.NONE),  # sin etiqueta
    ]
    second = {
        k: {"etiqueta": v}
        for k, v in {
            "a": "deslizamiento",
            "b": "no_deslizamiento",
            "c": "no_deslizamiento",
            "d": "deslizamiento",
        }.items()
    }
    rep = ag.agreement_report(samples, second)
    assert rep["tres_clases"].n == 3
    assert rep["binario"].n == 2 and rep["binario"].kappa == pytest.approx(1.0)
