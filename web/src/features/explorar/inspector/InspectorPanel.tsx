/** Inspector derecho (380 px): Punto, Polígono, Área seleccionada, Evento y Perfil del terreno. */

import turfArea from "@turf/area";
import turfBuffer from "@turf/buffer";
import { point as turfPoint } from "@turf/helpers";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Bookmark,
  CircleDot,
  Download,
  ExternalLink,
  Layers,
  MapPin,
  Play,
  Radar,
  Trash2,
  X,
} from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { apiFetchJson, subscribeToJob } from "@/api/client";
import {
  useParroquias,
  usePointContext,
  usePointSerie,
  useSavedAreas,
  useWaybackCaptures,
  useZonas,
} from "@/api/queries";
import { CoordinateText } from "@/components/CoordinateText";
import { EChart } from "@/components/EChart";
import { Kpi } from "@/components/Kpi";
import { Button, ErrorState, ProgressBar, SegmentedControl, Skeleton } from "@/components/ui";
import { DATA_PALETTES, confidenceColor, zoneColor } from "@/design/data-palettes";
import { PANEL_SPRING, useReducedMotion } from "@/design/motion";
import { googleEarthUrl, googleMapsUrl } from "@/lib/coords";
import {
  filterCandidates,
  summarizeCandidates,
  type CandidateFeature,
} from "@/lib/filters";
import {
  formatAreaHa,
  formatAreaKm2,
  formatAreaM2,
  formatConfidence,
  formatDegrees,
  formatDistanceM,
  formatMeters,
  formatNumber,
  formatPercent,
} from "@/lib/format";
import { useFilterStore } from "@/stores/filterStore";
import { useMapStore } from "@/stores/mapStore";
import {
  useSelectionStore,
  type ProfilePoint,
  type RegionAnalysisResult,
} from "@/stores/selectionStore";
import type { MultiPolygon, Polygon } from "geojson";

export function InspectorPanel({
  allCandidates,
  onOpenExport,
}: {
  allCandidates: CandidateFeature[];
  onOpenExport: () => void;
}) {
  const mode = useSelectionStore((s) => s.mode);
  const clearSelection = useSelectionStore((s) => s.clearSelection);
  const reduced = useReducedMotion();

  if (mode === "none") return null;

  const titles: Record<string, string> = {
    point: "Inspector de punto",
    polygon: "Polígono candidato",
    area: "Área seleccionada",
    event: "Análisis de evento",
    profile: "Perfil del terreno",
  };

  return (
    <motion.aside
      aria-label={titles[mode] ?? "Inspector"}
      initial={reduced ? { opacity: 0 } : { opacity: 0, x: 28 }}
      animate={{ opacity: 1, x: 0 }}
      exit={reduced ? { opacity: 0 } : { opacity: 0, x: 20 }}
      transition={reduced ? { duration: 0.12 } : PANEL_SPRING}
      className="glass-panel absolute right-3 top-3 bottom-16 z-20 flex w-[380px] max-w-[92vw] flex-col overflow-hidden"
    >
      <div className="flex items-center justify-between border-b border-[var(--border)] px-3.5 py-2.5">
        <h2 className="text-[14px] font-semibold text-[var(--text-1)]">{titles[mode]}</h2>
        <button
          type="button"
          onClick={clearSelection}
          aria-label="Cerrar inspector"
          className="rounded p-1 text-[var(--text-3)] hover:bg-[var(--surface-2)] hover:text-[var(--text-1)] cursor-pointer"
        >
          <X size={15} />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-3.5 space-y-4">
        {mode === "point" && <PointInspector />}
        {mode === "polygon" && <PolygonInspector />}
        {mode === "area" && (
          <AreaInspector allCandidates={allCandidates} onOpenExport={onOpenExport} />
        )}
        {mode === "event" && <EventInspector />}
        {mode === "profile" && <ProfileInspector />}
      </div>
    </motion.aside>
  );
}

/* --- 1. Inspector de Punto --- */

