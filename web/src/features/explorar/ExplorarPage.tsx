import { Download } from "lucide-react";
import { AnimatePresence } from "motion/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import {
  useAoi,
  useCampanaPuntos,
  useCandidatos,
  useCapas,
  useEstado,
  useEventos,
  useSngrEventos,
  useZonas,
} from "@/api/queries";
import { Button } from "@/components/ui";
import { filterCandidates } from "@/lib/filters";
import { isEditableTarget } from "@/lib/keyboard";
import { buildMapUrl, parseMapSearchParams } from "@/lib/url";
import { useFilterStore } from "@/stores/filterStore";
import { useMapStore, type MapTool } from "@/stores/mapStore";
import { useSelectionStore } from "@/stores/selectionStore";
import { InspectorPanel } from "./inspector/InspectorPanel";
import { LayersPanel } from "./layers/LayersPanel";
import { MapView, type MapViewHandle } from "./MapView";
import { TimelineBar } from "./timeline/TimelineBar";
import { CompareOverlay } from "./tools/CompareOverlay";
import { ExportDialog } from "./tools/ExportDialog";
import { Toolbar } from "./tools/Toolbar";

// Referencias estables: un `?? []` en línea crea un arreglo nuevo en cada render y obliga al mapa
// a recargar sus fuentes tras cada movimiento de cámara (la URL se actualiza en cada «moveend»).
const NO_CAPAS: NonNullable<ReturnType<typeof useCapas>["data"]> = [];
const NO_SNGR: NonNullable<ReturnType<typeof useSngrEventos>["data"]>["features"] = [];
const NO_PUNTOS: NonNullable<ReturnType<typeof useCampanaPuntos>["data"]>["puntos"] = [];

const TOOL_KEYS: Record<string, MapTool> = {
  v: "select",
  p: "polygon",
  r: "rectangle",
  c: "circle",
  l: "lasso",
  f: "profile",
  m: "measure",
  s: "compare",
};

