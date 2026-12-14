/** Desempeño de B2 por rangos de pendiente (plan_pendiente.md): conteos, área y umbrales. */

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { useMemo, useState } from "react";
import { apiFetchJson } from "@/api/client";
import { EChart } from "@/components/EChart";
import { EmptyState, SegmentedControl, Skeleton } from "@/components/ui";
import { formatNumber } from "@/lib/format";

export type Particion = "prueba" | "calibracion" | "todas";
type Campo = "slope" | "slope_p90_30m";
type Unidad = "puntos" | "area";

export interface FilaPuntos {
  particion: string;
  campo_pendiente: string;
  orden: number;
  rango: string;
  n_puntos: number;
  n_inciertos: number;
  n_evaluados: number;
  positivos_ref: number;
  vp: number;
  fp: number;
  fn: number;
  vn: number;
  precision: number | null;
  sensibilidad: number | null;
  f1: number | null;
}

export interface FilaArea {
  particion: string;
  campo_pendiente: string;
  orden: number;
  rango: string;
  area_km2: number;
  area_estimable_km2: number;
  estratos_no_estimables: string | null;
  completo: boolean;
  vp_km2: number;
  fp_km2: number;
  fn_km2: number;
  precision: number | null;
  sensibilidad: number | null;
  f1: number | null;
}

export interface FilaRegla {
  umbral_p90: number;
  vigente: boolean;
  elegido: boolean;
  particion: string;
  vp: number;
  fp: number;
  fn: number;
  precision_ponderada: number | null;
  sensibilidad_ponderada: number | null;
  f1_ponderado: number | null;
  aciertos_perdidos: number;
  aciertos_ganados: number;
  falsas_alarmas_evitadas: number;
  falsas_alarmas_anadidas: number;
  aciertos_perdidos_por_falsa_alarma_evitada: number | null;
}

export interface RendimientoPendiente {
  disponible: boolean;
  par: string;
  campos: Record<Campo, string>;
  puntos: FilaPuntos[];
  area: FilaArea[];
  reglas: {
    disponible: boolean;
    umbral_vigente: number;
    umbral_elegido: number | null;
    filas: FilaRegla[];
  };
  nota: string;
}

const ESTRATOS: Record<string, string> = { "0": "ninguna", "1": "solo A", "2": "A y B" };

/** Métrica con su denominador entre paréntesis; «—» si es indeterminada. */
export function metricaConSoporte(valor: number | null, soporte: number): string {
  return `${formatNumber(valor, 2)} (${soporte})`;
}

function th(text: string, align: "left" | "right" = "right") {
  return (
    <th
      key={text}
      className={`px-2 py-1.5 font-medium text-[var(--text-3)] ${align === "left" ? "text-left" : "text-right"}`}
    >
      {text}
    </th>
  );
}

const td = "px-2 py-1 text-right font-mono-tabular";

