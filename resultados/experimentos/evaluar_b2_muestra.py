"""Evalúa la implementación GEE real de B2 congelado sobre los 160 puntos (solo registra calibración).

Guarda ``resultados/experimentos/b2_muestra_2019_2020.json`` con las máscaras B2 y A2 en los 160
puntos para uso único del reporte final en ``prueba``.
"""

from __future__ import annotations

import json
from dataclasses import replace

import ee

from deslizamientos.config import PROJECT_ROOT, load_settings
from deslizamientos.domain.experiments import evaluate_experiment, upsert_registry_rows
from deslizamientos.domain.quality import Quality, YearPair
from deslizamientos.domain.validation import (
    CALIBRATION,
    SampleDesign,
    predict_b,
    samples_from_csv,
)
from deslizamientos.gee import session
from deslizamientos.gee import terrain as terrain_mod
from deslizamientos.gee.analysis import Analysis
from deslizamientos.gee.aoi import resolve_aoi


def main() -> None:
    settings = load_settings()
    settings_b2 = replace(settings, deteccion=replace(settings.deteccion, variant_mode="B2"))
    session.initialize(settings.gee.project)
    aoi = resolve_aoi(settings.aoi)
    analysis = Analysis(settings_b2, aoi)
    pair = YearPair(2019, 2020, Quality.RELIABLE, persistence_year=2021)

    csv_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.csv"
    json_path = PROJECT_ROOT / "data" / "validacion" / "muestra_2019_2020.json"
    samples = samples_from_csv(csv_path.read_text(encoding="utf-8-sig"))
    design = SampleDesign.from_json(json_path.read_text(encoding="utf-8"))

    change_b2 = analysis.pair_change_b2(pair)
    img = ee.Image.cat(
        change_b2.mask_a.unmask(0).rename("b2_mask_a"),
        change_b2.mask_b.unmask(0).rename("b2_mask_b"),
        change_b2.score.unmask(0).rename("b2_score"),
        change_b2.d_ndvi.rename("b2_dNDVI"),
    )
    fc = ee.FeatureCollection(
        [ee.Feature(ee.Geometry.Point([s.lon, s.lat]), {"sid": s.id}) for s in samples]
    )
    feats = img.reduceRegions(
        collection=fc,
        reducer=ee.Reducer.first(),
        scale=10,
        crs=terrain_mod.WORKING_CRS,
        tileScale=4,
    ).getInfo()["features"]
    by_id = {str(f["properties"]["sid"]): f["properties"] for f in feats}

    out_path = PROJECT_ROOT / "resultados" / "experimentos" / "b2_muestra_2019_2020.json"
    out_path.write_text(json.dumps(by_id, indent=2), encoding="utf-8")

    def b2_pred(s):
        return bool(by_id.get(s.id, {}).get("b2_mask_b"))
    row = evaluate_experiment(
        exp_id="E13-B2-congelado",
        hypothesis="Variante B2 implementada en GEE reproduce mejora en calibración",
        change_desc="B2 (mediana, CS+>=0.70, pendP90>17°, NDVIpre>0.55, JRC20m, DW<=0.30, MODIS+dNBR>0.15>=2600m, MMU=8)",
        samples=samples,
        predictor=b2_pred,
        stratum_area_km2=design.stratum_area_km2,
        split=CALIBRATION,
        baseline_predictor=predict_b,
        decision="adoptar_b2",
        note=f"Muestreo GEE real guardado en {out_path.name}",
    )
    upsert_registry_rows(PROJECT_ROOT / "resultados" / "experimentos" / "registro.csv", [row])
    print("E13-B2-congelado (calibración):", row["TP"], "TP,", row["FP"], "FP, P=", row["P"], "F1=", row["F1"])


if __name__ == "__main__":
    main()
