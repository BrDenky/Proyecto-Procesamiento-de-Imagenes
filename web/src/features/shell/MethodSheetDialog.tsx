import { AlertTriangle, FlaskConical, Lock, RotateCcw } from "lucide-react";
import { useState } from "react";
import { useEstado } from "@/api/queries";
import { Button, Dialog, SegmentedControl, Slider, Switch } from "@/components/ui";
import { useMapStore } from "@/stores/mapStore";

export function MethodSheetDialog() {
  const open = useMapStore((s) => s.methodDialogOpen);
  const setOpen = useMapStore((s) => s.setMethodDialogOpen);
  const researcherMode = useMapStore((s) => s.researcherMode);
  const setResearcherMode = useMapStore((s) => s.setResearcherMode);
  const scenarioOverrides = useMapStore((s) => s.scenarioOverrides);
  const setScenarioOverrides = useMapStore((s) => s.setScenarioOverrides);
  const variant = useMapStore((s) => s.variant);
  const setVariant = useMapStore((s) => s.setVariant);
  const pushToast = useMapStore((s) => s.pushToast);

  const { data: estado } = useEstado();
  const b2 = (estado?.parametros?.variante_b2 ?? {}) as Record<string, unknown>;
  const s2 = (estado?.parametros?.sentinel2 ?? {}) as Record<string, unknown>;

  const [slopeMin, setSlopeMin] = useState<number>(Number(b2.slope_min_deg ?? 17));
  const [ndviPre, setNdviPre] = useState<number>(Number(b2.ndvi_pre_min ?? 0.55));
  const [adaptiveK, setAdaptiveK] = useState<number>(Number(b2.adaptive_k ?? 5.5));
  const [minPatch, setMinPatch] = useState<number>(Number(b2.min_patch_pixels ?? 8));
  const [escala, setEscala] = useState<number>(scenarioOverrides?.escala ?? 10);
  const [areaMin, setAreaMin] = useState<number>(scenarioOverrides?.area_minima_m2 ?? 500);
  const [limite, setLimite] = useState<number>(scenarioOverrides?.limite ?? 2000);

  const applyScenario = () => {
    setScenarioOverrides({
      variante_b2: {
        slope_min_deg: slopeMin,
        ndvi_pre_min: ndviPre,
        adaptive_k: adaptiveK,
        min_patch_pixels: minPatch,
      },
      escala,
      area_minima_m2: areaMin,
      limite,
    });
    pushToast({
      title: "Escenario temporal aplicado",
      description: "Los análisis de región y vectorización usarán estos parámetros (no oficial).",
      tone: "warning",
    });
  };

  const resetScenario = () => {
    setSlopeMin(Number(b2.slope_min_deg ?? 17));
    setNdviPre(Number(b2.ndvi_pre_min ?? 0.55));
    setAdaptiveK(Number(b2.adaptive_k ?? 5.5));
    setMinPatch(Number(b2.min_patch_pixels ?? 8));
    setEscala(10);
    setAreaMin(500);
    setLimite(2000);
    setScenarioOverrides(null);
    pushToast({ title: "Parámetros restaurados al método congelado", tone: "success" });
  };

  return (
    <Dialog
      open={open}
      onOpenChange={setOpen}
      title={`Ficha del método · v${estado?.version ?? "2.1.0"}`}
      description="Los parámetros del método congelado son de solo lectura. Active el modo investigador solo para escenarios temporales."
      maxWidth="max-w-2xl"
    >
      <div className="space-y-4">
        {/* Resumen congelado */}
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 text-[12px]">
          <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
            <span className="text-[var(--text-3)]">Estado</span>
            <p className="mt-0.5 flex items-center gap-1.5 font-medium text-[var(--text-1)]">
              <Lock size={13} className="text-[var(--success)]" />
              {estado?.metodo_congelado ? "Congelado" : "Modificado"}
            </p>
          </div>
          <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
            <span className="text-[var(--text-3)]">Huella SHA-256</span>
            <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">{estado?.huella_metodo ?? "—"}</p>
          </div>
          <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
            <span className="text-[var(--text-3)]">Proyecto GEE</span>
            <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">{estado?.proyecto_gee ?? "—"}</p>
          </div>
          <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
            <span className="text-[var(--text-3)]">Compuesto y nubes</span>
            <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">
              {String(b2.composite ?? "mediana")} · CS+ ≥ {String(b2.cs_threshold ?? s2.cs_threshold ?? 0.7)}
            </p>
          </div>
          <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
            <span className="text-[var(--text-3)]">Umbral ΔNDVI</span>
            <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">
              adaptativo k={String(b2.adaptive_k ?? 5.5)} · mín {String(b2.adaptive_min_drop ?? -0.15)}
            </p>
          </div>
          <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-2.5">
            <span className="text-[var(--text-3)]">Filtros B2</span>
            <p className="mt-0.5 font-mono-tabular text-[var(--text-1)]">
              pend. &gt; {String(b2.slope_min_deg ?? 17)}° · NDVIpre &gt; {String(b2.ndvi_pre_min ?? 0.55)} · ≥ {String(b2.min_patch_pixels ?? 8)} píx.
            </p>
          </div>
        </div>

        {/* Selector de variante activa */}
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] px-3 py-2.5">
          <div>
            <p className="text-[13px] font-medium text-[var(--text-1)]">Variante activa en el mapa</p>
            <p className="text-[12px] text-[var(--text-3)]">B2 (v2 por defecto), B2Z (zonas × pendiente), B (v1) o A (espectral)</p>
          </div>
          <SegmentedControl
            ariaLabel="Variante activa"
            value={variant}
            onChange={setVariant}
            options={[
              { value: "B2", label: "B2" },
              { value: "B2Z", label: "B2Z" },
              { value: "B", label: "B (v1)" },
              { value: "A", label: "A" },
            ]}
          />
        </div>

        {/* Interruptor de Modo investigador (sección 8.6) */}
        <div className="rounded-[var(--radius-panel)] border border-[var(--border-strong)] bg-[var(--surface-2)] p-3.5 space-y-3">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <FlaskConical size={16} className="text-[var(--warning)]" />
              <div>
                <p className="text-[13px] font-semibold text-[var(--text-1)]">Modo investigador</p>
                <p className="text-[12px] text-[var(--text-2)]">
                  Habilita escenarios temporales, nuevas campañas, exportación a Drive y capas de diagnóstico.
                </p>
              </div>
            </div>
            <Switch
              id="switch-researcher-mode"
              checked={researcherMode}
              onCheckedChange={setResearcherMode}
            />
          </div>

          {researcherMode && (
            <div className="space-y-3 border-t border-[var(--border)] pt-3">
              <div className="flex items-start gap-2 rounded-[var(--radius-control)] border border-[var(--warning)]/50 bg-[var(--warning)]/10 p-2.5 text-[12px] text-[var(--text-1)]">
                <AlertTriangle size={15} className="mt-0.5 shrink-0 text-[var(--warning)]" />
                <span>
                  Los cambios crean un <strong>Escenario no oficial</strong> en memoria. No modifican{" "}
                  <code className="font-mono-tabular">config.toml</code> ni invalidan las muestras congeladas.
                </span>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-[12px]">
                <div className="space-y-1">
                  <div className="flex justify-between text-[var(--text-2)]">
                    <span>Pendiente mínima</span>
                    <span className="font-mono-tabular text-[var(--text-1)]">{slopeMin}°</span>
                  </div>
                  <Slider value={[slopeMin]} onValueChange={([v]) => setSlopeMin(v)} min={5} max={40} step={1} ariaLabel="Pendiente mínima" />
                </div>

                <div className="space-y-1">
                  <div className="flex justify-between text-[var(--text-2)]">
                    <span>NDVI previo mínimo</span>
                    <span className="font-mono-tabular text-[var(--text-1)]">{ndviPre.toFixed(2)}</span>
                  </div>
                  <Slider value={[Math.round(ndviPre * 100)]} onValueChange={([v]) => setNdviPre(v / 100)} min={20} max={85} step={5} ariaLabel="NDVI previo mínimo" />
                </div>

                <div className="space-y-1">
                  <div className="flex justify-between text-[var(--text-2)]">
                    <span>k adaptativo (σ)</span>
                    <span className="font-mono-tabular text-[var(--text-1)]">{adaptiveK.toFixed(1)}</span>
                  </div>
                  <Slider value={[Math.round(adaptiveK * 10)]} onValueChange={([v]) => setAdaptiveK(v / 10)} min={25} max={70} step={1} ariaLabel="k adaptativo" />
                </div>

                <div className="space-y-1">
                  <div className="flex justify-between text-[var(--text-2)]">
                    <span>Unidad mínima (píxeles 10 m)</span>
                    <span className="font-mono-tabular text-[var(--text-1)]">{minPatch} píx.</span>
                  </div>
                  <Slider value={[minPatch]} onValueChange={([v]) => setMinPatch(v)} min={1} max={30} step={1} ariaLabel="Unidad mínima en píxeles" />
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2 text-[12px]">
                <label className="space-y-1">
                  <span className="text-[var(--text-2)]">Escala vector (m)</span>
                  <select
                    value={escala}
                    onChange={(e) => setEscala(Number(e.target.value))}
                    className="h-8 w-full rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-1)] px-2 text-[var(--text-1)]"
                  >
                    <option value={10}>10 m</option>
                    <option value={20}>20 m</option>
                    <option value={30}>30 m</option>
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="text-[var(--text-2)]">Área mín. (m²)</span>
                  <input
                    type="number"
                    min={0}
                    step={100}
                    value={areaMin}
                    onChange={(e) => setAreaMin(Number(e.target.value))}
                    className="h-8 w-full rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-1)] px-2 font-mono-tabular text-[var(--text-1)]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[var(--text-2)]">Máx. polígonos</span>
                  <input
                    type="number"
                    min={50}
                    max={5000}
                    step={100}
                    value={limite}
                    onChange={(e) => setLimite(Number(e.target.value))}
                    className="h-8 w-full rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-1)] px-2 font-mono-tabular text-[var(--text-1)]"
                  />
                </label>
              </div>

              <div className="flex items-center justify-end gap-2 pt-1">
                <Button size="sm" variant="ghost" leftIcon={<RotateCcw size={13} />} onClick={resetScenario}>
                  Restaurar congelado
                </Button>
                <Button size="sm" variant="primary" onClick={applyScenario}>
                  Aplicar escenario temporal
                </Button>
              </div>
            </div>
          )}
        </div>
      </div>
    </Dialog>
  );
}
