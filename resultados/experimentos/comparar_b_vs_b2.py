"""Compara áreas por par y exhaustividad SNGR entre B (v1) y B2 (v2) desde la caché en disco.

No realiza peticiones nuevas a Earth Engine si la caché está completa: lee de
``resultados/precalculo/``.

Las áreas se calculan a ``ESCALA_AREAS_M`` = 10 m, la escala de las máscaras validadas (muestra y
SNGR). Con la escala de ``stats_scale`` (30 m) Earth Engine no suma las máscaras de 10 m: recalcula
la cadena a 30 m y la unidad mínima cartografiable se cuenta en píxeles de 30 m (5 px de B =
4 500 m², 8 px de B2 = 7 200 m²), lo que exagera la reducción de B2 frente a B.
Uso:
    .\\.venv\\Scripts\\python.exe resultados/experimentos/comparar_b_vs_b2.py
"""

from __future__ import annotations

import csv
from dataclasses import replace
from pathlib import Path

from deslizamientos.app import services
from deslizamientos.config import PROJECT_ROOT, load_settings
from deslizamientos.domain import sngr
from deslizamientos.domain.quality import classify_years, consecutive_pairs, usable_years
from deslizamientos.gee.aoi import resolve_aoi
from deslizamientos.precompute import CONTROL_ARGS, SNGR_LAST_YEAR

ESCALA_AREAS_M = 10


def main() -> None:
    settings = load_settings()
    settings_b2 = replace(settings, deteccion=replace(settings.deteccion, variant_mode="B2"))
    # Solo las áreas usan 10 m; el contraste SNGR ya muestrea a 10 m y conserva sus ajustes.
    area_v1 = replace(
        settings,
        deteccion=replace(settings.deteccion, stats_scale=ESCALA_AREAS_M),
        variante_b2=replace(settings.variante_b2, stats_scale=ESCALA_AREAS_M),
    )
    area_b2 = replace(area_v1, deteccion=replace(area_v1.deteccion, variant_mode="B2"))
    aoi = resolve_aoi(settings.aoi)
    services.register_aoi(aoi)

    covs = services.coverages(settings, aoi.key)
    qualities = classify_years(covs, settings.calidad)
    default_years = usable_years(qualities, include_caution=True)
    series = consecutive_pairs(qualities, overrides={y: y in default_years for y in qualities})

    pair_rows = []
    for pair in series:
        st_v1 = services.pair_stats(area_v1, aoi.key, pair)
        st_b2 = services.pair_stats(area_b2, aoi.key, pair)
        red_b = st_v1.filtered_fraction
        red_b2 = (
            max(0.0, 1.0 - st_b2.total_km2 / st_v1.variant_a_km2)
            if st_v1.variant_a_km2 > 0
            else None
        )
        pair_rows.append(
            {
                "Par": pair.label,
                "Calidad": pair.quality.value,
                "A_v1 (km²)": round(st_v1.variant_a_km2, 3),
                "B_v1 (km²)": round(st_v1.total_km2, 3),
                "B2_v2 (km²)": round(st_b2.total_km2, 3),
                "A_B2 (km²)": round(st_b2.variant_a_km2, 3),
                "Reducción B vs A_v1 (%)": None if red_b is None else round(100 * red_b, 1),
                "Reducción B2 vs A_v1 (%)": None if red_b2 is None else round(100 * red_b2, 1),
                "Cambio B2 vs B (%)": (
                    None
                    if st_v1.total_km2 <= 0
                    else round(100 * (st_b2.total_km2 - st_v1.total_km2) / st_v1.total_km2, 1)
                ),
                "Escala (m)": ESCALA_AREAS_M,
            }
        )

    out_pairs = PROJECT_ROOT / "resultados" / "variantes_B_vs_B2_por_par.csv"
    _write_csv(out_pairs, pair_rows)

    records = sngr.load_extract_file(settings.sngr.extract_path())
    buffer_m = settings.sngr.buffer_m
    sngr_rows = []
    for pair in series:
        if pair.year_from > SNGR_LAST_YEAR:
            continue
        events = tuple(sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from, pair.year_to))
        nearby = tuple(
            sngr.select(records, sngr.MASS_MOVEMENT, pair.year_from - 1, pair.year_to + 1)
        )
        hits_v1 = services.sngr_event_hits(settings, aoi.key, pair, events, buffer_m)
        ctrl_v1 = services.sngr_controls(
            settings, aoi.key, pair, events, nearby, *CONTROL_ARGS, buffer_m
        )
        hits_b2 = services.sngr_event_hits(settings_b2, aoi.key, pair, events, buffer_m)
        ctrl_b2 = services.sngr_controls(
            settings_b2, aoi.key, pair, events, nearby, *CONTROL_ARGS, buffer_m
        )

        rec_v1 = sngr.event_recall(hits_v1)
        rec_b2 = sngr.event_recall(hits_b2)
        base_v1 = {(r.variant, r.control): r for r in sngr.compare_with_baseline(hits_v1, ctrl_v1)}
        base_b2 = {(r.variant, r.control): r for r in sngr.compare_with_baseline(hits_b2, ctrl_b2)}

        b_cant = base_v1[("B", "azar_canton")]
        b_ring = base_v1[("B", "anillo_1_3km")]
        b2_cant = base_b2[("B", "azar_canton")]
        b2_ring = base_b2[("B", "anillo_1_3km")]

        sngr_rows.append(
            {
                "Par": pair.label,
                "Eventos SNGR": rec_v1.n_events,
                "Evaluables v1 / B2": f"{rec_v1.n_evaluable} / {rec_b2.n_evaluable}",
                "Exhaust. A (%)": None if rec_v1.recall_a is None else round(100 * rec_v1.recall_a, 1),
                "Exhaust. B (%)": None if rec_v1.recall_b is None else round(100 * rec_v1.recall_b, 1),
                "Exhaust. B2 (%)": None if rec_b2.recall_b is None else round(100 * rec_b2.recall_b, 1),
                "B vs cantón": f"×{round(b_cant.lift or 0, 2)} (p={b_cant.p_value:.3f})",
                "B2 vs cantón": f"×{round(b2_cant.lift or 0, 2)} (p={b2_cant.p_value:.3f})",
                "B vs anillo": f"×{round(b_ring.lift or 0, 2)} (p={b_ring.p_value:.3f})",
                "B2 vs anillo": f"×{round(b2_ring.lift or 0, 2)} (p={b2_ring.p_value:.3f})",
            }
        )

    out_sngr = PROJECT_ROOT / "resultados" / "sngr_resumen_B_vs_B2.csv"
    _write_csv(out_sngr, sngr_rows)
    print(f"Escritos {out_pairs} y {out_sngr}")


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
