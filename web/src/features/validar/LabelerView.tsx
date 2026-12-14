/** Etiquetador ciego enfocado: teclado D/N/I, 1–9, ←/→, Z, Espacio, G y precarga de 2 puntos (sección 8.3). */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowRight,
  Download,
  ExternalLink,
  Maximize2,
  RotateCcw,
  Upload,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { apiFetchJson } from "@/api/client";
import {
  useCampanaPuntos,
  useGuardarEtiqueta,
  useWaybackCaptures,
  type BlindPoint,
} from "@/api/queries";
import { CoordinateText } from "@/components/CoordinateText";
import {
  Button,
  Dialog,
  EmptyState,
  ErrorState,
  Kbd,
  Panel,
  ProgressBar,
  Skeleton,
  Switch,
} from "@/components/ui";
import { DATA_PALETTES } from "@/design/data-palettes";
import { EASE_ENTER, useReducedMotion } from "@/design/motion";
import { googleEarthUrl, googleMapsUrl } from "@/lib/coords";
import { formatDegrees, formatMeters, formatNumber, formatPercent } from "@/lib/format";
import { isEditableTarget } from "@/lib/keyboard";
import { useMapStore } from "@/stores/mapStore";

const DEFAULT_CAUSE = "sin cambio visible";

export function LabelerView({ campana }: { campana: string }) {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const qc = useQueryClient();
  const reduced = useReducedMotion();
  const pushToast = useMapStore((s) => s.pushToast);

  const [onlyPending, setOnlyPending] = useState(true);
  const [interpreter, setInterpreter] = useState(
    () => window.localStorage.getItem("desliz_interprete") || ""
  );
  const [currentId, setCurrentId] = useState<string | null>(searchParams.get("punto"));
  const [selectedCause, setSelectedCause] = useState(DEFAULT_CAUSE);
  const [notes, setNotes] = useState("");
  const [beforeIdx, setBeforeIdx] = useState(0);
  const [afterIdx, setAfterIdx] = useState(-1);
  const [fullscreen, setFullscreen] = useState(false);
  const [fullscreenSide, setFullscreenSide] = useState<"antes" | "despues">("despues");
  const [showPartialResults, setShowPartialResults] = useState(false);
  const [canUndoCount, setCanUndoCount] = useState(0);

  const { data, isLoading, error, refetch } = useCampanaPuntos(campana, onlyPending);
  const saveMutation = useGuardarEtiqueta(campana);

  const points = useMemo(() => data?.puntos ?? [], [data?.puntos]);
  const causas = useMemo(() => data?.causas ?? [], [data?.causas]);
  const progreso = data?.progreso ?? { total: 0, etiquetados: 0, pendientes: 0 };

  // Punto actual seguro
  const idx = useMemo(() => {
    if (!points.length) return -1;
    if (currentId) {
      const found = points.findIndex((p) => p.id === currentId);
      if (found >= 0) return found;
    }
    return 0;
  }, [points, currentId]);

  const current: BlindPoint | null = idx >= 0 ? points[idx] : null;
  const currentKey = current?.id ?? null;
  const currentCausa = current?.causa || DEFAULT_CAUSE;
  const currentNotas = current?.notas || "";

  // Sincronizar causa/notas al cambiar de punto
  useEffect(() => {
    if (!currentKey) return;
    setSelectedCause(currentCausa);
    setNotes(currentNotas);
    setBeforeIdx(0);
    setAfterIdx(-1);
  }, [currentKey, currentCausa, currentNotas]);

  // Guardar intérprete en localStorage
  useEffect(() => {
    window.localStorage.setItem("desliz_interprete", interpreter);
  }, [interpreter]);

  // Capturas Wayback del punto actual
  const yearStart = current ? Math.max(2014, Number(current.par.split("-")[0]) - 3) : 2016;
  const { data: wbData, isLoading: loadingWb } = useWaybackCaptures(
    current?.lat ?? null,
    current?.lon ?? null,
    yearStart
  );
  const caps = wbData?.capturas ?? [];
  const capBefore = caps[Math.min(beforeIdx, Math.max(0, caps.length - 1))];
  const capAfter =
    caps[afterIdx >= 0 ? Math.min(afterIdx, Math.max(0, caps.length - 1)) : Math.max(0, caps.length - 1)];

  // PRECARGA DE LOS 2 PUNTOS SIGUIENTES (sección 8.3: la espera desaparece)
  useEffect(() => {
    if (idx < 0 || !points.length) return;
    const nextTwo = points.slice(idx + 1, idx + 3);
    for (const np of nextTwo) {
      const y0 = Math.max(2014, Number(np.par.split("-")[0]) - 3);
      qc.prefetchQuery({
        queryKey: ["wayback", np.lat, np.lon, y0],
        queryFn: () =>
          apiFetchJson<{
            capturas: Array<{ recorte_url: string }>;
          }>(`/api/imagenes/wayback?lat=${np.lat}&lon=${np.lon}&desde=${y0}`),
        staleTime: 60 * 60 * 1000,
      }).then(() => {
        const cached = qc.getQueryData<{ capturas: Array<{ recorte_url: string }> }>([
          "wayback",
          np.lat,
          np.lon,
          y0,
        ]);
        if (cached?.capturas?.length) {
          const urls = [
            cached.capturas[0]?.recorte_url,
            cached.capturas[cached.capturas.length - 1]?.recorte_url,
          ];
          for (const u of urls) {
            if (u) {
              const img = new Image();
              img.src = u;
            }
          }
        }
      });
      // Precargar también miniaturas Sentinel-2
      for (const lado of ["antes", "despues"]) {
        const img = new Image();
        img.src = `/api/imagenes/sentinel2/${lado}?lat=${np.lat}&lon=${np.lon}&par=${encodeURIComponent(np.par)}`;
      }
    }
  }, [idx, points, qc]);

  const handleLabel = useCallback(
    (label: "deslizamiento" | "no_deslizamiento" | "incierto") => {
      if (!current) return;
      const nextPoint = points[idx + 1] ?? points[idx - 1] ?? null;
      const wbNote =
        capBefore && capAfter ? `wayback antes=${capBefore.fecha} después=${capAfter.fecha}` : "";
      const combinedNotes = [notes.trim(), wbNote].filter(Boolean).join(" | ");

      // Avanzar inmediatamente (actualización optimista)
      if (nextPoint) setCurrentId(nextPoint.id);

      saveMutation.mutate(
        {
          pointId: current.id,
          etiqueta: label,
          causa: selectedCause,
          interprete: interpreter.trim(),
          notas: combinedNotes,
          version: current.version,
        },
        {
          onSuccess: () => {
            setCanUndoCount((c) => c + 1);
            pushToast({
              title: "Guardado",
              description: `${current.id} → ${label.replace("_", " ")}`,
              tone: "success",
            });
          },
          onError: (err) => {
            setCurrentId(current.id);
            pushToast({
              title: "No se pudo guardar la etiqueta",
              description: err instanceof Error ? err.message : "Conflicto de edición",
              tone: "danger",
            });
          },
        }
      );
    },
    [current, points, idx, capBefore, capAfter, notes, selectedCause, interpreter, saveMutation, pushToast]
  );

  const handleUndo = useCallback(async () => {
    try {
      const res = await apiFetchJson<{ punto: BlindPoint }>(`/api/validacion/${encodeURIComponent(campana)}/deshacer`, {
        method: "POST",
        body: JSON.stringify({ interprete: interpreter.trim() }),
      });
      setCanUndoCount((c) => Math.max(0, c - 1));
      setCurrentId(res.punto.id);
      qc.invalidateQueries({ queryKey: ["validacion-puntos", campana] });
      qc.invalidateQueries({ queryKey: ["validacion-campanas"] });
      pushToast({ title: "Etiqueta revertida", description: res.punto.id, tone: "info" });
    } catch (err) {
      pushToast({
        title: "Nada que deshacer",
        description: err instanceof Error ? err.message : "",
        tone: "warning",
      });
    }
  }, [campana, interpreter, qc, pushToast]);

  // Atajos de teclado completos: D/N/I, 1–9, ←/→, Z, Espacio, G (sección 8.3)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (isEditableTarget(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "d") {
        e.preventDefault();
        handleLabel("deslizamiento");
      } else if (k === "n") {
        e.preventDefault();
        handleLabel("no_deslizamiento");
      } else if (k === "i") {
        e.preventDefault();
        handleLabel("incierto");
      } else if (k === "z") {
        e.preventDefault();
        handleUndo();
      } else if (k === "arrowleft" && idx > 0) {
        e.preventDefault();
        setCurrentId(points[idx - 1].id);
      } else if (k === "arrowright" && idx >= 0 && idx + 1 < points.length) {
        e.preventDefault();
        setCurrentId(points[idx + 1].id);
      } else if (k === " " && current) {
        e.preventDefault();
        if (!fullscreen) setFullscreen(true);
        else setFullscreenSide((s) => (s === "antes" ? "despues" : "antes"));
      } else if (k === "g" && current) {
        e.preventDefault();
        window.open(googleEarthUrl(current.lat, current.lon), "_blank", "noopener,noreferrer");
      } else if (/^[1-9]$/.test(k)) {
        const ci = Number(k) - 1;
        if (causas[ci]) {
          e.preventDefault();
          setSelectedCause(causas[ci]);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleLabel, handleUndo, idx, points, current, fullscreen, causas]);

  // Resultados (ocultos hasta completar o confirmación explícita)
  const canShowResults = progreso.pendientes === 0 || showPartialResults;
  const { data: resultsData } = useQuery({
    queryKey: ["validacion-resultados", campana],
    queryFn: () =>
      apiFetchJson<Record<string, unknown>>(
        `/api/validacion/${encodeURIComponent(campana)}/resultados`
      ),
    enabled: canShowResults,
  });

  const { data: kappaData, refetch: refetchKappa } = useQuery({
    queryKey: ["validacion-kappa", campana],
    queryFn: () =>
      apiFetchJson<{
        disponible: boolean;
        n_objetivo: number;
        n_completados: number;
        reporte: Record<string, { n: number; acuerdo_observado: number | null; kappa: number | null; fuerza: string }> | null;
      }>(`/api/validacion/${encodeURIComponent(campana)}/kappa`),
  });

  const handleImportCsv = async (file: File) => {
    const fd = new FormData();
    fd.append("archivo", file);
    try {
      const res = await apiFetchJson<{ importadas: number }>(
        `/api/validacion/${encodeURIComponent(campana)}/importar`,
        { method: "POST", body: fd }
      );
      qc.invalidateQueries({ queryKey: ["validacion-puntos", campana] });
      qc.invalidateQueries({ queryKey: ["validacion-campanas"] });
      pushToast({ title: "CSV importado", description: `${res.importadas} etiquetas actualizadas.`, tone: "success" });
    } catch (err) {
      pushToast({ title: "Error al importar CSV", description: err instanceof Error ? err.message : "", tone: "danger" });
    }
  };

  const handleUploadRev2 = async (file: File) => {
    const fd = new FormData();
    fd.append("archivo", file);
    try {
      const res = await apiFetchJson<{ guardadas: number }>(
        `/api/validacion/${encodeURIComponent(campana)}/kappa`,
        { method: "POST", body: fd }
      );
      refetchKappa();
      pushToast({ title: "Segunda revisión guardada", description: `${res.guardadas} etiquetas.`, tone: "success" });
    } catch (err) {
      pushToast({ title: "Error al subir 2ª revisión", description: err instanceof Error ? err.message : "", tone: "danger" });
    }
  };

  if (isLoading) {
    return (
      <div className="p-6 max-w-6xl mx-auto space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-[460px]" />
      </div>
    );
  }
  if (error) {
    return (
      <div className="p-6 max-w-3xl mx-auto">
        <ErrorState message={error.message} onRetry={() => refetch()} />
      </div>
    );
  }

  const pct = progreso.total > 0 ? (100 * progreso.etiquetados) / progreso.total : 0;

  return (
    <div className="h-full overflow-y-auto p-4 lg:p-6">
      <div className="mx-auto max-w-6xl space-y-4">
        {/* Cabecera enfocada */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Button size="sm" variant="ghost" leftIcon={<ArrowLeft size={14} />} onClick={() => navigate("/validar")}>
              Campañas
            </Button>
            <div>
              <h1 className="text-[18px] font-semibold text-[var(--text-1)]">{campana}</h1>
              <p className="text-[12px] text-[var(--text-3)]">
                Etiquetado ciego garantizado: el estrato y la variante no se envían ni muestran.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <input
              type="text"
              value={interpreter}
              onChange={(e) => setInterpreter(e.target.value)}
              placeholder="Nombre del intérprete"
              aria-label="Nombre del intérprete"
              className="h-8 w-44 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 text-[13px] text-[var(--text-1)]"
            />
            <Switch
              id="val-only-pending"
              checked={onlyPending}
              onCheckedChange={setOnlyPending}
              label="Solo pendientes"
            />
          </div>
        </div>

        <ProgressBar
          value={pct}
          label={`${progreso.etiquetados} de ${progreso.total} puntos etiquetados (${progreso.pendientes} pendientes)`}
        />

        {/* Área principal de etiquetado */}
        {!current ? (
          <EmptyState
            title="¡Todos los puntos visibles están etiquetados!"
            description="Desactive «Solo pendientes» para revisar etiquetas previas o abra los resultados de la campaña abajo."
            action={
              <Button variant="secondary" onClick={() => setOnlyPending(false)}>
                Revisar todos los puntos
              </Button>
            }
          />
        ) : (
          <AnimatePresence mode="wait">
            <motion.div
              key={current.id}
              initial={reduced ? { opacity: 0 } : { opacity: 0, x: 18 }}
              animate={{ opacity: 1, x: 0 }}
              exit={reduced ? { opacity: 0 } : { opacity: 0, x: -18 }}
              transition={{ duration: reduced ? 0.12 : 0.2, ease: EASE_ENTER }}
              className="grid grid-cols-1 lg:grid-cols-12 gap-4"
            >
              {/* Columna izquierda: Imágenes Wayback antes/después + S2 + enlaces */}
              <div className="lg:col-span-8 space-y-3">
                <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-3 space-y-3">
                  <div className="flex items-center justify-between text-[12px]">
                    <span className="text-[var(--text-2)]">
                      Par <strong className="font-mono-tabular text-[var(--text-1)]">{current.par.replace("-", "→")}</strong> · observe el centro (círculo 50 m)
                    </span>
                    <Button
                      size="sm"
                      variant="ghost"
                      leftIcon={<Maximize2 size={13} />}
                      onClick={() => setFullscreen(true)}
                    >
                      Alternar pantalla completa <Kbd className="ml-1">Espacio</Kbd>
                    </Button>
                  </div>

                  {loadingWb ? (
                    <div className="grid grid-cols-2 gap-3">
                      <Skeleton className="aspect-square" />
                      <Skeleton className="aspect-square" />
                    </div>
                  ) : caps.length > 0 ? (
                    <div className="grid grid-cols-2 gap-3">
                      {[
                        { tag: "ANTES", cap: capBefore, idxVal: beforeIdx, setIdx: setBeforeIdx },
                        {
                          tag: "DESPUÉS",
                          cap: capAfter,
                          idxVal: afterIdx < 0 ? caps.length - 1 : afterIdx,
                          setIdx: setAfterIdx,
                        },
                      ].map((slot) => (
                        <div key={slot.tag} className="space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[11px] font-semibold tracking-wider text-[var(--text-2)]">
                              {slot.tag}
                            </span>
                            <select
                              aria-label={`Fecha Wayback ${slot.tag}`}
                              value={slot.idxVal}
                              onChange={(e) => slot.setIdx(Number(e.target.value))}
                              className="h-7 rounded border border-[var(--border)] bg-[var(--surface-2)] px-1.5 text-[11px] font-mono-tabular text-[var(--text-1)]"
                            >
                              {caps.map((c, ci) => (
                                <option key={c.fecha} value={ci}>
                                  {c.fecha} · {c.resolucion_m} m
                                </option>
                              ))}
                            </select>
                          </div>
                          {slot.cap && (
                            <img
                              src={slot.cap.recorte_url}
                              alt={`${slot.tag} Wayback ${slot.cap.fecha}`}
                              className="aspect-square w-full rounded-[var(--radius-control)] border border-[var(--border)] object-cover bg-[var(--surface-2)]"
                            />
                          )}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="rounded bg-[var(--surface-2)] p-3 text-[12px] text-[var(--warning)]">
                      Sin capturas de alta resolución ≤ 1 m en Wayback para este punto. Apóyese en Sentinel-2 o Google Earth Pro.
                    </p>
                  )}

                  {/* Fila inferior: Sentinel-2 antes / después + contexto rápido */}
                  <div className="grid grid-cols-3 gap-3 pt-1">
                    <div className="space-y-1">
                      <span className="text-[11px] font-mono-tabular text-[var(--text-3)]">
                        S2 {current.par.split("-")[0]}
                      </span>
                      <img
                        src={`/api/imagenes/sentinel2/antes?lat=${current.lat}&lon=${current.lon}&par=${encodeURIComponent(current.par)}`}
                        alt={`Sentinel-2 ${current.par.split("-")[0]}`}
                        className="aspect-square w-full rounded-[var(--radius-control)] border border-[var(--border)] object-cover bg-[var(--surface-2)]"
                      />
                    </div>
                    <div className="space-y-1">
                      <span className="text-[11px] font-mono-tabular text-[var(--text-3)]">
                        S2 {current.par.split("-")[1]}
                      </span>
                      <img
                        src={`/api/imagenes/sentinel2/despues?lat=${current.lat}&lon=${current.lon}&par=${encodeURIComponent(current.par)}`}
                        alt={`Sentinel-2 ${current.par.split("-")[1]}`}
                        className="aspect-square w-full rounded-[var(--radius-control)] border border-[var(--border)] object-cover bg-[var(--surface-2)]"
                      />
                    </div>
                    <div className="flex flex-col justify-between rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5 text-[12px]">
                      <div className="space-y-1.5">
                        <span className="text-[11px] uppercase tracking-wider text-[var(--text-3)]">
                          Ubicación y enlaces
                        </span>
                        <CoordinateText lat={current.lat} lon={current.lon} compact />
                      </div>
                      <div className="space-y-1.5 pt-2">
                        <a
                          href={googleEarthUrl(current.lat, current.lon)}
                          target="_blank"
                          rel="noreferrer"
                          className="flex items-center justify-between rounded border border-[var(--border)] bg-[var(--surface-1)] px-2 py-1 text-[12px] text-[var(--text-1)] hover:border-[var(--accent)]"
                        >
                          <span>Google Earth</span>
                          <span className="flex items-center gap-1">
                            <Kbd>G</Kbd>
                            <ExternalLink size={11} />
                          </span>
                        </a>
                        <a
                          href={googleMapsUrl(current.lat, current.lon)}
                          target="_blank"
                          rel="noreferrer"
                          className="flex items-center justify-between rounded border border-[var(--border)] bg-[var(--surface-1)] px-2 py-1 text-[12px] text-[var(--text-1)] hover:border-[var(--accent)]"
                        >
                          <span>Google Maps</span>
                          <ExternalLink size={11} />
                        </a>
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              {/* Columna derecha: Ficha del punto, causas 1–9, notas, D/N/I, ←/→/Z */}
              <div className="lg:col-span-4">
                <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-3.5">
                  <div className="flex items-baseline justify-between">
                    <span data-testid="labeler-point-id" className="font-mono-tabular text-[16px] font-semibold text-[var(--text-1)]">
                      {current.id}
                    </span>
                    <span className="font-mono-tabular text-[12px] text-[var(--text-3)]">
                      {idx + 1} / {points.length}
                    </span>
                  </div>

                  <p className="text-[12px] font-mono-tabular text-[var(--text-2)]">
                    Pendiente {formatDegrees(current.pendiente_deg, 0)} · {formatMeters(current.altitud_m)} ·{" "}
                    {current.cobertura_nombre}
                  </p>

                  {current.etiqueta && (
                    <div className="rounded-[var(--radius-control)] border border-[var(--border-strong)] bg-[var(--surface-2)] px-2.5 py-1.5 text-[12px]">
                      Etiqueta actual:{" "}
                      <strong
                        style={{
                          color:
                            DATA_PALETTES.validationLabels[current.etiqueta] ?? "var(--text-1)",
                        }}
                      >
                        {current.etiqueta.replace("_", " ")}
                      </strong>{" "}
                      {current.causa && `· ${current.causa}`}
                    </div>
                  )}

                  {/* Causas 1–9 */}
                  <div className="space-y-1.5">
                    <span className="text-[12px] font-medium text-[var(--text-2)]">Causa del cambio (teclas 1–9)</span>
                    <div className="grid grid-cols-2 gap-1.5">
                      {causas.map((c, ci) => {
                        const active = selectedCause === c;
                        return (
                          <button
                            key={c}
                            type="button"
                            onClick={() => setSelectedCause(c)}
                            aria-pressed={active}
                            className={`flex items-center gap-1.5 rounded-[var(--radius-control)] border px-2 py-1 text-left text-[11px] cursor-pointer transition-colors ${
                              active
                                ? "border-[var(--accent)] bg-[var(--accent-muted)] text-[var(--text-1)] font-medium"
                                : "border-[var(--border)] bg-[var(--surface-2)] text-[var(--text-2)] hover:text-[var(--text-1)]"
                            }`}
                          >
                            <Kbd>{ci + 1}</Kbd>
                            <span className="truncate">{c}</span>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Notas */}
                  <label className="block space-y-1">
                    <span className="text-[12px] text-[var(--text-2)]">Notas (opcional)</span>
                    <input
                      type="text"
                      value={notes}
                      onChange={(e) => setNotes(e.target.value)}
                      placeholder="Observaciones de fotointerpretación…"
                      className="h-8 w-full rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 text-[13px] text-[var(--text-1)]"
                    />
                  </label>

                  {/* Botones de etiquetado D / N / I */}
                  <div className="space-y-2 pt-1">
                    <Button
                      variant="primary"
                      size="lg"
                      className="w-full justify-between"
                      style={{ backgroundColor: DATA_PALETTES.validationLabels.deslizamiento, color: "#fff" }}
                      onClick={() => handleLabel("deslizamiento")}
                    >
                      <span>Deslizamiento</span>
                      <Kbd>D</Kbd>
                    </Button>
                    <Button
                      variant="secondary"
                      size="lg"
                      className="w-full justify-between"
                      onClick={() => handleLabel("no_deslizamiento")}
                    >
                      <span>No es deslizamiento</span>
                      <Kbd>N</Kbd>
                    </Button>
                    <Button
                      variant="secondary"
                      size="lg"
                      className="w-full justify-between"
                      onClick={() => handleLabel("incierto")}
                    >
                      <span>Incierto</span>
                      <Kbd>I</Kbd>
                    </Button>
                  </div>

                  {/* Navegación ← / → / Z */}
                  <div className="grid grid-cols-3 gap-2 pt-1">
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={idx <= 0}
                      leftIcon={<ArrowLeft size={13} />}
                      onClick={() => idx > 0 && setCurrentId(points[idx - 1].id)}
                    >
                      Ant.
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={idx + 1 >= points.length}
                      onClick={() => idx + 1 < points.length && setCurrentId(points[idx + 1].id)}
                    >
                      Sig. <ArrowRight size={13} />
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={canUndoCount === 0}
                      leftIcon={<RotateCcw size={13} />}
                      onClick={handleUndo}
                    >
                      <Kbd>Z</Kbd>
                    </Button>
                  </div>
                </div>
              </div>
            </motion.div>
          </AnimatePresence>
        )}

        {/* Herramientas secundarias: importar CSV, 2ª revisión y kappa, resultados ocultos */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {data?.tipo === "muestra" && (
            <Panel title="Importar Google Earth Pro y segunda revisión (kappa)" defaultOpen={false}>
              <div className="space-y-3 text-[12px]">
                <div className="flex flex-wrap items-center gap-2">
                  <label className="inline-flex items-center gap-1.5 h-8 px-3 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] text-[var(--text-1)] hover:border-[var(--accent)] cursor-pointer">
                    <Upload size={13} /> Importar CSV etiquetado
                    <input
                      type="file"
                      accept=".csv"
                      className="sr-only"
                      onChange={(e) => e.target.files?.[0] && handleImportCsv(e.target.files[0])}
                    />
                  </label>
                  <a
                    href={`/api/validacion/${encodeURIComponent(campana)}/revision2?formato=csv`}
                    className="inline-flex items-center gap-1.5 h-8 px-3 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] text-[var(--text-1)] hover:border-[var(--accent)]"
                  >
                    <Download size={13} /> CSV 2º intérprete
                  </a>
                  <a
                    href={`/api/validacion/${encodeURIComponent(campana)}/revision2?formato=kml`}
                    className="inline-flex items-center gap-1.5 h-8 px-3 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] text-[var(--text-1)] hover:border-[var(--accent)]"
                  >
                    <Download size={13} /> KML 2º intérprete
                  </a>
                </div>

                <div className="border-t border-[var(--border)] pt-2.5 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-[var(--text-2)]">
                      Subconjunto 20 %: {kappaData?.n_completados ?? 0} / {kappaData?.n_objetivo ?? 0}
                    </span>
                    <label className="inline-flex items-center gap-1.5 h-7 px-2.5 rounded border border-[var(--border)] bg-[var(--surface-2)] cursor-pointer">
                      <Upload size={12} /> Subir 2ª revisión
                      <input
                        type="file"
                        accept=".csv"
                        className="sr-only"
                        onChange={(e) => e.target.files?.[0] && handleUploadRev2(e.target.files[0])}
                      />
                    </label>
                  </div>

                  {kappaData?.disponible && kappaData.reporte && (
                    <div className="grid grid-cols-2 gap-2 font-mono-tabular">
                      {Object.entries(kappaData.reporte).map(([k, v]) => (
                        <div key={k} className="rounded bg-[var(--surface-2)] p-2">
                          <span className="block text-[11px] text-[var(--text-3)]">{k.replace("_", " ")}</span>
                          <span className="text-[14px] font-semibold text-[var(--text-1)]">
                            κ = {formatNumber(v.kappa, 3)}
                          </span>
                          <span className="block text-[11px] text-[var(--text-2)]">
                            Acuerdo {formatPercent(v.acuerdo_observado)} · {v.fuerza}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </Panel>
          )}

          <Panel
            title="Resultados de la campaña"
            defaultOpen={progreso.pendientes === 0}
          >
            {progreso.pendientes > 0 && !showPartialResults ? (
              <div className="space-y-2 text-[12px] text-[var(--text-2)]">
                <p>
                  Los resultados permanecen ocultos hasta completar los {progreso.total} puntos para no sesgar el etiquetado ciego.
                </p>
                <Switch
                  id="val-show-partial"
                  checked={showPartialResults}
                  onCheckedChange={setShowPartialResults}
                  label="Confirmar y mostrar resultados parciales"
                />
              </div>
            ) : (
              <div className="space-y-2 text-[12px]">
                {resultsData?.tipo === "zonas" ? (
                  <pre className="overflow-auto rounded bg-[var(--surface-2)] p-2.5 text-[11px] font-mono-tabular text-[var(--text-1)]">
                    {JSON.stringify((resultsData as { comparacion?: unknown }).comparacion, null, 2)}
                  </pre>
                ) : (
                  <div className="space-y-1.5">
                    {((resultsData as { variantes?: Array<Record<string, unknown>> })?.variantes ?? []).map((v) => (
                      <div key={String(v.variante)} className="flex items-center justify-between rounded bg-[var(--surface-2)] px-2.5 py-1.5 font-mono-tabular">
                        <span className="font-semibold text-[var(--text-1)]">Variante {String(v.variante)}</span>
                        <span className="text-[var(--text-2)]">
                          P={formatPercent(v.precision as number | null)} · R={formatPercent(v.exhaustividad as number | null)} · F1={formatNumber(v.f1 as number | null, 3)}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </Panel>
        </div>
      </div>

      {/* Modal pantalla completa Espacio: alterna antes/después */}
      <Dialog
        open={fullscreen}
        onOpenChange={setFullscreen}
        title={`${current?.id ?? ""} · ${fullscreenSide === "antes" ? `ANTES (${capBefore?.fecha ?? ""})` : `DESPUÉS (${capAfter?.fecha ?? ""})`}`}
        description="Pulse la barra espaciadora para alternar entre antes y después."
        maxWidth="max-w-3xl"
      >
        <div className="space-y-3">
          <div className="flex justify-center">
            <img
              src={fullscreenSide === "antes" ? capBefore?.recorte_url : capAfter?.recorte_url}
              alt={`Vista completa ${fullscreenSide}`}
              className="max-h-[65vh] rounded-[var(--radius-control)] border border-[var(--border)] object-contain"
            />
          </div>
          <div className="flex justify-center gap-2">
            <Button
              size="sm"
              variant={fullscreenSide === "antes" ? "primary" : "secondary"}
              onClick={() => setFullscreenSide("antes")}
            >
              Antes ({capBefore?.fecha ?? "—"})
            </Button>
            <Button
              size="sm"
              variant={fullscreenSide === "despues" ? "primary" : "secondary"}
              onClick={() => setFullscreenSide("despues")}
            >
              Después ({capAfter?.fecha ?? "—"})
            </Button>
          </div>
        </div>
      </Dialog>
    </div>
  );
}
