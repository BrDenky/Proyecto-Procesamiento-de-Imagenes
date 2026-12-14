import { create } from "zustand";
import type { CameraState } from "@/lib/url";

export type MapTool =
  | "select" // V
  | "polygon" // P
  | "rectangle" // R
  | "circle" // C
  | "lasso" // L
  | "profile" // F
  | "measure" // M
  | "compare"; // S

export type ThemePreference = "system" | "dark" | "light";
export type VariantId = "A" | "B" | "B2" | "B2Z";

export interface ToastMessage {
  id: string;
  title: string;
  description?: string;
  tone?: "info" | "success" | "warning" | "danger";
}

export interface ScenarioOverrides {
  deteccion?: Record<string, unknown>;
  variante_b2?: Record<string, unknown>;
  sentinel2?: Record<string, unknown>;
  escala?: number;
  area_minima_m2?: number;
  limite?: number;
}

export interface MapStoreState {
  // Navegación / tema
  themePref: ThemePreference;
  resolvedTheme: "dark" | "light";
  setThemePref: (pref: ThemePreference) => void;
  setResolvedTheme: (t: "dark" | "light") => void;

  // Par y variante
  pair: string;
  setPair: (pair: string) => void;
  variant: VariantId;
  setVariant: (v: VariantId) => void;

  // Modo investigador (sección 8.6)
  researcherMode: boolean;
  setResearcherMode: (enabled: boolean) => void;
  scenarioOverrides: ScenarioOverrides | null;
  setScenarioOverrides: (overrides: ScenarioOverrides | null) => void;
  methodDialogOpen: boolean;
  setMethodDialogOpen: (open: boolean) => void;
  commandPaletteOpen: boolean;
  setCommandPaletteOpen: (open: boolean) => void;

  // Cámara y 3D
  camera: CameraState;
  flyRequest: { camera: CameraState; nonce: number } | null;
  is3D: boolean;
  exaggeration: number;
  terrainSource: "aws" | "copernicus";
  basemap: "dark" | "satellite";
  extrude3D: "none" | "confidence" | "dndvi";
  lowPowerMode: boolean;
  introPlayed: boolean;

  setCamera: (cam: CameraState) => void;
  flyTo: (cam: Partial<CameraState> & { lat: number; lon: number }) => void;
  setIs3D: (v: boolean) => void;
  setExaggeration: (v: number) => void;
  setTerrainSource: (src: "aws" | "copernicus") => void;
  setBasemap: (b: "dark" | "satellite") => void;
  setExtrude3D: (m: "none" | "confidence" | "dndvi") => void;
  setLowPowerMode: (v: boolean) => void;
  markIntroPlayed: () => void;

  // Capas
  activeLayers: Record<string, boolean>;
  layerOpacities: Record<string, number>;
  setLayerVisible: (clave: string, visible: boolean) => void;
  setLayerOpacity: (clave: string, opacity: number) => void;
  applyActiveLayers: (claves: string[]) => void;

  // Herramienta activa y comparador
  tool: MapTool;
  setTool: (tool: MapTool) => void;
  compareSplit: number; // 0..100
  setCompareSplit: (pct: number) => void;
  layersPanelOpen: boolean;
  setLayersPanelOpen: (open: boolean) => void;
  timelinePlaying: boolean;
  setTimelinePlaying: (playing: boolean) => void;

  // Anuncios toast y aria-live
  toasts: ToastMessage[];
  liveAnnouncement: string;
  pushToast: (toast: Omit<ToastMessage, "id">) => void;
  dismissToast: (id: string) => void;
  announce: (text: string) => void;
}

const DEFAULT_CAMERA: CameraState = {
  lat: 0.345,
  lon: -78.605,
  zoom: 10.6,
  pitch: 55,
  bearing: -18,
};

function initialThemePref(): ThemePreference {
  if (typeof window === "undefined") return "dark";
  const saved = window.localStorage.getItem("desliz_theme");
  if (saved === "dark" || saved === "light" || saved === "system") return saved;
  return "dark";
}

function resolveTheme(pref: ThemePreference): "dark" | "light" {
  if (pref !== "system") return pref;
  if (
    typeof window !== "undefined" &&
    window.matchMedia?.("(prefers-color-scheme: light)").matches
  ) {
    return "light";
  }
  return "dark";
}

const initPref = initialThemePref();

/** Mapa base guardado: si el usuario trabaja en satélite, la app abre directamente en satélite. */
function initialBasemap(): "dark" | "satellite" {
  if (typeof window === "undefined") return "dark";
  return window.localStorage.getItem("desliz_basemap") === "satellite" ? "satellite" : "dark";
}

