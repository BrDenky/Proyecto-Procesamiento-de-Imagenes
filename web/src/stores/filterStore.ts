import { create } from "zustand";
import { DEFAULT_FILTERS, type FilterCriteria } from "@/lib/filters";

export type ColorMode = "confianza" | "probabilidad";

export interface FilterStoreState extends FilterCriteria {
  colorMode: ColorMode;
  setMinAreaM2: (v: number) => void;
  setSlopeRange: (min: number, max: number) => void;
  toggleConfidence: (level: number) => void;
  toggleZone: (zone: number) => void;
  toggleLandcover: (code: number) => void;
  setOnlyInSelectedArea: (v: boolean) => void;
  setColorMode: (m: ColorMode) => void;
  resetFilters: () => void;
}

export const useFilterStore = create<FilterStoreState>((set) => ({
  ...DEFAULT_FILTERS,
  colorMode: "confianza",

  setMinAreaM2: (minAreaM2) => set({ minAreaM2 }),
  setSlopeRange: (minSlopeDeg, maxSlopeDeg) => set({ minSlopeDeg, maxSlopeDeg }),
  toggleConfidence: (level) =>
    set((s) => {
      const exists = s.confidences.includes(level);
      const next = exists
        ? s.confidences.filter((c) => c !== level)
        : [...s.confidences, level].sort();
      return { confidences: next };
    }),
  toggleZone: (zone) =>
    set((s) => ({
      zones: s.zones.includes(zone) ? s.zones.filter((z) => z !== zone) : [...s.zones, zone].sort(),
    })),
  toggleLandcover: (code) =>
    set((s) => ({
      landcovers: s.landcovers.includes(code)
        ? s.landcovers.filter((c) => c !== code)
        : [...s.landcovers, code].sort(),
    })),
  setOnlyInSelectedArea: (onlyInSelectedArea) => set({ onlyInSelectedArea }),
  setColorMode: (colorMode) => set({ colorMode }),
  resetFilters: () => set({ ...DEFAULT_FILTERS }),
}));
