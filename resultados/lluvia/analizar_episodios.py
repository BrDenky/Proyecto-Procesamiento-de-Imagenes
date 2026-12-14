"""Fase P7 (T27): análisis exploratorio por episodio de lluvia extrema vs par anual.

Selecciona episodios prioritarios (>= 2018) con eventos SNGR (diciembre 2023 en Intag, máximo
de 2021) más 2 episodios fuertes de control sin eventos SNGR, ejecuta análisis óptico + SAR en
ventanas cortas (60/60 d, o 90/90 d si cobertura < 50 %) y sortea una muestra independiente de
30 puntos estratificados en el episodio principal.

Uso:
    .\\.venv\\Scripts\\python.exe resultados/lluvia/analizar_episodios.py
"""

from __future__ import annotations

import csv
import json
from dataclasses import replace
from datetime import date
from typing import Any

from deslizamientos.app import services
from deslizamientos.config import PROJECT_ROOT, S2_FIRST_YEAR, EventsConfig, load_settings
from deslizamientos.domain import sngr
from deslizamientos.domain.events import bracketing_pair, event_windows
from deslizamientos.domain.precipitation import (
    episode_to_event,
    match_episodes_events,
    provenance,
)
from deslizamientos.domain.quality import classify_years, custom_pair
from deslizamientos.domain.runlog import write_run_metadata
from deslizamientos.domain.validation import (
    SampleDesign,
    Stratum,
    filter_far_from,
    samples_from_csv,
    samples_to_csv,
    samples_to_kml,
)
from deslizamientos.gee import session, stats
from deslizamientos.gee import validation as gv
from deslizamientos.gee.analysis import Analysis
from deslizamientos.gee.aoi import resolve_aoi


def _priority_pools(
    episodes, match_rows
) -> list[tuple[str, int, list[tuple[Any, dict[str, Any]]]]]:
    """Pools ordenados de episodios candidatos para cada rol exploratorio."""
    by_id = {r["episodio_id"]: r for r in match_rows}
    eligible = [
        ep for ep in episodes if ep.peak_date.year >= S2_FIRST_YEAR and ep.peak_date.year <= 2025
    ]

    dec_start, dec_end = date(2023, 12, 1), date(2023, 12, 31)
    p_dec23 = [
        (ep, by_id[ep.id])
        for ep in sorted(
            [
                ep
                for ep in eligible
                if ((ep.start <= dec_end and ep.end >= dec_start) or ep.peak_date.year == 2023)
                and by_id[ep.id]["n_eventos_sngr"] > 0
            ],
            key=lambda e: (
                e.start <= dec_end and e.end >= dec_start,
                by_id[e.id]["n_eventos_sngr"],
                e.peak_percentile,
            ),
            reverse=True,
        )
    ]

    p_2021 = [
        (ep, by_id[ep.id])
        for ep in sorted(
            [
                ep
                for ep in eligible
                if ep.peak_date.year == 2021 and by_id[ep.id]["n_eventos_sngr"] > 0
            ],
            key=lambda e: (by_id[e.id]["n_eventos_sngr"], e.peak_percentile),
            reverse=True,
        )
    ]

    p_other_sngr = [
        (ep, by_id[ep.id])
        for ep in sorted(
            [ep for ep in eligible if by_id[ep.id]["n_eventos_sngr"] > 0],
            key=lambda e: (by_id[e.id]["n_eventos_sngr"], e.peak_percentile),
            reverse=True,
        )
    ]

    controls = [
        (ep, by_id[ep.id])
        for ep in sorted(
            [ep for ep in eligible if by_id[ep.id]["n_eventos_sngr"] == 0],
            key=lambda e: (e.peak_percentile, e.peak_mm),
            reverse=True,
        )
    ]

    return [
        ("prioritario_2023", 1, p_dec23),
        ("prioritario_2021", 1, p_2021),
        ("prioritario_sngr", 1, p_other_sngr),
        ("control_sin_sngr", 2, controls),
    ]


