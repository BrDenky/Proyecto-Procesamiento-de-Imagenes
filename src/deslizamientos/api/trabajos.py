"""Cola de trabajos largos en memoria (ThreadPoolExecutor + SSE + cancelación cooperativa)."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from deslizamientos.servicios.deteccion import RegionTooLargeError

from .esquemas import ApiError, ErrorBody, TrabajoResponse

JOB_EXPIRY_S = 3600.0


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class JobState:
    id: str
    tipo: str
    estado: str = "en_cola"
    progreso: float = 0.0
    mensaje: str = "En cola…"
    resultado: Any = None
    error: ErrorBody | None = None
    creado_utc: str = field(default_factory=_now_iso)
    actualizado_utc: str = field(default_factory=_now_iso)
    created_mono: float = field(default_factory=time.monotonic)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    cond: threading.Condition = field(default_factory=threading.Condition)

    def to_response(self) -> TrabajoResponse:
        return TrabajoResponse(
            id=self.id,
            tipo=self.tipo,
            estado=self.estado,  # type: ignore[arg-type]
            progreso=round(max(0.0, min(1.0, self.progreso)), 3),
            mensaje=self.mensaje,
            resultado=self.resultado,
            error=self.error,
            creado_utc=self.creado_utc,
            actualizado_utc=self.actualizado_utc,
        )

    def push(self, event_name: str, data: dict[str, Any]) -> None:
        with self.cond:
            self.events.append((event_name, data))
            self.actualizado_utc = _now_iso()
            self.cond.notify_all()


class JobManager:
    """Gestor ligero de trabajos largos (max_workers=3, expiración 1 h)."""

    def __init__(self, max_workers: int = 3, expiry_s: float = JOB_EXPIRY_S) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="desliz-job")
        self._expiry_s = expiry_s
        self._jobs: dict[str, JobState] = {}
        self._lock = threading.Lock()

    def _cleanup(self) -> None:
        now = time.monotonic()
        expired = [
            jid
            for jid, j in self._jobs.items()
            if j.estado in ("listo", "error", "cancelado") and (now - j.created_mono) > self._expiry_s
        ]
        for jid in expired:
            self._jobs.pop(jid, None)

    def submit(
        self,
        tipo: str,
        fn: Callable[[Callable[[float, str], None], Callable[[], bool]], Any],
    ) -> TrabajoResponse:
        job_id = uuid.uuid4().hex[:12]
        job = JobState(id=job_id, tipo=tipo)
        with self._lock:
            self._cleanup()
            self._jobs[job_id] = job

        def _progress(p: float, msg: str) -> None:
            with job.cond:
                job.progreso = max(0.0, min(1.0, float(p)))
                job.mensaje = msg
                job.actualizado_utc = _now_iso()
                job.events.append(("progreso", {"progreso": job.progreso, "mensaje": msg}))
                job.events.append(("mensaje", {"mensaje": msg}))
                job.cond.notify_all()

        def _is_cancelled() -> bool:
            return job.cancel_event.is_set()

        def _runner() -> None:
            if job.cancel_event.is_set():
                job.estado = "cancelado"
                job.mensaje = "Cancelado antes de iniciar."
                job.push("error", {"codigo": "entrada_invalida", "mensaje": job.mensaje})
                return
            with job.cond:
                job.estado = "ejecutando"
                job.mensaje = "Iniciando…"
                job.events.append(("progreso", {"progreso": 0.05, "mensaje": job.mensaje}))
                job.cond.notify_all()
            try:
                result = fn(_progress, _is_cancelled)
                if job.cancel_event.is_set():
                    job.estado = "cancelado"
                    job.mensaje = "Trabajo cancelado."
                    job.push("error", {"codigo": "entrada_invalida", "mensaje": job.mensaje})
                    return
                with job.cond:
                    job.estado = "listo"
                    job.progreso = 1.0
                    job.resultado = result
                    job.mensaje = "Completado."
                    job.actualizado_utc = _now_iso()
                    job.events.append(("listo", {"progreso": 1.0, "resultado": result}))
                    job.cond.notify_all()
            except RegionTooLargeError as exc:
                err = ErrorBody(
                    codigo="region_demasiado_grande",
                    mensaje=str(exc),
                    detalle={"area_km2": exc.area_km2, "limite_km2": exc.limit_km2},
                )
                with job.cond:
                    job.estado = "error"
                    job.error = err
                    job.mensaje = err.mensaje
                    job.events.append(("error", err.model_dump()))
                    job.cond.notify_all()
            except ApiError as exc:
                err = ErrorBody(codigo=exc.codigo, mensaje=exc.mensaje, detalle=exc.detalle)
                with job.cond:
                    job.estado = "error"
                    job.error = err
                    job.mensaje = err.mensaje
                    job.events.append(("error", err.model_dump()))
                    job.cond.notify_all()
            except Exception as exc:
                code = "gee_timeout" if "timeout" in str(exc).lower() else "entrada_invalida"
                if job.cancel_event.is_set():
                    job.estado = "cancelado"
                    job.mensaje = "Cancelado por el usuario."
                    job.push("error", {"codigo": "entrada_invalida", "mensaje": job.mensaje})
                    return
                err = ErrorBody(codigo=code, mensaje=str(exc), detalle={"tipo": type(exc).__name__})
                with job.cond:
                    job.estado = "error"
                    job.error = err
                    job.mensaje = err.mensaje
                    job.events.append(("error", err.model_dump()))
                    job.cond.notify_all()

        self._executor.submit(_runner)
        return job.to_response()

    def get(self, job_id: str) -> TrabajoResponse | None:
        with self._lock:
            job = self._jobs.get(job_id)
        return job.to_response() if job else None

    def get_state(self, job_id: str) -> JobState | None:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> TrabajoResponse | None:
        job = self.get_state(job_id)
        if job is None:
            return None
        job.cancel_event.set()
        if job.estado == "en_cola":
            job.estado = "cancelado"
            job.mensaje = "Cancelado."
            job.push("error", {"codigo": "entrada_invalida", "mensaje": job.mensaje})
        return job.to_response()

    async def stream_events(self, job_id: str) -> AsyncIterator[str]:
        job = self.get_state(job_id)
        if job is None:
            yield f"event: error\ndata: {json.dumps({'codigo': 'no_encontrado', 'mensaje': 'Trabajo no encontrado'})}\n\n"
            return

        cursor = 0
        while True:
            batch: list[tuple[str, dict[str, Any]]] = []
            terminal = False
            with job.cond:
                if cursor < len(job.events):
                    batch = job.events[cursor:]
                    cursor = len(job.events)
                terminal = job.estado in ("listo", "error", "cancelado")

            for ev_name, payload in batch:
                yield f"event: {ev_name}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"

            if terminal and cursor >= len(job.events):
                break
            await asyncio.sleep(0.15)


JOB_MANAGER = JobManager()
