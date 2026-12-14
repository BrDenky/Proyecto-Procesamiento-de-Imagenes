"""Sentinel-2 L2A: colección con máscara de nubes por píxel, composites e índices.

Mejoras respecto al notebook original:

- La fecha final de ``filterDate`` es exclusiva: el notebook usaba ``AAAA-12-31`` y perdía el
  último día del año. Aquí se usa ``(AAAA+1)-01-01``.
- Máscara de nubes por píxel con **Cloud Score+** (Pasquarella et al., 2023; recomendada por
  Google y por defecto) o con s2cloudless. Cloud Score+ evalúa la calidad de cada píxel frente
  a una referencia limpia y ya penaliza nubes, sombras de nube y neblina, que en Intag
  (Chocó) son frecuentes.
- Opcionalmente se enmascaran además sombras de nube, cirros y píxeles saturados con la banda
  SCL. En terreno montañoso SCL confunde sombras topográficas con sombras de nube, por eso con
  Cloud Score+ se recomienda desactivarlo.
- Cada composite incluye la banda ``n_obs`` (observaciones limpias por píxel), base del
  diagnóstico de calidad: una mediana de 1 observación no es una mediana.
- Composites robustos a colecciones vacías (no fallan, quedan enmascarados).
- Se aplica el factor de escala de reflectancia (0,0001) antes de calcular índices, como
  indica la revisión de literatura (sección 6.3). NDVI, NDMI y BSI no cambian (son cocientes),
  pero MSAVI sí depende de la escala.
- Índices: NDVI (vegetación), NDMI (humedad de la vegetación), MSAVI (vegetación con menor
  influencia del suelo) y BSI (suelo desnudo), los usados en la literatura revisada.
"""

from __future__ import annotations

import ee

from deslizamientos.config import Sentinel2Config

S2_SR = "COPERNICUS/S2_SR_HARMONIZED"
S2_CLOUD_PROB = "COPERNICUS/S2_CLOUD_PROBABILITY"
S2_CLOUD_SCORE_PLUS = "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"

BANDS = ("B2", "B3", "B4", "B8", "B11", "B12")  # azul, verde, rojo, NIR, SWIR1, SWIR2
REFLECTANCE_SCALE = 0.0001  # valores digitales -> reflectancia de superficie (0–1)
INDICES = ("NDVI", "NDMI", "MSAVI", "BSI", "NBR")

# Clases SCL descartadas: 0 sin dato, 1 saturado/defectuoso, 3 sombra de nube,
# 8 nube prob. media, 9 nube prob. alta, 10 cirros.
SCL_MASKED_CLASSES = (0, 1, 3, 8, 9, 10)


def _scenes(aoi: ee.Geometry, start: str, end: str, cfg: Sentinel2Config) -> ee.ImageCollection:
    return (
        ee.ImageCollection(S2_SR)
        .filterBounds(aoi)
        .filterDate(start, end)
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", cfg.scene_cloud_max))
    )


def _join_cloud_probability(aoi: ee.Geometry, start: str, end: str, cfg: Sentinel2Config):
    sr = _scenes(aoi, start, end, cfg)
    prob = ee.ImageCollection(S2_CLOUD_PROB).filterBounds(aoi).filterDate(start, end)
    return ee.ImageCollection(
        ee.Join.saveFirst("s2cloudless").apply(
            primary=sr,
            secondary=prob,
            condition=ee.Filter.equals(leftField="system:index", rightField="system:index"),
        )
    )


def cloud_masked_collection(
    aoi: ee.Geometry, start: str, end: str, cfg: Sentinel2Config
) -> ee.ImageCollection:
    """Imágenes S2 SR con nubes (y opcionalmente sombras) enmascaradas píxel a píxel.

    ``end`` es exclusivo (convención de Earth Engine).
    """
    cloud_thresh = cfg.cloud_prob_thresh
    cs_threshold = cfg.cs_threshold
    mask_shadows = cfg.mask_shadows
    use_csplus = cfg.cloud_mask == "cloudscore_plus"

    def mask_image(img: ee.Image) -> ee.Image:
        img = ee.Image(img)
        if use_csplus:
            clear = img.select("cs_cdf").gte(cs_threshold)
        else:
            probability = ee.Image(img.get("s2cloudless")).select("probability")
            clear = probability.lt(cloud_thresh)
        if mask_shadows:
            scl_ok = img.select("SCL").remap(
                list(SCL_MASKED_CLASSES), [0] * len(SCL_MASKED_CLASSES), 1
            )
            clear = clear.And(scl_ok)
        # toFloat(): tipo homogéneo con la imagen de respaldo de ``_empty_fallback``.
        masked = img.select(list(BANDS)).multiply(REFLECTANCE_SCALE).toFloat().updateMask(clear)
        return ee.Image(masked.copyProperties(img, ["system:time_start", "system:index"]))

    if use_csplus:
        scores = ee.ImageCollection(S2_CLOUD_SCORE_PLUS)
        # Las escenas sin Cloud Score+ quedan con cs_cdf enmascarado: no aportan píxeles.
        scenes = _scenes(aoi, start, end, cfg).linkCollection(scores, ["cs_cdf"])
    else:
        scenes = _join_cloud_probability(aoi, start, end, cfg)
    return scenes.map(mask_image)


