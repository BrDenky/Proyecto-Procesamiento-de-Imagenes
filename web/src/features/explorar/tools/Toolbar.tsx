import {
  Activity,
  Circle,
  Compass,
  Columns2,
  Globe,
  Lasso,
  MousePointer2,
  Mountain,
  Pentagon,
  RotateCcw,
  Ruler,
  Square,
} from "lucide-react";
import { IconButton, SegmentedControl, Slider } from "@/components/ui";
import { useMapStore, type MapTool } from "@/stores/mapStore";

const TOOLS: Array<{ id: MapTool; label: string; shortcut: string; icon: typeof MousePointer2 }> = [
  { id: "select", label: "Seleccionar", shortcut: "V", icon: MousePointer2 },
  { id: "polygon", label: "Polígono", shortcut: "P", icon: Pentagon },
  { id: "rectangle", label: "Rectángulo", shortcut: "R", icon: Square },
  { id: "circle", label: "Círculo / buffer", shortcut: "C", icon: Circle },
  { id: "lasso", label: "Lazo", shortcut: "L", icon: Lasso },
  { id: "profile", label: "Perfil del terreno", shortcut: "F", icon: Activity },
  { id: "measure", label: "Medir distancia / área", shortcut: "M", icon: Ruler },
  { id: "compare", label: "Comparador antes / después", shortcut: "S", icon: Columns2 },
];

export function Toolbar({
  onResetExtent,
  onResetNorth,
}: {
  onResetExtent: () => void;
  onResetNorth: () => void;
}) {
  const tool = useMapStore((s) => s.tool);
  const setTool = useMapStore((s) => s.setTool);
  const is3D = useMapStore((s) => s.is3D);
  const setIs3D = useMapStore((s) => s.setIs3D);
  const exaggeration = useMapStore((s) => s.exaggeration);
  const setExaggeration = useMapStore((s) => s.setExaggeration);
  const terrainSource = useMapStore((s) => s.terrainSource);
  const setTerrainSource = useMapStore((s) => s.setTerrainSource);
  const basemap = useMapStore((s) => s.basemap);
  const setBasemap = useMapStore((s) => s.setBasemap);

  return (
    <>
      {/* Barra flotante de herramientas (arriba al centro) */}
      <div
        role="toolbar"
        aria-label="Herramientas del mapa"
        className="glass-panel absolute left-1/2 top-3 z-20 flex -translate-x-1/2 items-center gap-1 px-2 py-1.5"
      >
        {TOOLS.map(({ id, label, shortcut, icon: Icon }) => (
          <IconButton
            key={id}
            label={label}
            shortcut={shortcut}
            active={tool === id}
            icon={<Icon size={16} strokeWidth={1.5} />}
            onClick={() => setTool(id)}
          />
        ))}
      </div>

      {/* Controles de cámara y terreno (abajo a la derecha, sobre la línea de tiempo) */}
      <div className="glass-panel absolute bottom-16 right-3 z-20 flex flex-col gap-2 p-2">
        <div className="flex items-center gap-1.5">
          <SegmentedControl
            ariaLabel="Modo 2D o 3D"
            value={is3D ? "3d" : "2d"}
            onChange={(v) => setIs3D(v === "3d")}
            options={[
              { value: "2d", label: "2D" },
              { value: "3d", label: "3D" },
            ]}
          />
          <IconButton
            label={basemap === "dark" ? "Cambiar a imagen satelital" : "Cambiar a mapa base oscuro"}
            icon={<Globe size={15} strokeWidth={1.5} />}
            active={basemap === "satellite"}
            onClick={() => setBasemap(basemap === "dark" ? "satellite" : "dark")}
          />
          <IconButton
            label={terrainSource === "aws" ? "Usar DEM Copernicus GLO-30" : "Usar AWS Terrain Tiles"}
            icon={<Mountain size={15} strokeWidth={1.5} />}
            active={terrainSource === "copernicus"}
            onClick={() => setTerrainSource(terrainSource === "aws" ? "copernicus" : "aws")}
          />
          <IconButton
            label="Centrar en Cotacachi"
            icon={<RotateCcw size={15} strokeWidth={1.5} />}
            onClick={onResetExtent}
          />
          <IconButton
            label="Orientar al norte"
            shortcut="N"
            icon={<Compass size={15} strokeWidth={1.5} />}
            onClick={onResetNorth}
          />
        </div>

        {is3D && (
          <div className="flex items-center gap-2 px-1">
            <span className="text-[11px] text-[var(--text-3)] whitespace-nowrap">Relieve</span>
            <Slider
              ariaLabel="Exageración del relieve 3D"
              value={[Math.round(exaggeration * 10)]}
              onValueChange={([v]) => setExaggeration(v / 10)}
              min={10}
              max={30}
              step={1}
              className="w-24"
            />
            <span className="text-[11px] font-mono-tabular text-[var(--text-2)] w-8 text-right">
              {exaggeration.toFixed(1)}×
            </span>
          </div>
        )}
      </div>
    </>
  );
}
