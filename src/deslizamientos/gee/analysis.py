"""Fachada que arma el análisis completo a partir de la configuración.

Reúne AOI, terreno, máscara de coberturas y composites para que la app y la CLI construyan
exactamente los mismos objetos de Earth Engine con los mismos parámetros.
"""

from __future__ import annotations

from datetime import date
from functools import cached_property

import ee

from deslizamientos.config import Settings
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

    @cached_property
    def aoi(self) -> ee.Geometry:
        return self.aoi_source.to_ee()

    @cached_property
    def terrain(self) -> terrain_mod.Terrain:
        return terrain_mod.terrain(self.aoi)

    @cached_property
    def allowed(self) -> ee.Image:
        return landcover.allowed_mask(self.settings.deteccion)

    def annual(self, year: int) -> ee.Image:
        if year not in self._annual:
            self._annual[year] = sentinel2.annual_composite(self.aoi, year, self.settings.sentinel2)
        return self._annual[year]

    def pair_change(self, pair: YearPair) -> detection.ChangeResult:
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
