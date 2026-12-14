/**
 * Fuente única de paletas de datos (sección 10.4).
 * Iguales en tema oscuro «Basalto» y claro «Caliza», aptas para daltonismo.
 */

export type Rgba = [number, number, number, number];

export const DATA_PALETTES = {
  confidence: {
    1: "#F6C177", // baja
    2: "#E8803A", // media
    3: "#C8402B", // alta
  },
  confidenceList: ["#F6C177", "#E8803A", "#C8402B"] as const,
  variantA: "#9B7FD1",
  noEvidence: "#7D8792",
  dndvi: ["#8E3B2E", "#D08A5C", "#EFE6D8", "#7FB08A", "#2E6B4F"] as const,
  slope: ["#F3EEE4", "#C9A27A", "#7A4B2A"] as const,
  recurrence: ["#F3D9C6", "#E3A07D", "#C9603F", "#8E2F22"] as const,
  zones: {
    1: { name: "Intag bajo", color: "#5E8C6A" },
    2: { name: "Intag medio-alto", color: "#8FA66B" },
    3: { name: "Valle interandino", color: "#C4A266" },
    4: { name: "Páramo y cumbre", color: "#8FA0B3" },
  } as Record<number, { name: string; color: string }>,
  sngrEvent: {
    fill: "#F2D16B",
    stroke: "#0E1216",
  },
  validationLabels: {
    deslizamiento: "#D4574E", // rojo (seguro junto a azul para daltonismo)
    no_deslizamiento: "#4C9BD6", // azul acero
    incierto: "#9AA5AF", // gris neutro
    pendiente: "#667482",
  },
  rain: ["#E8F1F8", "#6FA3CF", "#1D4E89"] as const,
  probability: [
    { min: 0.75, label: "Prob. ≥ 0,75", color: "#C8402B" },
    { min: 0.5, label: "Prob. 0,50–0,75", color: "#E8803A" },
    { min: 0.25, label: "Prob. 0,25–0,50", color: "#F6C177" },
    { min: 0, label: "Prob. < 0,25", color: "#4C9BD6" },
  ] as const,
} as const;

export function hexToRgba(hex: string, alpha = 220): Rgba {
  const clean = hex.replace("#", "");
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return [r, g, b, Math.max(0, Math.min(255, Math.round(alpha)))];
}

export function confidenceColor(score: number | null | undefined): string {
  if (score === 3) return DATA_PALETTES.confidence[3];
  if (score === 2) return DATA_PALETTES.confidence[2];
  if (score === 1) return DATA_PALETTES.confidence[1];
  return DATA_PALETTES.variantA;
}

export function probabilityColor(prob: number | null | undefined): string {
  if (prob == null || Number.isNaN(prob)) return DATA_PALETTES.noEvidence;
  for (const tier of DATA_PALETTES.probability) {
    if (prob >= tier.min) return tier.color;
  }
  return DATA_PALETTES.probability[DATA_PALETTES.probability.length - 1].color;
}

export function zoneColor(zoneId: number | null | undefined): string {
  if (zoneId != null && DATA_PALETTES.zones[zoneId]) {
    return DATA_PALETTES.zones[zoneId].color;
  }
  return "#8FA0B3";
}

/** Parámetros ``vis`` enviados a ``/api/capas`` para que mapa ráster y leyenda coincidan siempre. */
export function buildApiVisOverrides(): Record<string, Record<string, unknown>> {
  return {
    b2_raster: { min: 1, max: 3, palette: [...DATA_PALETTES.confidenceList] },
    b2z_raster: { min: 1, max: 3, palette: [...DATA_PALETTES.confidenceList] },
    variante_a: { palette: [DATA_PALETTES.variantA] },
    sin_evidencia: { palette: [DATA_PALETTES.noEvidence] },
    dndvi: { min: -0.5, max: 0.5, palette: [...DATA_PALETTES.dndvi] },
    pendiente: { min: 0, max: 45, palette: [...DATA_PALETTES.slope] },
    recurrencia: { min: 1, max: 4, palette: [...DATA_PALETTES.recurrence] },
    lluvia: { min: 500, max: 3500, palette: [...DATA_PALETTES.rain] },
  };
}
