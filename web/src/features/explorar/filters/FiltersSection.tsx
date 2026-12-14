import { RotateCcw } from "lucide-react";
import { useEffect } from "react";
import { Panel, Slider, Switch } from "@/components/ui";
import { DATA_PALETTES } from "@/design/data-palettes";
import { formatAreaM2 } from "@/lib/format";
import { useFilterStore } from "@/stores/filterStore";
import { useMapStore } from "@/stores/mapStore";

const LANDCOVER_CHIPS = [
  { code: 10, label: "Árboles" },
  { code: 30, label: "Pastizal" },
  { code: 40, label: "Cultivo" },
  { code: 20, label: "Arbustos" },
];

export function FiltersSection({
  totalCount,
  visibleCount,
  hasArea,
}: {
  totalCount: number;
  visibleCount: number;
  hasArea: boolean;
}) {
  const minAreaM2 = useFilterStore((s) => s.minAreaM2);
  const minSlopeDeg = useFilterStore((s) => s.minSlopeDeg);
  const maxSlopeDeg = useFilterStore((s) => s.maxSlopeDeg);
  const confidences = useFilterStore((s) => s.confidences);
  const zones = useFilterStore((s) => s.zones);
  const landcovers = useFilterStore((s) => s.landcovers);
  const onlyInSelectedArea = useFilterStore((s) => s.onlyInSelectedArea);

  const setMinAreaM2 = useFilterStore((s) => s.setMinAreaM2);
  const setSlopeRange = useFilterStore((s) => s.setSlopeRange);
  const toggleConfidence = useFilterStore((s) => s.toggleConfidence);
  const toggleZone = useFilterStore((s) => s.toggleZone);
  const toggleLandcover = useFilterStore((s) => s.toggleLandcover);
  const setOnlyInSelectedArea = useFilterStore((s) => s.setOnlyInSelectedArea);
  const resetFilters = useFilterStore((s) => s.resetFilters);
  const announce = useMapStore((s) => s.announce);

  useEffect(() => {
    announce(`${visibleCount} de ${totalCount} candidatos visibles tras filtrar.`);
  }, [visibleCount, totalCount, announce]);

  return (
    <Panel
      title="Filtros"
      defaultOpen={true}
      badge={
        <span
          data-testid="filter-count-badge"
          className="rounded-full bg-[var(--accent-muted)] px-2 py-0.5 text-[11px] font-mono-tabular text-[var(--accent)]"
        >
          {visibleCount}/{totalCount}
        </span>
      }
      actions={
        <button
          type="button"
          onClick={resetFilters}
          aria-label="Restablecer filtros"
          className="rounded p-1 text-[var(--text-3)] hover:bg-[var(--surface-2)] hover:text-[var(--text-1)] cursor-pointer"
        >
          <RotateCcw size={13} />
        </button>
      }
    >
      <div className="space-y-3 text-[12px]">
        {/* Área mínima */}
        <div className="space-y-1">
          <div className="flex justify-between text-[var(--text-2)]">
            <span>Área mínima</span>
            <span className="font-mono-tabular text-[var(--text-1)]">{formatAreaM2(minAreaM2)}</span>
          </div>
          <Slider
            ariaLabel="Área mínima del candidato"
            value={[minAreaM2]}
            onValueChange={([v]) => setMinAreaM2(v)}
            min={0}
            max={25000}
            step={500}
          />
        </div>

        {/* Pendiente */}
        <div className="space-y-1">
          <div className="flex justify-between text-[var(--text-2)]">
            <span>Pendiente</span>
            <span className="font-mono-tabular text-[var(--text-1)]">
              {minSlopeDeg}° – {maxSlopeDeg}°
            </span>
          </div>
          <Slider
            ariaLabel="Rango de pendiente en grados"
            value={[minSlopeDeg, maxSlopeDeg]}
            onValueChange={([a, b]) => setSlopeRange(a, b)}
            min={0}
            max={65}
            step={1}
          />
        </div>

        {/* Confianza */}
        <div className="space-y-1">
          <span className="text-[var(--text-2)]">Confianza</span>
          <div className="flex gap-1.5">
            {([1, 2, 3] as const).map((lvl) => {
              const active = confidences.includes(lvl);
              const label = lvl === 1 ? "Baja" : lvl === 2 ? "Media" : "Alta";
              return (
                <button
                  key={lvl}
                  type="button"
                  aria-pressed={active}
                  onClick={() => toggleConfidence(lvl)}
                  className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-[var(--radius-control)] border py-1 text-[11px] cursor-pointer transition-colors ${
                    active
                      ? "border-[var(--border-strong)] bg-[var(--surface-3)] text-[var(--text-1)] font-medium"
                      : "border-[var(--border)] bg-transparent text-[var(--text-3)]"
                  }`}
                >
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: DATA_PALETTES.confidence[lvl] }}
                  />
                  {label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Zonas ZE */}
        <div className="space-y-1">
          <span className="text-[var(--text-2)]">Zona física (ZE)</span>
          <div className="grid grid-cols-2 gap-1.5">
            {[1, 2, 3, 4].map((z) => {
              const active = zones.includes(z);
              const meta = DATA_PALETTES.zones[z];
              return (
                <button
                  key={z}
                  type="button"
                  aria-pressed={active}
                  onClick={() => toggleZone(z)}
                  className={`inline-flex items-center gap-1.5 rounded-[var(--radius-control)] border px-2 py-1 text-left text-[11px] truncate cursor-pointer ${
                    active
                      ? "border-[var(--accent)] bg-[var(--accent-muted)] text-[var(--text-1)]"
                      : "border-[var(--border)] bg-transparent text-[var(--text-2)] hover:bg-[var(--surface-2)]"
                  }`}
                >
                  <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: meta.color }} />
                  <span className="truncate">{meta.name}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Cobertura */}
        <div className="space-y-1">
          <span className="text-[var(--text-2)]">Cobertura</span>
          <div className="flex flex-wrap gap-1.5">
            {LANDCOVER_CHIPS.map((c) => {
              const active = landcovers.includes(c.code);
              return (
                <button
                  key={c.code}
                  type="button"
                  aria-pressed={active}
                  onClick={() => toggleLandcover(c.code)}
                  className={`rounded-[var(--radius-pill)] border px-2 py-0.5 text-[11px] cursor-pointer ${
                    active
                      ? "border-[var(--accent)] bg-[var(--accent-muted)] text-[var(--text-1)]"
                      : "border-[var(--border)] text-[var(--text-2)] hover:bg-[var(--surface-2)]"
                  }`}
                >
                  {c.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Solo en el área seleccionada */}
        <div className="pt-1 border-t border-[var(--border)]">
          <Switch
            id="filter-only-area"
            checked={onlyInSelectedArea}
            onCheckedChange={setOnlyInSelectedArea}
            disabled={!hasArea}
            label="Solo en el área seleccionada"
          />
        </div>
      </div>
    </Panel>
  );
}
