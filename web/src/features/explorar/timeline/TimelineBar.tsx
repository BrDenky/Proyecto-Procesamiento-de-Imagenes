import { ChevronLeft, ChevronRight, Pause, Play } from "lucide-react";
import { useEffect, useMemo } from "react";
import { usePares } from "@/api/queries";
import { isEditableTarget } from "@/lib/keyboard";
import { useMapStore } from "@/stores/mapStore";

export function TimelineBar() {
  const { data: pares } = usePares();
  const pair = useMapStore((s) => s.pair);
  const setPair = useMapStore((s) => s.setPair);
  const playing = useMapStore((s) => s.timelinePlaying);
  const setPlaying = useMapStore((s) => s.setTimelinePlaying);

  const list = useMemo(() => pares ?? [], [pares]);
  const idx = Math.max(
    0,
    list.findIndex((p) => p.id === pair)
  );

  // Avance automático cada 2,5 s al pulsar ▶ (sección 11.2)
  useEffect(() => {
    if (!playing || list.length < 2) return;
    const id = window.setInterval(() => {
      const cur = useMapStore.getState().pair;
      const curIdx = list.findIndex((p) => p.id === cur);
      const next = list[(curIdx + 1) % list.length];
      if (next) setPair(next.id);
    }, 2500);
    return () => window.clearInterval(id);
  }, [playing, list, setPair]);

  // Flechas ←/→ para cambiar de par en Explorar
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isEditableTarget(e.target) || list.length < 2) return;
      if (e.key === "ArrowLeft") {
        const prev = list[Math.max(0, idx - 1)];
        if (prev) setPair(prev.id);
      } else if (e.key === "ArrowRight") {
        const next = list[Math.min(list.length - 1, idx + 1)];
        if (next) setPair(next.id);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [idx, list, setPair]);

  if (!list.length) return null;

  return (
    <div
      aria-label="Línea de tiempo de pares de años"
      className="z-20 flex h-12 shrink-0 items-center justify-between gap-3 border-t border-[var(--border)] bg-[var(--surface-1)] px-4"
    >
      <div className="flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => setPlaying(!playing)}
          aria-label={playing ? "Pausar recorrido de la serie" : "Recorrer la serie temporal"}
          className="inline-flex h-7 w-7 items-center justify-center rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] text-[var(--text-1)] hover:border-[var(--accent)] cursor-pointer"
        >
          {playing ? <Pause size={13} /> : <Play size={13} />}
        </button>
        <button
          type="button"
          disabled={idx <= 0}
          onClick={() => list[idx - 1] && setPair(list[idx - 1].id)}
          aria-label="Par anterior"
          className="inline-flex h-7 w-7 items-center justify-center rounded-[var(--radius-control)] text-[var(--text-2)] hover:bg-[var(--surface-2)] disabled:opacity-35 cursor-pointer"
        >
          <ChevronLeft size={15} />
        </button>
        <button
          type="button"
          disabled={idx >= list.length - 1}
          onClick={() => list[idx + 1] && setPair(list[idx + 1].id)}
          aria-label="Par siguiente"
          className="inline-flex h-7 w-7 items-center justify-center rounded-[var(--radius-control)] text-[var(--text-2)] hover:bg-[var(--surface-2)] disabled:opacity-35 cursor-pointer"
        >
          <ChevronRight size={15} />
        </button>
      </div>

      <div className="flex flex-1 items-center justify-center gap-1 overflow-x-auto">
        {list.map((p) => {
          const active = p.id === pair;
          const qualityDot =
            p.calidad === "confiable"
              ? "bg-[var(--success)] border-[var(--success)]"
              : p.calidad === "precaución"
                ? "bg-transparent border-[var(--warning)]"
                : "swatch-hatched border-[var(--text-3)]";
          return (
            <button
              key={p.id}
              type="button"
              onClick={() => {
                setPlaying(false);
                setPair(p.id);
              }}
              aria-current={active ? "step" : undefined}
              title={`Par ${p.etiqueta} · calidad: ${p.calidad}`}
              className={`inline-flex items-center gap-2 rounded-[var(--radius-pill)] border px-3 py-1 text-[12px] font-mono-tabular transition-colors duration-[var(--dur-fast)] cursor-pointer whitespace-nowrap ${
                active
                  ? "border-[var(--accent)] bg-[var(--accent-muted)] text-[var(--text-1)] font-medium"
                  : "border-transparent text-[var(--text-2)] hover:bg-[var(--surface-2)] hover:text-[var(--text-1)]"
              }`}
            >
              <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-full border-2 ${qualityDot}`} />
              <span>{p.etiqueta}</span>
            </button>
          );
        })}
      </div>

      <div className="hidden lg:flex items-center gap-3 text-[11px] text-[var(--text-3)]">
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-[var(--success)]" /> Confiable
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full border-2 border-[var(--warning)]" /> Precaución
        </span>
      </div>
    </div>
  );
}
