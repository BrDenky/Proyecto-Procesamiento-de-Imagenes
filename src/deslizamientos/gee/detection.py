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
import threading
from collections.abc import Iterator
from contextlib import contextmanager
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


def noise_by_group(
    d_ndvi: ee.Image,
    ndvi_pre: ee.Image,
    valid: ee.Image,
    group: ee.Image,
    n_groups: int,
    region: ee.Geometry,
    min_pixels: int,
    fallback: ee.List | ee.Number,
) -> ee.List:
    """σ robusto de ΔNDVI (IQR / 1,349) agrupado con respaldo por debajo de ``min_pixels``."""
    stable = valid.And(ndvi_pre.gt(STABLE_NDVI_PRE))
    data = d_ndvi.updateMask(stable).addBands(group.rename("cls"))
    reducer = ee.Reducer.percentile([25, 75]).combine(ee.Reducer.count(), sharedInputs=True)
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

    def _entry(g):
        gd = ee.Dictionary(g)
        cnt = ee.Number(gd.get("count"))
        sig = ee.Number(gd.get("p75")).subtract(gd.get("p25")).divide(1.349)
        return ee.Dictionary({"sig": sig, "cnt": cnt})

    by_cls = ee.Dictionary.fromLists(
        groups.map(lambda g: ee.Number(ee.Dictionary(g).get("cls")).format("%d")),
        groups.map(_entry),
    )

    is_list = isinstance(fallback, ee.List)
    out = []
    for i in range(int(n_groups)):
        fb_val = (
            fallback.get(ee.Number(i).mod(fallback.length()))
            if is_list
            else ee.Number(fallback)
        )
        key = str(i)
        val = ee.Algorithms.If(
            by_cls.contains(key),
            ee.Algorithms.If(
                ee.Number(ee.Dictionary(by_cls.get(key)).get("cnt")).gte(min_pixels),
                ee.Dictionary(by_cls.get(key)).get("sig"),
                fb_val,
            ),
            fb_val,
        )
        out.append(val)
    if _MATERIALIZE_NOISE:
        # Una sola petición: los σ quedan como constantes y las peticiones posteriores (p. ej.
        # por teselas) no vuelven a reducir todo el cantón.
        return ee.List([float(v) for v in ee.List(out).getInfo()])
    return ee.List(out)


_MATERIALIZE_NOISE = 0
_MATERIALIZE_LOCK = threading.Lock()


@contextmanager
def materialized_noise() -> Iterator[None]:
    """Calcula los σ de ruido en el cliente al construir la detección (ver ``noise_by_group``).

    Útil cuando la misma detección se evalúa en muchas peticiones pequeñas (teselas): evita
    repetir en cada una la reducción del ruido sobre todo el cantón.
    """
    global _MATERIALIZE_NOISE
    with _MATERIALIZE_LOCK:  # contador: seguro con varios hilos a la vez
        _MATERIALIZE_NOISE += 1
    try:
        yield
    finally:
        with _MATERIALIZE_LOCK:
            _MATERIALIZE_NOISE -= 1


def _overall_noise_sigma(
    d_ndvi: ee.Image, ndvi_pre: ee.Image, valid: ee.Image, region: ee.Geometry
) -> ee.Number:
    stable = valid.And(ndvi_pre.gt(STABLE_NDVI_PRE))
    overall = d_ndvi.updateMask(stable).reduceRegion(
        ee.Reducer.percentile([25, 75]),
        region,
        NOISE_SCALE_M * 2,
        maxPixels=1e10,
        tileScale=8,
        bestEffort=True,
    )
    first = ee.String(overall.keys().get(0))
    return ee.Number(overall.get(overall.keys().get(1))).subtract(overall.get(first)).divide(1.349)


def noise_by_slope(
    d_ndvi: ee.Image, ndvi_pre: ee.Image, valid: ee.Image, slope: ee.Image, region: ee.Geometry
) -> ee.List:
    """σ robusto de ΔNDVI (IQR / 1,349) en vegetación estable, por clase de pendiente.

    Devuelve una ``ee.List`` (calculada en el servidor) con un σ por clase de ``SLOPE_BINS``;
    las clases sin píxeles toman el σ global.
    """
    overall_sigma = _overall_noise_sigma(d_ndvi, ndvi_pre, valid, region)
    return noise_by_group(
        d_ndvi,
        ndvi_pre,
        valid,
        slope_class(slope),
        len(SLOPE_BINS) - 1,
        region,
        min_pixels=1,
        fallback=overall_sigma,
    )


