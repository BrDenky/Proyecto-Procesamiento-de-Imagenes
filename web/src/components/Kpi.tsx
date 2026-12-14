/** Tarjeta KPI con unidad, IC95, tendencia y conteo único al entrar en pantalla (sección 11.2). */

import { useEffect, useRef, useState } from "react";
import { useReducedMotion } from "@/design/motion";
import { formatNumber } from "@/lib/format";

export interface KpiProps {
  label: string;
  value: number | string | null;
  unit?: string;
  digits?: number;
  ci?: string;
  trend?: string;
  tone?: "default" | "success" | "warning" | "danger";
  animate?: boolean;
}

const TONE_COLOR = {
  default: "text-[var(--text-1)]",
  success: "text-[var(--success)]",
  warning: "text-[var(--warning)]",
  danger: "text-[var(--danger)]",
};

export function Kpi({
  label,
  value,
  unit,
  digits = 1,
  ci,
  trend,
  tone = "default",
  animate = true,
}: KpiProps) {
  const reduced = useReducedMotion();
  const ref = useRef<HTMLDivElement>(null);
  const animatedOnce = useRef(false);
  const [displayNum, setDisplayNum] = useState<number | null>(
    typeof value === "number" ? (animate && !reduced ? 0 : value) : null
  );

  useEffect(() => {
    if (typeof value !== "number") return;
    if (!animate || reduced || animatedOnce.current) {
      setDisplayNum(value);
      return;
    }

    const startAnim = () => {
      animatedOnce.current = true;
      const start = performance.now();
      const duration = 600;
      const step = (now: number) => {
        const t = Math.min(1, (now - start) / duration);
        const eased = 1 - Math.pow(1 - t, 3);
        setDisplayNum(value * eased);
        if (t < 1) requestAnimationFrame(step);
        else setDisplayNum(value);
      };
      requestAnimationFrame(step);
    };

    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") {
      startAnim();
      return;
    }
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          obs.disconnect();
          startAnim();
        }
      },
      { threshold: 0.2 }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [value, animate, reduced]);

  const formatted =
    typeof value === "number"
      ? formatNumber(displayNum ?? value, digits)
      : value ?? "—";

  return (
    <div
      ref={ref}
      className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-2)] px-4 py-3"
    >
      <p className="text-[12px] text-[var(--text-2)]">{label}</p>
      <div className="mt-1 flex items-baseline gap-1.5">
        <span className={`text-[24px] font-semibold font-mono-tabular leading-tight ${TONE_COLOR[tone]}`}>
          {formatted}
        </span>
        {unit && <span className="text-[13px] text-[var(--text-2)]">{unit}</span>}
      </div>
      {(ci || trend) && (
        <div className="mt-1 flex flex-wrap items-center gap-2 text-[12px] text-[var(--text-3)] font-mono-tabular">
          {ci && <span>IC95 {ci}</span>}
          {trend && <span>{trend}</span>}
        </div>
      )}
    </div>
  );
}
