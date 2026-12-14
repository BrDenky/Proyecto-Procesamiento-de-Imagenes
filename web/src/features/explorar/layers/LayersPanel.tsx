import { ChevronLeft, Eye, EyeOff, Layers } from "lucide-react";
import { useCapas, type CapaItem } from "@/api/queries";
import { Legend } from "@/components/Legend";
import { Panel, SegmentedControl, Skeleton, Slider } from "@/components/ui";
import { useFilterStore } from "@/stores/filterStore";
import { useMapStore } from "@/stores/mapStore";
import { FiltersSection } from "../filters/FiltersSection";

const GROUPS: Array<{ key: CapaItem["grupo"]; title: string; defaultOpen: boolean }> = [
  { key: "deteccion", title: "Detección", defaultOpen: true },
  { key: "contexto", title: "Contexto", defaultOpen: true },
  { key: "imagen", title: "Imagen", defaultOpen: false },
  { key: "referencia", title: "Referencia", defaultOpen: false },
];

export function LayersPanel({
  totalCount,
  visibleCount,
  hasArea,
}: {
  totalCount: number;
  visibleCount: number;
  hasArea: boolean;
}) {
  const pair = useMapStore((s) => s.pair);
  const researcherMode = useMapStore((s) => s.researcherMode);
  const activeLayers = useMapStore((s) => s.activeLayers);
  const layerOpacities = useMapStore((s) => s.layerOpacities);
  const setLayerVisible = useMapStore((s) => s.setLayerVisible);
  const setLayerOpacity = useMapStore((s) => s.setLayerOpacity);
  const is3D = useMapStore((s) => s.is3D);
  const extrude3D = useMapStore((s) => s.extrude3D);
  const setExtrude3D = useMapStore((s) => s.setExtrude3D);
  const open = useMapStore((s) => s.layersPanelOpen);
  const setOpen = useMapStore((s) => s.setLayersPanelOpen);

  const colorMode = useFilterStore((s) => s.colorMode);
  const setColorMode = useFilterStore((s) => s.setColorMode);

  const { data: capas, isLoading } = useCapas(pair);

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label="Abrir panel de capas y filtros"
        className="glass-panel absolute left-3 top-3 z-20 flex items-center gap-2 px-3 py-2 text-[13px] font-medium text-[var(--text-1)] hover:bg-[var(--surface-2)] cursor-pointer"
      >
        <Layers size={15} strokeWidth={1.5} className="text-[var(--accent)]" />
        <span>Capas y filtros</span>
        <span className="rounded-full bg-[var(--accent-muted)] px-1.5 py-0.5 text-[11px] font-mono-tabular text-[var(--accent)]">
          {visibleCount}
        </span>
      </button>
    );
  }

  const visibleCatalog = (capas ?? []).filter((c) => researcherMode || !c.solo_investigador);

  return (
    <aside
      aria-label="Capas y filtros del mapa"
      className="glass-panel absolute left-3 top-3 bottom-16 z-20 flex w-[280px] flex-col overflow-hidden"
    >
      <div className="flex items-center justify-between border-b border-[var(--border)] px-3 py-2.5">
        <div className="flex items-center gap-2">
          <Layers size={15} strokeWidth={1.5} className="text-[var(--accent)]" />
          <h2 className="text-[13px] font-semibold uppercase tracking-wide text-[var(--text-1)]">
            Capas
          </h2>
        </div>
        <button
          type="button"
          onClick={() => setOpen(false)}
          aria-label="Plegar panel de capas"
          className="rounded p-1 text-[var(--text-3)] hover:bg-[var(--surface-2)] hover:text-[var(--text-1)] cursor-pointer"
        >
          <ChevronLeft size={15} />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-2.5 space-y-2.5">
        {/* Simbología de polígonos y extrusión 3D */}
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[12px] text-[var(--text-2)]">Color polígonos</span>
            <SegmentedControl
              ariaLabel="Colorear candidatos por"
              value={colorMode}
              onChange={setColorMode}
              options={[
                { value: "confianza", label: "Confianza" },
                { value: "probabilidad", label: "Prob. ML" },
              ]}
            />
          </div>
          {is3D && (
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12px] text-[var(--text-2)]">Extrusión 3D</span>
              <SegmentedControl
                ariaLabel="Extrusión 3D de candidatos"
                value={extrude3D}
                onChange={setExtrude3D}
                options={[
                  { value: "none", label: "No" },
                  { value: "confidence", label: "Conf." },
                  { value: "dndvi", label: "ΔNDVI" },
                ]}
              />
            </div>
          )}
        </div>

        {/* 4 grupos de capas */}
        {isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-9" />
            <Skeleton className="h-9" />
            <Skeleton className="h-9" />
          </div>
        ) : (
          GROUPS.map((g) => {
            const items = visibleCatalog.filter((c) => c.grupo === g.key);
            if (!items.length) return null;
            const activeCount = items.filter((c) => activeLayers[c.clave] ?? c.visible).length;
            return (
              <Panel
                key={g.key}
                title={g.title}
                defaultOpen={g.defaultOpen}
                badge={
                  activeCount > 0 ? (
                    <span className="rounded-full bg-[var(--accent-muted)] px-1.5 text-[11px] font-mono-tabular text-[var(--accent)]">
                      {activeCount}
                    </span>
                  ) : undefined
                }
              >
                <div className="space-y-2.5">
                  {items.map((layer) => {
                    const isOn = activeLayers[layer.clave] ?? layer.visible;
                    const opacity = layerOpacities[layer.clave] ?? layer.opacidad;
                    return (
                      <div key={layer.clave} className="space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => setLayerVisible(layer.clave, !isOn)}
                            aria-pressed={isOn}
                            className="flex min-h-6 flex-1 items-center gap-2 py-0.5 text-left text-[12px] cursor-pointer min-w-0"
                          >
                            {isOn ? (
                              <Eye size={14} strokeWidth={1.5} className="shrink-0 text-[var(--accent)]" />
                            ) : (
                              <EyeOff size={14} strokeWidth={1.5} className="shrink-0 text-[var(--text-3)]" />
                            )}
                            <span className={`truncate ${isOn ? "text-[var(--text-1)] font-medium" : "text-[var(--text-2)]"}`}>
                              {layer.nombre}
                            </span>
                          </button>
                          {isOn && (
                            <span className="text-[11px] font-mono-tabular text-[var(--text-3)]">
                              {Math.round(opacity * 100)}%
                            </span>
                          )}
                        </div>

                        {isOn && (
                          <div className="pl-5 space-y-1.5">
                            <Slider
                              ariaLabel={`Opacidad de ${layer.nombre}`}
                              value={[Math.round(opacity * 100)]}
                              onValueChange={([v]) => setLayerOpacity(layer.clave, v / 100)}
                              min={10}
                              max={100}
                              step={5}
                            />
                            {layer.leyenda.items.length > 0 && (
                              <Legend
                                tipo={layer.leyenda.tipo}
                                items={layer.leyenda.items}
                                colores={layer.leyenda.colores}
                                unidad={layer.leyenda.unidad}
                              />
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </Panel>
            );
          })
        )}

        {/* Filtros instantáneos debajo de las capas (sección 8.2) */}
        <FiltersSection
          totalCount={totalCount}
          visibleCount={visibleCount}
          hasArea={hasArea}
        />
      </div>
    </aside>
  );
}