def with_indices(img: ee.Image) -> ee.Image:
    """Agrega NDVI, NDMI, MSAVI, BSI y NBR a una imagen de reflectancia (0–1) con ``BANDS``."""
    ndvi = img.normalizedDifference(["B8", "B4"]).rename("NDVI")
    ndmi = img.normalizedDifference(["B8", "B11"]).rename("NDMI")
    msavi = img.expression(
        "(2 * NIR + 1 - sqrt((2 * NIR + 1) ** 2 - 8 * (NIR - RED))) / 2",
        {"NIR": img.select("B8"), "RED": img.select("B4")},
    ).rename("MSAVI")
    bsi = img.expression(
        "((SWIR + RED) - (NIR + BLUE)) / ((SWIR + RED) + (NIR + BLUE))",
        {
            "SWIR": img.select("B11"),
            "RED": img.select("B4"),
            "NIR": img.select("B8"),
            "BLUE": img.select("B2"),
        },
    ).rename("BSI")
    nbr = img.normalizedDifference(["B8", "B12"]).rename("NBR")
    return img.addBands([ndvi, ndmi, msavi, bsi, nbr]).toFloat()


def _empty_fallback() -> ee.Image:
    """Imagen totalmente enmascarada con las bandas esperadas (para colecciones vacías)."""
    return ee.Image.constant([0] * len(BANDS)).rename(list(BANDS)).toFloat().updateMask(ee.Image(0))


def composite(aoi: ee.Geometry, start: str, end: str, cfg: Sentinel2Config) -> ee.Image:
    """Composite con bandas espectrales, índices y ``n_obs`` según ``cfg.composite``.

    Modos: ``"mediana"`` (por defecto v1), ``"max_ndvi"`` (*greenest pixel*), ``"p75"``, ``"p90"``.
    Propiedad ``n_scenes``: escenas que entraron en el composite.
    """
    col = cloud_masked_collection(aoi, start, end, cfg)
    safe = col.merge(ee.ImageCollection([_empty_fallback()]))
    n_obs = safe.select("B4").count().unmask(0).rename("n_obs")  # el respaldo no suma (enmascarado)

    mode = cfg.composite
    if mode == "mediana":
        base = with_indices(safe.median())
    else:
        all_bands = [*BANDS, *INDICES]
        safe_idx = col.map(with_indices).merge(ee.ImageCollection([with_indices(_empty_fallback())]))
        if mode == "max_ndvi":
            base = safe_idx.qualityMosaic("NDVI").select(all_bands)
        else:
            pct = 75 if mode == "p75" else 90
            base = (
                safe_idx.select(all_bands)
                .reduce(ee.Reducer.percentile([pct]))
                .rename(all_bands)
            )

    return (
        base.addBands(n_obs)
        .clip(aoi)
        .set({"n_scenes": col.size(), "start": start, "end": end, "composite": mode})
    )


def annual_composite(aoi: ee.Geometry, year: int, cfg: Sentinel2Config) -> ee.Image:
    """Composite del año calendario completo.

    Cotacachi va de los Andes al Chocó (Intag), por lo que no existe una única "temporada
    seca" común a todo el cantón: se usa el año completo.
    """
    return composite(aoi, f"{year}-01-01", f"{year + 1}-01-01", cfg).set("year", year)


def ndvi_observations(
    point: ee.Geometry, start: str, end: str, cfg: Sentinel2Config, buffer_m: float = 15
) -> ee.FeatureCollection:
    """Serie de NDVI de cada observación limpia en un punto (para validar fechas de cambio)."""
    region = point.buffer(buffer_m)

    def to_feature(img: ee.Image) -> ee.Feature:
        img = ee.Image(img)
        value = (
            img.normalizedDifference(["B8", "B4"])
            .reduceRegion(ee.Reducer.mean(), region, 10)
            .get("nd")
        )
        return ee.Feature(None, {"date": img.date().format("YYYY-MM-dd"), "ndvi": value})

    return (
        cloud_masked_collection(region, start, end, cfg)
        .map(to_feature)
        .filter(ee.Filter.notNull(["ndvi"]))
    )


def ndvi_observations_at_points(
    aoi: ee.Geometry, points: ee.FeatureCollection, start: str, end: str, cfg: Sentinel2Config
) -> ee.FeatureCollection:
    """Muestrea el NDVI de cada escena limpia a 10 m en puntos con la propiedad ``sid``."""

    def sample_image(image: ee.Image) -> ee.FeatureCollection:
        captured = image.date().format("YYYY-MM-dd", "America/Guayaquil")
        ndvi = image.normalizedDifference(["B8", "B4"]).rename("ndvi")
        return ndvi.sampleRegions(
            collection=points, properties=["sid"], scale=10, tileScale=4
        ).map(lambda sample: sample.set("fecha", captured))

    scenes = cloud_masked_collection(aoi, start, end, cfg)
    return ee.FeatureCollection(scenes.map(sample_image)).flatten()
