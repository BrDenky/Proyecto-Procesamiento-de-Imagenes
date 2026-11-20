"""Inicialización de Earth Engine con mensajes de error accionables."""

from __future__ import annotations

import logging

import ee

log = logging.getLogger(__name__)


class GeeAuthError(RuntimeError):
    """No se pudo inicializar Earth Engine."""


_initialized_project: str | None = None


def initialize(project: str, interactive_auth: bool = False) -> None:
    """Inicializa Earth Engine para ``project`` (idempotente).

    Con ``interactive_auth=True`` (CLI / notebook) lanza el flujo de autenticación si no hay
    credenciales. En la app web no se hace: el flujo requiere una terminal.
    """
    global _initialized_project
    if _initialized_project == project:
        return
    try:
        ee.Initialize(project=project)
    except Exception as first_error:
        if not interactive_auth:
            raise GeeAuthError(_explain(first_error, project)) from first_error
        log.info("Credenciales de Earth Engine no válidas; iniciando autenticación.")
        ee.Authenticate()
        try:
            ee.Initialize(project=project)
        except Exception as second_error:
            raise GeeAuthError(_explain(second_error, project)) from second_error
    _initialized_project = project
    log.info("Earth Engine inicializado con el proyecto %s", project)


def _explain(error: Exception, project: str) -> str:
    message = str(error)
    if "not registered" in message:
        hint = (
            f"El proyecto '{project}' no está registrado en Earth Engine. Regístrelo (uso no "
            f"comercial) en https://console.cloud.google.com/earth-engine/configuration?project={project}"
        )
    elif "has not been used" in message or "is disabled" in message:
        hint = (
            f"La API de Earth Engine no está habilitada en el proyecto '{project}'. Habilítela en "
            f"https://console.cloud.google.com/apis/library/earthengine.googleapis.com?project={project} "
            "y registre el proyecto en https://code.earthengine.google.com/register (uso no "
            "comercial). La activación puede tardar unos minutos en propagarse."
        )
    elif "serviceusage" in message or "permission" in message.lower():
        hint = (
            f"La cuenta autenticada no tiene permiso para usar el proyecto '{project}'. "
            "Use un proyecto de Google Cloud con la API de Earth Engine habilitada en el que su "
            "cuenta tenga el rol 'Service Usage Consumer', o autentíquese con la cuenta correcta "
            "ejecutando `earthengine authenticate --force`."
        )
    elif "credentials" in message.lower() or "authenticate" in message.lower():
        hint = "No hay credenciales de Earth Engine. Ejecute `earthengine authenticate` en una terminal."
    else:
        hint = "Revise su conexión y el nombre del proyecto de Google Cloud."
    return f"{hint}\n\nDetalle: {message}"
