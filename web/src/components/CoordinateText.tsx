/** Coordenadas WGS84 + UTM 17N copiables con feedback accesible (sección 10.7). */

import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { formatUtm17N, formatWgs84 } from "@/lib/coords";
import { useMapStore } from "@/stores/mapStore";

export function CoordinateText({
  lat,
  lon,
  compact = false,
}: {
  lat: number;
  lon: number;
  compact?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const pushToast = useMapStore((s) => s.pushToast);
  const wgs = formatWgs84(lat, lon);
  const utm = formatUtm17N(lat, lon);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(wgs);
      setCopied(true);
      pushToast({ title: "Coordenadas copiadas", description: wgs, tone: "success" });
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      pushToast({ title: "No se pudo copiar al portapapeles", tone: "warning" });
    }
  };

  return (
    <div className="flex items-start justify-between gap-2 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 py-1.5">
      <div className="min-w-0 font-mono-tabular text-[12px]">
        <div className="text-[var(--text-1)]">{wgs}</div>
        {!compact && <div className="text-[11px] text-[var(--text-3)]">{utm}</div>}
      </div>
      <button
        type="button"
        onClick={handleCopy}
        aria-label="Copiar coordenadas WGS84"
        className="mt-0.5 shrink-0 rounded p-1 text-[var(--text-2)] hover:bg-[var(--surface-3)] hover:text-[var(--text-1)] cursor-pointer"
      >
        {copied ? <Check size={14} className="text-[var(--success)]" /> : <Copy size={14} />}
      </button>
    </div>
  );
}
