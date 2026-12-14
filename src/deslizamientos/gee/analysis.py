"""Fachada que arma el análisis completo a partir de la configuración.

Reúne AOI, terreno, máscara de coberturas y composites para que la app y la CLI construyan
exactamente los mismos objetos de Earth Engine con los mismos parámetros.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from functools import cached_property

import ee

from deslizamientos.config import DetectionConfig, Settings
from deslizamientos.domain.events import EventWindows, KnownEvent
from deslizamientos.domain.quality import YearPair
from deslizamientos.gee import confounders, detection, landcover, sentinel1, sentinel2
from deslizamientos.gee import terrain as terrain_mod
from deslizamientos.gee.aoi import AoiSource


class Analysis:
    def __init__(self, settings: Settings, aoi: AoiSource) -> None:
        self.settings = settings
        self.aoi_source = aoi
        self._annual: dict[int, ee.Image] = {}
        self._annual_b2: dict[int, ee.Image] = {}

    @cached_property
    def aoi(self) -> ee.Geometry:
        return self.aoi_source.to_ee()

    @cached_property
    def terrain(self) -> terrain_mod.Terrain:
        return terrain_mod.terrain(self.aoi)

    @cached_property
    def zone_layer(self) -> tuple[ee.Image, int]:
        from deslizamientos.gee import zoning as zoning_gee

        return zoning_gee.zone_image(self.settings.zonificacion, self.aoi)

    @cached_property
    def allowed(self) -> ee.Image:
        return landcover.allowed_mask(self.settings.deteccion)

    @cached_property
    def allowed_b2(self) -> ee.Image:
        b2 = self.settings.variante_b2
        cfg = DetectionConfig(
            exclude_water=b2.exclude_water,
            exclude_builtup=b2.exclude_builtup,
            exclude_cropland=b2.exclude_cropland,
        )
        return landcover.allowed_mask(cfg)

    def annual(self, year: int) -> ee.Image:
        if year not in self._annual:
            self._annual[year] = sentinel2.annual_composite(self.aoi, year, self.settings.sentinel2)
        return self._annual[year]

    def annual_b2(self, year: int) -> ee.Image:
        b2 = self.settings.variante_b2
        s2_b2 = replace(
            self.settings.sentinel2, cs_threshold=b2.cs_threshold, composite=b2.composite
        )
        if s2_b2 == self.settings.sentinel2:
            return self.annual(year)
        if year not in self._annual_b2:
            self._annual_b2[year] = sentinel2.annual_composite(self.aoi, year, s2_b2)
        return self._annual_b2[year]

    def pair_dw_crops(self, pair: YearPair) -> ee.Image:
        start, end = self.pair_period(pair)
        return confounders.dynamic_world_probs(self.aoi, start, end, prefix="dw_pair").select(
            ["dw_pair_crops"], ["dw_crops_pair"]
        )

    def pair_change(self, pair: YearPair, variant: str | None = None) -> detection.ChangeResult:
        mode = variant or self.settings.deteccion.variant_mode
        if mode in ("B2", "B2Z"):
            return self.pair_change_b2(pair, use_zones=(mode == "B2Z"))
        after = self.annual(pair.persistence_year) if pair.persistence_year else None
        return detection.detect_change(
            pre=self.annual(pair.year_from),
            post=self.annual(pair.year_to),
            slope=self.terrain.slope,
            allowed=self.allowed,
            cfg=self.settings.deteccion,
            min_obs=self.settings.calidad.min_obs,
            after=after,
            burned=self.pair_burned(pair),
            region=self.aoi,
        )

    def pair_change_b2(self, pair: YearPair, use_zones: bool | None = None) -> detection.ChangeResult:
        b2 = self.settings.variante_b2
        zc = self.settings.zonificacion
        active_zones = (
            use_zones
            if use_zones is not None
            else (self.settings.deteccion.variant_mode == "B2Z" or zc.modo == "zonas")
        )
        zones_img, n_zones = self.zone_layer if active_zones else (None, 0)
        after = self.annual_b2(pair.persistence_year) if pair.persistence_year else None
        jrc_water = (
            confounders.jrc_water_mask(b2.jrc_water_margin_m)
            if b2.jrc_water_margin_m >= 0
            else None
        )
        dw_crops = self.pair_dw_crops(pair) if b2.dw_crops_max < 1.0 else None
        hand = terrain_mod.hand(self.aoi) if b2.hand_min_m > 0 else None
        return detection.detect_change_b2(
            pre=self.annual_b2(pair.year_from),
            post=self.annual_b2(pair.year_to),
            terrain_obj=self.terrain,
            allowed=self.allowed_b2,
            cfg=b2,
            after=after,
            burned=self.pair_burned(pair),
            region=self.aoi,
            jrc_water=jrc_water,
            dw_crops=dw_crops,
            hand=hand,
            zones=zones_img,
            n_zones=n_zones,
            sigma_min_pixeles=zc.sigma_min_pixeles,
            transicion_m=zc.transicion_m,
        )

    def pair_polygon_extras(self, pair: YearPair, change: detection.ChangeResult | None = None) -> ee.Image:
        """Bandas adicionales por polígono para puntuación de forma y modelo ML (Fase 3)."""
        ch = change or self.pair_change(pair)
        rec = (
            ch.recovery
            if ch.recovery is not None
            else ee.Image.constant(0).toFloat().updateMask(ee.Image(0)).rename("recovery")
        )
        return ee.Image.cat(
            ch.ndvi_pre,
            ch.deltas.select(["dNDMI", "dMSAVI", "dNBR", "rdNDVI"]),
            terrain_mod.slope_p90(self.terrain.slope, 30),
            self.terrain.aspect,
            terrain_mod.hand(self.aoi),
            confounders.jrc_water_occurrence(),
            self.pair_dw_crops(pair),
            terrain_mod.curvature(self.terrain.elevation),
            terrain_mod.tpi(self.terrain.elevation, 90),
            rec.rename("recovery"),
        )

    # --- Factores de confusión ----------------------------------------------------------

    @staticmethod
    def pair_period(pair: YearPair) -> tuple[str, str]:
        """Periodo cubierto por los composites del par (fin exclusivo)."""
        return f"{pair.year_from}-01-01", f"{pair.year_to + 1}-01-01"

    def pair_burned(self, pair: YearPair) -> ee.Image:
        return confounders.burned(*self.pair_period(pair))

    def pair_confounders(self, pair: YearPair) -> ee.Image:
        """Bandas ``burned``, ``forest_loss`` y ``landcover`` para describir candidatos."""
        return ee.Image.cat(
            self.pair_burned(pair),
            confounders.forest_loss(pair.year_from, pair.year_to),
            confounders.landcover_class(),
        )

    # --- Eventos conocidos -------------------------------------------------------------

    def event_region(self, event: KnownEvent) -> ee.Geometry:
        radius_km = event.radius_km or self.settings.eventos.radius_km
        return ee.Geometry.Point([event.lon, event.lat]).buffer(radius_km * 1000)

    def event_composites(
        self, event: KnownEvent, windows: EventWindows
    ) -> tuple[ee.Image, ee.Image]:
        region = self.event_region(event)
        pre_start, pre_end, post_start, post_end = windows.as_iso()
        s2 = self.settings.sentinel2
        return (
            sentinel2.composite(region, pre_start, pre_end, s2),
            sentinel2.composite(region, post_start, post_end, s2),
        )

    def event_change(self, event: KnownEvent, windows: EventWindows) -> detection.ChangeResult:
        """Cambio óptico pre/post evento. Sin persistencia (no hay composite posterior fijo).

        Las ventanas de un evento suelen tener menos observaciones que un año completo, por
        eso se exige solo 1 observación limpia (se informa la cobertura para juzgarlo).
        """
        pre, post = self.event_composites(event, windows)
        region = self.event_region(event)
        return detection.detect_change(
            pre=pre,
            post=post,
            slope=terrain_mod.terrain(region).slope,
            allowed=self.allowed,
            cfg=self.settings.deteccion,
            min_obs=1,
            burned=confounders.burned(windows.pre_start.isoformat(), windows.post_end.isoformat()),
            region=region,
        )

    def event_sar_change(
        self, event: KnownEvent, windows: EventWindows
    ) -> sentinel1.SarChangeResult:
        region = self.event_region(event)
        pre_start, pre_end, post_start, post_end = windows.as_iso()
        return sentinel1.sar_change(
            region,
            (pre_start, pre_end),
            (post_start, post_end),
            terrain_mod.terrain(region).slope,
            self.settings.deteccion.slope_min_deg,
            self.settings.sentinel1,
        )

    # --- Sentinel-1 sobre el AOI -------------------------------------------------------

    def sar_change(
        self, pre: tuple[date, date], post: tuple[date, date]
    ) -> sentinel1.SarChangeResult:
        return sentinel1.sar_change(
            self.aoi,
            (pre[0].isoformat(), pre[1].isoformat()),
            (post[0].isoformat(), post[1].isoformat()),
            self.terrain.slope,
            self.settings.deteccion.slope_min_deg,
            self.settings.sentinel1,
        )
