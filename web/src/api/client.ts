/** Cliente HTTP tipado (openapi-fetch) + SSE para trabajos largos + descargas SIG. */

import createClient from "openapi-fetch";
import type { paths } from "./schema";

export const apiClient = createClient<paths>({
  baseUrl: "",
});

export interface ApiErrorPayload {
  codigo: string;
  mensaje: string;
  detalle?: Record<string, unknown>;
}

export class ApiClientError extends Error {
  codigo: string;
  status: number;
  detalle: Record<string, unknown>;

  constructor(status: number, payload: ApiErrorPayload) {
    super(payload.mensaje || `Error HTTP ${status}`);
    this.codigo = payload.codigo || "entrada_invalida";
    this.status = status;
    this.detalle = payload.detalle || {};
  }
}

export async function apiFetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let payload: ApiErrorPayload = {
      codigo: "entrada_invalida",
      mensaje: `Error HTTP ${res.status}`,
    };
    try {
      const json = await res.json();
      if (json?.error) payload = json.error;
    } catch {
      // respuesta no JSON
    }
    throw new ApiClientError(res.status, payload);
  }
  return (await res.json()) as T;
}

export async function apiDownloadFile(url: string, body: unknown, fallbackName: string): Promise<void> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let payload: ApiErrorPayload = { codigo: "entrada_invalida", mensaje: "No se pudo exportar" };
    try {
      const j = await res.json();
      if (j?.error) payload = j.error;
    } catch {
      // ignore
    }
    throw new ApiClientError(res.status, payload);
  }
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") || "";
  const match = cd.match(/filename="([^"]+)"/);
  const filename = match?.[1] || fallbackName;
  const objUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = objUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(objUrl), 1000);
}

export interface JobEventCallbacks<T = unknown> {
  onProgress?: (progress: number, message: string) => void;
  onDone?: (result: T) => void;
  onError?: (error: ApiErrorPayload) => void;
}

export function subscribeToJob<T = unknown>(
  jobId: string,
  callbacks: JobEventCallbacks<T>
): () => void {
  const es = new EventSource(`/api/trabajos/${jobId}/eventos`);
  let closed = false;

  const close = () => {
    if (!closed) {
      closed = true;
      es.close();
    }
  };

  es.addEventListener("progreso", (ev) => {
    try {
      const data = JSON.parse((ev as MessageEvent).data);
      callbacks.onProgress?.(data.progreso ?? 0, data.mensaje ?? "");
    } catch {
      // ignore
    }
  });

  es.addEventListener("listo", (ev) => {
    try {
      const data = JSON.parse((ev as MessageEvent).data);
      callbacks.onProgress?.(1, "Completado");
      callbacks.onDone?.(data.resultado as T);
    } finally {
      close();
    }
  });

  es.addEventListener("error", (ev) => {
    const msgEv = ev as MessageEvent;
    if (msgEv.data) {
      try {
        callbacks.onError?.(JSON.parse(msgEv.data));
      } catch {
        callbacks.onError?.({ codigo: "entrada_invalida", mensaje: "Error en el trabajo." });
      }
      close();
    } else if (!closed) {
      // Verificar estado final vía GET por si la conexión cerró tras finalizar
      apiFetchJson<{ estado: string; resultado?: T; error?: ApiErrorPayload }>(`/api/trabajos/${jobId}`)
        .then((job) => {
          if (job.estado === "listo") callbacks.onDone?.(job.resultado as T);
          else if (job.error) callbacks.onError?.(job.error);
        })
        .catch(() => {
          callbacks.onError?.({ codigo: "gee_timeout", mensaje: "Se perdió la conexión SSE." });
        })
        .finally(close);
    }
  });

  return close;
}
