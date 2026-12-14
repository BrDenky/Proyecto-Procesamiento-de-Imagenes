"""Línea de comandos para corridas reproducibles por lotes (sin interfaz gráfica).

Ejemplos::

    deslizamientos cobertura
    deslizamientos pares --salida resultados/resumen_pares.csv
    deslizamientos exportar --desde 2020 --hasta 2021 --formato SHP
    deslizamientos auditoria --anio 2020
    deslizamientos muestra --desde 2019 --hasta 2020
    deslizamientos validar --muestra data/validacion/muestra_2019_2020.csv
"""

from __future__ import annotations

import argparse
import csv
import logging
import sys
from pathlib import Path

from deslizamientos.config import Settings, load_settings
from deslizamientos.domain.quality import classify_years, consecutive_pairs, custom_pair

log = logging.getLogger("deslizamientos")


def _bootstrap(args: argparse.Namespace):
    from deslizamientos.gee import session
    from deslizamientos.gee.analysis import Analysis
    from deslizamientos.gee.aoi import resolve_aoi

    settings: Settings = load_settings(args.config)
    if args.proyecto:
        settings = settings.with_project(args.proyecto)
    session.initialize(settings.gee.project, interactive_auth=True)
    aoi = resolve_aoi(settings.aoi)
    log.info("AOI: %s", aoi.description)
    return settings, Analysis(settings, aoi)


def _coverage(analysis, settings):
    from deslizamientos.gee import stats

    covs = stats.year_coverages(analysis, settings.periodo.years)
    return covs, classify_years(covs, settings.calidad)


def cmd_cobertura(args: argparse.Namespace) -> int:
    settings, analysis = _bootstrap(args)
    covs, qualities = _coverage(analysis, settings)
    print(f"{'Año':<6}{'Escenas':>8}{'≥1 obs':>9}{'≥N obs':>9}  Calidad")
    for c in covs:
        print(
            f"{c.year:<6}{c.n_scenes:>8}{c.coverage_any:>9.1%}{c.coverage_min_obs:>9.1%}  "
            f"{qualities[c.year].value}"
        )
    return 0


def cmd_pares(args: argparse.Namespace) -> int:
    from deslizamientos.gee import stats

    settings, analysis = _bootstrap(args)
    _, qualities = _coverage(analysis, settings)
    rows = []
    for pair in consecutive_pairs(qualities, include_caution=not args.solo_confiables):
        log.info("Calculando %s…", pair.label)
        result = stats.change_stats(
            analysis.pair_change(pair), analysis.aoi, settings.deteccion.stats_scale, pair.label
        )
        rows.append({**result.as_row(), "Calidad": pair.quality.value})
        print(f"{pair.label}: {result.total_km2:.2f} km² candidatos")

    if args.salida and rows:
        out = Path(args.salida)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(f"Resumen guardado en {out}")
    return 0


def cmd_exportar(args: argparse.Namespace) -> int:
    from deslizamientos.gee import export

    settings, analysis = _bootstrap(args)
    _, qualities = _coverage(analysis, settings)
    pair = custom_pair(args.desde, args.hasta, qualities, list(qualities))
    fc = export.candidate_polygons(
        analysis.pair_change(pair),
        analysis.terrain,
        analysis.aoi,
        pair.label,
        args.escala,
        args.area_minima,
    )
    task = export.export_vectors_to_drive(
        fc, f"deslizamientos_candidatos_{pair.year_from}_{pair.year_to}", args.carpeta, args.formato
    )
    print(f"Tarea iniciada en Earth Engine: {task.description} ({task.id})")
    return 0


def cmd_auditoria(args: argparse.Namespace) -> int:
    from deslizamientos.domain.runlog import write_run_metadata
    from deslizamientos.gee import audit

    settings, analysis = _bootstrap(args)
    rows = audit.scene_audit(
        analysis.aoi, f"{args.anio}-01-01", f"{args.anio + 1}-01-01", settings.sentinel2
    )
    out = Path(args.salida or f"resultados/auditoria_escenas_{args.anio}.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["id"])
        writer.writeheader()
        writer.writerows(rows)
    write_run_metadata(out.with_suffix(".json"), settings, anio=args.anio, escenas=len(rows))
    accepted = sum(r["aceptada"] for r in rows)
    print(f"{args.anio}: {len(rows)} escenas tocan el AOI, {accepted} aceptadas. Guardado en {out}")
    return 0


def _excluded_points(paths: list[str]) -> list[tuple[float, float]]:
    from deslizamientos.domain.validation import samples_from_csv

    points: list[tuple[float, float]] = []
    for path in paths:
        csv_path = Path(path)
        if not csv_path.exists():
            raise SystemExit(f"No existe la muestra a excluir: {csv_path}")
        points += [(s.lat, s.lon) for s in samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))]
    return points


