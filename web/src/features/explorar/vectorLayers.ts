/**
 * Capas vectoriales nativas de MapLibre (candidatos, zonas, SNGR, validación, área, perfil).
 *
 * Se usan capas nativas en lugar de deck.gl porque MapLibre las proyecta sobre el terreno 3D:
 * los rellenos y líneas se «drapean» sobre el relieve, los círculos y extrusiones se apoyan en la
 * elevación del DEM. Con deck.gl intercalado los objetos quedaban a 0 m y el relieve (≈ 2 000–4 900 m
 * en Cotacachi) los ocultaba en el modo 3D.
 */

import type { Feature, FeatureCollection, Geometry } from "geojson";
import type maplibregl from "maplibre-gl";
import { DATA_PALETTES } from "@/design/data-palettes";

export const VEC = {
  zonasFill: "vec-zonas-fill",
  zonasLine: "vec-zonas-line",
  candFill: "vec-cand-fill",
  candExtrusion: "vec-cand-extrusion",
  candLine: "vec-cand-line",
  candSelLine: "vec-cand-sel-line",
  areaFill: "vec-area-fill",
  areaLine: "vec-area-line",
  perfilLine: "vec-perfil-line",
  sngr: "vec-sngr",
  validacion: "vec-validacion",
  markers: "vec-markers",
} as const;

export const SRC = {
  zonas: "vsrc-zonas",
  cand: "vsrc-candidatos",
  area: "vsrc-area",
  perfil: "vsrc-perfil",
  sngr: "vsrc-sngr",
  validacion: "vsrc-validacion",
  markers: "vsrc-markers",
} as const;

/** Primera capa vectorial: las capas de contexto (velo AOI, ráster GEE) se insertan por debajo. */
export const FIRST_VECTOR_LAYER = VEC.zonasFill;

/** Capas que responden a clic, en orden de prioridad (puntos antes que polígonos). */
export const INTERACTIVE_LAYERS = [
  VEC.sngr,
  VEC.validacion,
  VEC.candExtrusion,
  VEC.candFill,
] as const;

export const EMPTY_FC: FeatureCollection = { type: "FeatureCollection", features: [] };

const HIGHLIGHT = "#4C9BD6";

export function fc<G extends Geometry>(features: Feature<G>[]): FeatureCollection<G> {
  return { type: "FeatureCollection", features };
}

/** Crea (una vez por estilo) todas las fuentes y capas vectoriales vacías. */
export function ensureVectorLayers(map: maplibregl.Map): void {
  if (map.getSource(SRC.cand)) return;

  for (const id of Object.values(SRC)) {
    map.addSource(id, {
      type: "geojson",
      data: EMPTY_FC,
      ...(id === SRC.cand ? { promoteId: "id" } : {}),
    });
  }

  map.addLayer({
    id: VEC.zonasFill,
    type: "fill",
    source: SRC.zonas,
    layout: { visibility: "none" },
    paint: { "fill-color": ["get", "_fill"], "fill-opacity": 0.25 },
  });
  map.addLayer({
    id: VEC.zonasLine,
    type: "line",
    source: SRC.zonas,
    layout: { visibility: "none" },
    paint: { "line-color": "#E7ECF0", "line-opacity": 0.63, "line-width": 1.5 },
  });

  map.addLayer({
    id: VEC.candFill,
    type: "fill",
    source: SRC.cand,
    paint: {
      "fill-color": [
        "case",
        ["boolean", ["feature-state", "hover"], false],
        HIGHLIGHT,
        ["get", "_fill"],
      ],
      "fill-opacity": ["*", ["get", "_dim"], 0.72],
    },
  });
  map.addLayer({
    id: VEC.candExtrusion,
    type: "fill-extrusion",
    source: SRC.cand,
    layout: { visibility: "none" },
    paint: {
      "fill-extrusion-color": [
        "case",
        ["boolean", ["feature-state", "hover"], false],
        HIGHLIGHT,
        ["get", "_fill"],
      ],
      "fill-extrusion-height": ["get", "_elev"],
      "fill-extrusion-base": 0,
      "fill-extrusion-opacity": 0.85,
    },
  });
  map.addLayer({
    id: VEC.candLine,
    type: "line",
    source: SRC.cand,
    paint: {
      "line-color": ["get", "_fill"],
      "line-opacity": ["*", ["get", "_dim"], 0.92],
      "line-width": ["interpolate", ["linear"], ["zoom"], 10, 0.8, 15, 1.8],
    },
  });
  map.addLayer({
    id: VEC.candSelLine,
    type: "line",
    source: SRC.cand,
    filter: ["==", ["get", "id"], "__ninguno__"],
    paint: { "line-color": HIGHLIGHT, "line-width": 3 },
  });

  map.addLayer({
    id: VEC.areaFill,
    type: "fill",
    source: SRC.area,
    paint: { "fill-color": HIGHLIGHT, "fill-opacity": 0.15 },
  });
  map.addLayer({
    id: VEC.areaLine,
    type: "line",
    source: SRC.area,
    paint: { "line-color": HIGHLIGHT, "line-width": 2.5 },
  });

  map.addLayer({
    id: VEC.perfilLine,
    type: "line",
    source: SRC.perfil,
    layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": "#D9A33E", "line-opacity": 0.94, "line-width": 3 },
  });

  map.addLayer({
    id: VEC.sngr,
    type: "circle",
    source: SRC.sngr,
    paint: {
      "circle-color": DATA_PALETTES.sngrEvent.fill,
      "circle-opacity": 0.96,
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, 5, 15, 12],
      "circle-stroke-color": DATA_PALETTES.sngrEvent.stroke,
      "circle-stroke-width": 2,
    },
  });
  map.addLayer({
    id: VEC.validacion,
    type: "circle",
    source: SRC.validacion,
    layout: { visibility: "none" },
    paint: {
      "circle-color": ["get", "_fill"],
      "circle-opacity": 0.92,
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, 4.5, 15, 9],
      "circle-stroke-color": "#0E1216",
      "circle-stroke-opacity": 0.94,
      "circle-stroke-width": 1.5,
    },
  });
  map.addLayer({
    id: VEC.markers,
    type: "circle",
    source: SRC.markers,
    paint: {
      "circle-color": HIGHLIGHT,
      "circle-radius": 7,
      "circle-stroke-color": "#FFFFFF",
      "circle-stroke-width": 2.5,
    },
  });
}

export function setSourceData(
  map: maplibregl.Map,
  sourceId: string,
  data: FeatureCollection
): void {
  const src = map.getSource(sourceId) as maplibregl.GeoJSONSource | undefined;
  src?.setData(data);
}

export function setVisible(map: maplibregl.Map, layerId: string, visible: boolean): void {
  if (!map.getLayer(layerId)) return;
  const next = visible ? "visible" : "none";
  if (map.getLayoutProperty(layerId, "visibility") !== next) {
    map.setLayoutProperty(layerId, "visibility", next);
  }
}
