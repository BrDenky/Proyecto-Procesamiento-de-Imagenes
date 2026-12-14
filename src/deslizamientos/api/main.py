"""Fábrica FastAPI: monta ``/api``, manejo uniforme de errores, OpenAPI y SPA compilada."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from deslizamientos import __version__
from deslizamientos.config import PROJECT_ROOT
from deslizamientos.gee.session import GeeAuthError
from deslizamientos.servicios.contexto import Contexto, set_contexto
from deslizamientos.servicios.deteccion import RegionTooLargeError

from .esquemas import ApiError
from .routers import (
    datos,
    estado,
    eventos,
    exportacion,
    lluvia,
    mapa,
    punto,
    region,
    sngr,
    trabajos,
    validacion,
    zonas,
)

log = logging.getLogger(__name__)
WEB_DIST = PROJECT_ROOT / "web" / "dist"


def create_app(*, demo: bool | None = None, conectar_gee: bool = True) -> FastAPI:
    """Crea la aplicación FastAPI completa (API + SPA estática si existe ``web/dist``)."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ctx = Contexto(demo=demo)
        ctx.inicializar(conectar_gee=conectar_gee)
        set_contexto(ctx)
        yield

    app = FastAPI(
        title="Deslizamientos · Cotacachi API",
        version=__version__,
        description="API REST y SSE para detección, exploración 3D y validación de deslizamientos en Cotacachi.",
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # --- Manejo unificado de errores (sección 6.2) ---

    @app.exception_handler(ApiError)
    async def _handle_api_error(_req: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"codigo": exc.codigo, "mensaje": exc.mensaje, "detalle": exc.detalle}},
        )

    @app.exception_handler(GeeAuthError)
    async def _handle_gee_auth(_req: Request, exc: GeeAuthError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "codigo": "gee_no_autenticado",
                    "mensaje": str(exc),
                    "detalle": {},
                }
            },
        )

    @app.exception_handler(RegionTooLargeError)
    async def _handle_region_large(_req: Request, exc: RegionTooLargeError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "codigo": "region_demasiado_grande",
                    "mensaje": str(exc),
                    "detalle": {"area_km2": exc.area_km2, "limite_km2": exc.limit_km2},
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(_req: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "codigo": "entrada_invalida",
                    "mensaje": "Los datos enviados no cumplen el esquema esperado.",
                    "detalle": {"errores": exc.errors()},
                }
            },
        )

    @app.exception_handler(Exception)
    async def _handle_generic(_req: Request, exc: Exception) -> JSONResponse:
        msg = str(exc)
        low = msg.lower()
        if "quota" in low or "429" in low or "rate limit" in low:
            code, status = "gee_cuota", 429
        elif "timeout" in low or "timed out" in low or "deadline" in low:
            code, status = "gee_timeout", 504
        elif "not initialized" in low or "credentials" in low or "authenticate" in low:
            code, status = "gee_no_autenticado", 503
        else:
            code, status = "entrada_invalida", 500
        log.exception("Error no controlado en la API (%s)", code)
        return JSONResponse(
            status_code=status,
            content={"error": {"codigo": code, "mensaje": msg, "detalle": {"tipo": type(exc).__name__}}},
        )

    # --- Routers bajo /api ---
    for r in (
        estado.router,
        mapa.router,
        region.router,
        punto.router,
        validacion.router,
        sngr.router,
        lluvia.router,
        zonas.router,
        eventos.router,
        datos.router,
        exportacion.router,
        trabajos.router,
    ):
        app.include_router(r, prefix="/api")

    # --- SPA compilada (web/dist) ---
    dist_dir = Path(os.environ.get("DESLIZ_WEB_DIST", WEB_DIST))
    if dist_dir.is_dir() and (dist_dir / "index.html").is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
        fonts_dir = dist_dir / "fonts"
        if fonts_dir.is_dir():
            app.mount("/fonts", StaticFiles(directory=fonts_dir), name="fonts")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def _spa_fallback(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse(
                    status_code=404,
                    content={"error": {"codigo": "no_encontrado", "mensaje": "Ruta API no encontrada", "detalle": {}}},
                )
            candidate = dist_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")

    return app


def run() -> None:
    """Punto de entrada del script ``deslizamientos-web``."""
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(
        prog="deslizamientos-web",
        description="Inicia la aplicación web de Deslizamientos Cotacachi (API + interfaz).",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true")
    parser.add_argument("--demo", action="store_true", help="Modo demostración sin Earth Engine.")
    args = parser.parse_args()
    if args.demo:
        os.environ["DESLIZAMIENTOS_DEMO"] = "1"
    uvicorn.run(
        "deslizamientos.api.main:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
