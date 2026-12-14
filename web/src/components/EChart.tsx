/** Envoltorio modular de Apache ECharts 5 (importación por partes para presupuesto JS). */

import * as echarts from "echarts/core";
import { BarChart, LineChart, ScatterChart } from "echarts/charts";
import {
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  TooltipComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { Download } from "lucide-react";
import { useEffect, useRef } from "react";
import { baseChartOptions } from "@/design/echarts-theme";
import { useMapStore } from "@/stores/mapStore";

echarts.use([
  BarChart,
  LineChart,
  ScatterChart,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  TooltipComponent,
  CanvasRenderer,
]);

export interface EChartProps {
  option: Record<string, unknown>;
  height?: number;
  title?: string;
  exportName?: string;
  onAxisHover?: (dataIndex: number | null) => void;
}

export function EChart({ option, height = 240, title, exportName, onAxisHover }: EChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const instanceRef = useRef<echarts.ECharts | null>(null);
  const theme = useMapStore((s) => s.resolvedTheme);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = echarts.init(el, undefined, { renderer: "canvas" });
    instanceRef.current = chart;

    const ro = new ResizeObserver(() => {
      chart.resize();
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.dispose();
      instanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart) return;
    const base = baseChartOptions(theme);
    chart.setOption(
      {
        ...base,
        ...option,
        tooltip: { ...base.tooltip, ...(option.tooltip as Record<string, unknown> | undefined) },
        grid: { ...base.grid, ...(option.grid as Record<string, unknown> | undefined) },
      },
      { notMerge: true }
    );
  }, [option, theme]);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart || !onAxisHover) return;
    const handleAxis = (ev: unknown) => {
      const e = ev as { axesInfo?: Array<{ value?: number }> };
      const idx = e?.axesInfo?.[0]?.value;
      onAxisHover(typeof idx === "number" ? idx : null);
    };
    const handleOut = () => onAxisHover(null);
    chart.on("updateAxisPointer", handleAxis);
    chart.on("globalout", handleOut);
    return () => {
      chart.off("updateAxisPointer", handleAxis);
      chart.off("globalout", handleOut);
    };
  }, [onAxisHover]);

  const handleDownloadPng = () => {
    const chart = instanceRef.current;
    if (!chart) return;
    const url = chart.getDataURL({
      type: "png",
      pixelRatio: 2,
      backgroundColor: theme === "light" ? "#FFFFFF" : "#151B21",
    });
    const a = document.createElement("a");
    a.href = url;
    a.download = `${exportName || "grafico"}.png`;
    a.click();
  };

  return (
    <div className="space-y-1">
      {(title || exportName) && (
        <div className="flex items-center justify-between gap-2">
          {title ? <p className="text-[13px] font-medium text-[var(--text-1)]">{title}</p> : <span />}
          {exportName && (
            <button
              type="button"
              onClick={handleDownloadPng}
              aria-label={`Exportar ${title || "gráfico"} como PNG`}
              className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] text-[var(--text-3)] hover:bg-[var(--surface-2)] hover:text-[var(--text-1)] cursor-pointer"
            >
              <Download size={12} /> PNG
            </button>
          )}
        </div>
      )}
      <div ref={containerRef} style={{ height }} className="w-full" />
    </div>
  );
}
