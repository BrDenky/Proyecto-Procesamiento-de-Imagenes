/** Página interna /dev/componentes (solo desarrollo, sección 10.7). */

import { Download, Layers } from "lucide-react";
import { useState } from "react";
import { CoordinateText } from "@/components/CoordinateText";
import { Kpi } from "@/components/Kpi";
import { Legend } from "@/components/Legend";
import {
  Button,
  Combobox,
  Dialog,
  EmptyState,
  ErrorState,
  IconButton,
  Kbd,
  Panel,
  ProgressBar,
  SegmentedControl,
  Select,
  Skeleton,
  Slider,
  Switch,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { DATA_PALETTES } from "@/design/data-palettes";
import { useMapStore } from "@/stores/mapStore";

export function DevComponentsPage() {
  const [seg, setSeg] = useState<"2d" | "3d">("3d");
  const [sw, setSw] = useState(true);
  const [sl, setSl] = useState([65]);
  const [sel, setSel] = useState("B2");
  const [dlg, setDlg] = useState(false);
  const pushToast = useMapStore((s) => s.pushToast);

  return (
    <div className="h-full overflow-y-auto p-6 max-w-5xl mx-auto space-y-6">
      <div className="border-b border-[var(--border)] pb-3">
        <h1 className="text-[24px]">Sistema de diseño · Basalto y Caliza</h1>
        <p className="mt-1 text-[13px] text-[var(--text-2)]">
          Catálogo de componentes base verificados para contraste WCAG 2.2 AA y daltonismo.
        </p>
      </div>

      <section className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Panel title="Botones y controles">
          <div className="flex flex-wrap gap-2">
            <Button variant="primary">Primario</Button>
            <Button variant="secondary" leftIcon={<Download size={14} />}>Secundario</Button>
            <Button variant="ghost">Fantasma</Button>
            <Button variant="danger">Peligro</Button>
            <IconButton label="Capas" shortcut="L" icon={<Layers size={15} />} active />
            <Button size="sm" onClick={() => pushToast({ title: "Guardado", tone: "success" })}>
              Lanzar Toast
            </Button>
            <Button size="sm" onClick={() => setDlg(true)}>Abrir Dialog</Button>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-4">
            <SegmentedControl
              ariaLabel="Modo vista"
              value={seg}
              onChange={setSeg}
              options={[
                { value: "2d", label: "2D" },
                { value: "3d", label: "3D" },
              ]}
            />
            <Switch checked={sw} onCheckedChange={setSw} label="Terreno 3D" id="dev-sw" />
            <Select
              ariaLabel="Variante"
              value={sel}
              onChange={setSel}
              options={[
                { value: "B2", label: "Variante B2" },
                { value: "B2Z", label: "Variante B2Z" },
              ]}
            />
            <Kbd>Ctrl+K</Kbd>
          </div>
          <div className="mt-4 space-y-2">
            <Slider value={sl} onValueChange={setSl} ariaLabel="Opacidad" />
            <Combobox
              ariaLabel="Parroquia"
              value="apuela"
              onSelect={() => {}}
              options={[
                { value: "apuela", label: "Apuela", hint: "Intag" },
                { value: "quiroga", label: "Quiroga", hint: "Valle" },
              ]}
            />
          </div>
        </Panel>

        <Panel title="KPI, coordenadas y progreso">
          <div className="grid grid-cols-2 gap-2.5">
            <Kpi label="Área candidata B2" value={1.42} unit="km²" digits={2} ci="1,18–1,69" />
            <Kpi label="Precisión SNGR" value={68.4} unit="%" tone="success" />
          </div>
          <div className="mt-3 space-y-2.5">
            <CoordinateText lat={0.3517} lon={-78.7002} />
            <ProgressBar value={64} label="Calculando σ por pendiente…" />
            <ProgressBar indeterminate label="Consultando Earth Engine…" />
            <Skeleton className="h-6 w-2/3" />
          </div>
        </Panel>
      </section>

      <section className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Panel title="Leyendas y paletas de datos">
          <div className="space-y-3">
            <Legend
              tipo="ordinal"
              items={[
                { etiqueta: "Baja (1)", color: DATA_PALETTES.confidence[1] },
                { etiqueta: "Media (2)", color: DATA_PALETTES.confidence[2] },
                { etiqueta: "Alta (3)", color: DATA_PALETTES.confidence[3] },
                { etiqueta: "Sin evidencia", color: DATA_PALETTES.noEvidence, trama: true },
              ]}
            />
            <Legend
              tipo="divergente"
              colores={[...DATA_PALETTES.dndvi]}
              unidad="ΔNDVI"
              items={[
                { etiqueta: "−0,5", color: DATA_PALETTES.dndvi[0] },
                { etiqueta: "0,0", color: DATA_PALETTES.dndvi[2] },
                { etiqueta: "+0,5", color: DATA_PALETTES.dndvi[4] },
              ]}
            />
          </div>
        </Panel>

        <Panel title="Pestañas y estados">
          <Tabs defaultValue="empty">
            <TabsList>
              <TabsTrigger value="empty">Vacío</TabsTrigger>
              <TabsTrigger value="error">Error</TabsTrigger>
            </TabsList>
            <TabsContent value="empty" className="pt-3">
              <EmptyState title="Sin candidatos en esta área" description="Pruebe ampliando el filtro de pendiente." />
            </TabsContent>
            <TabsContent value="error" className="pt-3">
              <ErrorState message="Tiempo agotado en Google Earth Engine." code="gee_timeout" onRetry={() => {}} />
            </TabsContent>
          </Tabs>
        </Panel>
      </section>

      <Dialog open={dlg} onOpenChange={setDlg} title="Diálogo de ejemplo">
        <p className="text-[13px] text-[var(--text-2)]">Accesible por teclado, foco atrapado y cierre con Escape.</p>
      </Dialog>
    </div>
  );
}