function PointInspector() {
  const pt = useSelectionStore((s) => s.point);
  const selectArea = useSelectionStore((s) => s.selectArea);
  const pair = useMapStore((s) => s.pair);
  const [beforeIdx, setBeforeIdx] = useState(0);
  const [afterIdx, setAfterIdx] = useState(-1);

  const { data: ctx, isLoading: loadingCtx, error: ctxErr, refetch: refetchCtx } = usePointContext(
    pt?.lat ?? null,
    pt?.lon ?? null,
    pair
  );
  const { data: serie, isLoading: loadingSerie } = usePointSerie(pt?.lat ?? null, pt?.lon ?? null);
  const { data: wb } = useWaybackCaptures(pt?.lat ?? null, pt?.lon ?? null);

  const ndviOption = useMemo(() => {
    if (!serie) return null;
    return {
      xAxis: { type: "category", data: serie.anual.map((a) => String(a.anio)) },
      yAxis: { type: "value", name: "NDVI", min: 0, max: 1 },
      series: [
        {
          name: "Mediana anual",
          type: "line",
          smooth: true,
          data: serie.anual.map((a) => a.ndvi),
          itemStyle: { color: "#4C9BD6" },
          lineStyle: { width: 2.5 },
        },
      ],
    };
  }, [serie]);

  if (!pt) return null;

  const caps = wb?.capturas ?? [];
  const capBefore = caps[Math.min(beforeIdx, Math.max(0, caps.length - 1))];
  const capAfter =
    caps[afterIdx >= 0 ? Math.min(afterIdx, Math.max(0, caps.length - 1)) : Math.max(0, caps.length - 1)];

  const handleBufferArea = () => {
    const buf = turfBuffer(turfPoint([pt.lon, pt.lat]), 0.5, { units: "kilometers" });
    if (buf?.geometry && (buf.geometry.type === "Polygon" || buf.geometry.type === "MultiPolygon")) {
      selectArea(buf.geometry, "Buffer 500 m alrededor del punto");
    }
  };

  return (
    <div className="space-y-4">
      <CoordinateText lat={pt.lat} lon={pt.lon} />

      <div className="flex gap-2">
        <a
          href={googleEarthUrl(pt.lat, pt.lon)}
          target="_blank"
          rel="noreferrer"
          className="flex-1 inline-flex items-center justify-center gap-1.5 h-8 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] text-[12px] text-[var(--text-1)] hover:border-[var(--accent)]"
        >
          Google Earth <ExternalLink size={12} />
        </a>
        <a
          href={googleMapsUrl(pt.lat, pt.lon)}
          target="_blank"
          rel="noreferrer"
          className="flex-1 inline-flex items-center justify-center gap-1.5 h-8 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] text-[12px] text-[var(--text-1)] hover:border-[var(--accent)]"
        >
          Google Maps <ExternalLink size={12} />
        </a>
      </div>

      {loadingCtx ? (
        <div className="grid grid-cols-2 gap-2">
          <Skeleton className="h-14" />
          <Skeleton className="h-14" />
          <Skeleton className="h-14" />
          <Skeleton className="h-14" />
        </div>
      ) : ctxErr ? (
        <ErrorState message={ctxErr.message} onRetry={() => refetchCtx()} />
      ) : (
        ctx && (
          <div className="space-y-2.5">
            <div className="grid grid-cols-2 gap-2 text-[12px]">
              <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
                <span className="text-[var(--text-3)]">Pendiente · Altitud</span>
                <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">
                  {formatDegrees(ctx.pendiente_deg)} · {formatMeters(ctx.altitud_m)}
                </p>
              </div>
              <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
                <span className="text-[var(--text-3)]">Zona · Cobertura</span>
                <p className="mt-0.5 text-[var(--text-1)] truncate">
                  {ctx.zona_nombre ?? "—"} · {ctx.cobertura_nombre}
                </p>
              </div>
              <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
                <span className="text-[var(--text-3)]">ΔNDVI ({pair.replace("-", "→")})</span>
                <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">
                  {formatNumber(ctx.dndvi, 3)}
                </p>
              </div>
              <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
                <span className="text-[var(--text-3)]">Umbral aplicado</span>
                <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">
                  {formatNumber(ctx.umbral_aplicado.umbral_dndvi, 3)}
                  {ctx.umbral_aplicado.sigma ? ` (σ=${formatNumber(ctx.umbral_aplicado.sigma, 3)})` : ""}
                </p>
              </div>
            </div>

            {ctx.lluvia && (
              <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5 text-[12px]">
                <span className="text-[var(--text-3)]">Lluvia en el periodo (CHIRPS)</span>
                <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">
                  Máx. 5 d: {formatNumber(ctx.lluvia.max_acc_mm, 1)} mm (P{formatNumber(ctx.lluvia.max_percentile, 0)}) ·{" "}
                  {ctx.lluvia.days_over_p95 ?? 0} días &gt; P95
                </p>
              </div>
            )}
          </div>
        )
      )}

      {/* Imágenes Wayback antes / después */}
      {caps.length > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-[12px]">
            <span className="font-medium text-[var(--text-1)]">Alta resolución (Wayback)</span>
            <span className="text-[var(--text-3)]">{caps.length} capturas</span>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {[
              { label: "Antes", cap: capBefore, idx: beforeIdx, setIdx: setBeforeIdx },
              { label: "Después", cap: capAfter, idx: afterIdx < 0 ? caps.length - 1 : afterIdx, setIdx: setAfterIdx },
            ].map((slot) => (
              <div key={slot.label} className="space-y-1">
                <select
                  aria-label={`Fecha Wayback ${slot.label}`}
                  value={slot.idx}
                  onChange={(e) => slot.setIdx(Number(e.target.value))}
                  className="h-7 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-1.5 text-[11px] font-mono-tabular text-[var(--text-1)]"
                >
                  {caps.map((c, i) => (
                    <option key={c.fecha} value={i}>
                      {c.fecha}
                    </option>
                  ))}
                </select>
                {slot.cap && (
                  <img
                    src={slot.cap.recorte_url}
                    alt={`Wayback ${slot.label} ${slot.cap.fecha}`}
                    className="aspect-square w-full rounded-[var(--radius-control)] border border-[var(--border)] object-cover"
                    loading="lazy"
                  />
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Miniaturas Sentinel-2 */}
      <div className="space-y-1.5">
        <span className="text-[12px] font-medium text-[var(--text-1)]">Sentinel-2 (600 m × 600 m)</span>
        <div className="grid grid-cols-2 gap-2">
          <img
            src={`/api/imagenes/sentinel2/antes?lat=${pt.lat}&lon=${pt.lon}&par=${encodeURIComponent(pair)}`}
            alt={`Sentinel-2 inicio ${pair}`}
            className="aspect-square w-full rounded-[var(--radius-control)] border border-[var(--border)] object-cover"
            loading="lazy"
          />
          <img
            src={`/api/imagenes/sentinel2/despues?lat=${pt.lat}&lon=${pt.lon}&par=${encodeURIComponent(pair)}`}
            alt={`Sentinel-2 fin ${pair}`}
            className="aspect-square w-full rounded-[var(--radius-control)] border border-[var(--border)] object-cover"
            loading="lazy"
          />
        </div>
      </div>

      {/* Serie NDVI */}
      {loadingSerie ? (
        <Skeleton className="h-44" />
      ) : (
        ndviOption && <EChart title="Serie temporal NDVI" option={ndviOption} height={190} exportName="serie_ndvi_punto" />
      )}

      <Button variant="secondary" size="sm" className="w-full" leftIcon={<CircleDot size={14} />} onClick={handleBufferArea}>
        Usar buffer de 500 m como área
      </Button>
    </div>
  );
}

/* --- 2. Inspector de Polígono Candidato --- */

function PolygonInspector() {
  const poly = useSelectionStore((s) => s.polygon);
  const selectPoint = useSelectionStore((s) => s.selectPoint);
  const selectArea = useSelectionStore((s) => s.selectArea);

  if (!poly) return null;
  const p = poly.properties;
  const col = confidenceColor(p.score_max);

  const handleUseBuffer = () => {
    const buf = turfBuffer(turfPoint([p.lon, p.lat]), 0.8, { units: "kilometers" });
    if (buf?.geometry && (buf.geometry.type === "Polygon" || buf.geometry.type === "MultiPolygon")) {
      selectArea(buf.geometry, `Entorno de ${p.id}`);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <div>
          <p className="font-mono-tabular text-[14px] font-semibold text-[var(--text-1)]">{p.id}</p>
          <p className="text-[12px] text-[var(--text-2)]">
            Variante {p.variant ?? "B2"} · Par {p.pair ?? "—"}
          </p>
        </div>
        <span
          className="inline-flex items-center gap-1.5 rounded-[var(--radius-pill)] border px-2.5 py-0.5 text-[12px] font-medium"
          style={{ borderColor: col, color: col }}
        >
          {formatConfidence(p.score_max)}
        </span>
      </div>

      <CoordinateText lat={p.lat} lon={p.lon} />

      <div className="grid grid-cols-2 gap-2 text-[12px]">
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
          <span className="text-[var(--text-3)]">Área</span>
          <p className="mt-0.5 font-mono-tabular text-[15px] font-semibold text-[var(--text-1)]">
            {formatAreaM2(p.area_m2)}
          </p>
        </div>
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
          <span className="text-[var(--text-3)]">Pendiente media</span>
          <p className="mt-0.5 font-mono-tabular text-[15px] font-semibold text-[var(--text-1)]">
            {formatDegrees(p.slope)}
          </p>
        </div>
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
          <span className="text-[var(--text-3)]">ΔNDVI · ΔBSI</span>
          <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">
            {formatNumber(p.dNDVI, 3)} · {formatNumber(p.dBSI, 3)}
          </p>
        </div>
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
          <span className="text-[var(--text-3)]">Altitud · Recurrencia</span>
          <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">
            {formatMeters(p.elevation)} · {p.recurrence ?? 1} par(es)
          </p>
        </div>
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
          <span className="text-[var(--text-3)]">Zona física</span>
          <p className="mt-0.5 flex items-center gap-1.5 text-[var(--text-1)]">
            <span className="h-2 w-2 rounded-full" style={{ backgroundColor: zoneColor(p.zona) }} />
            <span className="truncate">{p.zona_nombre ?? "—"}</span>
          </p>
        </div>
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
          <span className="text-[var(--text-3)]">Probabilidad ML</span>
          <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">
            {p.prob_deslizamiento != null ? formatPercent(p.prob_deslizamiento, 1) : "—"}
          </p>
        </div>
      </div>

      <div className="space-y-2">
        <Button
          variant="primary"
          size="sm"
          className="w-full"
          leftIcon={<MapPin size={14} />}
          onClick={() => selectPoint(p.lat, p.lon)}
        >
          Inspeccionar centroide (Wayback, S2 y serie NDVI)
        </Button>
        <Button
          variant="secondary"
          size="sm"
          className="w-full"
          leftIcon={<CircleDot size={14} />}
          onClick={handleUseBuffer}
        >
          Usar entorno (800 m) como área de análisis
        </Button>
      </div>
    </div>
  );
}

/* --- 3. Inspector de Área Seleccionada (flujo completo 9.3) --- */

function AreaInspector({
  allCandidates,
  onOpenExport,
}: {
  allCandidates: CandidateFeature[];
  onOpenExport: () => void;
}) {
  const area = useSelectionStore((s) => s.area);
  const selectArea = useSelectionStore((s) => s.selectArea);
  const areaAnalysis = useSelectionStore((s) => s.areaAnalysis);
  const setAreaAnalysis = useSelectionStore((s) => s.setAreaAnalysis);
  const compareMode = useSelectionStore((s) => s.areaCompareMode);
  const setCompareMode = useSelectionStore((s) => s.setAreaCompareMode);

  const pair = useMapStore((s) => s.pair);
  const variant = useMapStore((s) => s.variant);
  const scenarioOverrides = useMapStore((s) => s.scenarioOverrides);
  const pushToast = useMapStore((s) => s.pushToast);

  const filterState = useFilterStore();
  const qc = useQueryClient();

  const [jobState, setJobState] = useState<{ id: string; pct: number; msg: string } | null>(null);
  const [saveName, setSaveName] = useState("");
  const { data: savedAreas } = useSavedAreas();
  const { data: zonas } = useZonas();
  const { data: parroquias } = useParroquias();

  // Paso 2 (cliente < 100 ms): resumen instantáneo con Turf
  const instant = useMemo(() => {
    if (!area) return null;
    const areaM2 = turfArea({ type: "Feature", properties: {}, geometry: area.geometry });
    const { visible } = filterCandidates(
      allCandidates,
      { ...filterState, onlyInSelectedArea: true },
      area.geometry
    );
    const stats = summarizeCandidates(visible);
    return { areaKm2: areaM2 / 1e6, ...stats };
  }, [area, allCandidates, filterState]);

  // Paso 3: POST /api/region/resumen (< 5 s)
  const { data: terrainSummary, isLoading: loadingSummary } = useQuery({
    queryKey: ["region-resumen", pair, area ? JSON.stringify(area.geometry).slice(0, 120) : ""],
    queryFn: () =>
      apiFetchJson<{
        area_km2: number;
        excede_limite_analisis: boolean;
        zonas: Array<{ zona: number; nombre: string; porcentaje: number; color: string }>;
        histograma_pendiente: Array<{ desde: number; hasta: number; conteo: number }>;
        histograma_altitud: Array<{ desde: number; hasta: number; conteo: number }>;
        cobertura: Array<{ codigo: number; nombre: string; porcentaje: number }>;
        area_candidata_ha: { A: number; B: number; B2: number; sin_evidencia: number };
      }>("/api/region/resumen", {
        method: "POST",
        body: JSON.stringify({ geometria: area?.geometry, par: pair }),
      }),
    enabled: Boolean(area),
    staleTime: 10 * 60 * 1000,
  });

  if (!area || !instant) return null;

  // Paso 5: POST /api/region/analisis (trabajo SSE a 10 m)
  const runDetailedAnalysis = async () => {
    try {
      const job = await apiFetchJson<{ id: string }>("/api/region/analisis", {
        method: "POST",
        body: JSON.stringify({
          geometria: area.geometry,
          par: pair,
          variante: variant,
          parametros: scenarioOverrides,
        }),
      });
      setJobState({ id: job.id, pct: 8, msg: "En cola…" });
      subscribeToJob<RegionAnalysisResult>(job.id, {
        onProgress: (p, msg) => setJobState({ id: job.id, pct: Math.round(p * 100), msg }),
        onDone: (res) => {
          setJobState(null);
          setAreaAnalysis(res);
          setCompareMode("actual");
          pushToast({
            title: "Análisis a 10 m completado",
            description: `${res.candidatos.features.length} polígonos detectados en el área.`,
            tone: "success",
          });
        },
        onError: (err) => {
          setJobState(null);
          pushToast({ title: "Error en análisis de región", description: err.mensaje, tone: "danger" });
        },
      });
    } catch (err) {
      pushToast({
        title: "No se pudo analizar la región",
        description: err instanceof Error ? err.message : "",
        tone: "danger",
      });
    }
  };

  const handleCancelJob = async () => {
    if (!jobState) return;
    await apiFetchJson(`/api/trabajos/${jobState.id}`, { method: "DELETE" }).catch(() => {});
    setJobState(null);
  };

  const handleSaveArea = async () => {
    const nombre = saveName.trim() || area.name;
    await apiFetchJson("/api/areas", {
      method: "POST",
      body: JSON.stringify({ nombre, geometria: area.geometry }),
    });
    setSaveName("");
    qc.invalidateQueries({ queryKey: ["areas-guardadas"] });
    pushToast({ title: "Área guardada", description: nombre, tone: "success" });
  };

  const handleDeleteArea = async (id: string) => {
    await apiFetchJson(`/api/areas/${encodeURIComponent(id)}`, { method: "DELETE" });
    qc.invalidateQueries({ queryKey: ["areas-guardadas"] });
  };

  const slopeOption = terrainSummary
    ? {
        xAxis: { type: "category", data: terrainSummary.histograma_pendiente.map((b) => `${b.desde}°`) },
        yAxis: { type: "value", show: false },
        grid: { left: 10, right: 10, top: 10, bottom: 24 },
        series: [
          {
            type: "bar",
            data: terrainSummary.histograma_pendiente.map((b) => b.conteo),
            itemStyle: { color: "#C9A27A", borderRadius: [3, 3, 0, 0] },
          },
        ],
      }
    : null;

  return (
    <div className="space-y-4">
      <div>
        <p className="text-[14px] font-semibold text-[var(--text-1)]">{area.name}</p>
        <p className="text-[12px] text-[var(--text-3)]">
          Resumen inmediato en cliente · los polígonos fuera del área se atenúan al 25 %.
        </p>
      </div>

      {/* KPIs instantáneos (< 100 ms) */}
      <div className="grid grid-cols-2 gap-2">
        <Kpi label="Superficie del área" value={instant.areaKm2} unit="km²" digits={2} animate={false} />
        <Kpi label="Candidatos dentro" value={instant.count} digits={0} animate={false} />
      </div>

      <div className="grid grid-cols-3 gap-1.5 text-center text-[11px] font-mono-tabular">
        {([1, 2, 3] as const).map((lvl) => (
          <div key={lvl} className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2">
            <span className="block text-[var(--text-3)]">
              {lvl === 1 ? "Baja" : lvl === 2 ? "Media" : "Alta"}
            </span>
            <span className="font-semibold" style={{ color: DATA_PALETTES.confidence[lvl] }}>
              {formatAreaHa(instant.byConfHa[lvl])}
            </span>
          </div>
        ))}
      </div>

      {/* Acciones principales: Analizar 10 m + Exportar */}
      <div className="flex gap-2">
        <Button
          variant="primary"
          size="sm"
          className="flex-1"
          disabled={jobState !== null || terrainSummary?.excede_limite_analisis}
          leftIcon={<Play size={13} />}
          onClick={runDetailedAnalysis}
        >
          Analizar a 10 m
        </Button>
        <Button
          variant="secondary"
          size="sm"
          leftIcon={<Download size={13} />}
          onClick={onOpenExport}
        >
          Exportar
        </Button>
      </div>

      {terrainSummary?.excede_limite_analisis && (
        <p className="text-[12px] text-[var(--warning)]">
          El área supera el límite de 150 km² para el análisis detallado a 10 m. Redúzcala para ejecutarlo.
        </p>
      )}

      {jobState && (
        <div className="rounded-[var(--radius-control)] border border-[var(--accent)]/40 bg-[var(--surface-2)] p-3 space-y-2">
          <ProgressBar value={jobState.pct} label={jobState.msg} />
          <Button size="sm" variant="ghost" onClick={handleCancelJob}>
            Cancelar trabajo
          </Button>
        </div>
      )}

      {areaAnalysis && (
        <div className="rounded-[var(--radius-control)] border border-[var(--success)]/50 bg-[var(--surface-2)] p-3 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[12px] font-semibold text-[var(--success)]">
              Análisis 10 m listo ({areaAnalysis.candidatos.features.length} pol.)
            </span>
            <SegmentedControl
              ariaLabel="Comparar análisis nuevo con anterior"
              value={compareMode}
              onChange={setCompareMode}
              options={[
                { value: "actual", label: "Ahora" },
                { value: "antes", label: "Antes" },
              ]}
            />
          </div>
          {areaAnalysis.es_escenario_no_oficial && (
            <p className="text-[11px] text-[var(--warning)]">Escenario no oficial (Modo investigador)</p>
          )}
        </div>
      )}

      {/* Resumen del terreno del servidor */}
      {loadingSummary ? (
        <Skeleton className="h-32" />
      ) : (
        terrainSummary && (
          <div className="space-y-3 border-t border-[var(--border)] pt-3">
            <div className="space-y-1.5">
              <span className="text-[12px] font-medium text-[var(--text-1)]">Zonas ZE que cruza</span>
              {terrainSummary.zonas.map((z) => (
                <div key={z.zona} className="space-y-0.5 text-[12px]">
                  <div className="flex justify-between">
                    <span className="text-[var(--text-2)]">{z.nombre}</span>
                    <span className="font-mono-tabular text-[var(--text-1)]">{z.porcentaje} %</span>
                  </div>
                  <div className="h-1.5 w-full rounded-full bg-[var(--surface-3)] overflow-hidden">
                    <div className="h-full rounded-full" style={{ width: `${z.porcentaje}%`, backgroundColor: z.color }} />
                  </div>
                </div>
              ))}
            </div>

            {slopeOption && <EChart title="Histograma de pendiente (°)" option={slopeOption} height={130} />}

            <div className="space-y-1 text-[12px]">
              <span className="font-medium text-[var(--text-1)]">Área candidata por variante</span>
              <div className="grid grid-cols-3 gap-1.5 font-mono-tabular">
                <div className="rounded bg-[var(--surface-2)] p-2">
                  <span className="text-[11px] text-[var(--text-3)] block">Var. A</span>
                  {formatAreaHa(terrainSummary.area_candidata_ha.A)}
                </div>
                <div className="rounded bg-[var(--surface-2)] p-2">
                  <span className="text-[11px] text-[var(--text-3)] block">Var. B</span>
                  {formatAreaHa(terrainSummary.area_candidata_ha.B)}
                </div>
                <div className="rounded bg-[var(--surface-2)] p-2">
                  <span className="text-[11px] text-[var(--text-3)] block">Var. B2</span>
                  {formatAreaHa(terrainSummary.area_candidata_ha.B2)}
                </div>
              </div>
            </div>
          </div>
        )
      )}

      {/* Guardar área y elegir otra predefinida (zona / parroquia / guardadas) */}
      <div className="space-y-2 border-t border-[var(--border)] pt-3">
        <p className="text-[12px] font-medium text-[var(--text-1)]">Guardar área</p>
        <div className="flex gap-1.5">
          <input
            type="text"
            value={saveName}
            onChange={(e) => setSaveName(e.target.value)}
            placeholder="Nombre del área (p. ej. Cuenca Apuela)"
            aria-label="Nombre para guardar el área"
            className="h-8 flex-1 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 text-[12px] text-[var(--text-1)]"
          />
          <Button size="sm" variant="secondary" leftIcon={<Bookmark size={13} />} onClick={handleSaveArea}>
            Guardar
          </Button>
        </div>

        {(savedAreas ?? []).length > 0 && (
          <div className="space-y-1">
            <span className="text-[11px] text-[var(--text-3)]">Áreas guardadas</span>
            {(savedAreas ?? []).map((sa) => (
              <div
                key={sa.id}
                className="flex items-center justify-between gap-2 rounded bg-[var(--surface-2)] px-2.5 py-1.5 text-[12px]"
              >
                <button
                  type="button"
                  onClick={() => selectArea(sa.geometria, sa.nombre)}
                  className="truncate text-left text-[var(--text-1)] hover:text-[var(--accent)] cursor-pointer"
                >
                  {sa.nombre} <span className="text-[var(--text-3)] font-mono-tabular">({formatAreaKm2(sa.area_km2)})</span>
                </button>
                <button
                  type="button"
                  aria-label={`Eliminar ${sa.nombre}`}
                  onClick={() => handleDeleteArea(sa.id)}
                  className="text-[var(--text-3)] hover:text-[var(--danger)] cursor-pointer"
                >
                  <Trash2 size={13} />
                </button>
              </div>
            ))}
          </div>
        )}

        {/* Atajo: usar zona ZE o parroquia */}
        <div className="flex flex-wrap gap-1 pt-1">
          {(zonas?.geojson?.features ?? []).map((f) => {
            const props = (f.properties ?? {}) as Record<string, unknown>;
            return (
              <button
                key={String(props.zona)}
                type="button"
                onClick={() => selectArea(f.geometry as Polygon | MultiPolygon, `Zona ${props.zona} · ${props.nombre}`)}
                className="rounded-[var(--radius-pill)] border border-[var(--border)] px-2 py-0.5 text-[11px] text-[var(--text-2)] hover:border-[var(--accent)] hover:text-[var(--text-1)] cursor-pointer"
              >
                Z{String(props.zona)} {String(props.nombre)}
              </button>
            );
          })}
          {(parroquias ?? []).slice(0, 4).map((pr) => (
            <button
              key={pr.id}
              type="button"
              onClick={() => selectArea(pr.geometria, `Parroquia ${pr.nombre}`)}
              className="rounded-[var(--radius-pill)] border border-[var(--border)] px-2 py-0.5 text-[11px] text-[var(--text-2)] hover:border-[var(--accent)] hover:text-[var(--text-1)] cursor-pointer"
            >
              {pr.nombre}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

/* --- 4. Inspector de Evento (óptico + radar Sentinel-1 + lluvia 1/3/7/30 d, sección 8.7) --- */

function EventInspector() {
  const ev = useSelectionStore((s) => s.event);
  const selectArea = useSelectionStore((s) => s.selectArea);
  const setEventOverlayLayers = useSelectionStore((s) => s.setEventOverlayLayers);
  const pushToast = useMapStore((s) => s.pushToast);

  const [orbit, setOrbit] = useState<"DESCENDING" | "ASCENDING">("DESCENDING");
  const [preDays, setPreDays] = useState(180);
  const [postDays, setPostDays] = useState(180);
  const [jobState, setJobState] = useState<{ pct: number; msg: string } | null>(null);
  const [result, setResult] = useState<{
    ventanas: { pre_inicio: string; pre_fin: string; post_inicio: string; post_fin: string };
    par_sugerido: string | null;
    optico: { escenas_pre: number; escenas_post: number; cobertura_pre: number; cobertura_post: number; candidatos_ha: number };
    radar: { orbita: string; escenas_pre: number; escenas_post: number; umbral_db: number };
    lluvia: {
      producto: string;
      ventanas: Array<{ dias: number; mm: number | null; percentil: number | null }>;
      serie_diaria: Array<{ fecha: string; mm: number }>;
    } | null;
    capas: Array<{ id: string; nombre: string; tiles: string; opacidad: number; visible: boolean }>;
  } | null>(null);

  useEffect(() => {
    setResult(null);
    setJobState(null);
  }, [ev?.id]);

  if (!ev) return null;

  const runAnalysis = async () => {
    try {
      const job = await apiFetchJson<{ id: string }>(`/api/eventos/${encodeURIComponent(ev.id)}/analisis`, {
        method: "POST",
        body: JSON.stringify({ pre_dias: preDays, post_dias: postDays, radio_km: ev.radio_km ?? 3, orbita: orbit }),
      });
      setJobState({ pct: 10, msg: "Iniciando análisis óptico + radar…" });
      subscribeToJob<typeof result>(job.id, {
        onProgress: (p, msg) => setJobState({ pct: Math.round(p * 100), msg }),
        onDone: (res) => {
          setJobState(null);
          setResult(res);
          if (res?.capas) setEventOverlayLayers(res.capas);
          pushToast({ title: "Análisis de evento listo", description: ev.nombre, tone: "success" });
        },
        onError: (err) => {
          setJobState(null);
          pushToast({ title: "Error en análisis de evento", description: err.mensaje, tone: "danger" });
        },
      });
    } catch (err) {
      pushToast({ title: "No se pudo lanzar el análisis", description: err instanceof Error ? err.message : "", tone: "danger" });
    }
  };

  const rainChart = result?.lluvia
    ? {
        xAxis: { type: "category", data: result.lluvia.serie_diaria.map((d) => d.fecha.slice(5)) },
        yAxis: { type: "value", name: "mm/d" },
        series: [
          {
            type: "bar",
            data: result.lluvia.serie_diaria.map((d) => d.mm),
            itemStyle: { color: "#6FA3CF" },
          },
        ],
      }
    : null;

  return (
    <div className="space-y-4">
      <div>
        <span className="inline-block rounded-[var(--radius-pill)] bg-[var(--warning)]/15 px-2 py-0.5 text-[11px] font-medium text-[var(--warning)] uppercase">
          {ev.origen}
        </span>
        <p className="mt-1 text-[14px] font-semibold text-[var(--text-1)]">{ev.nombre}</p>
        <p className="text-[12px] font-mono-tabular text-[var(--text-2)]">
          Fecha: {ev.fecha} {ev.zona_nombre ? `· ${ev.zona_nombre}` : ""}
        </p>
      </div>

      <CoordinateText lat={ev.lat} lon={ev.lon} />

      <div className="grid grid-cols-3 gap-2 text-[12px]">
        <label className="space-y-1">
          <span className="text-[var(--text-3)]">Días pre</span>
          <input
            type="number"
            min={15}
            max={365}
            value={preDays}
            onChange={(e) => setPreDays(Number(e.target.value))}
            className="h-8 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 font-mono-tabular text-[var(--text-1)]"
          />
        </label>
        <label className="space-y-1">
          <span className="text-[var(--text-3)]">Días post</span>
          <input
            type="number"
            min={15}
            max={365}
            value={postDays}
            onChange={(e) => setPostDays(Number(e.target.value))}
            className="h-8 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 font-mono-tabular text-[var(--text-1)]"
          />
        </label>
        <label className="space-y-1">
          <span className="text-[var(--text-3)]">Órbita S1</span>
          <select
            value={orbit}
            onChange={(e) => setOrbit(e.target.value as "DESCENDING" | "ASCENDING")}
            className="h-8 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-1.5 text-[11px] text-[var(--text-1)]"
          >
            <option value="DESCENDING">DESC</option>
            <option value="ASCENDING">ASC</option>
          </select>
        </label>
      </div>

      <div className="flex gap-2">
        <Button
          variant="primary"
          size="sm"
          className="flex-1"
          disabled={jobState !== null}
          leftIcon={<Radar size={14} />}
          onClick={runAnalysis}
        >
          Analizar óptico + radar + lluvia
        </Button>
        <Button
          variant="secondary"
          size="sm"
          leftIcon={<Layers size={14} />}
          onClick={() => {
            const buf = turfBuffer(turfPoint([ev.lon, ev.lat]), ev.radio_km ?? 3, { units: "kilometers" });
            if (buf?.geometry && (buf.geometry.type === "Polygon" || buf.geometry.type === "MultiPolygon")) {
              selectArea(buf.geometry, `Buffer ${ev.radio_km ?? 3} km · ${ev.nombre.slice(0, 28)}`);
            }
          }}
        >
          Buffer
        </Button>
      </div>

      {jobState && <ProgressBar value={jobState.pct} label={jobState.msg} />}

      {result && (
        <div className="space-y-3 border-t border-[var(--border)] pt-3">
          <div className="grid grid-cols-2 gap-2 text-[12px]">
            <div className="rounded bg-[var(--surface-2)] p-2.5">
              <span className="text-[var(--text-3)]">Sentinel-2 pre / post</span>
              <p className="font-mono-tabular text-[var(--text-1)]">
                {result.optico.escenas_pre} / {result.optico.escenas_post} esc. ·{" "}
                {formatPercent(result.optico.cobertura_pre, 0)} / {formatPercent(result.optico.cobertura_post, 0)}
              </p>
            </div>
            <div className="rounded bg-[var(--surface-2)] p-2.5">
              <span className="text-[var(--text-3)]">Sentinel-1 ({result.radar.orbita})</span>
              <p className="font-mono-tabular text-[var(--text-1)]">
                {result.radar.escenas_pre} / {result.radar.escenas_post} esc. (|ΔVH| ≥ {result.radar.umbral_db} dB)
              </p>
            </div>
          </div>

          <Kpi label="Candidatos ópticos en el radio" value={result.optico.candidatos_ha} unit="ha" digits={1} animate={false} />

          {result.lluvia && (
            <div className="space-y-2">
              <p className="text-[12px] font-medium text-[var(--text-1)]">
                Lluvia antecedente ({result.lluvia.producto})
              </p>
              <div className="grid grid-cols-3 gap-1.5 text-[11px] font-mono-tabular">
                {result.lluvia.ventanas
                  .filter((w) => [1, 3, 7, 30].includes(w.dias))
                  .map((w) => (
                    <div key={w.dias} className="rounded bg-[var(--surface-2)] p-2">
                      <span className="text-[var(--text-3)] block">{w.dias} día(s)</span>
                      <span className="text-[var(--text-1)] font-semibold">
                        {formatNumber(w.mm, 1)} mm
                      </span>
                      {w.percentil != null && (
                        <span className="block text-[var(--accent)]">P{formatNumber(w.percentil, 0)}</span>
                      )}
                    </div>
                  ))}
              </div>
              {rainChart && <EChart title="Lluvia diaria (−30 a +10 d)" option={rainChart} height={160} exportName={`lluvia_${ev.id}`} />}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/* --- 5. Inspector de Perfil del Terreno (sección 9.4) --- */

function ProfileInspector() {
  const line = useSelectionStore((s) => s.profileLine);
  const setHover = useSelectionStore((s) => s.setProfileHoverPoint);
  const pair = useMapStore((s) => s.pair);

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["region-perfil", pair, line ? JSON.stringify(line.coordinates) : ""],
    queryFn: () =>
      apiFetchJson<{ par: string; longitud_m: number; puntos: ProfilePoint[] }>("/api/region/perfil", {
        method: "POST",
        body: JSON.stringify({ linea: line, par: pair, n: 128 }),
      }),
    enabled: Boolean(line),
  });

  const option = useMemo(() => {
    if (!data) return null;
    const pts = data.puntos;
    return {
      tooltip: { trigger: "axis" },
      xAxis: {
        type: "category",
        data: pts.map((p) => `${Math.round(p.distancia_m)} m`),
      },
      yAxis: [
        { type: "value", name: "Altitud (m)", scale: true },
        { type: "value", name: "Pend. (°)", min: 0, max: 60 },
      ],
      series: [
        {
          name: "Altitud (m)",
          type: "line",
          smooth: true,
          areaStyle: { opacity: 0.2 },
          data: pts.map((p) => p.altitud_m),
          itemStyle: { color: "#C9A27A" },
        },
        {
          name: "Pendiente (°)",
          type: "line",
          yAxisIndex: 1,
          data: pts.map((p) => p.pendiente_deg),
          itemStyle: { color: "#4C9BD6" },
          lineStyle: { width: 1.5, type: "dashed" },
        },
        {
          name: "Candidato",
          type: "scatter",
          symbolSize: 8,
          data: pts.map((p) => (p.confianza > 0 ? p.altitud_m : null)),
          itemStyle: { color: "#C8402B" },
        },
      ],
    };
  }, [data]);

  if (!line) return null;
  if (isLoading) return <Skeleton className="h-56" />;
  if (error) return <ErrorState message={error.message} onRetry={() => refetch()} />;
  if (!data || !option) return null;

  const candCount = data.puntos.filter((p) => p.confianza > 0).length;

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-[12px] text-[var(--text-2)]">
        <Activity size={15} className="text-[var(--accent)]" />
        <span>
          Longitud: <strong className="font-mono-tabular text-[var(--text-1)]">{formatDistanceM(data.longitud_m)}</strong> ·{" "}
          {candCount} muestras sobre candidatos
        </span>
      </div>
      <p className="text-[12px] text-[var(--text-3)]">
        Mueva el cursor sobre el perfil para seguir el marcador sobre la línea en el mapa 3D.
      </p>
      <EChart
        option={option}
        height={240}
        title="Altitud, pendiente y tramos con candidatos"
        exportName="perfil_terreno"
        onAxisHover={(idx) => setHover(idx != null && data.puntos[idx] ? data.puntos[idx] : null)}
      />
    </div>
  );
}
