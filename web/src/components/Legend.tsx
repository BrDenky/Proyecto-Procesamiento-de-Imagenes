/** Leyendas accesibles (ordinal, divergente, secuencial, categórica y trama). */

export interface LegendItem {
  etiqueta: string;
  color: string;
  trama?: boolean;
}

export interface LegendProps {
  tipo: string;
  items: LegendItem[];
  colores?: string[];
  unidad?: string;
}

export function Legend({ tipo, items, colores, unidad }: LegendProps) {
  if ((tipo === "divergente" || tipo === "secuencial") && colores && colores.length >= 2) {
    return (
      <div className="space-y-1 pt-1">
        <div
          aria-hidden="true"
          className="h-2 w-full rounded-full border border-[var(--border)]"
          style={{ background: `linear-gradient(90deg, ${colores.join(", ")})` }}
        />
        <div className="flex items-center justify-between text-[11px] font-mono-tabular text-[var(--text-3)]">
          {items.map((it) => (
            <span key={it.etiqueta}>{it.etiqueta}</span>
          ))}
        </div>
        {unidad && <p className="text-[11px] text-[var(--text-3)]">Unidad: {unidad}</p>}
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1">
      {items.map((it) => (
        <span key={it.etiqueta} className="inline-flex items-center gap-1.5 text-[12px] text-[var(--text-2)]">
          <span
            aria-hidden="true"
            className={`inline-block h-3 w-3 rounded-[3px] shrink-0 ${
              it.trama ? "swatch-hatched" : "border border-black/30"
            }`}
            style={it.trama ? undefined : { backgroundColor: it.color }}
          />
          <span>{it.etiqueta}</span>
        </span>
      ))}
    </div>
  );
}
