/** Sección Resultados: 5 bloques en tarjetas con KPIs animados, ECharts y «Ver en el mapa» (sección 8.4). */

import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { AlertTriangle, Map as MapIcon, Play, Upload } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { apiFetchJson, subscribeToJob } from "@/api/client";
import { DataTable } from "@/components/DataTable";
import { EChart } from "@/components/EChart";
import { Kpi } from "@/components/Kpi";
import {
  Button,
  Panel,
  ProgressBar,
  SegmentedControl,
  Select,
  Skeleton,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { buildMapUrl } from "@/lib/url";
import { formatNumber, formatPercent } from "@/lib/format";
import { useMapStore } from "@/stores/mapStore";
import { PendientePanel } from "./PendientePanel";

function autoColumns(rows: Array<Record<string, unknown>>): ColumnDef<Record<string, unknown>, unknown>[] {
  if (!rows.length) return [];
  return Object.keys(rows[0]).map((key) => ({
    accessorKey: key,
    header: key.replace(/_/g, " "),
    cell: ({ getValue }) => {
      const v = getValue();
      if (v == null || v === "") return "—";
      if (typeof v === "boolean") return v ? "sí" : "no";
      return String(v);
    },
  }));
}

export function ResultadosPage() {
  const { seccion } = useParams();
  const navigate = useNavigate();
  const pair = useMapStore((s) => s.pair);
  const variant = useMapStore((s) => s.variant);
  const pushToast = useMapStore((s) => s.pushToast);

  const [tab, setTab] = useState(seccion || "rendimiento");
  const [split, setSplit] = useState<"prueba" | "calibracion" | "todas">("prueba");
  const [calIdx, setCalIdx] = useState("dNDVI");
  const [iouResult, setIouResult] = useState<Record<string, Record<string, number | null>> | null>(null);
  const [controlsJob, setControlsJob] = useState<{ pct: number; msg: string } | null>(null);
  const [controlsRows, setControlsRows] = useState<Array<Record<string, unknown>> | null>(null);

  const { data: valRes, isLoading: loadingVal } = useQuery({
    queryKey: ["validacion-resultados", "muestra_2019_2020", split, calIdx],
    queryFn: () =>
      apiFetchJson<{
        variantes: Array<{
          variante: string;
          n: number;
          precision: number | null;
          exhaustividad: number | null;
          f1: number | null;
          mcc: number | null;
          ic95: Record<string, [number, number] | null>;
        }>;
        causas_fp: Array<{ causa: string; conteo: number }>;
        calibracion: {
          indice: string;
          indices_disponibles: string[];
          filas: Array<{ umbral: number; precision: number | null; exhaustividad: number | null; f1: number | null }>;
        };
        advertencia_muestra: string;
      }>(`/api/validacion/muestra_2019_2020/resultados?particion=${split}&indice=${calIdx}`),
  });

  const { data: b2zRes } = useQuery({
    queryKey: ["validacion-resultados", "zonas_b2_b2z"],
    queryFn: () =>
      apiFetchJson<{
        progreso: { total: number; etiquetados: number; pendientes: number };
        comparacion: {
          veredicto: string;
          n_etiquetados: number;
          delta_tp_ha: number;
          delta_fp_ha: number;
          delta_tp_ic95_ha: [number, number] | null;
          delta_fp_ic95_ha: [number, number] | null;
          ganados_tp_ha: number;
          anadidos_fp_ha: number;
          perdidos_tp_ha: number;
          eliminados_fp_ha: number;
        };
        por_par: Array<Record<string, unknown>>;
        por_zona: Array<Record<string, unknown>>;
      }>("/api/validacion/zonas_b2_b2z/resultados"),
  });

  const { data: sngrResumen } = useQuery({
    queryKey: ["sngr-resumen"],
    queryFn: () =>
      apiFetchJson<{
        resumen_sngr: Array<Record<string, unknown>>;
        linea_base_precalculada: Record<string, Array<Record<string, unknown>>>;
        serie_b_vs_b2: Array<Record<string, unknown>>;
        experimentos: Array<Record<string, unknown>>;
      }>("/api/sngr/resumen"),
  });

  const { data: sngrHits } = useQuery({
    queryKey: ["sngr-aciertos", pair, variant],
    queryFn: () =>
      apiFetchJson<{
        resumen: {
          n_eventos: number;
          evaluables: number;
          detectados_a: number;
          detectados_b: number;
          exhaustividad_a: number | null;
          exhaustividad_b: number | null;
          no_detectados: number;
          sin_dato: number;
        };
        eventos: Array<Record<string, unknown>>;
        por_zona: Array<Record<string, unknown>>;
      }>(`/api/sngr/aciertos?par=${encodeURIComponent(pair)}&variante=${encodeURIComponent(variant)}`),
  });

  const { data: sngrCross } = useQuery({
    queryKey: ["sngr-cruce", pair],
    queryFn: () =>
      apiFetchJson<{
        disponible: boolean;
        conteos: Record<string, number>;
        tabla_cruzada: Record<string, Record<string, number>>;
      }>(`/api/sngr/cruce-muestra?par=${encodeURIComponent(pair)}`),
  });

  const { data: rainAnnual } = useQuery({
    queryKey: ["lluvia-anual"],
    queryFn: () => apiFetchJson<{ filas: Array<Record<string, unknown>> }>("/api/lluvia/anual"),
  });

  const { data: ranking } = useQuery({
    queryKey: ["zonas-ranking"],
    queryFn: () => apiFetchJson<{ filas: Array<Record<string, unknown>> }>("/api/zonas/ranking"),
  });

  const { data: coherence } = useQuery({
    queryKey: ["zonas-coherencia"],
    queryFn: () => apiFetchJson<{ decision: string | null; filas: Array<Record<string, unknown>> }>("/api/zonas/coherencia"),
  });

  const { data: sigmas } = useQuery({
    queryKey: ["pair-sigmas", pair],
    queryFn: () => apiFetchJson<{ filas: Array<Record<string, unknown>> }>(`/api/pares/${encodeURIComponent(pair)}/sigmas`),
  });

  const varB = valRes?.variantes?.find((v) => v.variante === "B");

  const runFisherControls = async () => {
    try {
      const job = await apiFetchJson<{ id: string }>("/api/sngr/controles", {
        method: "POST",
        body: JSON.stringify({ par: pair, variante: variant }),
      });
      setControlsJob({ pct: 12, msg: "Generando controles al azar…" });
      subscribeToJob<{ filas: Array<Record<string, unknown>> }>(job.id, {
        onProgress: (p, msg) => setControlsJob({ pct: Math.round(p * 100), msg }),
        onDone: (res) => {
          setControlsJob(null);
          setControlsRows(res.filas);
          pushToast({ title: "Prueba exacta de Fisher lista", tone: "success" });
        },
        onError: (e) => {
          setControlsJob(null);
          pushToast({ title: "Error en controles SNGR", description: e.mensaje, tone: "danger" });
        },
      });
    } catch (err) {
      setControlsJob(null);
      pushToast({ title: "No se pudo ejecutar", description: err instanceof Error ? err.message : "", tone: "danger" });
    }
  };

  const handleIouUpload = async (file: File) => {
    try {
      const gj = JSON.parse(await file.text());
      const res = await apiFetchJson<{ variantes: Record<string, Record<string, number | null>> }>(
        "/api/validacion/muestra_2019_2020/iou",
        { method: "POST", body: JSON.stringify({ par: pair, referencia: gj }) }
      );
      setIouResult(res.variantes);
      pushToast({ title: "IoU calculado", tone: "success" });
    } catch (err) {
      pushToast({ title: "GeoJSON inválido", description: err instanceof Error ? err.message : "", tone: "danger" });
    }
  };

  // Gráficos ECharts
  const calChart = useMemo(() => {
    const rows = valRes?.calibracion?.filas ?? [];
    if (!rows.length) return null;
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      xAxis: { type: "category", data: rows.map((r) => String(r.umbral)) },
      yAxis: { type: "value", min: 0, max: 1 },
      series: [
        { name: "Precisión", type: "line", data: rows.map((r) => r.precision), itemStyle: { color: "#4C9BD6" } },
        { name: "Exhaustividad", type: "line", data: rows.map((r) => r.exhaustividad), itemStyle: { color: "#3FA37F" } },
        { name: "F1", type: "line", data: rows.map((r) => r.f1), itemStyle: { color: "#E8803A" }, lineStyle: { width: 2.5 } },
      ],
    };
  }, [valRes]);

  const seriesChart = useMemo(() => {
    const rows = sngrResumen?.serie_b_vs_b2 ?? [];
    if (!rows.length) return null;
    const keys = Object.keys(rows[0]);
    const pairCol = keys[0];
    // Columnas de variantes_B_vs_B2_por_par.csv: "B_v1 (km²)" y "B2_v2 (km²)". Buscar "v1" a secas
    // tomaba "A_v1 (km²)", la primera columna que lo contiene.
    const bCol =
      keys.find((k) => k.toLowerCase().startsWith("b_v1")) ??
      keys.find((k) => k.toLowerCase().includes("b ") || k.toLowerCase().includes("v1")) ??
      keys[1];
    const b2Col =
      keys.find((k) => k.toLowerCase().startsWith("b2_")) ??
      keys.find((k) => k.toLowerCase().includes("b2")) ??
      keys[2];
    const rainByYear = new Map(
      (rainAnnual?.filas ?? []).map((r) => [String(r.anio), Number(r.anomalia_pct ?? 0)])
    );
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      xAxis: { type: "category", data: rows.map((r) => String(r[pairCol])) },
      yAxis: [
        { type: "value", name: "km²" },
        { type: "value", name: "Anomalía lluvia (%)" },
      ],
      series: [
        { name: bCol, type: "bar", data: rows.map((r) => Number(r[bCol] ?? 0)), itemStyle: { color: "#9B7FD1" } },
        { name: b2Col, type: "bar", data: rows.map((r) => Number(r[b2Col] ?? 0)), itemStyle: { color: "#E8803A" } },
        {
          name: "Anomalía lluvia (%)",
          type: "line",
          yAxisIndex: 1,
          data: rows.map((r) => {
            const m = String(r[pairCol]).match(/(\d{4})$/);
            return m ? rainByYear.get(m[1]) ?? null : null;
          }),
          itemStyle: { color: "#4C9BD6" },
        },
      ],
    };
  }, [sngrResumen, rainAnnual]);

  const coherenceChart = useMemo(() => {
    const rows = coherence?.filas ?? [];
    if (!rows.length || !("iqr_k_ef" in rows[0])) return null;
    const pairs = Array.from(new Set(rows.map((r) => String(r.par))));
    const vars = Array.from(new Set(rows.map((r) => String(r.variante))));
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      xAxis: { type: "category", data: pairs },
      yAxis: { type: "value", name: "IQR k_ef (menor = mejor)" },
      series: vars.map((v, i) => ({
        name: v,
        type: "bar",
        itemStyle: { color: i === 0 ? "#4C9BD6" : "#3FA37F" },
        data: pairs.map((p) => {
          const hit = rows.find((r) => String(r.par) === p && String(r.variante) === v);
          return hit ? Number(hit.iqr_k_ef ?? 0) : 0;
        }),
      })),
    };
  }, [coherence]);

  const precalcFisher =
    controlsRows ??
    sngrResumen?.linea_base_precalculada?.[pair] ??
    Object.values(sngrResumen?.linea_base_precalculada ?? {})[0] ??
    [];

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mx-auto max-w-6xl space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border)] pb-4">
          <div>
            <h1 className="text-[24px] font-semibold text-[var(--text-1)]">Resultados</h1>
            <p className="mt-1 text-[13px] text-[var(--text-2)]">
              Desempeño validado, contraste oficial SNGR, comparación B2 vs B2Z, serie temporal y zonificación.
            </p>
          </div>
          <Button
            size="sm"
            variant="secondary"
            leftIcon={<MapIcon size={14} />}
            onClick={() => navigate(buildMapUrl({ par: pair, capas: ["b2", "sngr", "zonas"] }))}
          >
            Ver par {pair.replace("-", "→")} en el mapa
          </Button>
        </div>

        {/* Cifras clave con conteo animado */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <Kpi
            label="Precisión B (prueba 2019→2020)"
            value={varB?.precision != null ? varB.precision * 100 : null}
            unit="%"
            ci={
              varB?.ic95?.precision
                ? `${formatNumber(varB.ic95.precision[0] * 100, 1)}–${formatNumber(varB.ic95.precision[1] * 100, 1)} %`
                : undefined
            }
          />
          <Kpi
            label={`Exhaustividad SNGR (${pair.replace("-", "→")})`}
            value={
              sngrHits?.resumen.exhaustividad_b != null ? sngrHits.resumen.exhaustividad_b * 100 : null
            }
            unit="%"
            trend={
              sngrHits ? `${sngrHits.resumen.detectados_b}/${sngrHits.resumen.evaluables} evaluables` : undefined
            }
            tone="success"
          />
          <Kpi
            label="Etiquetado B2 vs B2Z"
            value={b2zRes?.progreso.etiquetados ?? 0}
            digits={0}
            unit={`/ ${b2zRes?.progreso.total ?? 150}`}
            trend={b2zRes?.comparacion.veredicto}
          />
          <Kpi
            label="Decisión coherencia Z9"
            value={coherence?.decision ?? "Pendiente"}
            animate={false}
          />
        </div>

        <Tabs value={tab} onValueChange={setTab}>
          <TabsList className="overflow-x-auto">
            <TabsTrigger value="rendimiento">1. Rendimiento</TabsTrigger>
            <TabsTrigger value="sngr">2. Contraste SNGR</TabsTrigger>
            <TabsTrigger value="b2z">3. B2 vs B2Z</TabsTrigger>
            <TabsTrigger value="serie">4. Serie temporal</TabsTrigger>
            <TabsTrigger value="zonificacion">5. Zonificación</TabsTrigger>
          </TabsList>

          {/* § 1 Rendimiento */}
          <TabsContent value="rendimiento" className="pt-4 space-y-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-[16px] font-semibold">Validación por fotointerpretación (2019→2020)</h2>
                  <p className="text-[12px] text-[var(--text-3)]">Estimación ponderada por área (Olofsson et al., 2014)</p>
                </div>
                <div className="flex items-center gap-2">
                  <SegmentedControl
                    ariaLabel="Partición de muestra"
                    value={split}
                    onChange={setSplit}
                    options={[
                      { value: "prueba", label: "Prueba" },
                      { value: "calibracion", label: "Calibración" },
                      { value: "todas", label: "Todas" },
                    ]}
                  />
                  <Button
                    size="sm"
                    variant="secondary"
                    leftIcon={<MapIcon size={13} />}
                    onClick={() => navigate(buildMapUrl({ par: "2019-2020", capas: ["b2", "validacion"] }))}
                  >
                    Ver en el mapa
                  </Button>
                </div>
              </div>

              {loadingVal ? (
                <Skeleton className="h-28" />
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {(valRes?.variantes ?? []).map((v) => (
                    <div key={v.variante} className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-3 space-y-1.5">
                      <div className="flex justify-between">
                        <span className="font-semibold text-[var(--text-1)]">Variante {v.variante}</span>
                        <span className="text-[12px] font-mono-tabular text-[var(--text-3)]">n = {v.n}</span>
                      </div>
                      <div className="grid grid-cols-4 gap-2 text-[12px] font-mono-tabular">
                        <div><span className="text-[var(--text-3)] block">Prec.</span>{formatPercent(v.precision)}</div>
                        <div><span className="text-[var(--text-3)] block">Exh.</span>{formatPercent(v.exhaustividad)}</div>
                        <div><span className="text-[var(--text-3)] block">F1</span>{formatNumber(v.f1, 3)}</div>
                        <div><span className="text-[var(--text-3)] block">MCC</span>{formatNumber(v.mcc, 3)}</div>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {valRes?.advertencia_muestra && (
                <div className="flex items-start gap-2 rounded-[var(--radius-control)] border border-[var(--warning)]/40 bg-[var(--warning)]/10 p-2.5 text-[12px] text-[var(--text-1)]">
                  <AlertTriangle size={14} className="mt-0.5 shrink-0 text-[var(--warning)]" />
                  <span>{valRes.advertencia_muestra}</span>
                </div>
              )}

              {(sngrResumen?.experimentos?.length ?? 0) > 0 && (
                <div className="space-y-2">
                  <h3 className="text-[14px] font-semibold">Registro de experimentos clave</h3>
                  <DataTable
                    data={sngrResumen!.experimentos}
                    columns={autoColumns(sngrResumen!.experimentos)}
                    exportFilename="experimentos_clave.csv"
                    maxHeight="max-h-64"
                  />
                </div>
              )}

              {/* Desplegables: Calibración de umbrales e IoU (Tabla 12) */}
              <Panel title="Calibración de umbrales (partición de calibración)" defaultOpen={false}>
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <span className="text-[12px] text-[var(--text-2)]">Índice espectral:</span>
                    <Select
                      ariaLabel="Índice de calibración"
                      value={calIdx}
                      onChange={setCalIdx}
                      options={(valRes?.calibracion?.indices_disponibles ?? ["dNDVI", "dMSAVI", "dNDMI"]).map((x) => ({
                        value: x,
                        label: x,
                      }))}
                    />
                  </div>
                  {calChart && <EChart option={calChart} height={220} exportName={`calibracion_${calIdx}`} />}
                </div>
              </Panel>

              <Panel title="Desempeño de B2 por rango de pendiente" defaultOpen={false}>
                <PendientePanel particion={split} />
              </Panel>

              <Panel title="Delimitación: IoU con polígonos de referencia" defaultOpen={false}>
                <div className="space-y-3 text-[12px]">
                  <p className="text-[var(--text-2)]">
                    Suba un archivo GeoJSON (EPSG:4326) de deslizamientos delimitados para medir la intersección sobre unión (IoU).
                  </p>
                  <label className="inline-flex items-center gap-1.5 h-8 px-3 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] text-[var(--text-1)] hover:border-[var(--accent)] cursor-pointer">
                    <Upload size={13} /> Cargar polígonos de referencia (.geojson)
                    <input
                      type="file"
                      accept=".geojson,.json"
                      className="sr-only"
                      onChange={(e) => e.target.files?.[0] && handleIouUpload(e.target.files[0])}
                    />
                  </label>
                  {iouResult && (
                    <div className="grid grid-cols-2 gap-2 font-mono-tabular">
                      {Object.entries(iouResult).map(([k, r]) => (
                        <div key={k} className="rounded bg-[var(--surface-2)] p-2.5">
                          <span className="font-semibold text-[var(--text-1)]">Variante {k}</span>
                          <p className="text-[var(--text-2)]">
                            IoU: {formatNumber(r.iou, 3)} · Común: {formatNumber(r.area_comun_ha, 2)} ha
                          </p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </Panel>
            </div>
          </TabsContent>

          {/* § 2 Contraste SNGR */}
          <TabsContent value="sngr" className="pt-4 space-y-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-[16px] font-semibold">Contraste con eventos SNGR ({pair.replace("-", "→")})</h2>
                  <p className="text-[12px] text-[var(--text-3)]">
                    Radio de tolerancia: 200 m · prueba exacta de Fisher frente a controles al azar y anillo 1–3 km.
                  </p>
                </div>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={controlsJob !== null}
                    leftIcon={<Play size={13} />}
                    onClick={runFisherControls}
                  >
                    Ejecutar controles Fisher
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    leftIcon={<MapIcon size={13} />}
                    onClick={() => navigate(buildMapUrl({ par: pair, capas: ["b2", "sngr"] }))}
                  >
                    Ver en el mapa
                  </Button>
                </div>
              </div>

              {controlsJob && <ProgressBar value={controlsJob.pct} label={controlsJob.msg} />}

              {precalcFisher.length > 0 && (
                <div className="space-y-1.5">
                  <h3 className="text-[14px] font-semibold">Prueba exacta de Fisher vs azar</h3>
                  <DataTable
                    data={precalcFisher}
                    columns={autoColumns(precalcFisher)}
                    exportFilename={`fisher_sngr_${pair}.csv`}
                    maxHeight="max-h-56"
                  />
                </div>
              )}

              {(sngrHits?.eventos?.length ?? 0) > 0 && (
                <div className="space-y-1.5">
                  <h3 className="text-[14px] font-semibold">Detalle por evento SNGR (clic para ir al mapa)</h3>
                  <DataTable
                    data={sngrHits!.eventos}
                    columns={autoColumns(sngrHits!.eventos)}
                    exportFilename={`sngr_detalle_${pair}.csv`}
                    onRowClick={(row) =>
                      navigate(buildMapUrl({ par: pair, capas: ["b2", "sngr"], evento: `sngr-${row.id}` }))
                    }
                  />
                </div>
              )}

              {sngrCross?.disponible && (
                <Panel title={`Cruce 1:1 con la muestra de validación (${pair.replace("-", "→")})`} defaultOpen={false}>
                  <div className="grid grid-cols-3 gap-2 text-[12px] font-mono-tabular">
                    {Object.entries(sngrCross.conteos).map(([k, v]) => (
                      <div key={k} className="rounded bg-[var(--surface-2)] p-2.5">
                        <span className="text-[var(--text-3)] block">{k.replace("_", " ")}</span>
                        <span className="text-[16px] font-semibold text-[var(--text-1)]">{v}</span>
                      </div>
                    ))}
                  </div>
                </Panel>
              )}
            </div>
          </TabsContent>

          {/* § 3 B2 vs B2Z */}
          <TabsContent value="b2z" className="pt-4 space-y-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-[16px] font-semibold">Evaluación pareada B2 vs B2Z (zonas × pendiente)</h2>
                  <p className="text-[12px] text-[var(--text-3)]">
                    Progreso actual: {b2zRes?.progreso.etiquetados ?? 0} / {b2zRes?.progreso.total ?? 150} puntos etiquetados.
                  </p>
                </div>
                <div className="flex gap-2">
                  <Button size="sm" variant="primary" onClick={() => navigate("/validar/zonas_b2_b2z")}>
                    Ir al etiquetador B2 vs B2Z
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    leftIcon={<MapIcon size={13} />}
                    onClick={() => navigate(buildMapUrl({ par: pair, capas: ["b2z", "zonas"] }))}
                  >
                    Ver en el mapa
                  </Button>
                </div>
              </div>

              {b2zRes && (
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <Kpi label="Veredicto actual" value={b2zRes.comparacion.veredicto} animate={false} />
                    <Kpi
                      label="ΔTP neto que gana B2Z"
                      value={b2zRes.comparacion.delta_tp_ha}
                      unit="ha"
                      digits={2}
                      ci={
                        b2zRes.comparacion.delta_tp_ic95_ha
                          ? `[${formatNumber(b2zRes.comparacion.delta_tp_ic95_ha[0], 2)}; ${formatNumber(b2zRes.comparacion.delta_tp_ic95_ha[1], 2)}]`
                          : undefined
                      }
                    />
                    <Kpi
                      label="ΔFP neto que añade B2Z"
                      value={b2zRes.comparacion.delta_fp_ha}
                      unit="ha"
                      digits={2}
                      ci={
                        b2zRes.comparacion.delta_fp_ic95_ha
                          ? `[${formatNumber(b2zRes.comparacion.delta_fp_ic95_ha[0], 2)}; ${formatNumber(b2zRes.comparacion.delta_fp_ic95_ha[1], 2)}]`
                          : undefined
                      }
                    />
                  </div>
                  {b2zRes.por_zona.length > 0 && (
                    <DataTable
                      data={b2zRes.por_zona}
                      columns={autoColumns(b2zRes.por_zona)}
                      exportFilename="b2_vs_b2z_por_zona.csv"
                    />
                  )}
                </>
              )}
            </div>
          </TabsContent>

          {/* § 4 Serie temporal */}
          <TabsContent value="serie" className="pt-4 space-y-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-[16px] font-semibold">Área candidata por par (B vs B2) y lluvia</h2>
                <Button
                  size="sm"
                  variant="secondary"
                  leftIcon={<MapIcon size={13} />}
                  onClick={() => navigate(buildMapUrl({ par: pair, capas: ["b2", "recurrencia"] }))}
                >
                  Ver recurrencia en el mapa
                </Button>
              </div>
              {seriesChart && <EChart option={seriesChart} height={280} exportName="serie_area_candidata" />}
              {(sngrResumen?.serie_b_vs_b2?.length ?? 0) > 0 && (
                <DataTable
                  data={sngrResumen!.serie_b_vs_b2}
                  columns={autoColumns(sngrResumen!.serie_b_vs_b2)}
                  exportFilename="variantes_B_vs_B2_por_par.csv"
                />
              )}
            </div>
          </TabsContent>

          {/* § 5 Zonificación */}
          <TabsContent value="zonificacion" className="pt-4 space-y-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-[16px] font-semibold">Ranking de métodos, coherencia Z9 y σ por zona × pendiente</h2>
                <Button
                  size="sm"
                  variant="secondary"
                  leftIcon={<MapIcon size={13} />}
                  onClick={() => navigate(buildMapUrl({ par: pair, capas: ["zonas", "b2z"] }))}
                >
                  Ver zonas en el mapa
                </Button>
              </div>

              {coherenceChart && (
                <EChart
                  title="Dispersión de k efectivo por par de reserva (menor = más coherente)"
                  option={coherenceChart}
                  height={240}
                  exportName="coherencia_z9"
                />
              )}

              {(sigmas?.filas?.length ?? 0) > 0 && (
                <div className="space-y-1.5">
                  <h3 className="text-[14px] font-semibold">Umbral σ por zona × pendiente ({pair.replace("-", "→")})</h3>
                  <DataTable
                    data={sigmas!.filas}
                    columns={autoColumns(sigmas!.filas)}
                    exportFilename={`sigmas_${pair}.csv`}
                    maxHeight="max-h-64"
                  />
                </div>
              )}

              {(ranking?.filas?.length ?? 0) > 0 && (
                <div className="space-y-1.5">
                  <h3 className="text-[14px] font-semibold">Ranking de métodos de zonificación</h3>
                  <DataTable
                    data={ranking!.filas}
                    columns={autoColumns(ranking!.filas)}
                    exportFilename="ranking_zonificacion.csv"
                    maxHeight="max-h-64"
                  />
                </div>
              )}
            </div>
          </TabsContent>
        </Tabs>
      </div>
    </div>
  );
}
