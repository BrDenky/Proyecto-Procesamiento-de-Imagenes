"""Detección de cambio óptica: candidatos a deslizamiento a partir de dos composites.

Sigue el diseño mínimo propuesto en la revisión de literatura (sección 6.2), que compara dos
variantes sobre la misma unidad cartográfica:

- **Variante A — cambio espectral:** caída de NDVI (ΔNDVI < umbral) en píxeles con datos
  válidos en ambos composites.
- **Variante B — cambio + filtros de contexto:** la señal de A restringida a pendiente
  pronunciada, vegetación previa, coberturas permitidas (ESA WorldCover) y, opcionalmente,
  fuera de áreas quemadas (MODIS).

Por construcción B ⊆ A, lo que permite estratificar la validación (A∩B, solo A, ninguna) y
estimar con la misma muestra el desempeño de ambas variantes.

Sobre la variante B se calcula además un puntaje de confianza aditivo (ver
``deslizamientos.domain.results.Confidence``):

    1  criterio de la variante B
    +1 si el suelo desnudo aumenta (ΔBSI > umbral): la cicatriz expone suelo/roca
    +1 si el NDVI no se recupera en el composite posterior (persistencia). Un deslizamiento
       real deja la ladera expuesta durante años; nubes residuales o cosechas se recuperan.

La misma función sirve para pares de años y para ventanas pre/post de eventos conocidos.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

import ee

from deslizamientos.config import DetectionConfig, VariantB2Config
from deslizamientos.domain.validation import SLOPE_BINS
from deslizamientos.gee import terrain as terrain_mod


@dataclass(frozen=True)
class ChangeResult:
    score: ee.Image  # variante B: 1..3 en candidatos, enmascarado en el resto
    mask_a: ee.Image  # variante A: 1 candidato / 0 no candidato (enmascarado sin evidencia)
    mask_b: ee.Image  # variante B: 1 candidato / 0 no candidato (enmascarado sin evidencia)
    deltas: ee.Image  # bandas dNDVI, dNDMI, dMSAVI, dBSI, dNBR, rdNDVI
    ndvi_pre: ee.Image
    no_evidence: ee.Image  # 1 donde falta dato válido en alguno de los composites
    persistence_checked: bool
    recovery: ee.Image | None = None

    @property
    def d_ndvi(self) -> ee.Image:
        return self.deltas.select("dNDVI")

    @property
    def d_bsi(self) -> ee.Image:
        return self.deltas.select("dBSI")

    @property
    def d_nbr(self) -> ee.Image:
        return self.deltas.select("dNBR")

    @property
    def rd_ndvi(self) -> ee.Image:
        return self.deltas.select("rdNDVI")

    @property
    def evidence(self) -> ee.Image:
        """1 donde hay datos válidos en ambos composites (población evaluable)."""
        return self.mask_a.mask().rename("evidence")


# Clases de pendiente (°) para estimar el ruido de ΔNDVI en el umbral adaptativo.
STABLE_NDVI_PRE = 0.6  # vegetación densa: allí el ΔNDVI es casi todo ruido (cambios raros)
NOISE_SCALE_M = 60


def slope_class(slope: ee.Image) -> ee.Image:
    cls = ee.Image(0)
    for i, (lo, hi) in enumerate(itertools.pairwise(SLOPE_BINS)):
        cls = cls.where(slope.gte(lo).And(slope.lt(hi)), i)
    return cls.rename("slope_class").toInt()


def noise_by_slope(
    d_ndvi: ee.Image, ndvi_pre: ee.Image, valid: ee.Image, slope: ee.Image, region: ee.Geometry
) -> ee.List:
    """σ robusto de ΔNDVI (IQR / 1,349) en vegetación estable, por clase de pendiente.

    Devuelve una ``ee.List`` (calculada en el servidor) con un σ por clase de ``SLOPE_BINS``;
    las clases sin píxeles toman el σ global.
    """
    stable = valid.And(ndvi_pre.gt(STABLE_NDVI_PRE))
    data = d_ndvi.updateMask(stable).addBands(slope_class(slope))
    reducer = ee.Reducer.percentile([25, 75])
    groups = ee.List(
        data.reduceRegion(
            reducer.group(groupField=1, groupName="cls"),
            region,
            NOISE_SCALE_M,
            maxPixels=1e10,
            tileScale=8,
            bestEffort=True,
        ).get("groups")
    )
    overall = data.select(0).reduceRegion(
        reducer, region, NOISE_SCALE_M * 2, maxPixels=1e10, tileScale=8, bestEffort=True
    )
    first = ee.String(overall.keys().get(0))
    overall_sigma = (
        ee.Number(overall.get(overall.keys().get(1))).subtract(overall.get(first)).divide(1.349)
    )

    def sigma_of(group):
        g = ee.Dictionary(group)
        return ee.Number(g.get("p75")).subtract(g.get("p25")).divide(1.349)

    by_cls = ee.Dictionary.fromLists(
        groups.map(lambda g: ee.Number(ee.Dictionary(g).get("cls")).format("%d")),
        groups.map(sigma_of),
    )
    return ee.List([by_cls.get(str(i), overall_sigma) for i in range(len(SLOPE_BINS) - 1)])


def adaptive_threshold(
    d_ndvi: ee.Image,
    ndvi_pre: ee.Image,
    valid: ee.Image,
    slope: ee.Image,
    region: ee.Geometry,
    k: float,
    min_drop: float,
) -> ee.Image:
    """Umbral de ΔNDVI por píxel: min(min_drop, −k·σ(clase de pendiente)).

    En laderas el ΔNDVI de la vegetación estable varía menos que en terreno plano (el composite
    anual y la geometría de iluminación "comprimen" las diferencias), por lo que un umbral fijo
    es mucho más exigente en las laderas, justamente donde se buscan deslizamientos.
    """
    sigmas = noise_by_slope(d_ndvi, ndvi_pre, valid, slope, region)
    classes = list(range(len(SLOPE_BINS) - 1))
    sigma = slope_class(slope).remap(classes, sigmas).rename("sigma")
    return sigma.multiply(-k).min(min_drop).rename("threshold")


def _minimum_mapping_unit(mask: ee.Image, min_pixels: int) -> ee.Image:
    """Descarta parches con menos de ``min_pixels`` píxeles conectados (8-conectividad).

    En el mapa se evalúa a la escala de visualización; en estadísticas, vectores y muestras,
    a la escala pedida (10 m en el inventario y la validación).
    """
    if min_pixels <= 1:
        return mask
    patch_size = mask.selfMask().connectedPixelCount(min_pixels, True)
    return patch_size.gte(min_pixels).unmask(0)


def _compute_deltas(pre: ee.Image, post: ee.Image) -> ee.Image:
    d_nbr = pre.select("NBR").subtract(post.select("NBR")).rename("dNBR")
    ndvi_sum = pre.select("NDVI").add(post.select("NDVI"))
    rd_ndvi = (
        post.select("NDVI")
        .subtract(pre.select("NDVI"))
        .divide(ndvi_sum.max(1e-6).sqrt())
        .updateMask(ndvi_sum.gt(0))
        .rename("rdNDVI")
    )
    return ee.Image.cat(
        [
            *[
                post.select(b).subtract(pre.select(b)).rename(f"d{b}")
                for b in ("NDVI", "NDMI", "MSAVI", "BSI")
            ],
            d_nbr,
            rd_ndvi,
        ]
    )


def _compute_raw_a(
    deltas: ee.Image,
    ndvi_pre: ee.Image,
    valid: ee.Image,
    slope: ee.Image,
    region: ee.Geometry | None,
    *,
    mode: str,
    adaptive_k: float,
    adaptive_min_drop: float,
    fixed_drop: float,
    rdndvi_drop: float = -0.15,
) -> ee.Image:
    if mode == "adaptativo":
        if region is None:
            raise ValueError("El umbral adaptativo necesita la región (AOI).")
        threshold = adaptive_threshold(
            deltas.select("dNDVI"),
            ndvi_pre,
            valid,
            slope,
            region,
            adaptive_k,
            adaptive_min_drop,
        )
        signal = deltas.select("dNDVI")
    elif mode == "rdndvi":
        threshold = ee.Image.constant(rdndvi_drop)
        signal = deltas.select("rdNDVI")
    else:
        threshold = ee.Image.constant(fixed_drop)
        signal = deltas.select("dNDVI")
    return signal.lt(threshold).And(valid).unmask(0)


def _finalize_change(
    raw_a: ee.Image,
    raw_b: ee.Image,
    valid: ee.Image,
    deltas: ee.Image,
    ndvi_pre: ee.Image,
    pre: ee.Image,
    post: ee.Image,
    after: ee.Image | None,
    *,
    min_obs: int,
    min_patch_pixels: int,
    bsi_increase_min: float,
    max_recovery: float,
    require_persistence: bool,
) -> ChangeResult:
    recovery_img: ee.Image | None = None
    persistent: ee.Image | None = None
    if after is not None:
        ndvi_post = post.select("NDVI")
        lost = pre.select("NDVI").subtract(ndvi_post)
        recovered = after.select("NDVI").subtract(ndvi_post).divide(lost.where(lost.lte(1e-6), 1e-6))
        after_valid = after.select("n_obs").gte(min_obs)
        recovery_img = recovered.updateMask(lost.gt(1e-6).And(after_valid)).rename("recovery")
        persistent = recovered.lt(max_recovery).And(after_valid).unmask(0)
        if require_persistence:
            raw_b = raw_b.And(persistent)

    # La misma unidad mínima para ambas variantes; como B ⊆ A antes del filtro, también B ⊆ A
    # después (todo parche de B de tamaño ≥ n está dentro de un parche de A de tamaño ≥ n).
    mask_a = _minimum_mapping_unit(raw_a, min_patch_pixels)
    mask_b = _minimum_mapping_unit(raw_b, min_patch_pixels)

    soil_exposed = deltas.select("dBSI").gt(bsi_increase_min).unmask(0)
    score = mask_b.add(mask_b.And(soil_exposed))
    if persistent is not None:
        score = score.add(mask_b.And(persistent))

    return ChangeResult(
        score=score.updateMask(mask_b).rename("score").toUint8(),
        mask_a=mask_a.updateMask(valid).rename("mask_a").toUint8(),
        mask_b=mask_b.updateMask(valid).rename("mask_b").toUint8(),
        deltas=deltas,
        ndvi_pre=ndvi_pre,
        no_evidence=valid.Not().selfMask().rename("no_evidence"),
        persistence_checked=after is not None,
        recovery=recovery_img,
    )


def detect_change(
    pre: ee.Image,
    post: ee.Image,
    slope: ee.Image,
    allowed: ee.Image,
    cfg: DetectionConfig,
    min_obs: int,
    after: ee.Image | None = None,
    burned: ee.Image | None = None,
    region: ee.Geometry | None = None,
) -> ChangeResult:
    """Compara dos composites (salida de ``sentinel2.composite``) con la variante v1 (A y B)."""
    valid = pre.select("n_obs").gte(min_obs).And(post.select("n_obs").gte(min_obs))
    deltas = _compute_deltas(pre, post)
    ndvi_pre = pre.select("NDVI").rename("NDVI_pre")

    raw_a = _compute_raw_a(
        deltas,
        ndvi_pre,
        valid,
        slope,
        region,
        mode=cfg.threshold_mode,
        adaptive_k=cfg.adaptive_k,
        adaptive_min_drop=cfg.adaptive_min_drop,
        fixed_drop=cfg.ndvi_drop,
    )
    context = slope.gt(cfg.slope_min_deg).And(ndvi_pre.gt(cfg.ndvi_pre_min)).And(allowed)
    if cfg.exclude_burned and burned is not None:
        context = context.And(burned.Not())
    raw_b = raw_a.And(context.unmask(0))

    return _finalize_change(
        raw_a,
        raw_b,
        valid,
        deltas,
        ndvi_pre,
        pre,
        post,
        after,
        min_obs=min_obs,
        min_patch_pixels=cfg.min_patch_pixels,
        bsi_increase_min=cfg.bsi_increase_min,
        max_recovery=cfg.max_recovery,
        require_persistence=cfg.require_persistence,
    )


def detect_change_b2(
    pre: ee.Image,
    post: ee.Image,
    terrain_obj: terrain_mod.Terrain,
    allowed: ee.Image,
    cfg: VariantB2Config,
    after: ee.Image | None = None,
    burned: ee.Image | None = None,
    region: ee.Geometry | None = None,
    jrc_water: ee.Image | None = None,
    dw_crops: ee.Image | None = None,
    hand: ee.Image | None = None,
) -> ChangeResult:
    """Variante mejorada B2 (Fases 1–2): pendiente P90, JRC agua, Dynamic World, dNBR+elevación."""
    valid = pre.select("n_obs").gte(cfg.min_obs).And(post.select("n_obs").gte(cfg.min_obs))
    deltas = _compute_deltas(pre, post)
    ndvi_pre = pre.select("NDVI").rename("NDVI_pre")

    raw_a = _compute_raw_a(
        deltas,
        ndvi_pre,
        valid,
        terrain_obj.slope,
        region,
        mode=cfg.threshold_mode,
        adaptive_k=cfg.adaptive_k,
        adaptive_min_drop=cfg.adaptive_min_drop,
        fixed_drop=cfg.ndvi_drop,
        rdndvi_drop=cfg.rdndvi_drop,
    )

    if cfg.slope_mode == "p90_30m":
        slope_layer = terrain_mod.slope_p90(terrain_obj.slope, 30)
    elif cfg.slope_mode == "max_30m":
        slope_layer = terrain_mod.slope_max(terrain_obj.slope, 30)
    else:
        slope_layer = terrain_obj.slope

    context = slope_layer.gt(cfg.slope_min_deg).And(ndvi_pre.gt(cfg.ndvi_pre_min)).And(allowed)
    if cfg.exclude_burned and burned is not None:
        context = context.And(burned.Not())
    if cfg.hand_min_m > 0 and hand is not None:
        context = context.And(hand.unmask(999).gte(cfg.hand_min_m))
    if cfg.jrc_water_margin_m >= 0 and jrc_water is not None:
        context = context.And(jrc_water.unmask(0).Not())
    if cfg.dw_crops_max < 1.0 and dw_crops is not None:
        context = context.And(dw_crops.unmask(0).lte(cfg.dw_crops_max))
    if cfg.dnbr_burn_min < 1.0:
        paramo_burn = deltas.select("dNBR").gt(cfg.dnbr_burn_min).And(
            terrain_obj.elevation.gte(cfg.dnbr_elev_min)
        )
        context = context.And(paramo_burn.unmask(0).Not())
    if cfg.elev_max < 9000:
        context = context.And(terrain_obj.elevation.lt(cfg.elev_max))

    raw_b = raw_a.And(context.unmask(0))

    return _finalize_change(
        raw_a,
        raw_b,
        valid,
        deltas,
        ndvi_pre,
        pre,
        post,
        after,
        min_obs=cfg.min_obs,
        min_patch_pixels=cfg.min_patch_pixels,
        bsi_increase_min=cfg.bsi_increase_min,
        max_recovery=cfg.max_recovery,
        require_persistence=cfg.require_persistence,
    )


def first_detection_year(scores_by_year_to: dict[int, ee.Image]) -> ee.Image:
    """Año (``year_to`` del par) en que cada píxel fue candidato por primera vez."""
    layers = [
        score.gt(0).multiply(year).toInt16().selfMask().rename("first_year")
        for year, score in sorted(scores_by_year_to.items())
    ]
    return ee.ImageCollection(layers).min().rename("first_year")


def recurrence(scores: list[ee.Image]) -> ee.Image:
    """Número de pares en que cada píxel fue candidato.

    Un deslizamiento suele detectarse una sola vez; una recurrencia alta sugiere cultivos
    rotativos, nubes recurrentes o problemas de datos, y conviene revisarlo con cautela.
    """
    layers = [score.gt(0).unmask(0).toUint8() for score in scores]
    return ee.ImageCollection(layers).sum().selfMask().rename("recurrence")
