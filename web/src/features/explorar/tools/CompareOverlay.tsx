/** Cortina interactiva antes / después (herramienta S, sección 8.2). */

import { GripVertical, X } from "lucide-react";
import { useCallback, useRef } from "react";
import { useMapStore } from "@/stores/mapStore";

export function CompareOverlay({
  yearFrom,
  yearTo,
}: {
  yearFrom: number;
  yearTo: number;
}) {
  const split = useMapStore((s) => s.compareSplit);
  const setSplit = useMapStore((s) => s.setCompareSplit);
  const setTool = useMapStore((s) => s.setTool);
  const dragging = useRef(false);

  const updateFromClientX = useCallback(
    (clientX: number) => {
      const pct = Math.max(5, Math.min(95, (clientX / window.innerWidth) * 100));
      setSplit(pct);
    },
    [setSplit]
  );

  return (
    <div
      className="pointer-events-none absolute inset-0 z-10 select-none"
      aria-label="Comparador antes y después"
    >
      {/* Etiquetas flotantes */}
      <div className="pointer-events-auto absolute left-1/2 top-16 flex -translate-x-1/2 items-center gap-3 rounded-[var(--radius-pill)] border border-[var(--border-strong)] bg-[var(--surface-1-glass)] px-3 py-1 text-[12px] backdrop-blur-md">
        <span className="font-mono-tabular text-[var(--text-1)]">Antes · {yearFrom}</span>
        <span className="text-[var(--text-3)]">⇄</span>
        <span className="font-mono-tabular text-[var(--text-1)]">Después · {yearTo}</span>
        <button
          type="button"
          onClick={() => setTool("select")}
          aria-label="Cerrar comparador"
          className="ml-1 rounded p-0.5 text-[var(--text-3)] hover:bg-[var(--surface-2)] hover:text-[var(--text-1)] cursor-pointer"
        >
          <X size={13} />
        </button>
      </div>

      {/* Línea divisoria arrastrable */}
      <div
        role="slider"
        tabIndex={0}
        aria-label="Divisor del comparador antes y después"
        aria-valuemin={5}
        aria-valuemax={95}
        aria-valuenow={Math.round(split)}
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft") setSplit(Math.max(5, split - 2));
          if (e.key === "ArrowRight") setSplit(Math.min(95, split + 2));
        }}
        onPointerDown={(e) => {
          dragging.current = true;
          (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          if (dragging.current) updateFromClientX(e.clientX);
        }}
        onPointerUp={() => {
          dragging.current = false;
        }}
        style={{ left: `${split}%` }}
        className="pointer-events-auto absolute top-0 bottom-0 -ml-3 flex w-6 cursor-ew-resize items-center justify-center"
      >
        <div className="h-full w-0.5 bg-[var(--accent)] shadow-[0_0_8px_rgba(76,155,214,0.8)]" />
        <div className="absolute flex h-9 w-6 items-center justify-center rounded-full border border-[var(--accent)] bg-[var(--surface-1)] text-[var(--accent)] shadow-[var(--shadow-float)]">
          <GripVertical size={14} />
        </div>
      </div>
    </div>
  );
}