def adaptive_threshold(
    d_ndvi: ee.Image,
    ndvi_pre: ee.Image,
    valid: ee.Image,
    slope: ee.Image,
    region: ee.Geometry,
    k: float,
    min_drop: float,
    zones: ee.Image | None = None,
    n_zones: int = 0,
    min_pixels: int = 2000,
    transition_m: float = 0.0,
) -> ee.Image:
    """Umbral de ΔNDVI por píxel: min(min_drop, −k·σ(clase de pendiente o zona×pendiente))."""
    sigmas = noise_by_slope(d_ndvi, ndvi_pre, valid, slope, region)
    n_slope = len(SLOPE_BINS) - 1
    classes = list(range(n_slope))
    s_cls = slope_class(slope)
    if zones is None or int(n_zones) <= 0:
        sigma = s_cls.remap(classes, sigmas).rename("sigma")
        return sigma.multiply(-k).min(min_drop).rename("threshold")

    from deslizamientos.gee.zoning import zone_weights

    # Código compacto (zona - 1) * 6 + clase_pendiente para evaluar 1..K × 0..5 con 1 sola petición
    group = zones.subtract(1).multiply(n_slope).add(s_cls).toInt()
    z_sigmas = noise_by_group(
        d_ndvi,
        ndvi_pre,
        valid,
        group,
        int(n_zones) * n_slope,
        region,
        min_pixels=int(min_pixels),
        fallback=sigmas,
    )
    if transition_m <= 0:
        flat_classes = list(range(int(n_zones) * n_slope))
        sigma = group.remap(flat_classes, z_sigmas).rename("sigma")
        return sigma.multiply(-k).min(min_drop).rename("threshold")

    weights = zone_weights(zones, int(n_zones), float(transition_m))
    sigma_acc = ee.Image.constant(0).toFloat()
    for zi in range(int(n_zones)):
        z_slice = z_sigmas.slice(zi * n_slope, (zi + 1) * n_slope)
        sig_z = s_cls.remap(classes, z_slice).toFloat()
        w_z = weights.select(f"w_{zi + 1}")
        sigma_acc = sigma_acc.add(sig_z.multiply(w_z))
    return sigma_acc.rename("sigma").multiply(-k).min(min_drop).rename("threshold")


def pair_zone_sigmas(
    pre: ee.Image,
    post: ee.Image,
    slope: ee.Image,
    region: ee.Geometry,
    min_obs: int,
    zones: ee.Image | None = None,
    n_zones: int = 0,
    min_pixels: int = 2000,
) -> list[dict[str, object]]:
    """Evalúa y devuelve la tabla diagnóstica de σ por zona × pendiente para un par."""
    valid = pre.select("n_obs").gte(min_obs).And(post.select("n_obs").gte(min_obs))
    d_ndvi = post.select("NDVI").subtract(pre.select("NDVI")).rename("dNDVI")
    ndvi_pre = pre.select("NDVI")
    n_slope = len(SLOPE_BINS) - 1
    s_sigmas = noise_by_slope(d_ndvi, ndvi_pre, valid, slope, region)

    stable = valid.And(ndvi_pre.gt(STABLE_NDVI_PRE))
    if zones is None or int(n_zones) <= 0:
        data = d_ndvi.updateMask(stable).addBands(slope_class(slope).rename("cls"))
        red = ee.Reducer.percentile([25, 75]).combine(ee.Reducer.count(), sharedInputs=True)
        raw = ee.Dictionary(
            {
                "sigmas": s_sigmas,
                "groups": data.reduceRegion(
                    red.group(1, "cls"), region, NOISE_SCALE_M, maxPixels=1e10, tileScale=8, bestEffort=True
                ).get("groups"),
            }
        ).getInfo()
        cnt_by_s = {int(g["cls"]): int(g["count"]) for g in raw.get("groups") or []}
        return [
            {
                "zona": 0,
                "clase_pendiente": s,
                "rango_pendiente": f"{SLOPE_BINS[s]}–{SLOPE_BINS[s + 1]}°",
                "sigma": round(float(raw["sigmas"][s]), 6),
                "n_estables": cnt_by_s.get(s, 0),
                "respaldo": cnt_by_s.get(s, 0) < min_pixels,
            }
            for s in range(n_slope)
        ]

    group = zones.subtract(1).multiply(n_slope).add(slope_class(slope)).toInt().rename("cls")
    z_sigmas = noise_by_group(
        d_ndvi,
        ndvi_pre,
        valid,
        group,
        int(n_zones) * n_slope,
        region,
        min_pixels=int(min_pixels),
        fallback=s_sigmas,
    )
    data = d_ndvi.updateMask(stable).addBands(group)
    red = ee.Reducer.percentile([25, 75]).combine(ee.Reducer.count(), sharedInputs=True)
    raw = ee.Dictionary(
        {
            "sigmas": z_sigmas,
            "groups": data.reduceRegion(
                red.group(1, "cls"), region, NOISE_SCALE_M, maxPixels=1e10, tileScale=8, bestEffort=True
            ).get("groups"),
        }
    ).getInfo()
    cnt_by_g = {int(g["cls"]): int(g["count"]) for g in raw.get("groups") or []}
    rows: list[dict[str, object]] = []
    for zi in range(int(n_zones)):
        for s in range(n_slope):
            g_id = zi * n_slope + s
            cnt = cnt_by_g.get(g_id, 0)
            rows.append(
                {
                    "zona": zi + 1,
                    "clase_pendiente": s,
                    "rango_pendiente": f"{SLOPE_BINS[s]}–{SLOPE_BINS[s + 1]}°",
                    "sigma": round(float(raw["sigmas"][g_id]), 6),
                    "n_estables": cnt,
                    "respaldo": cnt < min_pixels,
                }
            )
    return rows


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
    zones: ee.Image | None = None,
    n_zones: int = 0,
    min_pixels: int = 2000,
    transition_m: float = 0.0,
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
            zones=zones,
            n_zones=n_zones,
            min_pixels=min_pixels,
            transition_m=transition_m,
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
    zones: ee.Image | None = None,
    n_zones: int = 0,
    sigma_min_pixeles: int = 2000,
    transicion_m: float = 0.0,
) -> ChangeResult:
    """Variante mejorada B2 (o B2Z si ``zones`` se pasa)."""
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
        zones=zones,
        n_zones=n_zones,
        min_pixels=sigma_min_pixeles,
        transition_m=transicion_m,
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