def cmd_muestra(args: argparse.Namespace) -> int:
    import json
    from dataclasses import replace

    from deslizamientos.domain.runlog import write_run_metadata
    from deslizamientos.domain.validation import (
        SampleDesign,
        Stratum,
        filter_far_from,
        samples_to_csv,
        samples_to_kml,
    )
    from deslizamientos.gee import validation as gv

    prefijo = getattr(args, "prefijo", "muestra") or "muestra"
    variante = getattr(args, "variante", "B") or "B"
    stem = Path(args.carpeta) / f"{prefijo}_{args.desde}_{args.hasta}"
    existing = stem.with_suffix(".csv")
    if existing.exists() and not args.sobrescribir:
        from deslizamientos.domain.validation import labeling_progress, samples_from_csv

        progress = labeling_progress(samples_from_csv(existing.read_text(encoding="utf-8-sig")))
        print(
            f"Ya existe {existing} ({progress}). No se sobrescribe: use --sobrescribir "
            "o --carpeta para guardarla en otro lugar."
        )
        return 1

    settings, analysis = _bootstrap(args)
    if variante == "B2" and settings.deteccion.variant_mode != "B2":
        from deslizamientos.gee.analysis import Analysis

        settings = replace(settings, deteccion=replace(settings.deteccion, variant_mode="B2"))
        analysis = Analysis(settings, analysis.aoi_source)
    _, qualities = _coverage(analysis, settings)
    pair = custom_pair(args.desde, args.hasta, qualities, list(qualities))
    change = analysis.pair_change(pair, variant=variante)
    n = {Stratum.BOTH: args.n_ab, Stratum.A_ONLY: args.n_a, Stratum.NONE: args.n_ninguna}
    excluded = _excluded_points(getattr(args, "excluir", None) or [])
    min_dist = float(getattr(args, "distancia_min", 100.0) or 0.0)
    # Con exclusión se sortean puntos de más y luego se recorta cada estrato a lo pedido.
    n_draw = (
        {h: (k + max(5, k // 5) if k else 0) for h, k in n.items()} if excluded else n
    )
    log.info("Sorteando %s puntos (%s) en %s…", sum(n_draw.values()), variante, pair.label)
    samples = gv.stratified_sample(
        change,
        analysis.terrain,
        analysis.pair_confounders(pair),
        analysis.aoi,
        n_draw,
        pair.label,
        seed=args.semilla,
        block_km=args.bloque_km,
        test_fraction=args.fraccion_prueba,
    )
    if excluded:
        samples, dropped = filter_far_from(samples, excluded, min_dist, n, seed=args.semilla)
        print(
            f"Excluidos {dropped} puntos a menos de {min_dist:.0f} m de {len(excluded)} puntos "
            "ya etiquetados."
        )
    if prefijo != "muestra":
        tag = prefijo.removeprefix("muestra_")
        samples = [replace(s, id=f"{tag}-{s.id}") for s in samples]
    scale = (
        settings.variante_b2.stats_scale
        if variante == "B2"
        else settings.deteccion.stats_scale
    )
    design = SampleDesign(
        pair_label=pair.label,
        stratum_area_km2=gv.stratum_areas(change, analysis.aoi, scale),
        n_requested=n,
        seed=args.semilla,
        block_km=args.bloque_km,
        test_fraction=args.fraccion_prueba,
    )
    stem.parent.mkdir(parents=True, exist_ok=True)
    stem.with_suffix(".csv").write_text(samples_to_csv(samples), encoding="utf-8")
    stem.with_suffix(".kml").write_text(
        samples_to_kml(samples, f"Muestra {pair.label}"), encoding="utf-8"
    )
    write_run_metadata(stem.with_suffix(".json"), settings, diseno=json.loads(design.to_json()))
    print(f"{len(samples)} puntos guardados en {stem.with_suffix('.csv')} (+ .kml y .json)")
    return 0


def cmd_validar(args: argparse.Namespace) -> int:
    from deslizamientos.domain.validation import (
        SampleDesign,
        bootstrap_intervals,
        evaluate,
        predict_a,
        predict_b,
        samples_from_csv,
    )

    csv_path = Path(args.muestra)
    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    json_path = csv_path.with_suffix(".json")
    design = (
        SampleDesign.from_json(json_path.read_text(encoding="utf-8"))
        if json_path.exists()
        else None
    )
    areas = design.stratum_area_km2 if design else None
    split = None if args.particion == "todas" else args.particion

    from deslizamientos.domain.runlog import read_method_differences

    diffs = read_method_differences(json_path, load_settings(args.config))
    if diffs:
        print(f"⚠ El método cambió desde que se sorteó la muestra ({len(diffs)} parámetros):")
        for d in diffs:
            print(f"   {d}")
        print("  Las métricas de A y B solo son válidas con el método original.")
    print(f"Partición: {args.particion} · ponderado por área: {'sí' if areas else 'no'}")
    print(f"{'Variante':<10}{'n':>5}{'Precisión':>11}{'Exhaust.':>10}{'F1':>8}{'MCC':>8}")
    for name, predictor in (("A", predict_a), ("B", predict_b)):
        ev = evaluate(samples, predictor, areas, split)
        m = ev.weighted or ev.counts

        def fmt(v):
            return "  n/d" if v is None else f"{v:.3f}"

        print(
            f"{name:<10}{ev.n_labeled:>5}{fmt(m.precision):>11}{fmt(m.recall):>10}{fmt(m.f1):>8}{fmt(m.mcc):>8}"
        )
        ci = bootstrap_intervals(samples, predictor, areas, split)
        if ci["f1"]:
            print(f"   F1 IC95%: {ci['f1'][0]:.3f} – {ci['f1'][1]:.3f}")
        if ev.missing_strata:
            print("   estratos sin etiquetas:", ", ".join(h.label for h in ev.missing_strata))

    from deslizamientos.domain import agreement

    review = (
        Path(args.revision2)
        if args.revision2
        else csv_path.with_name(f"{csv_path.stem}_revision2.csv")
    )
    if review.exists():
        second = agreement.parse_second_labels(review.read_text(encoding="utf-8-sig"))
        for name, ag in agreement.agreement_report(samples, second).items():
            kappa = "n/d" if ag.kappa is None else f"{ag.kappa:.3f}"
            print(f"Kappa ({name.replace('_', ' ')}): {kappa} · n={ag.n} · {ag.strength}")
    else:
        ids = agreement.double_review_ids(samples)
        print(
            f"Sin segunda revisión ({review.name}): faltan {len(ids)} puntos por doble etiquetado."
        )
    return 0


def cmd_sngr_extraer(args: argparse.Namespace) -> int:
    from deslizamientos.domain import sngr
    from deslizamientos.domain.events import events_to_csv

    settings: Settings = load_settings(args.config)
    text, counts = sngr.extract_from_base(Path(args.base).read_bytes(), settings.sngr.canton)
    out = settings.sngr.extract_path()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    records = sngr.load_extract(text)
    mm = sngr.select(records)
    print(
        f"{counts['total']} registros nacionales → {counts['canton']} en {settings.sngr.canton} "
        f"({counts['sin_fecha']} sin fecha, {counts['sin_coordenadas']} sin coordenadas). "
        f"Guardado en {out}"
    )
    by_year: dict[int, int] = {}
    for r in mm:
        by_year[r.date.year] = by_year.get(r.date.year, 0) + 1
    print("Movimientos en masa por año:", dict(sorted(by_year.items())))
    if args.eventos:
        events_path = Path(args.eventos)
        events = sngr.known_events(mm)
        events_path.write_text(events_to_csv(events), encoding="utf-8")
        print(f"{len(events)} eventos (≥ 2017) escritos en {events_path}")
    return 0


def cmd_sngr(args: argparse.Namespace) -> int:
    from deslizamientos.domain import sngr
    from deslizamientos.domain.runlog import write_run_metadata
    from deslizamientos.domain.validation import samples_from_csv
    from deslizamientos.gee import validation as gv

    settings, analysis = _bootstrap(args)
    records = sngr.load_extract_file(settings.sngr.extract_path())
    carpeta = Path(args.carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)

    # 1) Cruce 1:1 con la muestra de validación del par.
    muestra = Path(args.muestra or f"data/validacion/muestra_{args.desde}_{args.hasta}.csv")
    if muestra.exists():
        samples = samples_from_csv(muestra.read_text(encoding="utf-8-sig"))
        rows = sngr.match_samples(
            samples,
            records,
            args.desde,
            args.hasta,
            settings.sngr.buffer_m,
            settings.sngr.fire_buffer_m,
        )
        out = carpeta / f"sngr_vs_muestra_{args.desde}_{args.hasta}.csv"
        out.write_text(sngr.rows_to_csv(rows, sngr.MATCH_COLUMNS), encoding="utf-8")
        ref = {
            k: sum(r["referencia_sngr"] == k for r in rows)
            for k in ("deslizamiento", "incendio", "sin_registro")
        }
        print(
            f"Cruce 1:1 de {len(rows)} puntos con la SNGR ({args.desde}–{args.hasta}): {ref}. → {out}"
        )
    else:
        print(f"(No se encontró {muestra}: se omite el cruce 1:1.)")

    # 2) Exhaustividad sobre los eventos SNGR del periodo.
    _, qualities = _coverage(analysis, settings)
    pair = custom_pair(args.desde, args.hasta, qualities, list(qualities))
    events = sngr.select(records, sngr.MASS_MOVEMENT, args.desde, args.hasta)
    hits = gv.event_hits(analysis.pair_change(pair), events, settings.sngr.buffer_m)
    out = carpeta / f"sngr_eventos_detectados_{args.desde}_{args.hasta}.csv"
    out.write_text(sngr.rows_to_csv(hits), encoding="utf-8")
    write_run_metadata(out.with_suffix(".json"), settings, par=pair.label, eventos=len(events))
    rec = sngr.event_recall(hits)

    def pct(v):
        return "n/d" if v is None else f"{v:.0%}"

    print(
        f"{pair.label}: {rec.n_events} eventos SNGR, {rec.n_evaluable} con datos válidos. "
        f"Detectados por A: {rec.hits_a} ({pct(rec.recall_a)}) · por B: {rec.hits_b} ({pct(rec.recall_b)}). → {out}"
    )

    # 3) Línea base al azar: ¿se detectan los eventos más que círculos cualquiera?
    if args.n_azar or args.n_anillo:
        change = analysis.pair_change(pair)
        nearby = sngr.select(records, sngr.MASS_MOVEMENT, args.desde - 1, args.hasta + 1)
        points = {}
        if args.n_azar:
            points["azar_canton"] = gv.random_points(analysis.aoi, args.n_azar, args.semilla)
        if args.n_anillo:
            points["anillo_1_3km"] = sngr.ring_points(
                events, nearby, args.n_anillo, seed=args.semilla
            )
        controls = gv.control_hits(change, points, settings.sngr.buffer_m)
        rows = [r.as_dict() for r in sngr.compare_with_baseline(hits, controls)]
        base_out = carpeta / f"sngr_linea_base_{args.desde}_{args.hasta}.csv"
        base_out.write_text(sngr.rows_to_csv(rows), encoding="utf-8")
        for r in rows:
            print(
                f"  {r['variante']} vs {r['control']}: eventos {r['tasa_eventos_%']}% "
                f"({r['eventos_detectados']}/{r['eventos_evaluables']}) · azar {r['tasa_azar_%']}% "
                f"({r['control_detectados']}/{r['control_evaluables']}) · ×{r['veces_sobre_azar']} "
                f"· p={r['p_fisher']}"
            )
        print(f"  → {base_out}")
    return 0


def cmd_enriquecer(args: argparse.Namespace) -> int:
    from deslizamientos.domain.validation import samples_from_csv, samples_to_csv
    from deslizamientos.gee import validation as gv

    csv_path = Path(args.muestra)
    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    settings, analysis = _bootstrap(args)
    _, qualities = _coverage(analysis, settings)
    series = consecutive_pairs(qualities, include_caution=True)
    pair = custom_pair(args.desde, args.hasta, qualities, list(qualities))
    log.info("Enriqueciendo %d puntos de %s en Earth Engine…", len(samples), csv_path.name)
    enriched = gv.enrich_samples(analysis, pair, series, samples, scale=args.escala)
    csv_path.write_text(samples_to_csv(enriched), encoding="utf-8")
    print(f"{len(enriched)} puntos enriquecidos en {csv_path}")
    return 0


def cmd_precalcular(args: argparse.Namespace) -> int:
    from deslizamientos import precompute

    settings: Settings = load_settings(args.config)
    if args.proyecto:
        settings = settings.with_project(args.proyecto)
    return precompute.run(
        settings,
        wayback=not args.sin_wayback,
        audit=not args.sin_auditoria,
        lluvia=not args.sin_lluvia,
        b2z=args.b2z,
    )


def _rain_setup(args: argparse.Namespace, *, connect_gee: bool = False):
    from dataclasses import replace

    from deslizamientos.app import services
    from deslizamientos.gee import session
    from deslizamientos.gee.aoi import resolve_aoi

    logging.getLogger("streamlit").setLevel(logging.ERROR)
    settings: Settings = load_settings(args.config)
    if args.proyecto:
        settings = settings.with_project(args.proyecto)
    pc = settings.precipitacion
    if getattr(args, "producto", None):
        prod = args.producto
        ctrl = "" if pc.producto_control == prod else pc.producto_control
        pc = replace(pc, producto_principal=prod, producto_control=ctrl)
    if getattr(args, "percentil", None) is not None:
        pc = replace(pc, percentil_episodio=float(args.percentil))
    if getattr(args, "ventana", None) is not None:
        win = int(args.ventana)
        wins = pc.ventanas_dias if win in pc.ventanas_dias else tuple(sorted({*pc.ventanas_dias, win}))
        pc = replace(pc, ventanas_dias=wins, ventana_episodio_dias=win)

    aoi = resolve_aoi(settings.aoi)
    services.register_aoi(aoi)
    if connect_gee or (
        services.rain_grid is services._UNPATCHED_RAIN_GRID
        and not services.rain_cache_ready(pc, aoi.key, tuple(range(pc.base_inicio, pc.base_fin + 1)))
    ):
        session.initialize(settings.gee.project, interactive_auth=True)
    return settings, pc, aoi, services


def _write_csv_with_provenance(
    out_csv: Path,
    rows: list[dict],
    grid,
    clim,
    cfg,
    **extra,
) -> None:
    import json

    from deslizamientos.domain.precipitation import provenance

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0]) if rows else ["sin_filas"]
    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        if rows:
            w.writerows(rows)
    meta = provenance(grid, clim, cfg, filas=len(rows), **extra)
    out_csv.with_suffix(".json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def cmd_lluvia_descargar(args: argparse.Namespace) -> int:
    from datetime import date

    from deslizamientos.gee import precipitation as gee_precip

    settings, pc, aoi, services = _rain_setup(args, connect_gee=True)
    del settings
    products = [args.producto] if args.producto else list(filter(None, (pc.producto_principal, pc.producto_control)))
    y0 = args.desde if args.desde is not None else pc.base_inicio
    y1 = args.hasta if args.hasta is not None else date.today().year

    for prod in products:
        grid = services.rain_grid(pc, aoi.key, prod, y0, y1)
        clim = services.rain_climatology(pc, aoi.key, prod)
        latest = gee_precip.latest_date(prod)
        prov_txt = f" · provisional desde {grid.provisional_from}" if grid.provisional_from else ""
        print(
            f"{prod}: {grid.dates[0]} → {grid.dates[-1]} ({grid.values.shape[1]}×{grid.values.shape[2]} píxeles, "
            f"última imagen EE: {latest}, base climatológica {clim.base[0]}–{clim.base[1]}{prov_txt})"
        )
    return 0


def cmd_lluvia_resumen(args: argparse.Namespace) -> int:
    import json
    from datetime import date

    from deslizamientos.domain.precipitation import (
        annual_summary,
        monthly_climatology_table,
        pixel_mask_for_aoi,
        product_agreement,
        provenance,
    )

    _, pc, aoi, services = _rain_setup(args, connect_gee=False)
    prod = args.producto or pc.producto_principal
    y1 = date.today().year
    grid = services.rain_grid(pc, aoi.key, prod, pc.base_inicio, y1)
    clim = services.rain_climatology(pc, aoi.key, prod)
    mask = pixel_mask_for_aoi(grid, aoi.geojson)
    out_dir = Path(args.carpeta)
    out_dir.mkdir(parents=True, exist_ok=True)

    df_ann = annual_summary(grid, clim, mask, tuple(range(pc.base_inicio, y1 + 1)), pc.ventana_episodio_dias)
    ann_path = out_dir / "resumen_anual.csv"
    df_ann.to_csv(ann_path, index=False)
    ann_path.with_suffix(".json").write_text(
        json.dumps(provenance(grid, clim, pc, filas=len(df_ann)), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    df_mon = monthly_climatology_table(clim, mask)
    mon_path = out_dir / "climatologia_mensual.csv"
    df_mon.to_csv(mon_path, index=False)
    mon_path.with_suffix(".json").write_text(
        json.dumps(provenance(grid, clim, pc, filas=len(df_mon)), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if pc.producto_control and pc.producto_control != prod:
        ctrl = pc.producto_control
        grid_c = services.rain_grid(pc, aoi.key, ctrl, pc.base_inicio, y1)
        clim_c = services.rain_climatology(pc, aoi.key, ctrl)
        mask_c = pixel_mask_for_aoi(grid_c, aoi.geojson)
        agree = product_agreement(
            grid,
            grid_c,
            mask,
            mask_c,
            pc.ventana_episodio_dias,
            clim_a=clim,
            clim_b=clim_c,
            percentile=pc.percentil_episodio,
            min_pixels_a=pc.min_pixeles_episodio,
            min_pixels_b=1,
            merge_gap_days=pc.separacion_episodios_dias,
        )
        _write_csv_with_provenance(
            out_dir / "acuerdo_productos.csv",
            [agree],
            grid,
            clim,
            pc,
            producto_control=ctrl,
        )
        print(
            f"Acuerdo {prod} vs {ctrl} ({pc.ventana_episodio_dias} d): r={agree['pearson']}, "
            f"rho={agree['spearman']}, cociente={agree['cociente_b_sobre_a']}"
        )

    print(f"Resumen escrito en {out_dir}")
    return 0


def cmd_lluvia_episodios(args: argparse.Namespace) -> int:
    import json
    from datetime import date

    from deslizamientos.domain import sngr
    from deslizamientos.domain.precipitation import (
        detect_episodes,
        match_episodes_events,
        pixel_mask_for_aoi,
        provenance,
    )

    settings, pc, aoi, services = _rain_setup(args, connect_gee=False)
    prod = args.producto or pc.producto_principal
    grid = services.rain_grid(pc, aoi.key, prod, args.desde, date.today().year)
    clim = services.rain_climatology(pc, aoi.key, prod)
    mask = pixel_mask_for_aoi(grid, aoi.geojson)
    min_px = pc.min_pixeles_episodio if prod == pc.producto_principal else 1
    episodes = detect_episodes(
        grid,
        clim,
        pc.ventana_episodio_dias,
        pc.percentil_episodio,
        min_px,
        pc.separacion_episodios_dias,
        aoi_mask=mask,
    )
    records = (
        sngr.select(
            sngr.load_extract_file(settings.sngr.extract_path()),
            sngr.MASS_MOVEMENT,
            args.desde,
            2100,
        )
        if settings.sngr.extract_path().exists()
        else []
    )
    rows = match_episodes_events(episodes, records, max_days=3, max_km=10.0)
    out_csv = Path(args.carpeta) / f"episodios_{prod}.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    if rows:
        with out_csv.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
    else:
        out_csv.write_text("episodio_id,inicio,fin,pico_fecha,pico_mm,pico_percentil,n_pixeles_max,area_km2,centroide_lat,centroide_lon,n_eventos_sngr,sngr_ids,dist_min_km\n", encoding="utf-8")
    out_csv.with_suffix(".json").write_text(
        json.dumps(
            provenance(grid, clim, pc, episodios=len(episodes), eventos_sngr_considerados=len(records)),
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    with_sngr = sum(1 for r in rows if r["n_eventos_sngr"] > 0)
    print(f"{len(episodes)} episodios {prod} (≥ P{pc.percentil_episodio:g}, {with_sngr} con eventos SNGR) -> {out_csv}")
    return 0


def cmd_lluvia_eventos(args: argparse.Namespace) -> int:
    import statistics

    from deslizamientos.domain import sngr
    from deslizamientos.domain.precipitation import event_vs_control_auc, rain_at_many

    settings, pc, aoi, services = _rain_setup(args, connect_gee=False)
    extract_path = settings.sngr.extract_path()
    records = tuple(sngr.select(sngr.load_extract_file(extract_path), sngr.MASS_MOVEMENT, args.desde, args.hasta))
    tol = pc.tolerancia_evento_dias if args.tolerancia is None else int(args.tolerancia)
    rows = services.rain_at_events(pc, aoi.key, records, tolerance_days=tol)

    prod = pc.producto_principal
    y0 = max(pc.base_inicio, args.desde - 1)
    y1 = args.hasta
    grid = services.rain_grid(pc, aoi.key, prod, y0, y1)
    clim = services.rain_climatology(pc, aoi.key, prod)
    out_csv = Path(args.carpeta) / "lluvia_eventos_sngr.csv"
    _write_csv_with_provenance(
        out_csv,
        rows,
        grid,
        clim,
        pc,
        tolerancia_dias=tol,
        producto_control=pc.producto_control,
    )

    col_5d = f"{prod}_5d_mm"
    col_pct = f"{prod}_5d_pct"
    vals_5d = [r[col_5d] for r in rows if r.get(col_5d) is not None]
    pcts_5d = [r[col_pct] for r in rows if r.get(col_pct) is not None]
    med = statistics.median(vals_5d) if vals_5d else float("nan")
    over_80 = 100.0 * sum(1 for p in pcts_5d if p > 80.0) / len(pcts_5d) if pcts_5d else float("nan")
    auc_info = event_vs_control_auc(grid, clim, records, window=5)
    print(
        f"Eventos SNGR ({len(rows)}): mediana {prod} 5 d (tol=±{tol} d) = {med:.1f} mm · "
        f"{over_80:.1f} % > P80 · AUC(5 d, tol=0)={auc_info['auc_global']} "
        f"(dic–may={auc_info['auc_dic_may']}, med_tol0={auc_info['median_event_mm']} mm) -> {out_csv}"
    )
    # También validar rain_at_many sin tolerancia para uso silencioso de pylint/ruff
    del rain_at_many
    return 0


def cmd_lluvia_muestra(args: argparse.Namespace) -> int:
    from dataclasses import replace

    from deslizamientos.domain.precipitation import pair_rain_summary, rolling_sum
    from deslizamientos.domain.validation import samples_from_csv, samples_to_csv

    _, pc, aoi, services = _rain_setup(args, connect_gee=False)
    csv_path = Path(args.muestra)
    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    prod = args.producto or pc.producto_principal
    win = pc.ventana_episodio_dias
    grid = services.rain_grid(pc, aoi.key, prod, args.desde, args.hasta)
    clim = services.rain_climatology(pc, aoi.key, prod)
    acc_cache = rolling_sum(grid.values, win)

    enriched = []
    for s in samples:
        pr_sum = pair_rain_summary(
            grid, clim, s.lat, s.lon, args.desde, args.hasta, win, _acc_cache=acc_cache
        )
        attrs = dict(s.attrs)
        attrs["rain5_max_pair"] = pr_sum["max_acc_mm"]
        attrs["rain5_pct_max_pair"] = pr_sum["max_percentile"]
        attrs["rain_days_p95_pair"] = pr_sum["days_over_p95"]
        attrs["rain_anom_pair"] = pr_sum["anomaly_pct"]
        enriched.append(replace(s, attrs=attrs))

    csv_path.write_text(samples_to_csv(enriched), encoding="utf-8")
    print(f"{len(enriched)} puntos enriquecidos con lluvia ({prod} {args.desde}–{args.hasta}) en {csv_path}")
    return 0


def cmd_teselas_precalcular(args: argparse.Namespace) -> int:
    from deslizamientos.api.teselas import precompute_tiles
    from deslizamientos.servicios import contexto

    settings, analysis = _bootstrap(args)
    aoi = analysis.aoi_source
    contexto.register_aoi(aoi)
    parts = str(args.zoom).split("-")
    z0 = int(parts[0])
    z1 = int(parts[1]) if len(parts) > 1 else z0
    capas = tuple(c.strip() for c in str(args.capas).split(",") if c.strip())
    res = precompute_tiles(
        settings,
        aoi.geojson,
        aoi.key,
        zoom_min=z0,
        zoom_max=z1,
        layer_keys=capas,
        workers=args.hilos,
    )
    print(
        f"Teselas precalculadas (zoom {z0}–{z1}, {res['pares']} pares): "
        f"{res['descargadas']} descargadas, {res['errores']} errores."
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="deslizamientos", description=__doc__.splitlines()[0])
    parser.add_argument("--config", help="Ruta a config.toml (por defecto, el del proyecto).")
    parser.add_argument(
        "--proyecto", help="Proyecto de Earth Engine (sobrescribe la configuración)."
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("cobertura", help="Diagnóstico de cobertura y calidad por año.").set_defaults(
        func=cmd_cobertura
    )

    p = sub.add_parser("pares", help="Área de candidatos para cada par consecutivo.")
    p.add_argument("--salida", help="CSV de salida.")
    p.add_argument("--solo-confiables", action="store_true", help="Omitir años en 'precaución'.")
    p.set_defaults(func=cmd_pares)

    p = sub.add_parser("exportar", help="Exportar polígonos de un par a Google Drive.")
    p.add_argument("--desde", type=int, required=True)
    p.add_argument("--hasta", type=int, required=True)
    p.add_argument("--formato", default="SHP", choices=["SHP", "GeoJSON", "KML", "CSV"])
    p.add_argument("--carpeta", default="deslizamientos_cotacachi")
    p.add_argument("--escala", type=int, default=10)
    p.add_argument("--area-minima", type=float, default=500, help="m²")
    p.set_defaults(func=cmd_exportar)

    p = sub.add_parser("auditoria", help="Auditoría de escenas Sentinel-2 de un año.")
    p.add_argument("--anio", type=int, required=True)
    p.add_argument("--salida", help="CSV de salida (por defecto en resultados/).")
    p.set_defaults(func=cmd_auditoria)

    p = sub.add_parser("muestra", help="Muestra estratificada de validación (CSV + KML + JSON).")
    p.add_argument("--desde", type=int, required=True)
    p.add_argument("--hasta", type=int, required=True)
    p.add_argument("--n-ab", type=int, default=60, help="Puntos en el estrato A y B.")
    p.add_argument("--n-a", type=int, default=40, help="Puntos en el estrato solo A.")
    p.add_argument("--n-ninguna", type=int, default=60, help="Puntos en el estrato ninguna.")
    p.add_argument("--semilla", type=int, default=42)
    p.add_argument("--bloque-km", type=float, default=5.0)
    p.add_argument("--fraccion-prueba", type=float, default=0.5)
    p.add_argument("--carpeta", default="data/validacion")
    p.add_argument("--prefijo", default="muestra", help="Prefijo de salida (p. ej. muestra_confirmacion_v2).")
    p.add_argument("--variante", default="B", choices=["B", "B2"], help="Variante para estratificar.")
    p.add_argument("--sobrescribir", action="store_true", help="Reemplazar una muestra existente.")
    p.add_argument(
        "--excluir",
        action="append",
        help="CSV de una muestra anterior cuyos puntos no se deben repetir (se puede repetir).",
    )
    p.add_argument(
        "--distancia-min",
        type=float,
        default=100.0,
        help="Distancia mínima (m) a los puntos excluidos.",
    )
    p.set_defaults(func=cmd_muestra)

    p = sub.add_parser("validar", help="Métricas de A y B a partir de una muestra etiquetada.")
    p.add_argument("--muestra", required=True, help="CSV etiquetado (con su .json al lado).")
    p.add_argument("--particion", default="prueba", choices=["prueba", "calibracion", "todas"])
    p.add_argument(
        "--revision2",
        help="CSV del segundo intérprete (por defecto MUESTRA_revision2.csv si existe).",
    )
    p.set_defaults(func=cmd_validar)

    p = sub.add_parser(
        "sngr-extraer", help="Filtrar la base SNGR nacional al cantón (fuente de verdad)."
    )
    p.add_argument("--base", required=True, help="Ruta a Base_Eventos_2010_2023.csv")
    p.add_argument(
        "--eventos",
        default="data/eventos_conocidos.csv",
        help="Escribir los movimientos en masa como eventos conocidos ('' para omitir).",
    )
    p.set_defaults(func=cmd_sngr_extraer)

    p = sub.add_parser("sngr", help="Cruce 1:1 de la muestra con la SNGR y eventos detectados.")
    p.add_argument("--desde", type=int, required=True)
    p.add_argument("--hasta", type=int, required=True)
    p.add_argument(
        "--muestra", help="CSV de la muestra (por defecto data/validacion/muestra_DESDE_HASTA.csv)"
    )
    p.add_argument("--carpeta", default="resultados")
    p.add_argument(
        "--n-azar",
        type=int,
        default=1000,
        help="Círculos de control al azar en el cantón (0 = no).",
    )
    p.add_argument(
        "--n-anillo",
        type=int,
        default=20,
        help="Círculos de control por evento, a 1–3 km de él (0 = no).",
    )
    p.add_argument("--semilla", type=int, default=42)
    p.set_defaults(func=cmd_sngr)

    p = sub.add_parser(
        "enriquecer",
        help="Muestrear atributos adicionales (HAND, JRC, Dynamic World, dNBR, etc.) sobre una muestra.",
    )
    p.add_argument("--muestra", required=True, help="CSV de muestra existente.")
    p.add_argument("--desde", type=int, required=True)
    p.add_argument("--hasta", type=int, required=True)
    p.add_argument("--escala", type=int, default=10)
    p.set_defaults(func=cmd_enriquecer)

    p = sub.add_parser(
        "precalcular",
        help="Calcular y guardar en disco lo que consulta la app (carga rápida).",
    )
    p.add_argument("--sin-wayback", action="store_true", help="No consultar fechas de Wayback.")
    p.add_argument("--sin-auditoria", action="store_true", help="No auditar escenas por año.")
    p.add_argument("--sin-lluvia", action="store_true", help="No descargar ni precalcular lluvia.")
    p.add_argument("--b2z", action="store_true", help="Precalcular también B2Z (requiere zonas_v1.geojson).")
    p.set_defaults(func=cmd_precalcular)

    zonas_p = sub.add_parser("zonas", help="Zonificación física del cantón y variante B2Z (v2.2).")
    zsub = zonas_p.add_subparsers(dest="zonas_cmd", required=True)
    from deslizamientos import zoning_cli as zcli

    zp = zsub.add_parser("protocolo", help="Pre-registrar protocolo.json y su SHA-256 (falla si ya existe).")
    zp.add_argument("--carpeta", default="resultados/zonificacion")
    zp.set_defaults(func=zcli.cmd_zonas_protocolo)

    zp = zsub.add_parser("malla", help="Construir malla UTM y matriz de vecindad.")
    zp.add_argument("--celda", type=int, default=1000)
    zp.add_argument("--min-frac", type=float, default=0.25)
    zp.add_argument("--carpeta", default="resultados/zonificacion")
    zp.set_defaults(func=zcli.cmd_zonas_malla)

    zp = zsub.add_parser("variables", help="Extraer variables físicas EE + lluvia por celda.")
    zp.add_argument("--celda", type=int, default=1000)
    zp.add_argument("--periodo", default="2018-2025")
    zp.add_argument("--lote", type=int, default=300)
    zp.add_argument("--con-temporales", action="store_true", help="Exportar subperiodos 2018-2021 y 2022-2025.")
    zp.add_argument("--con-snic", action="store_true", help="Segmentar y guardar superpíxeles SNIC (size=10, 20).")
    zp.add_argument("--carpeta", default="resultados/zonificacion")
    zp.set_defaults(func=zcli.cmd_zonas_variables)

    zp = zsub.add_parser("ruido", help="Exportar histogramas 30 m de ΔNDVI estable por par.")
    zp.add_argument("--pares", default="todos", help="'todos' o pares separados por coma (p. ej. 2019->2020).")
    zp.add_argument("--lote", type=int, default=200)
    zp.add_argument("--forzar", action="store_true", help="Sobrescribir parquets existentes.")
    zp.add_argument("--carpeta", default="resultados/zonificacion")
    zp.set_defaults(func=zcli.cmd_zonas_ruido)

    zp = zsub.add_parser("comparar", help="Comparar métodos R0, R1, M1–M7 sobre la malla.")
    zp.add_argument("--metodos", default=None, help="Lista separada por comas (p. ej. R0,R1,M1,M3).")
    zp.add_argument("--procesos", type=int, default=4)
    zp.add_argument("--bootstrap", type=int, default=30)
    zp.add_argument("--carpeta", default="resultados/zonificacion")
    zp.set_defaults(func=zcli.cmd_zonas_comparar)

    zp = zsub.add_parser("seleccionar", help="Aplicar filtros eliminatorios, puntaje, bootstrap y desempate.")
    zp.add_argument("--carpeta", default="resultados/zonificacion")
    zp.add_argument(
        "--interpretabilidad",
        default=None,
        help="JSON {run_id: puntaje_1_a_3} o {run_id: [persona1, persona2]} (criterio C5).",
    )
    zp.add_argument("--candidatas", type=int, default=25, help="Candidatas para el bootstrap del ranking.")
    zp.set_defaults(func=zcli.cmd_zonas_seleccionar)

    zp = zsub.add_parser(
        "discrepancias", help="Objetos donde B2 y B2Z discrepan, para etiquetarlos en la app (Anexo A)."
    )
    zp.add_argument("--pares", default="2019-2020,2020-2021,2021-2022,2022-2023,2023-2024,2024-2025")
    zp.add_argument("--puntos-anade", type=int, default=60, help="Puntos en lo que B2Z añade (solo B2Z).")
    zp.add_argument("--puntos-quita", type=int, default=60, help="Puntos en lo que B2Z quita (solo B2).")
    zp.add_argument("--controles", type=int, default=30, help="Puntos de control donde ambas detectan.")
    zp.add_argument("--semilla", type=int, default=20261213)
    zp.add_argument("--teselas", type=int, default=4, help="Teselas por lado para no agotar el tiempo de GEE.")
    zp.add_argument("--controles-por-tesela", type=int, default=4)
    zp.add_argument("--salida", default="data/validacion")
    zp.add_argument("--reemplazar", action="store_true")
    zp.set_defaults(func=zcli.cmd_zonas_discrepancias)

    zp = zsub.add_parser("fichas", help="Regenerar las fichas de interpretabilidad (C5) en HTML.")
    zp.add_argument("--carpeta", default="resultados/zonificacion")
    zp.set_defaults(func=zcli.cmd_zonas_fichas)

    zp = zsub.add_parser("congelar", help="Exportar zonificación ganadora a data/zonas/zonas_v1.*.")
    zp.add_argument("--corrida", required=True, help="Identificador de corrida (run_id).")
    zp.add_argument("--nombres", required=True, help="Nombres por zona separados por coma.")
    zp.add_argument("--carpeta", default="resultados/zonificacion")
    zp.add_argument("--salida", default="data/zonas")
    zp.add_argument(
        "--justificacion",
        default=None,
        help="Motivo, si la corrida congelada no es la ganadora del ranking (desviación documentada).",
    )
    zp.set_defaults(func=zcli.cmd_zonas_congelar)

    zp = zsub.add_parser("coherencia", help="Evaluar coherencia B2 vs B2Z en pares de reserva (§12).")
    zp.add_argument("--transicion", type=float, default=1000.0)
    zp.add_argument("--zonas", default=None)
    zp.add_argument("--sin-gee", action="store_true", help="Evaluar solo con histogramas locales sin llamar EE.")
    zp.add_argument("--carpeta", default="resultados/zonificacion")
    zp.set_defaults(func=zcli.cmd_zonas_coherencia)

    lluvia_p = sub.add_parser("lluvia", help="Precipitación satelital diaria, episodios y cruces.")
    lsub = lluvia_p.add_subparsers(dest="lluvia_cmd", required=True)

    lp = lsub.add_parser("descargar", help="Descargar y cachear grillas diarias por producto.")
    lp.add_argument("--producto", choices=["chirps", "imerg", "era5"], help="Por defecto: principal + control.")
    lp.add_argument("--desde", type=int, default=None)
    lp.add_argument("--hasta", type=int, default=None)
    lp.set_defaults(func=cmd_lluvia_descargar)

    lp = lsub.add_parser("resumen", help="Resumen anual, climatología mensual y acuerdo entre productos.")
    lp.add_argument("--producto", choices=["chirps", "imerg", "era5"], default=None)
    lp.add_argument("--carpeta", default="resultados/lluvia")
    lp.set_defaults(func=cmd_lluvia_resumen)

    lp = lsub.add_parser("episodios", help="Detectar episodios extremos y cruzarlos con la SNGR.")
    lp.add_argument("--producto", choices=["chirps", "imerg", "era5"], default=None)
    lp.add_argument("--percentil", type=float, default=None)
    lp.add_argument("--ventana", type=int, default=None)
    lp.add_argument("--desde", type=int, default=2017)
    lp.add_argument("--carpeta", default="resultados/lluvia")
    lp.set_defaults(func=cmd_lluvia_episodios)

    lp = lsub.add_parser("eventos", help="Lluvia antecedente (3/5/10 d) en movimientos en masa SNGR.")
    lp.add_argument("--desde", type=int, default=2010)
    lp.add_argument("--hasta", type=int, default=2023)
    lp.add_argument("--tolerancia", type=int, default=None)
    lp.add_argument("--carpeta", default="resultados/lluvia")
    lp.set_defaults(func=cmd_lluvia_eventos)

    lp = lsub.add_parser("muestra", help="Añadir 4 columnas de lluvia del par a una muestra sin tocar etiquetas.")
    lp.add_argument("--muestra", required=True)
    lp.add_argument("--desde", type=int, required=True)
    lp.add_argument("--hasta", type=int, required=True)
    lp.add_argument("--producto", choices=["chirps", "imerg", "era5"], default=None)
    lp.set_defaults(func=cmd_lluvia_muestra)

    teselas_p = sub.add_parser("teselas", help="Caché de teselas de mapa para la aplicación web.")
    tsub = teselas_p.add_subparsers(dest="teselas_cmd", required=True)
    tp = tsub.add_parser("precalcular", help="Precalcular teselas PNG de las capas principales.")
    tp.add_argument("--zoom", default="9-14", help="Rango de zoom, p. ej. 9-14.")
    tp.add_argument("--capas", default="b2_raster,sin_evidencia,dndvi,pendiente")
    tp.add_argument("--hilos", type=int, default=6)
    tp.set_defaults(func=cmd_teselas_precalcular)
    return parser


def main(argv: list[str] | None = None) -> int:
    # La consola de Windows usa cp1252 por defecto y no puede imprimir "≥", "→" o "²".
    # Se reconfigura antes de leer argumentos para que también la ayuda salga bien.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )
    try:
        return args.func(args)
    except Exception as exc:
        log.error("%s", exc)
        if args.verbose:
            raise
        return 1


if __name__ == "__main__":
    sys.exit(main())
