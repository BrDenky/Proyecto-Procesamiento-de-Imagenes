import { CloudUpload, Download } from "lucide-react";
import { useState } from "react";
import { apiDownloadFile, apiFetchJson, subscribeToJob } from "@/api/client";
import { Button, Dialog, ProgressBar, SegmentedControl, Select } from "@/components/ui";
import type { CandidateFeature } from "@/lib/filters";
import { useFilterStore } from "@/stores/filterStore";
import { useMapStore } from "@/stores/mapStore";
import { useSelectionStore } from "@/stores/selectionStore";

export function ExportDialog({
  open,
  onOpenChange,
  filteredCandidates,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  filteredCandidates: CandidateFeature[];
}) {
  const pair = useMapStore((s) => s.pair);
  const variant = useMapStore((s) => s.variant);
  const researcherMode = useMapStore((s) => s.researcherMode);
  const pushToast = useMapStore((s) => s.pushToast);

  const area = useSelectionStore((s) => s.area);
  const filters = useFilterStore();

  const [formato, setFormato] = useState<"gpkg" | "geojson" | "kml" | "csv">("gpkg");
  const [busy, setBusy] = useState(false);

  // Exportación a Google Drive (modo investigador)
  const [driveType, setDriveType] = useState<"vector" | "raster">("vector");
  const [driveFormat, setDriveFormat] = useState<"SHP" | "GeoJSON" | "KML" | "CSV">("SHP");
  const [driveFolder, setDriveFolder] = useState("deslizamientos_cotacachi");
  const [driveProgress, setDriveProgress] = useState<{ pct: number; msg: string } | null>(null);

  const handleDirectExport = async () => {
    setBusy(true);
    try {
      const objeto = area ? "region" : "candidatos";
      await apiDownloadFile(
        "/api/exportar",
        {
          objeto,
          formato,
          par: pair,
          variante: variant,
          geometria: area?.geometry ?? null,
          candidatos: filteredCandidates,
          filtros: {
            area_min_m2: filters.minAreaM2,
            pendiente_min: filters.minSlopeDeg,
            confianzas: filters.confidences,
            zonas: filters.zones,
          },
        },
        `${objeto}_${variant}_${pair}.${formato}`
      );
      pushToast({
        title: "Exportación completada",
        description: `${filteredCandidates.length} candidatos exportados en ${formato.toUpperCase()} con metadatos.`,
        tone: "success",
      });
      onOpenChange(false);
    } catch (err) {
      pushToast({
        title: "Error al exportar",
        description: err instanceof Error ? err.message : "Intente nuevamente.",
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleDriveExport = async () => {
    setDriveProgress({ pct: 10, msg: "Iniciando tarea en Google Earth Engine…" });
    try {
      const job = await apiFetchJson<{ id: string }>("/api/exportar/drive", {
        method: "POST",
        body: JSON.stringify({
          tipo: driveType,
          par: pair,
          variante: variant,
          carpeta: driveFolder,
          formato: driveFormat,
        }),
      });
      subscribeToJob(job.id, {
        onProgress: (p, msg) => setDriveProgress({ pct: Math.round(p * 100), msg }),
        onDone: () => {
          setDriveProgress(null);
          pushToast({
            title: "Tarea enviada a Google Drive",
            description: `Carpeta: ${driveFolder}`,
            tone: "success",
          });
        },
        onError: (e) => {
          setDriveProgress(null);
          pushToast({ title: "Error en exportación Drive", description: e.mensaje, tone: "danger" });
        },
      });
    } catch (err) {
      setDriveProgress(null);
      pushToast({
        title: "No se pudo iniciar la tarea",
        description: err instanceof Error ? err.message : "",
        tone: "danger",
      });
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Exportar resultados SIG"
      description="Incluye metadatos con versión del método, par, filtros aplicados y fecha UTC."
      maxWidth="max-w-lg"
    >
      <div className="space-y-4">
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-3 text-[12px] space-y-1">
          <div className="flex justify-between">
            <span className="text-[var(--text-2)]">Ámbito</span>
            <span className="font-medium text-[var(--text-1)]">{area ? area.name : "Todo el cantón"}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-[var(--text-2)]">Candidatos incluidos</span>
            <span className="font-mono-tabular text-[var(--text-1)]">{filteredCandidates.length}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-[var(--text-2)]">Par y variante</span>
            <span className="font-mono-tabular text-[var(--text-1)]">
              {pair.replace("-", "→")} · {variant}
            </span>
          </div>
        </div>

        <div className="space-y-2">
          <p className="text-[12px] font-medium text-[var(--text-2)]">Formato de descarga directa</p>
          <SegmentedControl
            ariaLabel="Formato de exportación"
            value={formato}
            onChange={setFormato}
            size="md"
            options={[
              { value: "gpkg", label: "GeoPackage (QGIS)" },
              { value: "geojson", label: "GeoJSON" },
              { value: "kml", label: "KML" },
              { value: "csv", label: "CSV" },
            ]}
          />
          {formato === "gpkg" && (
            <p className="text-[12px] text-[var(--text-3)]">
              GeoPackage multi-capa: candidatos filtrados, área seleccionada (si existe), eventos SNGR dentro del área y tabla de metadatos.
            </p>
          )}
        </div>

        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancelar
          </Button>
          <Button
            variant="primary"
            disabled={busy}
            leftIcon={<Download size={14} />}
            onClick={handleDirectExport}
          >
            {busy ? "Generando archivo…" : `Descargar .${formato}`}
          </Button>
        </div>

        {/* Exportación a Google Drive solo en Modo investigador */}
        {researcherMode && (
          <div className="border-t border-[var(--border)] pt-4 space-y-3">
            <div className="flex items-center gap-2 text-[13px] font-semibold text-[var(--text-1)]">
              <CloudUpload size={15} className="text-[var(--warning)]" />
              <span>Exportar a Google Drive (Modo investigador)</span>
            </div>
            <div className="grid grid-cols-2 gap-2 text-[12px]">
              <Select
                ariaLabel="Tipo de exportación Drive"
                value={driveType}
                onChange={setDriveType}
                options={[
                  { value: "vector", label: "Polígonos (vector)" },
                  { value: "raster", label: "Confianza y ΔNDVI (GeoTIFF)" },
                ]}
              />
              {driveType === "vector" && (
                <Select
                  ariaLabel="Formato Drive"
                  value={driveFormat}
                  onChange={setDriveFormat}
                  options={[
                    { value: "SHP", label: "Shapefile (SHP)" },
                    { value: "GeoJSON", label: "GeoJSON" },
                    { value: "KML", label: "KML" },
                    { value: "CSV", label: "CSV" },
                  ]}
                />
              )}
            </div>
            <input
              type="text"
              value={driveFolder}
              onChange={(e) => setDriveFolder(e.target.value)}
              aria-label="Carpeta de Google Drive"
              placeholder="Carpeta de Drive"
              className="h-8 w-full rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 text-[13px] text-[var(--text-1)]"
            />
            {driveProgress && <ProgressBar value={driveProgress.pct} label={driveProgress.msg} />}
            <Button
              size="sm"
              variant="secondary"
              leftIcon={<CloudUpload size={14} />}
              disabled={driveProgress !== null}
              onClick={handleDriveExport}
            >
              Enviar tarea a Drive
            </Button>
          </div>
        )}
      </div>
    </Dialog>
  );
}
