/**
 * Filtros instantáneos en el cliente sobre los candidatos cargados (sección 8.2 y 13.3).
 * Diseñado para evaluar 2 000 polígonos en < 100 ms sin recalcular lógica científica.
 */

import booleanIntersects from "@turf/boolean-intersects";
import type { Feature, MultiPolygon, Polygon } from "geojson";

export interface CandidateProperties {
  id: string;
  lat: number;
  lon: number;
  area_m2: number;
  score_max: number;
  dNDVI?: number;
  dBSI?: number;
  slope?: number;
  elevation?: number;
  landcover?: number;
  cobertura_nombre?: string;
  zona?: number | null;
  zona_nombre?: string | null;
  burned?: number;
  forest_loss?: number;
  recurrence?: number;
  prob_deslizamiento?: number;
  pair?: string;
  variant?: string;
}

export type CandidateFeature = Feature<Polygon | MultiPolygon, CandidateProperties>;

export interface FilterCriteria {
  minAreaM2: number;
  minSlopeDeg: number;
  maxSlopeDeg: number;
  confidences: number[]; // [1, 2, 3] o [0] para solo A
  zones: number[]; // vacío = todas
  landcovers: number[]; // vacío = todas
  onlyInSelectedArea: boolean;
}

export const DEFAULT_FILTERS: FilterCriteria = {
  minAreaM2: 0,
  minSlopeDeg: 0,
  maxSlopeDeg: 90,
  confidences: [0, 1, 2, 3],
  zones: [],
  landcovers: [],
  onlyInSelectedArea: false,
};

function bboxOfPolygon(geom: Polygon | MultiPolygon): [number, number, number, number] {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  const rings =
    geom.type === "Polygon" ? geom.coordinates : geom.coordinates.flatMap((p) => p);
  for (const ring of rings) {
    for (const pt of ring) {
      if (pt[0] < minX) minX = pt[0];
      if (pt[1] < minY) minY = pt[1];
      if (pt[0] > maxX) maxX = pt[0];
      if (pt[1] > maxY) maxY = pt[1];
    }
  }
  return [minX, minY, maxX, maxY];
}

export function isCandidateInsideArea(
  feat: CandidateFeature,
  area: Polygon | MultiPolygon,
  areaBbox?: [number, number, number, number]
): boolean {
  const bb = areaBbox ?? bboxOfPolygon(area);
  const { lat, lon } = feat.properties;
  // Rechazo rápido por bounding box antes de Turf
  if (
    lon + 0.015 < bb[0] ||
    lon - 0.015 > bb[2] ||
    lat + 0.015 < bb[1] ||
    lat - 0.015 > bb[3]
  ) {
    return false;
  }
  try {
    return booleanIntersects(feat, { type: "Feature", properties: {}, geometry: area });
  } catch {
    return false;
  }
}

export function filterCandidates(
  features: CandidateFeature[],
  criteria: FilterCriteria,
  selectedArea: Polygon | MultiPolygon | null
): { visible: CandidateFeature[]; insideIds: Set<string> } {
  const confSet = new Set(criteria.confidences);
  const zoneSet = criteria.zones.length > 0 ? new Set(criteria.zones) : null;
  const lcSet = criteria.landcovers.length > 0 ? new Set(criteria.landcovers) : null;
  const areaBbox = selectedArea ? bboxOfPolygon(selectedArea) : undefined;

  const visible: CandidateFeature[] = [];
  const insideIds = new Set<string>();

  for (const feat of features) {
    const p = feat.properties;
    if ((p.area_m2 ?? 0) < criteria.minAreaM2) continue;
    const slope = p.slope ?? 0;
    if (slope < criteria.minSlopeDeg || slope > criteria.maxSlopeDeg) continue;
    const score = p.score_max ?? 0;
    if (confSet.size > 0 && !confSet.has(score)) continue;
    if (zoneSet && (p.zona == null || !zoneSet.has(p.zona))) continue;
    if (lcSet && (p.landcover == null || !lcSet.has(p.landcover))) continue;

    let inside = true;
    if (selectedArea) {
      inside = isCandidateInsideArea(feat, selectedArea, areaBbox);
      if (inside) insideIds.add(p.id);
      if (criteria.onlyInSelectedArea && !inside) continue;
    }
    visible.push(feat);
  }
  return { visible, insideIds };
}

export function summarizeCandidates(features: CandidateFeature[]) {
  let totalM2 = 0;
  const byConfHa: Record<number, number> = { 1: 0, 2: 0, 3: 0 };
  const byConfCount: Record<number, number> = { 1: 0, 2: 0, 3: 0 };
  for (const f of features) {
    const a = f.properties.area_m2 ?? 0;
    totalM2 += a;
    const sc = f.properties.score_max;
    if (sc === 1 || sc === 2 || sc === 3) {
      byConfHa[sc] += a / 1e4;
      byConfCount[sc] += 1;
    }
  }
  return {
    count: features.length,
    totalHa: totalM2 / 1e4,
    totalKm2: totalM2 / 1e6,
    byConfHa,
    byConfCount,
  };
}
