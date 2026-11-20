import pytest

from deslizamientos.domain.geometry import bounds, center, geometry_of, looks_geographic
from deslizamientos.domain.results import (
    Confidence,
    PairStats,
    features_to_rows,
    parse_grouped_areas,
)
from deslizamientos.gee.export import safe_task_name

SQUARE = {
    "type": "Polygon",
    "coordinates": [[[-78.8, 0.2], [-78.4, 0.2], [-78.4, 0.5], [-78.8, 0.5], [-78.8, 0.2]]],
}


def test_grouped_areas_to_km2():
    areas = parse_grouped_areas(
        [{"score": 1, "sum": 2_000_000}, {"score": 3.0, "sum": 500_000}, {"score": 0, "sum": 9e9}]
    )
    assert areas == {Confidence.LOW: 2.0, Confidence.MEDIUM: 0.0, Confidence.HIGH: 0.5}
    assert parse_grouped_areas(None) == dict.fromkeys(Confidence, 0.0)


def test_pair_stats_row():
    stats = PairStats("2020→2021", {Confidence.LOW: 1.0, Confidence.HIGH: 0.25}, 12.3456, True)
    row = stats.as_row()
    assert stats.total_km2 == 1.25
    assert row["Confianza media (km²)"] == 0
    assert row["Persistencia verificada"] == "sí"


def test_features_to_rows():
    feats = [
        {
            "properties": {
                "area_m2": 25_000,
                "score_max": 3.0,
                "slope": 31.27,
                "lat": 0.1,
                "lon": -78.0,
            }
        }
    ]
    (row,) = features_to_rows(feats)
    assert (
        row["area_ha"] == 2.5 and row["confianza"] == "alta" and row["pendiente_media_deg"] == 31.3
    )
    assert row["dNDVI_medio"] is None


def test_geometry_helpers():
    assert bounds(SQUARE) == (-78.8, 0.2, -78.4, 0.5)
    assert center({"type": "Feature", "geometry": SQUARE, "properties": {}}) == pytest.approx(
        (0.35, -78.6)
    )
    assert looks_geographic(SQUARE)
    utm = {
        "type": "Polygon",
        "coordinates": [[[790000, 30000], [800000, 30000], [800000, 40000], [790000, 30000]]],
    }
    assert not looks_geographic(utm)


def test_feature_collection_union():
    fc = {"type": "FeatureCollection", "features": [{"geometry": SQUARE}, {"geometry": SQUARE}]}
    assert geometry_of(fc)["type"] == "GeometryCollection"
    with pytest.raises(ValueError):
        geometry_of({"type": "FeatureCollection", "features": []})


def test_safe_task_name():
    assert safe_task_name("candidatos 2020→2021 (v2)") == "candidatos_2020_2021_v2"
    assert len(safe_task_name("x" * 300)) == 100
    assert safe_task_name("***") == "export"


def test_outside_mask_has_aoi_as_hole():
    from deslizamientos.domain.geometry import outside_mask

    square = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}
    multi = {
        "type": "MultiPolygon",
        "coordinates": [square["coordinates"], [[[2, 2], [3, 2], [3, 3], [2, 3], [2, 2]]]],
    }
    mask = outside_mask(multi, margin_deg=0.5)["geometry"]
    outer, *holes = mask["coordinates"]
    assert outer[0] == [-0.5, -0.5] and outer[2] == [3.5, 3.5]
    assert len(holes) == 2 and holes[0] == square["coordinates"][0]


def test_bounded_map_html():
    from deslizamientos.app import maps

    aoi = {
        "type": "Polygon",
        "coordinates": [[[-78.9, 0.2], [-78.1, 0.2], [-78.1, 0.5], [-78.9, 0.5], [-78.9, 0.2]]],
    }
    m = maps.build_map((0.35, -78.5), [], aoi)
    assert m.options["min_zoom"] == 10
    assert m.options["max_bounds"][0][1] == pytest.approx(-78.95)
    html = m.get_root().render()
    assert html.count('"bounds"') >= 3  # las tres capas base acotadas al entorno del cantón
    assert "Fuera del cant" in html or '"fillOpacity": 0.6' in html