export function ExplorarPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const mapRef = useRef<MapViewHandle>(null);
  const [exportOpen, setExportOpen] = useState(false);

  const pair = useMapStore((s) => s.pair);
  const setPair = useMapStore((s) => s.setPair);
  const variant = useMapStore((s) => s.variant);
  const tool = useMapStore((s) => s.tool);
  const setTool = useMapStore((s) => s.setTool);
  const camera = useMapStore((s) => s.camera);
  const flyTo = useMapStore((s) => s.flyTo);
  const activeLayers = useMapStore((s) => s.activeLayers);
  const applyActiveLayers = useMapStore((s) => s.applyActiveLayers);
  const scenarioOverrides = useMapStore((s) => s.scenarioOverrides);

  const filterState = useFilterStore();
  const selectedArea = useSelectionStore((s) => s.area);
  const areaAnalysis = useSelectionStore((s) => s.areaAnalysis);
  const areaCompareMode = useSelectionStore((s) => s.areaCompareMode);
  const selectedPolygon = useSelectionStore((s) => s.polygon);
  const selectPolygon = useSelectionStore((s) => s.selectPolygon);
  const selectEvent = useSelectionStore((s) => s.selectEvent);

  const { data: estado } = useEstado();
  const { data: aoi } = useAoi();
  const { data: capas } = useCapas(pair);
  const { data: candData } = useCandidatos(pair, variant, {
    escala: scenarioOverrides?.escala,
    areaMinM2: scenarioOverrides?.area_minima_m2,
    limite: scenarioOverrides?.limite,
  });
  const { data: zonasData } = useZonas();
  const { data: sngrData } = useSngrEventos(pair);
  const { data: eventosList } = useEventos();
  const { data: valPts } = useCampanaPuntos("muestra_2019_2020", false);

  // 1. Restaurar estado desde URL al entrar (sección 7.4)
  const hydratedRef = useRef(false);
  useEffect(() => {
    if (hydratedRef.current) return;
    hydratedRef.current = true;
    const parsed = parseMapSearchParams(location.search);
    if (parsed.par) setPair(parsed.par);
    if (parsed.capas) applyActiveLayers(parsed.capas);
    if (parsed.cam) flyTo(parsed.cam);
  }, [location.search, setPair, applyActiveLayers, flyTo]);

  // Seleccionar polígono o evento especificado en URL tras cargar datos
  useEffect(() => {
    const parsed = parseMapSearchParams(location.search);
    if (parsed.sel?.startsWith("pol:") && candData?.features) {
      const targetId = parsed.sel.slice(4);
      const found = candData.features.find((f) => f.properties.id === targetId);
      if (found) selectPolygon(found);
    }
    if (parsed.evento && eventosList) {
      const ev = eventosList.find((e) => e.id === parsed.evento);
      if (ev) {
        selectEvent(ev);
        flyTo({ lat: ev.lat, lon: ev.lon, zoom: 14 });
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [candData, eventosList]);

  // 2. Mantener URL sincronizada (replaceState sin ensuciar historial)
  useEffect(() => {
    const activeList = Object.entries(activeLayers)
      .filter(([, on]) => on)
      .map(([k]) => k);
    const nextUrl = buildMapUrl({
      par: pair,
      capas: activeList,
      cam: camera,
      sel: selectedPolygon ? `pol:${selectedPolygon.properties.id}` : undefined,
    });
    if (nextUrl !== `${location.pathname}${location.search}`) {
      navigate(nextUrl, { replace: true });
    }
  }, [pair, activeLayers, camera, selectedPolygon, location.pathname, location.search, navigate]);

  // 3. Atajos de teclado de herramientas (V/P/R/C/L/F/M/S/N)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isEditableTarget(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k in TOOL_KEYS) {
        e.preventDefault();
        setTool(TOOL_KEYS[k]);
      } else if (k === "n") {
        e.preventDefault();
        mapRef.current?.resetNorth();
      } else if (k === "escape") {
        setTool("select");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setTool]);

  // 4. Candidatos activos (sustituye dentro del área si se ejecutó análisis 10 m en modo "actual")
  const baseCandidates = useMemo(() => {
    const loaded = candData?.features ?? [];
    if (areaAnalysis && areaCompareMode === "actual") {
      return areaAnalysis.candidatos.features;
    }
    return loaded;
  }, [candData, areaAnalysis, areaCompareMode]);

  const { visible: filteredCandidates, insideIds } = useMemo(
    () => filterCandidates(baseCandidates, filterState, selectedArea?.geometry ?? null),
    [baseCandidates, filterState, selectedArea]
  );

  const [y0, y1] = pair.split("-").map(Number);

  return (
    <div className="flex h-full w-full flex-col overflow-hidden">
      <div className="relative flex-1 min-h-0 overflow-hidden">
        <MapView
          ref={mapRef}
          aoi={aoi}
          capas={capas ?? NO_CAPAS}
          candidates={filteredCandidates}
          insideAreaIds={insideIds}
          zonesGeoJson={zonasData?.geojson}
          sngrFeatures={sngrData?.features ?? NO_SNGR}
          validationPoints={valPts?.puntos ?? NO_PUNTOS}
          demoMode={Boolean(estado?.modo_demo)}
        />

        <LayersPanel
          totalCount={baseCandidates.length}
          visibleCount={filteredCandidates.length}
          hasArea={Boolean(selectedArea)}
        />

        <Toolbar
          onResetExtent={() => mapRef.current?.resetExtent()}
          onResetNorth={() => mapRef.current?.resetNorth()}
        />

        {/* Botón rápido de exportación cuando no hay área abierta */}
        {!selectedArea && (
          <div className="absolute right-3 top-3 z-10">
            <Button
              size="sm"
              variant="secondary"
              leftIcon={<Download size={13} />}
              onClick={() => setExportOpen(true)}
            >
              Exportar ({filteredCandidates.length})
            </Button>
          </div>
        )}

        {tool === "compare" && <CompareOverlay yearFrom={y0 || 2019} yearTo={y1 || 2020} />}

        <AnimatePresence>
          <InspectorPanel allCandidates={baseCandidates} onOpenExport={() => setExportOpen(true)} />
        </AnimatePresence>

        <ExportDialog
          open={exportOpen}
          onOpenChange={setExportOpen}
          filteredCandidates={filteredCandidates}
        />
      </div>

      <TimelineBar />
    </div>
  );
}
