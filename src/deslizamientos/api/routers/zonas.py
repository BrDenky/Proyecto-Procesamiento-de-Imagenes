"""Endpoints de zonificación física ZE, ranking, coherencia Z9, σ por zona y parroquias."""

from __future__ import annotations

from typing import Any

import pandas as pd
from fastapi import APIRouter

from deslizamientos.api import demo
from deslizamientos.api.esquemas import ApiError
from deslizamientos.servicios import deteccion, zonas
from deslizamientos.servicios.contexto import get_contexto

router = APIRouter(tags=["zonas"])


def _df_to_records(df: pd.DataFrame | None) -> list[dict[str, Any]]:
    if df is None or df.empty:
        return []
    return df.where(pd.notna(df), None).to_dict(orient="records")


@router.get("/zonas")
def get_zonas() -> dict[str, Any]:
    ctx = get_contexto()
    gj = zonas.zone_geojson(ctx.settings.zonificacion)
    summary = zonas.zone_summary(ctx.settings.zonificacion)
    meta = zonas.zone_metadata(ctx.settings.zonificacion)
    return {
        "disponible": gj is not None,
        "campo_zona": ctx.settings.zonificacion.campo_zona,
        "resumen": summary,
        "metadatos": meta,
        "geojson": gj or {"type": "FeatureCollection", "features": []},
    }


@router.get("/zonas/ranking")
def get_zonas_ranking() -> dict[str, Any]:
    df = zonas.zone_ranking_rows()
    rows = _df_to_records(df)
    return {"total": len(rows), "filas": rows[:25]}


@router.get("/zonas/coherencia")
def get_zonas_coherencia() -> dict[str, Any]:
    df = zonas.coherence_rows()
    rows = _df_to_records(df)
    decision = None
    if df is not None and "decision" in df.columns and df["decision"].notna().any():
        decision = str(df["decision"].dropna().iloc[0])
    return {"decision": decision, "filas": rows}


@router.get("/pares/{par}/sigmas")
def get_pair_sigmas(par: str) -> dict[str, Any]:
    ctx = get_contexto()
    covs = demo.demo_coverages() if ctx.demo_mode else deteccion.coverages(ctx.settings, ctx.aoi_key)
    try:
        pair = deteccion.resolve_pair(ctx.settings, covs, par)
    except ValueError as exc:
        raise ApiError("entrada_invalida", str(exc), status_code=400) from exc

    if ctx.demo_mode:
        rows = [
            {
                "zona": z,
                "clase_pendiente": sc,
                "sigma": round(0.025 + z * 0.004 + i * 0.002, 4),
                "umbral": round(min(-0.15, -5.5 * (0.025 + z * 0.004 + i * 0.002)), 4),
                "n_pixeles": 28000 - i * 3500,
            }
            for z in (1, 2, 3, 4)
            for i, sc in enumerate(("0–15°", "15–25°", "25–35°", ">35°"))
        ]
    else:
        rows = zonas.pair_zone_sigmas_table(ctx.settings, ctx.aoi_key, pair)
    return {"par": f"{pair.year_from}-{pair.year_to}", "filas": rows}


@router.get("/parroquias")
def get_parroquias() -> list[dict[str, Any]]:
    ctx = get_contexto()
    return zonas.parishes_catalog(ctx.settings)