export function PendientePanel({ particion }: { particion: Particion }) {
  const [campo, setCampo] = useState<Campo>("slope");
  const [unidad, setUnidad] = useState<Unidad>("puntos");

  const { data, isLoading } = useQuery({
    queryKey: ["validacion-pendiente"],
    queryFn: () => apiFetchJson<RendimientoPendiente>("/api/validacion/pendiente"),
    staleTime: Infinity,
  });

  const filasPuntos = useMemo(
    () =>
      (data?.puntos ?? [])
        .filter((r) => r.particion === particion && r.campo_pendiente === campo && r.n_puntos > 0)
        .sort((a, b) => a.orden - b.orden),
    [data, particion, campo]
  );
  const filasArea = useMemo(
    () =>
      (data?.area ?? [])
        .filter((r) => r.particion === particion && r.campo_pendiente === campo && r.area_km2 > 0)
        .sort((a, b) => a.orden - b.orden),
    [data, particion, campo]
  );

  const chart = useMemo(() => {
    if (!filasPuntos.length) return null;
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      xAxis: { type: "category", data: filasPuntos.map((r) => r.rango) },
      yAxis: { type: "value", name: "Puntos", minInterval: 1 },
      series: [
        { name: "Aciertos", type: "bar", stack: "t", data: filasPuntos.map((r) => r.vp), itemStyle: { color: "#3FA37F" } },
        { name: "Falsas alarmas", type: "bar", stack: "t", data: filasPuntos.map((r) => r.fp), itemStyle: { color: "#E8803A" } },
        { name: "Omisiones", type: "bar", stack: "t", data: filasPuntos.map((r) => r.fn), itemStyle: { color: "#9B7FD1" } },
      ],
    };
  }, [filasPuntos]);

  if (isLoading) return <Skeleton className="h-40" />;
  if (!data?.disponible) {
    return (
      <EmptyState
        title="Sin tabla por pendiente"
        description="Ejecute resultados/experimentos/pendiente_por_rango.py para generarla."
      />
    );
  }

  const reglasCal = data.reglas.filas.filter((r) => r.particion === "calibracion");
  const reglasPrueba = data.reglas.filas.filter((r) => r.particion === "prueba");

  return (
    <div className="space-y-4 text-[12px]">
      <div className="flex flex-wrap items-center gap-2">
        <SegmentedControl
          ariaLabel="Campo de pendiente"
          value={campo}
          onChange={setCampo}
          options={[
            { value: "slope", label: "Pendiente del punto" },
            { value: "slope_p90_30m", label: "P90 en 30 m (filtro B2)" },
          ]}
        />
        <SegmentedControl
          ariaLabel="Unidad de las métricas"
          value={unidad}
          onChange={setUnidad}
          options={[
            { value: "puntos", label: "Puntos" },
            { value: "area", label: "Área" },
          ]}
        />
        <span className="text-[var(--text-3)]">{data.campos[campo]}</span>
      </div>

      {unidad === "puntos" ? (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse" aria-label="Desempeño de B2 por rango de pendiente (puntos)">
            <thead className="border-b border-[var(--border)]">
              <tr>
                {th("Rango", "left")}
                {th("Puntos")}
                {th("Inciertos")}
                {th("Evaluados")}
                {th("Deslizamientos")}
                {th("VP")}
                {th("FP")}
                {th("FN")}
                {th("Precisión (VP+FP)")}
                {th("Sensibilidad (VP+FN)")}
                {th("F1")}
              </tr>
            </thead>
            <tbody>
              {filasPuntos.map((r) => (
                <tr key={r.rango} className="border-b border-[var(--border)]/50">
                  <td className="px-2 py-1 font-medium text-[var(--text-1)]">{r.rango}</td>
                  <td className={td}>{r.n_puntos}</td>
                  <td className={td}>{r.n_inciertos}</td>
                  <td className={td}>{r.n_evaluados}</td>
                  <td className={td}>{r.positivos_ref}</td>
                  <td className={td}>{r.vp}</td>
                  <td className={td}>{r.fp}</td>
                  <td className={td}>{r.fn}</td>
                  <td className={td}>{metricaConSoporte(r.precision, r.vp + r.fp)}</td>
                  <td className={td}>{metricaConSoporte(r.sensibilidad, r.vp + r.fn)}</td>
                  <td className={td}>{formatNumber(r.f1, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse" aria-label="Desempeño de B2 por rango de pendiente (área)">
            <thead className="border-b border-[var(--border)]">
              <tr>
                {th("Rango", "left")}
                {th("Área (km²)")}
                {th("Estimable")}
                {th("No estimables", "left")}
                {th("VP (km²)")}
                {th("FP (km²)")}
                {th("FN (km²)")}
                {th("Precisión")}
                {th("Sensibilidad")}
                {th("F1")}
              </tr>
            </thead>
            <tbody>
              {filasArea.map((r) => (
                <tr key={r.rango} className="border-b border-[var(--border)]/50">
                  <td className="px-2 py-1 font-medium text-[var(--text-1)]">{r.rango}</td>
                  <td className={td}>{formatNumber(r.area_km2, 2)}</td>
                  <td className={td}>
                    {formatNumber((100 * r.area_estimable_km2) / r.area_km2, 2)} %
                    {!r.completo && (
                      <span className="block text-[var(--text-2)]">
                        {r.area_estimable_km2 > 0 ? "Estimación parcial" : "Sin estimación"}
                      </span>
                    )}
                  </td>
                  <td className="px-2 py-1 text-[var(--text-2)]">
                    {r.estratos_no_estimables
                      ? String(r.estratos_no_estimables)
                          .split(";")
                          .map((h) => ESTRATOS[h] ?? h)
                          .join(", ")
                      : "—"}
                  </td>
                  <td className={td}>{formatNumber(r.vp_km2, 3)}</td>
                  <td className={td}>{formatNumber(r.fp_km2, 3)}</td>
                  <td className={td}>{formatNumber(r.fn_km2, 2)}</td>
                  <td className={td}>{formatNumber(r.precision, 2)}</td>
                  <td className={td}>{formatNumber(r.sensibilidad, 2)}</td>
                  <td className={td}>{formatNumber(r.f1, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1.5 text-[11px] text-[var(--text-3)]">
            Cada punto evaluado representa el área de su cruce estrato × rango dividida entre los puntos del cruce.
            En las filas parciales, la precisión, la sensibilidad y el F1 se refieren al área estimable.
          </p>
        </div>
      )}

      {unidad === "puntos" && chart && (
        <EChart option={chart} height={220} exportName={`b2_pendiente_${campo}_${particion}`} />
      )}

      <div className="flex items-start gap-2 rounded-[var(--radius-control)] border border-[var(--warning)]/40 bg-[var(--warning)]/10 p-2.5 text-[var(--text-1)]">
        <AlertTriangle size={14} className="mt-0.5 shrink-0 text-[var(--warning)]" />
        <span>{data.nota}</span>
      </div>

      {data.reglas.disponible && (
        <div className="space-y-2">
          <h4 className="text-[13px] font-semibold text-[var(--text-1)]">
            Umbral de pendiente P90 (comparación en calibración)
          </h4>
          <p className="text-[var(--text-2)]">
            Vigente: &gt; {data.reglas.umbral_vigente}° · Elegido en calibración: &gt; {data.reglas.umbral_elegido ?? "—"}°.
            Solo cambia el umbral de pendiente; el resto de B2 queda fijo. La prueba evalúa una vez el vigente y el elegido.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse" aria-label="Comparación de umbrales de pendiente">
              <thead className="border-b border-[var(--border)]">
                <tr>
                  {th("Partición", "left")}
                  {th("Umbral", "left")}
                  {th("VP")}
                  {th("FP")}
                  {th("FN")}
                  {th("Precisión pond.")}
                  {th("Aciertos perdidos")}
                  {th("FA evitadas")}
                  {th("Perdidos por FA evitada")}
                </tr>
              </thead>
              <tbody>
                {[...reglasCal, ...reglasPrueba].map((r) => (
                  <tr
                    key={`${r.particion}-${r.umbral_p90}`}
                    className={`border-b border-[var(--border)]/50 ${r.elegido ? "bg-[var(--accent)]/10" : ""}`}
                  >
                    <td className="px-2 py-1 text-[var(--text-2)]">{r.particion}</td>
                    <td className="px-2 py-1 font-medium text-[var(--text-1)]">
                      &gt; {r.umbral_p90}°{r.vigente ? " (vigente)" : ""}
                      {r.elegido ? " ✓" : ""}
                    </td>
                    <td className={td}>{r.vp}</td>
                    <td className={td}>{r.fp}</td>
                    <td className={td}>{r.fn}</td>
                    <td className={td}>{formatNumber(r.precision_ponderada, 3)}</td>
                    <td className={td}>{r.aciertos_perdidos}</td>
                    <td className={td}>{r.falsas_alarmas_evitadas}</td>
                    <td className={td}>{formatNumber(r.aciertos_perdidos_por_falsa_alarma_evitada, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
