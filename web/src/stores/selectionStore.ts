import type { LineString, MultiPolygon, Polygon } from "geojson";
import { create } from "zustand";
import type { CandidateFeature } from "@/lib/filters";

export interface SelectedPoint {
  lat: number;
  lon: number;
}

export interface SelectedEventItem {
  id: string;
  origen: string;
  nombre: string;
  fecha: string;
  lat: number;
  lon: number;
  radio_km?: number;
  fuente?: string;
  parroquia?: string;
  sector?: string;
  metros_via?: number | null;
  zona?: number | null;
  zona_nombre?: string | null;
  pico_mm?: number;
  pico_percentil?: number;
}

export interface RegionAnalysisResult {
  par: string;
  variante: string;
  es_escenario_no_oficial: boolean;
  area_km2: number;
  estadisticas: {
    total_km2: number;
    variante_a_km2: number;
    sin_evidencia_km2: number;
    por_confianza_km2: Record<string, number>;
  };
  candidatos: { type: "FeatureCollection"; features: CandidateFeature[] };
}

export interface ProfilePoint {
  distancia_m: number;
  lat: number;
  lon: number;
  altitud_m: number | null;
  pendiente_deg: number | null;
  dndvi: number | null;
  confianza: number;
}

export type InspectorMode = "none" | "point" | "polygon" | "area" | "event" | "profile";

export interface SelectionStoreState {
  mode: InspectorMode;
  point: SelectedPoint | null;
  polygon: CandidateFeature | null;
  area: { name: string; geometry: Polygon | MultiPolygon } | null;
  areaAnalysis: RegionAnalysisResult | null;
  areaCompareMode: "actual" | "antes";
  event: SelectedEventItem | null;
  eventOverlayLayers: Array<{ id: string; nombre: string; tiles: string; opacidad: number; visible: boolean }>;
  profileLine: LineString | null;
  profileHoverPoint: ProfilePoint | null;
  measureResult: { type: "distance" | "area"; value: number; coords: number[][] } | null;

  selectPoint: (lat: number, lon: number) => void;
  selectPolygon: (feat: CandidateFeature) => void;
  selectArea: (geometry: Polygon | MultiPolygon, name?: string) => void;
  setAreaAnalysis: (res: RegionAnalysisResult | null) => void;
  setAreaCompareMode: (m: "actual" | "antes") => void;
  selectEvent: (ev: SelectedEventItem) => void;
  setEventOverlayLayers: (layers: Array<{ id: string; nombre: string; tiles: string; opacidad: number; visible: boolean }>) => void;
  setProfileLine: (line: LineString | null) => void;
  setProfileHoverPoint: (pt: ProfilePoint | null) => void;
  setMeasureResult: (res: { type: "distance" | "area"; value: number; coords: number[][] } | null) => void;
  clearSelection: () => void;
}

export const useSelectionStore = create<SelectionStoreState>((set) => ({
  mode: "none",
  point: null,
  polygon: null,
  area: null,
  areaAnalysis: null,
  areaCompareMode: "actual",
  event: null,
  eventOverlayLayers: [],
  profileLine: null,
  profileHoverPoint: null,
  measureResult: null,

  selectPoint: (lat, lon) => set({ mode: "point", point: { lat, lon }, polygon: null }),
  selectPolygon: (polygon) => set({ mode: "polygon", polygon, point: null }),
  selectArea: (geometry, name = "Área seleccionada") =>
    set({
      mode: "area",
      area: { name, geometry },
      areaAnalysis: null,
      areaCompareMode: "actual",
    }),
  setAreaAnalysis: (areaAnalysis) => set({ areaAnalysis }),
  setAreaCompareMode: (areaCompareMode) => set({ areaCompareMode }),
  selectEvent: (event) => set({ mode: "event", event, eventOverlayLayers: [] }),
  setEventOverlayLayers: (eventOverlayLayers) => set({ eventOverlayLayers }),
  setProfileLine: (profileLine) =>
    set({ profileLine, mode: profileLine ? "profile" : "none", profileHoverPoint: null }),
  setProfileHoverPoint: (profileHoverPoint) => set({ profileHoverPoint }),
  setMeasureResult: (measureResult) => set({ measureResult }),
  clearSelection: () =>
    set({
      mode: "none",
      point: null,
      polygon: null,
      area: null,
      areaAnalysis: null,
      event: null,
      eventOverlayLayers: [],
      profileLine: null,
      profileHoverPoint: null,
      measureResult: null,
    }),
}));
