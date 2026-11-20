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

from dataclasses import dataclass

import ee

from deslizamientos.config import DetectionConfig


@dataclass(frozen=True)
class ChangeResult:
    score: ee.Image  # variante B: 1..3 en candidatos, enmascarado en el resto
    mask_a: ee.Image  # variante A: 1 candidato / 0 no candidato (enmascarado sin evidencia)
    mask_b: ee.Image  # variante B: 1 candidato / 0 no candidato (enmascarado sin evidencia)
    deltas: ee.Image  # bandas dNDVI, dNDMI, dMSAVI, dBSI
    ndvi_pre: ee.Image
    no_evidence: ee.Image  # 1 donde falta dato válido en alguno de los composites
    persistence_checked: bool

    @property
    def d_ndvi(self) -> ee.Image:
        return self.deltas.select("dNDVI")

    @property
    def d_bsi(self) -> ee.Image:
        return self.deltas.select("dBSI")

    @property
    def evidence(self) -> ee.Image:
        """1 donde hay datos válidos en ambos composites (población evaluable)."""
        return self.mask_a.mask().rename("evidence")


def _minimum_mapping_unit(mask: ee.Image, min_pixels: int) -> ee.Image:
    """Descarta parches con menos de ``min_pixels`` píxeles conectados (8-conectividad).

    En el mapa se evalúa a la escala de visualización; en estadísticas, vectores y muestras,
    a la escala pedida (10 m en el inventario y la validación).
    """
    if min_pixels <= 1:
        return mask
    patch_size = mask.selfMask().connectedPixelCount(min_pixels, True)
    return patch_size.gte(min_pixels).unmask(0)


def detect_change(
    pre: ee.Image,
    post: ee.Image,
    slope: ee.Image,
    allowed: ee.Image,
    cfg: DetectionConfig,
    min_obs: int,
    after: ee.Image | None = None,
    burned: ee.Image | None = None,
) -> ChangeResult:
    """Compara dos composites (salida de ``sentinel2.composite``).

    Args:
        pre, post: composites antes y después.
        slope: pendiente en grados.
        allowed: máscara 1/0 de coberturas donde se buscan deslizamientos.
        cfg: umbrales de detección.
        min_obs: observaciones limpias mínimas por píxel en cada composite.
        after: composite posterior a ``post`` para verificar persistencia (opcional).
        burned: 1 donde hubo quema en el periodo; se excluye de B si ``cfg.exclude_burned``.
    """
    valid = pre.select("n_obs").gte(min_obs).And(post.select("n_obs").gte(min_obs))

    deltas = ee.Image.cat(
        [
            post.select(b).subtract(pre.select(b)).rename(f"d{b}")
            for b in ("NDVI", "NDMI", "MSAVI", "BSI")
        ]
    )
    ndvi_pre = pre.select("NDVI").rename("NDVI_pre")

    # --- Variante A: solo cambio espectral --------------------------------------------
    raw_a = deltas.select("dNDVI").lt(cfg.ndvi_drop).And(valid).unmask(0)

    # --- Variante B: A + filtros de contexto -------------------------------------------
    context = slope.gt(cfg.slope_min_deg).And(ndvi_pre.gt(cfg.ndvi_pre_min)).And(allowed)
    if cfg.exclude_burned and burned is not None:
        context = context.And(burned.Not())
    raw_b = raw_a.And(context.unmask(0))

    # La misma unidad mínima para ambas variantes; como B ⊆ A antes del filtro, también B ⊆ A
    # después (todo parche de B de tamaño ≥ n está dentro de un parche de A de tamaño ≥ n).
    mask_a = _minimum_mapping_unit(raw_a, cfg.min_patch_pixels)
    mask_b = _minimum_mapping_unit(raw_b, cfg.min_patch_pixels)

    # --- Confianza sobre B ------------------------------------------------------------
    soil_exposed = deltas.select("dBSI").gt(cfg.bsi_increase_min).unmask(0)
    score = mask_b.add(mask_b.And(soil_exposed))
    if after is not None:
        ndvi_post = post.select("NDVI")
        lost = pre.select("NDVI").subtract(ndvi_post)  # > |ndvi_drop| en los candidatos
        recovered = after.select("NDVI").subtract(ndvi_post).divide(lost)
        persistent = (
            recovered.lt(cfg.max_recovery).And(after.select("n_obs").gte(min_obs)).unmask(0)
        )
        score = score.add(mask_b.And(persistent))

    return ChangeResult(
        score=score.updateMask(mask_b).rename("score").toUint8(),
        mask_a=mask_a.updateMask(valid).rename("mask_a").toUint8(),
        mask_b=mask_b.updateMask(valid).rename("mask_b").toUint8(),
        deltas=deltas,
        ndvi_pre=ndvi_pre,
        no_evidence=valid.Not().selfMask().rename("no_evidence"),
        persistence_checked=after is not None,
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
