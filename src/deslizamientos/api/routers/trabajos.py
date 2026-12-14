"""Endpoints de trabajos largos: estado, flujo SSE y cancelación cooperativa."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from deslizamientos.api.esquemas import ApiError, TrabajoResponse
from deslizamientos.api.trabajos import JOB_MANAGER

router = APIRouter(tags=["trabajos"])


@router.get("/trabajos/{job_id}", response_model=TrabajoResponse)
def get_trabajo(job_id: str) -> TrabajoResponse:
    job = JOB_MANAGER.get(job_id)
    if job is None:
        raise ApiError("no_encontrado", f"Trabajo {job_id} no encontrado.", status_code=404)
    return job


@router.get("/trabajos/{job_id}/eventos")
async def stream_trabajo_eventos(job_id: str) -> StreamingResponse:
    if JOB_MANAGER.get(job_id) is None:
        raise ApiError("no_encontrado", f"Trabajo {job_id} no encontrado.", status_code=404)
    return StreamingResponse(
        JOB_MANAGER.stream_events(job_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.delete("/trabajos/{job_id}", response_model=TrabajoResponse)
def delete_trabajo(job_id: str) -> TrabajoResponse:
    job = JOB_MANAGER.cancel(job_id)
    if job is None:
        raise ApiError("no_encontrado", f"Trabajo {job_id} no encontrado.", status_code=404)
    return job