def _resolve_windows(analysis: Analysis, ev, region):
    """Calcula ventanas 60/60 d (o 90/90 d si cobertura < 50 %) y resúmenes pre/post."""
    for days in (60, 90):
        ev_cfg = EventsConfig(
            pre_days=days, post_days=days, gap_days=5, radius_km=ev.radius_km or 10.0
        )
        windows = event_windows(ev, ev_cfg)
        pre, post = analysis.event_composites(ev, windows)
        pre_s = stats.composite_summary(pre, region)
        post_s = stats.composite_summary(post, region)
        if min(pre_s["coverage"], post_s["coverage"]) >= 0.5 or days == 90:
            return ev_cfg, windows, pre_s, post_s
    raise AssertionError("unreachable")


def main() -> None:
    settings = load_settings()
    pc = settings.precipitacion
    session.initialize(settings.gee.project)
    aoi = resolve_aoi(settings.aoi)
    services.register_aoi(aoi)
    analysis = Analysis(settings, aoi)

    covs = services.coverages(settings, aoi.key)
    qualities = classify_years(covs, settings.calidad)
    usable = [y for y, q in qualities.items() if q.value != "excluido"]

    grid = services.rain_grid(pc, aoi.key, pc.producto_principal, pc.base_inicio)
    clim = services.rain_climatology(pc, aoi.key, pc.producto_principal)
    episodes = services.rain_episodes(pc, aoi.key, start_year=S2_FIRST_YEAR)
    records = sngr.select(
        sngr.load_extract_file(settings.sngr.extract_path()),
        sngr.MASS_MOVEMENT,
        S2_FIRST_YEAR,
        2100,
    )
    match_rows = match_episodes_events(episodes, records, max_days=3, max_km=10.0)
    pools = _priority_pools(episodes, match_rows)

    selected: list[tuple[Any, dict[str, Any], str, Any, Any, Any, Any, Any, Any]] = []
    used_ids: set[str] = set()
    for role, target_n, pool in pools:
        taken = 0
        for ep, mr in pool:
            if taken >= target_n:
                break
            if ep.id in used_ids:
                continue
            ev = episode_to_event(ep)
            region = analysis.event_region(ev)
            ev_cfg, windows, pre_s, post_s = _resolve_windows(analysis, ev, region)
            if (
                pre_s["n_scenes"] == 0
                or post_s["n_scenes"] == 0
                or pre_s["coverage"] <= 0.0
                or post_s["coverage"] <= 0.0
            ):
                print(
                    f"[omitido] {role} {ep.id}: sin escenas/cobertura S2 "
                    f"(pre={pre_s['n_scenes']}/{pre_s['coverage']:.0%}, post={post_s['n_scenes']}/{post_s['coverage']:.0%})"
                )
                continue
            used_ids.add(ep.id)
            taken += 1
            selected.append((ep, mr, role, ev, region, ev_cfg, windows, pre_s, post_s))

    out_rows: list[dict[str, Any]] = []
    first_ep_bundle = None

    for idx, (ep, mr, role, ev, region, ev_cfg, windows, pre_s, post_s) in enumerate(selected):
        ch_ep = analysis.event_change(ev, windows)
        sar_ep = analysis.event_sar_change(ev, windows)
        n_s1_pre, n_s1_post = stats.sar_scene_counts(sar_ep.n_pre, sar_ep.n_post)
        st_ep = stats.change_stats(ch_ep, region, 10, ep.id)

        # Eventos SNGR dentro del radio y ventana del episodio (±3 días)
        sngr_ids = [s for s in (mr.get("sngr_ids") or "").split(";") if s]
        ep_sngr = [r for r in records if r.id in sngr_ids]
        ep_hits = gv.event_hits(ch_ep, ep_sngr, settings.sngr.buffer_m) if ep_sngr else []
        ep_eval_hits = sum(1 for h in ep_hits if h.get("evaluable"))
        ep_b_hits = sum(1 for h in ep_hits if h.get("detectado_B"))
        rand_pts = gv.random_points(region, 20, seed=42 + idx)
        ctrl_hits = gv.control_hits(ch_ep, {"azar_radio": rand_pts}, settings.sngr.buffer_m)[
            "azar_radio"
        ]
        ctrl_eval = [c for c in ctrl_hits if c.get("evaluable")]
        ctrl_rate = (
            100.0 * sum(1 for c in ctrl_eval if c.get("detectado_B")) / len(ctrl_eval)
            if ctrl_eval
            else None
        )

        # Comparación con el par anual que contiene el episodio (en la misma región circular)
        br = bracketing_pair(ep.peak_date, usable)
        pair_label = f"{br[0]}→{br[1]}" if br else "n/d"
        pair_area_km2 = None
        pair_b_hits = None
        if br:
            pair = custom_pair(br[0], br[1], qualities, usable)
            ch_pair = analysis.pair_change(pair)
            st_pair = stats.change_stats(ch_pair, region, 10, pair.label)
            pair_area_km2 = round(st_pair.total_km2, 3)
            if ep_sngr:
                ph = gv.event_hits(ch_pair, ep_sngr, settings.sngr.buffer_m)
                pair_b_hits = sum(1 for h in ph if h.get("detectado_B"))

        if first_ep_bundle is None and role == "prioritario_2023":
            first_ep_bundle = (ep, ev, region, ch_ep, windows)

        out_rows.append(
            {
                "rol": role,
                "episodio_id": ep.id,
                "inicio": ep.start.isoformat(),
                "fin": ep.end.isoformat(),
                "pico_fecha": ep.peak_date.isoformat(),
                "pico_mm": ep.peak_mm,
                "pico_percentil": ep.peak_percentile,
                "radio_km": ev.radius_km,
                "ventana_dias": ev_cfg.pre_days,
                "s2_escenas_pre": pre_s["n_scenes"],
                "s2_escenas_post": post_s["n_scenes"],
                "cobertura_pre_%": round(100 * pre_s["coverage"], 1),
                "cobertura_post_%": round(100 * post_s["coverage"], 1),
                "s1_escenas_pre": n_s1_pre,
                "s1_escenas_post": n_s1_post,
                "area_B_episodio_ha": round(st_ep.total_km2 * 100.0, 2),
                "area_A_episodio_ha": round(st_ep.variant_a_km2 * 100.0, 2),
                "eventos_sngr_n": len(ep_sngr),
                "sngr_evaluables_ep": ep_eval_hits,
                "sngr_detectados_B_ep": ep_b_hits,
                "azar_radio_B_%": None if ctrl_rate is None else round(ctrl_rate, 1),
                "par_anual": pair_label,
                "area_B_par_anual_ha": None
                if pair_area_km2 is None
                else round(pair_area_km2 * 100.0, 2),
                "sngr_detectados_B_par": pair_b_hits,
                "centroide_lat": ep.centroid_lat,
                "centroide_lon": ep.centroid_lon,
            }
        )
        print(
            f"[{role}] {ep.id}: cob {round(100 * pre_s['coverage'])}%/{round(100 * post_s['coverage'])}% "
            f"(ventana ±{ev_cfg.pre_days} d) | B={round(st_ep.total_km2 * 100, 1)} ha | "
            f"SNGR={ep_b_hits}/{len(ep_sngr)} (par {pair_label}: {pair_b_hits}/{len(ep_sngr)})"
        )

    out_csv = PROJECT_ROOT / "resultados" / "lluvia" / "episodios_analisis.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    if out_rows:
        with out_csv.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out_rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(out_rows)
    out_csv.with_suffix(".json").write_text(
        json.dumps(
            provenance(grid, clim, pc, episodios_analizados=len(out_rows), exploratorio=True),
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # Sortear muestra estratificada independiente (30 puntos) en el episodio prioritario
    sample_info = "No se sorteó muestra."
    if first_ep_bundle is not None:
        ep, ev, region, ch_ep, windows = first_ep_bundle
        slug = ep.peak_date.strftime("%Y%m%d")
        sample_stem = PROJECT_ROOT / "data" / "validacion" / f"muestra_episodio_{slug}"
        if not sample_stem.with_suffix(".csv").exists():
            # Evitar puntos cercanos a muestras previas (anti-leakage §11.4)
            excl: list[tuple[float, float]] = []
            for prev_name in ("muestra_2019_2020.csv", "muestra_confirmacion_v2_2019_2020.csv"):
                prev_csv = PROJECT_ROOT / "data" / "validacion" / prev_name
                if prev_csv.exists():
                    excl.extend(
                        (s.lat, s.lon)
                        for s in samples_from_csv(prev_csv.read_text(encoding="utf-8-sig"))
                    )
            areas = gv.stratum_areas(ch_ep, region, 10)
            n_req = {Stratum.BOTH: 10, Stratum.A_ONLY: 10, Stratum.NONE: 10}
            # Si algún estrato detectado tiene muy poca área (< 0.01 km²), reasignar a BOTH/NONE
            if areas[Stratum.A_ONLY] < 0.01:
                n_req = {Stratum.BOTH: 15, Stratum.A_ONLY: 0, Stratum.NONE: 15}
            if areas[Stratum.BOTH] < 0.01:
                n_req = {Stratum.BOTH: 0, Stratum.A_ONLY: 15, Stratum.NONE: 15}
            n_draw = {h: (k + 6 if k > 0 else 0) for h, k in n_req.items()}
            # Usar terrain sobre la región circular y quemas/confounders del periodo del episodio
            from deslizamientos.gee import confounders as conf_mod
            from deslizamientos.gee import terrain as terr_mod

            terr = terr_mod.terrain(region)
            pair_near = custom_pair(
                max(S2_FIRST_YEAR, ep.peak_date.year - 1),
                min(max(usable), max(S2_FIRST_YEAR + 1, ep.peak_date.year)),
                qualities,
                usable,
            )
            raw_samples = gv.stratified_sample(
                ch_ep,
                terr,
                conf_mod.burned(windows.pre_start.isoformat(), windows.post_end.isoformat())
                .addBands(conf_mod.forest_loss(pair_near.year_from, pair_near.year_to))
                .addBands(conf_mod.landcover_class()),
                region,
                n_draw,
                f"EP_{slug}",
                seed=2023,
                scale=10,
                block_km=5.0,
                test_fraction=0.5,
            )
            filtered, _ = filter_far_from(
                raw_samples, excl, min_distance_m=100.0, n_per_stratum=n_req, seed=2023
            )
            filtered = [
                replace(s, id=f"ep_{slug}-{i:04d}") for i, s in enumerate(filtered, start=1)
            ]
            design = SampleDesign(
                pair_label=f"EP_{slug}",
                stratum_area_km2=areas,
                n_requested=n_req,
                seed=2023,
                block_km=5.0,
                test_fraction=0.5,
            )
            sample_stem.with_suffix(".csv").write_text(samples_to_csv(filtered), encoding="utf-8")
            sample_stem.with_suffix(".kml").write_text(
                samples_to_kml(filtered, f"Episodio {ep.peak_date.isoformat()}"), encoding="utf-8"
            )
            write_run_metadata(
                sample_stem.with_suffix(".json"),
                settings,
                episodio=ep.id,
                ventanas=windows.as_iso(),
                diseno=json.loads(design.to_json()),
            )
            sample_info = f"Muestra independiente sorteada ({len(filtered)} puntos): `{sample_stem.relative_to(PROJECT_ROOT)}.csv`"
        else:
            sample_info = f"Muestra ya existente: `{sample_stem.relative_to(PROJECT_ROOT)}.csv`"

    md_lines = [
        "# Análisis exploratorio por episodio de lluvia (Fase P7 · T27)",
        "",
        "Resultados **exploratorios** con ventanas cortas antes/después alrededor de episodios extremos (`CHIRPS ≥ P95`), comparados contra el par anual correspondiente en la misma zona circular. La muestra estratificada independiente queda lista para fotointerpretación ciega.",
        "",
        f"- **Muestra del episodio:** {sample_info}",
        "",
        "| Rol | Episodio | Pico | mm (5 d) | Ventana | Cob. S2 pre/post | Área B ep. (ha) | Área B par anual (ha) | SNGR eval. ep. | SNGR ep. | SNGR par | Azar radio B (%) |",
        "|---|---|---|---:|---:|---|---:|---:|---|---|---|---:|",
    ]
    for r in out_rows:
        md_lines.append(
            f"| {r['rol']} | `{r['episodio_id']}` | {r['pico_fecha']} | {r['pico_mm']} | ±{r['ventana_dias']} d | "
            f"{r['cobertura_pre_%']}% / {r['cobertura_post_%']}% | {r['area_B_episodio_ha']} | "
            f"{r['area_B_par_anual_ha']} | {r['sngr_evaluables_ep']}/{r['eventos_sngr_n']} | "
            f"{r['sngr_detectados_B_ep']}/{r['eventos_sngr_n']} | "
            f"{r['sngr_detectados_B_par']}/{r['eventos_sngr_n']} | {r['azar_radio_B_%']} |"
        )
    out_md = PROJECT_ROOT / "resultados" / "lluvia" / "analisis_episodios.md"
    out_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"Escritos {out_csv} y {out_md}")


if __name__ == "__main__":
    main()