export const useMapStore = create<MapStoreState>((set) => ({
  themePref: initPref,
  resolvedTheme: resolveTheme(initPref),
  setThemePref: (pref) => {
    if (typeof window !== "undefined") {
      window.localStorage.setItem("desliz_theme", pref);
    }
    set({ themePref: pref, resolvedTheme: resolveTheme(pref) });
  },
  setResolvedTheme: (resolvedTheme) => set({ resolvedTheme }),

  pair: "2019-2020",
  setPair: (pair) => set({ pair }),
  variant: "B2",
  setVariant: (variant) => set({ variant }),

  researcherMode: false,
  setResearcherMode: (researcherMode) =>
    set((s) => ({
      researcherMode,
      scenarioOverrides: researcherMode ? s.scenarioOverrides : null,
    })),
  scenarioOverrides: null,
  setScenarioOverrides: (scenarioOverrides) => set({ scenarioOverrides }),
  methodDialogOpen: false,
  setMethodDialogOpen: (methodDialogOpen) => set({ methodDialogOpen }),
  commandPaletteOpen: false,
  setCommandPaletteOpen: (commandPaletteOpen) => set({ commandPaletteOpen }),

  camera: DEFAULT_CAMERA,
  flyRequest: null,
  is3D: true,
  exaggeration: 1.5,
  terrainSource: "aws",
  basemap: initialBasemap(),
  extrude3D: "none",
  lowPowerMode: false,
  introPlayed: false,

  setCamera: (camera) => set({ camera }),
  flyTo: (partial) =>
    set((s) => {
      const next: CameraState = {
        lat: partial.lat,
        lon: partial.lon,
        zoom: partial.zoom ?? Math.max(s.camera.zoom, 13.4),
        pitch: partial.pitch ?? (s.is3D ? 55 : 0),
        bearing: partial.bearing ?? s.camera.bearing,
      };
      return { camera: next, flyRequest: { camera: next, nonce: Date.now() + Math.random() } };
    }),
  setIs3D: (is3D) =>
    set((s) => ({
      is3D,
      camera: { ...s.camera, pitch: is3D ? 55 : 0 },
    })),
  setExaggeration: (exaggeration) => set({ exaggeration }),
  setTerrainSource: (terrainSource) => set({ terrainSource }),
  setBasemap: (basemap) => {
    if (typeof window !== "undefined") window.localStorage.setItem("desliz_basemap", basemap);
    set({ basemap });
  },
  setExtrude3D: (extrude3D) => set({ extrude3D }),
  setLowPowerMode: (lowPowerMode) => set({ lowPowerMode }),
  markIntroPlayed: () => set({ introPlayed: true }),

  activeLayers: {
    b2: true,
    sin_evidencia: true,
    sngr: true,
    zonas: false,
  },
  layerOpacities: {
    b2: 0.85,
    b2z: 0.85,
    sin_evidencia: 0.45,
    dndvi: 0.8,
    pendiente: 0.65,
    zonas: 0.45,
  },
  setLayerVisible: (clave, visible) =>
    set((s) => ({
      activeLayers: { ...s.activeLayers, [clave]: visible },
      variant: clave === "b2z" && visible ? "B2Z" : clave === "b2" && visible ? "B2" : s.variant,
    })),
  setLayerOpacity: (clave, opacity) =>
    set((s) => ({ layerOpacities: { ...s.layerOpacities, [clave]: opacity } })),
  applyActiveLayers: (claves) =>
    set(() => {
      const next: Record<string, boolean> = {};
      for (const c of claves) next[c] = true;
      return {
        activeLayers: next,
        variant: next.b2z ? "B2Z" : next.variante_a && !next.b2 ? "A" : "B2",
      };
    }),

  tool: "select",
  setTool: (tool) => set({ tool }),
  compareSplit: 50,
  setCompareSplit: (compareSplit) => set({ compareSplit }),
  layersPanelOpen: true,
  setLayersPanelOpen: (layersPanelOpen) => set({ layersPanelOpen }),
  timelinePlaying: false,
  setTimelinePlaying: (timelinePlaying) => set({ timelinePlaying }),

  toasts: [],
  liveAnnouncement: "",
  pushToast: (toast) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    set((s) => ({
      toasts: [...s.toasts.slice(-3), { ...toast, id }],
      liveAnnouncement: toast.description ? `${toast.title}. ${toast.description}` : toast.title,
    }));
    if (typeof window !== "undefined") {
      window.setTimeout(() => {
        useMapStore.getState().dismissToast(id);
      }, 4200);
    }
  },
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  announce: (liveAnnouncement) => set({ liveAnnouncement }),
}));
