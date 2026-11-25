from datetime import date

import pytest

from deslizamientos.imagery import wayback as w

CONFIG = {
    "10": {
        "itemTitle": "World Imagery (Wayback 2021-01-10)",
        "itemURL": "https://t/tile/10/{level}/{row}/{col}",
        "metadataLayerUrl": "https://m/2021_r01/MapServer",
    },
    "11": {
        "itemTitle": "World Imagery (Wayback 2021-03-20)",
        "itemURL": "https://t/tile/11/{level}/{row}/{col}",
        "metadataLayerUrl": "https://m/2021_r03/MapServer",
    },
    "12": {
        "itemTitle": "World Imagery (Wayback 2021-08-01)",
        "itemURL": "https://t/tile/12/{level}/{row}/{col}",
        "metadataLayerUrl": "https://m/2021_r08/MapServer",
    },
    "13": {
        "itemTitle": "World Imagery (Wayback 2023-02-01)",
        "itemURL": "https://t/tile/13/{level}/{row}/{col}",
        "metadataLayerUrl": "https://m/2023_r02/MapServer",
    },
    "99": {"itemTitle": "título raro"},
}


def test_parse_config_and_periodic():
    rs = w.parse_config(CONFIG)
    assert [r.number for r in rs] == [10, 11, 12, 13]
    assert rs[0].tile_url == "https://t/tile/10/{z}/{y}/{x}"
    picked = w.periodic(rs, 2021, 2023)
    assert [r.number for r in picked] == [11, 12, 13]  # último de cada semestre


def test_parse_identify_picks_finest_dated():
    rel = w.parse_config(CONFIG)[0]
    data = {
        "results": [
            {"attributes": {"SRC_DATE2": "Null", "SRC_RES": "0.3", "NICE_DESC": "X"}},
            {"attributes": {"SRC_DATE2": "8/27/2022", "SRC_RES": "0.5", "NICE_DESC": "Vantor"}},
            {"attributes": {"SRC_DATE2": "1/1/2020", "SRC_RES": "15", "NICE_DESC": "Earthstar"}},
        ]
    }
    cap = w.parse_identify(data, rel)
    assert (cap.date, cap.resolution_m, cap.provider) == (date(2022, 8, 27), 0.5, "Vantor")
    assert w.parse_identify({"results": []}, rel) is None
    # Formato en milisegundos (consultas /query)
    data_ms = {"results": [{"attributes": {"SRC_DATE2": 1661558400000, "SRC_RES": 0.5}}]}
    assert w.parse_identify(data_ms, rel).date == date(2022, 8, 27)


def test_distinct_and_default_pair():
    rs = w.parse_config(CONFIG)
    caps = [
        w.Capture(date(2020, 8, 13), 0.5, "Maxar", rs[2]),
        w.Capture(date(2020, 8, 13), 0.5, "Maxar", rs[0]),
        w.Capture(date(2022, 8, 27), 0.5, "Maxar", rs[3]),
        w.Capture(date(2022, 8, 27), 0.5, "Vantor", rs[3]),  # mismo dato, otro nombre
        None,
    ]
    distinct = w.distinct_captures(caps)
    assert [c.date for c in distinct] == [date(2020, 8, 13), date(2022, 8, 27)]
    assert distinct[0].release.number == 10  # versión más antigua que la muestra
    before, after = w.default_pair(distinct, 2021, 2022)
    assert before.date == date(2020, 8, 13) and after.date == date(2022, 8, 27)
    assert w.default_pair(distinct, 2022, 2023) == (distinct[1], None)


def test_tile_math():
    x, y = w.tile_position(0.0, 0.0, 1)
    assert (x, y) == (1.0, 1.0)  # el origen está en la esquina de las 4 teselas del zoom 1
    assert w.meters_per_pixel(0.0, 17) == pytest.approx(1.194, abs=0.001)


def test_snapshot_size_and_missing_tiles():
    import io

    from PIL import Image

    def fake_fetch(url):
        if url.endswith("/0"):  # algunas teselas fallan
            raise OSError("sin tesela")
        buf = io.BytesIO()
        Image.new("RGB", (256, 256), (0, 120, 0)).save(buf, format="PNG")
        return buf.getvalue()

    png = w.snapshot("https://t/{z}/{y}/{x}", 0.35, -78.5, size_m=600, fetch=fake_fetch)
    img = Image.open(io.BytesIO(png))
    side = 600 / w.meters_per_pixel(0.35, 17)
    assert abs(img.width - side) <= 2 and img.width == img.height
    assert img.getpixel((5, 5)) in ((0, 120, 0), (128, 128, 128))
    assert img.getpixel((img.width // 2 + 5, img.height // 2)) == (255, 0, 0)  # borde del punto
