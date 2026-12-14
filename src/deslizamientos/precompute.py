"""``deslizamientos precalcular``: llena la caché en disco con todo lo que la app consulta.

Llama a los **mismos servicios** que la app (``deslizamientos.app.services``) con los mismos
valores por defecto, para que las huellas coincidan y la app encuentre los archivos. Si se
cambian parámetros en la barra lateral, la app calcula lo nuevo (y también lo guarda).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

from deslizamientos import store
from deslizamientos.config import PROJECT_ROOT, Settings
from deslizamientos.domain import sngr
from deslizamientos.domain.quality import classify_years, consecutive_pairs, usable_years
from deslizamientos.domain.validation import samples_from_csv

log = logging.getLogger("deslizamientos")

# Deben coincidir con los valores por defecto de las vistas.
POLYGON_ARGS = (10, 500.0, 2000)  # escala, área mínima, máximo (inventario y "Modelo vs SNGR")
CONTROL_ARGS = (1000, 20)  # círculos al azar en el cantón, círculos por evento en el anillo
SNGR_LAST_YEAR = 2023


def _timed(label: str, fn: Callable[[], Any]) -> Any:
    t0 = time.perf_counter()
    try:
        result = fn()
    except Exception as exc:  # un paso fallido no detiene el resto
        print(f"  ✗ {label}: {exc}")
        return None
    print(f"  ✓ {label} ({time.perf_counter() - t0:.0f} s)")
    return result


def run(
    settings: Settings,
    wayback: bool = True,
    audit: bool = True,
    b2: bool = True,
    lluvia: bool = True,
    b2z: bool = False,
) -> int:
    # Fuera de "streamlit run" los decoradores de caché de Streamlit avisan por cada llamada.
    logging.getLogger("streamlit").setLevel(logging.ERROR)
    from deslizamientos.app import services

    t_start = time.perf_counter()
    print(f"Precálculo en {store.STORE_DIR}", flush=True)
    services.connect(settings.gee.project)
    aoi = _timed(
        "Área de interés", lambda: services.default_aoi(settings.aoi, settings.gee.project)
    )
    if aoi is None:
        return 1
    services.register_aoi(aoi)

    covs = _timed("Cobertura por año", lambda: services.coverages(settings, aoi.key))
    if covs is None:
        return 1
    qualities = classify_years(covs, settings.calidad)
    default_years = usable_years(qualities, include_caution=True)
    overrides = {y: y in default_years for y in qualities}
    series = consecutive_pairs(qualities, overrides=overrides)
    print(f"Serie: {', '.join(p.label for p in series)}", flush=True)

    if audit:
        for year in sorted(qualities):
            _timed(
                f"Auditoría de escenas {year}",
                lambda y=year: services.scene_audit(
                    settings, aoi.key, f"{y}-01-01", f"{y + 1}-01-01"
                ),
            )

    path = settings.sngr.extract_path()
    records = sngr.load_extract_file(path) if path.exists() else []
    buffer_m = settings.sngr.buffer_m
    for pair in series:
        print(f"Par {pair.label} (v1)", flush=True)
        _timed("estadísticas", lambda p=pair: services.pair_stats(settings, aoi.key, p))
        _timed("áreas por estrato", lambda p=pair: services.stratum_areas(settings, aoi.key, p))
        for variant in ("B", "A"):
            _timed(
                f"polígonos {variant}",
                lambda p=pair, v=variant: services.candidate_features(
                    settings, aoi.key, p, *POLYGON_ARGS, v
                ),
            )
        if records and pair.year_from <= SNGR_LAST_YEAR:
            events = tuple(sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from, pair.year_to))
            nearby = tuple(
                sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from - 1, pair.year_to + 1)
            )
            _timed(
                f"eventos SNGR ({len(events)})",
                lambda p=pair, e=events: services.sngr_event_hits(
                    settings, aoi.key, p, e, buffer_m
                ),
            )
            _timed(
                "controles al azar",
                lambda p=pair, e=events, n=nearby: services.sngr_controls(
                    settings, aoi.key, p, e, n, *CONTROL_ARGS, buffer_m
                ),
            )

    if b2:
        settings_b2 = replace(
            settings, deteccion=replace(settings.deteccion, variant_mode="B2")
        )
        for pair in series:
            print(f"Par {pair.label} (B2)", flush=True)
            _timed("estadísticas B2", lambda p=pair: services.pair_stats(settings_b2, aoi.key, p))
            _timed(
                "áreas por estrato B2",
                lambda p=pair: services.stratum_areas(settings_b2, aoi.key, p),
            )
            _timed(
                "polígonos B2",
                lambda p=pair: services.candidate_features(
                    settings_b2, aoi.key, p, *POLYGON_ARGS, "B2"
                ),
            )
            if records and pair.year_from <= SNGR_LAST_YEAR:
                events = tuple(
                    sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from, pair.year_to)
                )
                nearby = tuple(
                    sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from - 1, pair.year_to + 1)
                )
                _timed(
                    f"eventos SNGR B2 ({len(events)})",
                    lambda p=pair, e=events: services.sngr_event_hits(
                        settings_b2, aoi.key, p, e, buffer_m
                    ),
                )
                _timed(
                    "controles al azar B2",
                    lambda p=pair, e=events, n=nearby: services.sngr_controls(
                        settings_b2, aoi.key, p, e, n, *CONTROL_ARGS, buffer_m
                    ),
                )

    if b2z and settings.zonificacion.path().exists():
        import json

        settings_b2z = replace(
            settings,
            deteccion=replace(settings.deteccion, variant_mode="B2Z"),
            zonificacion=replace(settings.zonificacion, modo="zonas"),
        )
        z_out_dir = PROJECT_ROOT / "resultados" / "zonificacion"
        z_out_dir.mkdir(parents=True, exist_ok=True)
        for pair in series:
            print(f"Par {pair.label} (B2Z)", flush=True)
            _timed("estadísticas B2Z", lambda p=pair: services.pair_stats(settings_b2z, aoi.key, p))
            _timed(
                "áreas por estrato B2Z",
                lambda p=pair: services.stratum_areas(settings_b2z, aoi.key, p),
            )
            _timed(
                "polígonos B2Z",
                lambda p=pair: services.candidate_features(
                    settings_b2z, aoi.key, p, *POLYGON_ARGS, "B2Z"
                ),
            )

            def _save_pair_sigmas(p=pair):
                from deslizamientos.gee import detection as gee_det

                rows_b2z = services.pair_zone_sigmas_table(settings_b2z, aoi.key, p)
                (z_out_dir / f"sigmas_{p.year_from}_{p.year_to}_B2Z.json").write_text(
                    json.dumps(
                        {"par": p.label, "variante": "B2Z", "sigmas": rows_b2z},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                analysis_b2 = services._analysis(services._pair_settings(settings_b2z, "B2"), aoi.key)
                rows_b2 = gee_det.pair_zone_sigmas(
                    analysis_b2.annual_b2(p.year_from),
                    analysis_b2.annual_b2(p.year_to),
                    analysis_b2.terrain.slope,
                    analysis_b2.aoi,
                    settings_b2z.variante_b2.min_obs,
                    zones=None,
                    n_zones=0,
                    min_pixels=settings_b2z.zonificacion.sigma_min_pixeles,
                )
                (z_out_dir / f"sigmas_{p.year_from}_{p.year_to}_B2.json").write_text(
                    json.dumps(
                        {"par": p.label, "variante": "B2", "sigmas": rows_b2},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

            _timed("sigmas B2/B2Z por par", _save_pair_sigmas)
            if records and pair.year_from <= SNGR_LAST_YEAR:
                events = tuple(
                    sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from, pair.year_to)
                )
                nearby = tuple(
                    sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from - 1, pair.year_to + 1)
                )
                _timed(
                    f"eventos SNGR B2Z ({len(events)})",
                    lambda p=pair, e=events: services.sngr_event_hits(
                        settings_b2z, aoi.key, p, e, buffer_m
                    ),
                )
                _timed(
                    "controles al azar B2Z",
                    lambda p=pair, e=events, n=nearby: services.sngr_controls(
                        settings_b2z, aoi.key, p, e, n, *CONTROL_ARGS, buffer_m
                    ),
                )

    if lluvia:
        pc = settings.precipitacion
        for prod in filter(None, (pc.producto_principal, pc.producto_control)):
            cid = services._rain_product_collection(prod)
            for year in range(pc.base_inicio, date.today().year):
                _timed(
                    f"lluvia {prod} {year}",
                    lambda p=prod, c=cid, y=year: services._rain_grid_year_disk(
                        p, c, aoi.key, pc.margen_grilla_km, y
                    ),
                )
            _timed(
                f"climatología {prod}",
                lambda p=prod: services.rain_climatology(pc, aoi.key, p),
            )
        _timed("episodios de lluvia", lambda: services.rain_episodes(pc, aoi.key))
        if records:
            ev_mm = tuple(sngr.select(records, sngr.MASS_MOVEMENT, 2010, 2100))
            _timed(
                "lluvia en eventos SNGR",
                lambda ev=ev_mm: services.rain_at_events(pc, aoi.key, ev),
            )

    if wayback:
        _precompute_wayback(services, series, settings, aoi.key)
    print(f"Listo en {(time.perf_counter() - t_start) / 60:.1f} min. Archivos: {store.summary()}")
    return 0


def _precompute_wayback(services, series, settings, aoi_key) -> None:
    """Imágenes para etiquetar cada punto de las muestras existentes.

    Fechas de captura Wayback, las dos imágenes fijas que la pantalla propone por defecto
    (antes/después) y las miniaturas Sentinel-2 del par: así el etiquetado no espera a la red.
    """
    from deslizamientos.imagery import wayback as wb

    folder = PROJECT_ROOT / "data" / "validacion"
    year_now = date.today().year
    for csv_path in sorted(folder.glob("muestra_*_*.csv")):
        if csv_path.stem.endswith("_revision2"):
            continue
        try:
            y0, y1 = (int(x) for x in csv_path.stem.split("_")[-2:])
        except ValueError:
            continue
        pair = next((p for p in series if p.year_from == y0 and p.year_to == y1), None)
        if pair is None:
            continue
        samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
        t0 = time.perf_counter()

        def fetch(s, y0=y0, y1=y1, pair=pair):
            lat, lon = round(s.lat, 6), round(s.lon, 6)
            try:
                caps = [
                    c
                    for c in services.wayback_captures(lat, lon, y0 - 3, year_now)
                    if c.resolution_m <= 1.2
                ]
                if caps:
                    before, after = wb.default_pair(caps, y0, y1)
                    for cap in {before or caps[0], after or caps[-1]}:
                        services.wayback_snapshot(cap.release.tile_url, lat, lon)
                services.thumbnail_images(settings, aoi_key, pair, lat, lon)
                return True
            except Exception:  # red caída: ese punto se consultará al etiquetar
                return False

        with ThreadPoolExecutor(max_workers=4) as pool:
            ok = sum(pool.map(fetch, samples))
        print(
            f"  ✓ Imágenes para etiquetar {Path(csv_path).name}: {ok}/{len(samples)} puntos "
            f"({time.perf_counter() - t0:.0f} s)"
        )
