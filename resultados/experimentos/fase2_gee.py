"""Fase 2 (E10–E13): experimentos en Google Earth Engine (compuestos, persistencia, MMU, CS+).

Evalúa TODAS las variantes estrictamente en ``calibracion`` usando el estimador de Stehman
(2014) sobre la muestra v1 (mantiene ``sample.stratum`` original para las ponderaciones).

Uso:
    .\\.venv\\Scripts\\python.exe resultados/experimentos/fase2_gee.py
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import ee

from deslizamientos.config import PROJECT_ROOT, load_settings
from deslizamientos.domain.experiments import evaluate_experiment, upsert_registry_rows
from deslizamientos.domain.quality import Quality, YearPair
from deslizamientos.domain.validation import (
    CALIBRATION,
    SampleDesign,
    ValidationSample,
    predict_b,
    samples_from_csv,
)
from deslizamientos.gee import detection, session, stats
from deslizamientos.gee import terrain as terrain_mod
from deslizamientos.gee.analysis import Analysis
from deslizamientos.gee.aoi import resolve_aoi


def _sample_ee_at_points(
    image: ee.Image,
    samples: list[ValidationSample],
    scale: int = 10,
) -> dict[str, dict[str, Any]]:
    fc = ee.FeatureCollection(
        [ee.Feature(ee.Geometry.Point([s.lon, s.lat]), {"sid": s.id}) for s in samples]
    )
    feats = image.reduceRegions(
        collection=fc,
        reducer=ee.Reducer.first(),
        scale=scale,
        crs=terrain_mod.WORKING_CRS,
        tileScale=4,
    ).getInfo()["features"]
    return {str(f["properties"]["sid"]): f["properties"] for f in feats}


def _e09_predictor(
    sampled: dict[str, dict[str, Any]],
    best_f1: dict[str, Any],
    *,
    require_persistence: bool = False,
    max_recovery: float = 0.50,
    strict_after_data: bool = False,
    use_exp_mask_b: bool = False,
):
    """Evalúa un experimento GEE manteniendo los filtros ganadores de Fase 1 (E09)."""
    slope_attr = best_f1["slope_attr"]
    slope_min = float(best_f1["slope_min_deg"])
    ndvi_pre_min = float(best_f1["ndvi_pre_min"])
    hand_min = best_f1.get("hand_min_m")
    jrc_margin = best_f1.get("jrc_margin_m")
    dw_max = best_f1.get("dw_crops_max")
    exclude_burned = bool(best_f1.get("exclude_burned"))
    dnbr_min = best_f1.get("dnbr_burn_min")
    dnbr_elev = best_f1.get("dnbr_elev_min")

    def predict(s: ValidationSample) -> bool:
        p = sampled.get(s.id, {})
        if use_exp_mask_b:
            if not p.get("exp_mask_b"):
                return False
        elif not p.get("exp_mask_a"):
            return False

        a = s.attrs
        s_val = a.get(slope_attr)
        if s_val is None or not s_val > slope_min:
            return False

        pre_val = p.get("exp_NDVI_pre")
        if pre_val is None:
            pre_val = a.get("NDVI_pre")
        if pre_val is None or not pre_val > ndvi_pre_min:
            return False

        lc = a.get("landcover")
        if lc is not None and int(lc) in {50, 70, 80}:
            return False

        if exclude_burned and (a.get("burned") or 0) > 0:
            return False

        if hand_min and (a.get("hand") if a.get("hand") is not None else 999.0) < hand_min:
            return False

        if jrc_margin == 20 and (a.get("jrc_water_20m") or 0) > 0:
            return False
        if jrc_margin == 30 and (a.get("jrc_water_30m") or 0) > 0:
            return False
        if jrc_margin == 0 and (a.get("jrc_occ") or 0) > 0:
            return False

        if dw_max is not None and dw_max < 1.0 and (a.get("dw_crops_pair") or 0.0) > dw_max:
            return False

        dnbr_val = p.get("exp_dNBR")
        if dnbr_val is None:
            dnbr_val = a.get("dNBR")
        elev_val = a.get("elevation")
        if (
            dnbr_min is not None
            and dnbr_val is not None
            and dnbr_val > dnbr_min
            and (dnbr_elev is None or (elev_val is not None and elev_val >= dnbr_elev))
        ):
            return False

        if require_persistence:
            after_valid = bool(p.get("exp_after_valid"))
            rec = p.get("exp_recovery")
            if strict_after_data and not after_valid:
                return False
            if after_valid and rec is not None and rec >= max_recovery:
                return False

        return True

    return predict


def _no_change_share(samples: list[ValidationSample], predictor) -> str:
    cands = [s for s in samples if s.split == CALIBRATION and s.truth is not None and predictor(s)]
    if not cands:
        return "0/0"
    n_nc = sum(1 for s in cands if s.cause == "sin cambio visible")
    return f"{n_nc}/{len(cands)} ({n_nc / len(cands):.0%})"


def main() -> None:
    base_settings = load_settings()
    session.initialize(base_settings.gee.project)
    aoi = resolve_aoi(base_settings.aoi)
    pair = YearPair(2019, 2020, Quality.RELIABLE, persistence_year=2021)

    csv_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv"
    json_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json"
    best_f1_path = PROJECT_ROOT / "resultados" / "experimentos" / "fase1_mejor.json"
    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    design = SampleDesign.from_json(json_path.read_text(encoding="utf-8"))
    areas = design.stratum_area_km2
    best_f1 = json.loads(best_f1_path.read_text(encoding="utf-8"))

    rows: list[dict[str, Any]] = []
    md_sections: list[str] = []

    # ------------------------------------------------------------------
    # E10: Compuesto (mediana, max_ndvi, p75, p90)
    # ------------------------------------------------------------------
    e10_rows = []
    e10_sampled: dict[str, dict[str, dict[str, Any]]] = {}
    e10_sigmas: dict[str, list[float]] = {}
    for comp_mode in ("mediana", "max_ndvi", "p75", "p90"):
        s = replace(base_settings, sentinel2=replace(base_settings.sentinel2, composite=comp_mode))
        an = Analysis(s, aoi)
        ch = an.pair_change(pair)
        pre, post, after = an.annual(2019), an.annual(2020), an.annual(2021)
        valid = pre.select("n_obs").gte(s.calidad.min_obs).And(post.select("n_obs").gte(s.calidad.min_obs))
        sig_list = detection.noise_by_slope(
            ch.d_ndvi, ch.ndvi_pre, valid, an.terrain.slope, an.aoi
        ).getInfo()
        e10_sigmas[comp_mode] = [round(float(x), 4) for x in sig_list]

        rec_band = (
            ch.recovery
            if ch.recovery is not None
            else ee.Image.constant(0).toFloat().updateMask(ee.Image(0)).rename("recovery")
        )
        sample_img = ee.Image.cat(
            ch.mask_a.unmask(0).rename("exp_mask_a"),
            ch.mask_b.unmask(0).rename("exp_mask_b"),
            ch.ndvi_pre.rename("exp_NDVI_pre"),
            ch.d_nbr.rename("exp_dNBR"),
            ch.d_ndvi.rename("exp_dNDVI"),
            rec_band.rename("exp_recovery"),
            after.select("n_obs").gte(s.calidad.min_obs).unmask(0).rename("exp_after_valid"),
        )
        sampled = _sample_ee_at_points(sample_img, samples, scale=10)
        e10_sampled[comp_mode] = sampled

        # 1) Compuesto con filtros B v1
        def pred_v1b(pt, m=sampled):
            return bool(m.get(pt.id, {}).get("exp_mask_b"))
        nc_v1b = _no_change_share(samples, pred_v1b)
        e10_rows.append(
            evaluate_experiment(
                exp_id=f"E10-{comp_mode}-v1B",
                hypothesis="Compuesto max_ndvi/percentiles reduce 'sin cambio visible'",
                change_desc=f"composite={comp_mode} sobre reglas v1 B",
                samples=samples,
                predictor=pred_v1b,
                stratum_area_km2=areas,
                split=CALIBRATION,
                baseline_predictor=predict_b,
                note=f"sin_cambio_visible={nc_v1b}; sigmas={e10_sigmas[comp_mode]}",
            )
        )
        # 2) Compuesto con filtros ganadores de Fase 1 (E09)
        pred_e09 = _e09_predictor(sampled, best_f1)
        nc_e09 = _no_change_share(samples, pred_e09)
        e10_rows.append(
            evaluate_experiment(
                exp_id=f"E10-{comp_mode}-E09",
                hypothesis="Compuesto + mejores filtros de contexto (E09)",
                change_desc=f"composite={comp_mode} + E09",
                samples=samples,
                predictor=pred_e09,
                stratum_area_km2=areas,
                split=CALIBRATION,
                baseline_predictor=predict_b,
                note=f"sin_cambio_visible={nc_e09}; sigmas={e10_sigmas[comp_mode]}",
            )
        )
    rows.extend(e10_rows)
    md_sections.append(_table_md("E10 · Compuestos (mediana, max_ndvi, p75, p90)", e10_rows))

    # Elegir mejor compuesto de E10+E09 (criterio: F1/P con TP >= 6)
    e10_e09_only = [r for r in e10_rows if r["id"].endswith("-E09")]
    e10_e09_only.sort(key=lambda r: (int(r["TP"]) >= 6, float(r["F1"] or 0), float(r["P"] or 0)), reverse=True)
    best_comp = e10_e09_only[0]["id"].split("-")[1]

    # ------------------------------------------------------------------
    # E11: Persistencia como filtro (usando muestras de E10, sin peticiones extra)
    # ------------------------------------------------------------------
    e11_rows = []
    for comp_test in sorted({"mediana", best_comp}):
        sampled = e10_sampled[comp_test]
        for max_rec in (0.30, 0.50, 0.70):
            for strict_after in (False, True):
                tag = "estricto" if strict_after else "si_hay_2021"
                pred = _e09_predictor(
                    sampled,
                    best_f1,
                    require_persistence=True,
                    max_recovery=max_rec,
                    strict_after_data=strict_after,
                )
                e11_rows.append(
                    evaluate_experiment(
                        exp_id=f"E11-{comp_test}-rec{max_rec:.1f}-{tag}",
                        hypothesis="Exigir persistencia filtra artefactos de nubes y cosechas",
                        change_desc=f"{comp_test} + E09 + max_recovery<{max_rec} ({tag})",
                        samples=samples,
                        predictor=pred,
                        stratum_area_km2=areas,
                        split=CALIBRATION,
                        baseline_predictor=predict_b,
                        note=f"sin_cambio_visible={_no_change_share(samples, pred)}",
                    )
                )
    rows.extend(e11_rows)
    md_sections.append(_table_md("E11 · Persistencia como filtro (T25)", e11_rows))

    # ------------------------------------------------------------------
    # E12: Unidad mínima cartografiable (3, 5, 8, 10 píxeles)
    # ------------------------------------------------------------------
    e12_rows = []
    for mmu in (3, 5, 8, 10):
        s = replace(
            base_settings,
            sentinel2=replace(base_settings.sentinel2, composite=best_comp),
            deteccion=replace(base_settings.deteccion, min_patch_pixels=mmu),
        )
        an = Analysis(s, aoi)
        ch = an.pair_change(pair)
        st_res = stats.change_stats(ch, an.aoi, 30, pair.label)
        sampled = _sample_ee_at_points(
            ee.Image.cat(
                ch.mask_a.unmask(0).rename("exp_mask_a"),
                ch.mask_b.unmask(0).rename("exp_mask_b"),
                ch.ndvi_pre.rename("exp_NDVI_pre"),
                ch.d_nbr.rename("exp_dNBR"),
            ),
            samples,
            scale=10,
        )
        pred = _e09_predictor(sampled, best_f1)
        e12_rows.append(
            evaluate_experiment(
                exp_id=f"E12-{best_comp}-mmu{mmu}",
                hypothesis="Unidad mínima mayor reduce ruido; muy grande pierde cicatrices pequeñas",
                change_desc=f"{best_comp} + E09 + min_patch_pixels={mmu}",
                samples=samples,
                predictor=pred,
                stratum_area_km2=areas,
                split=CALIBRATION,
                baseline_predictor=predict_b,
                note=f"area_A={st_res.variant_a_km2:.2f} km2; area_B_base={st_res.total_km2:.2f} km2",
            )
        )
    rows.extend(e12_rows)
    md_sections.append(_table_md("E12 · Unidad mínima cartografiable (T24)", e12_rows))

    # ------------------------------------------------------------------
    # E13: Sensibilidad Cloud Score+ y min_obs (T3)
    # ------------------------------------------------------------------
    e13_rows = []
    e13_configs = [
        (0.50, 3),
        (0.60, 3),
        (0.65, 3),
        (0.70, 3),
        (0.60, 2),
        (0.60, 5),
    ]
    for cs_thr, min_obs in e13_configs:
        s = replace(
            base_settings,
            sentinel2=replace(base_settings.sentinel2, composite=best_comp, cs_threshold=cs_thr),
            calidad=replace(base_settings.calidad, min_obs=min_obs),
        )
        an = Analysis(s, aoi)
        covs = stats.year_coverages(an, (2019, 2020), scale=60)
        ch = an.pair_change(pair)
        sampled = _sample_ee_at_points(
            ee.Image.cat(
                ch.mask_a.unmask(0).rename("exp_mask_a"),
                ch.mask_b.unmask(0).rename("exp_mask_b"),
                ch.ndvi_pre.rename("exp_NDVI_pre"),
                ch.d_nbr.rename("exp_dNBR"),
            ),
            samples,
            scale=10,
        )
        pred = _e09_predictor(sampled, best_f1)
        cov_txt = f"cov2019={covs[0].coverage_min_obs:.1%}, cov2020={covs[1].coverage_min_obs:.1%}"
        e13_rows.append(
            evaluate_experiment(
                exp_id=f"E13-cs{cs_thr:.2f}-obs{min_obs}",
                hypothesis="Mayor cs_threshold o min_obs reduce nubes residuales a costa de cobertura",
                change_desc=f"{best_comp} + E09 + cs_threshold={cs_thr:.2f}, min_obs={min_obs}",
                samples=samples,
                predictor=pred,
                stratum_area_km2=areas,
                split=CALIBRATION,
                baseline_predictor=predict_b,
                note=f"{cov_txt}; sin_cambio_visible={_no_change_share(samples, pred)}",
            )
        )
    rows.extend(e13_rows)
    md_sections.append(_table_md("E13 · Sensibilidad de Cloud Score+ y min_obs (T3)", e13_rows))

    # Selección ganadora de Fase 2 (para VariantB2Config)
    # Consideramos todos los experimentos de E10-E13 con TP >= 6 (idealmente TP >= 7) en calibración
    all_f2 = [r for r in rows if int(r["TP"]) >= 6]
    all_f2.sort(key=lambda r: (int(r["TP"]) >= 7, float(r["F1"] or 0), float(r["P"] or 0)), reverse=True)
    winner = all_f2[0]
    winner["decision"] = "adoptar_b2"

    reg_path = PROJECT_ROOT / "resultados" / "experimentos" / "registro.csv"
    upsert_registry_rows(reg_path, rows)

    summary = {
        "best_comp_e10": best_comp,
        "sigmas_e10": e10_sigmas,
        "winner_id": winner["id"],
        "winner_desc": winner["cambio"],
        "winner_P": winner["P"],
        "winner_R": winner["R"],
        "winner_F1": winner["F1"],
        "winner_TP": winner["TP"],
        "winner_FP": winner["FP"],
    }
    (PROJECT_ROOT / "resultados" / "experimentos" / "fase2_mejor.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    md_path = PROJECT_ROOT / "resultados" / "experimentos" / "resumen_fase2.md"
    md_text = (
        "# Resumen de Fase 2 — Experimentos en Earth Engine (calibración)\n\n"
        f"**Mejor compuesto (E10):** `{best_comp}` (sigmas por clase de pendiente: `{e10_sigmas}`).\n\n"
        f"**Ganador Fase 2 (`{winner['id']}`):** `{winner['cambio']}` → "
        f"P={winner['P']}, R={winner['R']}, F1={winner['F1']}, TP={winner['TP']}/9, FP={winner['FP']}.\n\n"
        + "\n".join(md_sections)
    )
    md_path.write_text(md_text, encoding="utf-8")
    print(f"Fase 2 lista: {len(rows)} experimentos guardados. Ganador: {winner['id']}")


def _table_md(title: str, section_rows: list[dict[str, Any]]) -> str:
    cols = ["id", "cambio", "TP", "FP", "FN", "P", "R", "F1", "dF1_vs_v1", "aciertos_perdidos", "nota"]
    lines = [
        f"## {title}\n",
        "| " + " | ".join(cols) + " |",
        "|" + "|".join("---" for _ in cols) + "|",
    ]
    for r in section_rows:
        lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    main()
