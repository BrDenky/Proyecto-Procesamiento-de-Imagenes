/** Configuración de mapa base, terreno 3D (AWS / Copernicus GLO-30), cielo y detección de GPU (sección 9). */

import type { Map, StyleSpecification } from "maplibre-gl";

export const AWS_TERRARIUM_TILES = [
  "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png",
];

export const COPERNICUS_TERRARIUM_TILES = ["/api/terreno/{z}/{x}/{y}.png"];

export const COTACACHI_BOUNDS: [[number, number], [number, number]] = [
  [-79.35, 0.02],
  [-78.05, 0.72],
];

export type Basemap = "dark" | "satellite";

const SATELLITE_TILES = [
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
];

// CARTO (basemaps.cartocdn.com) exige ahora clave de API y devuelve teselas «API KEY REQUIRED»;
// los lienzos gris de Esri son libres con atribución y tienen el mismo carácter neutro.
function canvasTiles(theme: "dark" | "light"): string[] {
  return [
    theme === "light"
      ? "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}"
      : "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
  ];
}

function hillshadeOpacity(basemap: Basemap, theme: "dark" | "light"): number {
  // En satélite el relieve ya se aprecia en la imagen; se deja un sombreado suave
  return basemap === "satellite" ? 0.18 : theme === "light" ? 0.35 : 0.55;
}

export function buildBaseStyle(
  basemap: Basemap,
  theme: "dark" | "light",
  terrainSource: "aws" | "copernicus",
  demoMode: boolean
): StyleSpecification {
  const demTiles =
    demoMode || terrainSource === "copernicus" ? COPERNICUS_TERRARIUM_TILES : AWS_TERRARIUM_TILES;

  const sources: StyleSpecification["sources"] = {
    // Malla 3D: declarar 512 px con teselas de 256 px hace que MapLibre pida un nivel de zoom menos
    // (≈ 4 veces menos teselas y mallas de terreno). La malla sigue a ~20 m, suficiente para el relieve;
    // el detalle fino lo aporta el sombreado ráster.
    "terrain-dem": {
      type: "raster-dem",
      tiles: demTiles,
      encoding: "terrarium",
      tileSize: 512,
      maxzoom: 14,
    },
    // Sombreado precalculado (Esri World Hillshade) en lugar de una capa `hillshade` sobre el DEM:
    // MapLibre crea un framebuffer por cada tesela DEM sombreada y, en GPU integradas, cada creación
    // sincroniza la GPU y congela el cuadro (picos de 300–600 ms al rotar en 3D). Como ráster no tiene
    // ese coste y se ahorra la mitad de las descargas DEM.
    "hillshade-raster": {
      type: "raster",
      tiles: [
        theme === "light"
          ? "https://server.arcgisonline.com/ArcGIS/rest/services/Elevation/World_Hillshade/MapServer/tile/{z}/{y}/{x}"
          : "https://server.arcgisonline.com/ArcGIS/rest/services/Elevation/World_Hillshade_Dark/MapServer/tile/{z}/{y}/{x}",
      ],
      tileSize: 256,
      maxzoom: 15,
      attribution: "Esri World Hillshade",
    },
    // Los dos mapas base viven en el mismo estilo: cambiar entre ellos solo alterna la visibilidad
    // (ver applyBasemap), sin recrear el mapa ni volver a descargar terreno, capas GEE o candidatos.
    // Las teselas ya vistas quedan en la caché de MapLibre, así que volver a una vista es inmediato.
    "basemap-canvas": {
      type: "raster",
      tiles: canvasTiles(theme),
      tileSize: 256,
      maxzoom: 16,
      attribution: "Esri, HERE, Garmin, © OpenStreetMap contributors",
    },
    "basemap-satellite": {
      type: "raster",
      tiles: SATELLITE_TILES,
      tileSize: 256,
      maxzoom: 18,
      attribution: "Esri World Imagery",
    },
  };

  const layers: StyleSpecification["layers"] = [
    {
      id: "bg",
      type: "background",
      paint: {
        "background-color": theme === "light" ? "#EAEDE8" : "#0E1216",
      },
    },
    {
      id: "basemap-canvas-layer",
      type: "raster",
      source: "basemap-canvas",
      layout: { visibility: basemap === "dark" ? "visible" : "none" },
      paint: { "raster-fade-duration": 250, "raster-opacity": 0.85 },
    },
    {
      id: "basemap-satellite-layer",
      type: "raster",
      source: "basemap-satellite",
      layout: { visibility: basemap === "satellite" ? "visible" : "none" },
      paint: { "raster-fade-duration": 250, "raster-opacity": 0.92 },
    },
    {
      id: "terrain-hillshade",
      type: "raster",
      source: "hillshade-raster",
      paint: {
        "raster-opacity": hillshadeOpacity(basemap, theme),
        "raster-fade-duration": 250,
      },
    },
  ];

  return {
    version: 8,
    sources,
    layers,
  };
}

/** Cambia el mapa base en el estilo ya cargado (instantáneo, sin recrear el mapa). */
export function applyBasemap(map: Map, basemap: Basemap, theme: "dark" | "light"): void {
  const show = (id: string, on: boolean) => {
    if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
  };
  show("basemap-canvas-layer", basemap === "dark");
  show("basemap-satellite-layer", basemap === "satellite");
  if (map.getLayer("terrain-hillshade")) {
    map.setPaintProperty("terrain-hillshade", "raster-opacity", hillshadeOpacity(basemap, theme));
  }
}

/** Detecta equipos sin GPU dedicada combinando núcleos lógicos + medición de fps en los primeros 2 s. */
export function detectLowPowerHardware(onMeasuredLowPower: () => void): () => void {
  if (
    typeof navigator !== "undefined" &&
    navigator.hardwareConcurrency &&
    navigator.hardwareConcurrency <= 2
  ) {
    onMeasuredLowPower();
    return () => {};
  }
  let frames = 0;
  let rafId = 0;
  const start = performance.now();
  const tick = (now: number) => {
    frames += 1;
    if (now - start >= 2000) {
      const fps = (frames * 1000) / (now - start);
      if (fps < 28) onMeasuredLowPower();
      return;
    }
    rafId = requestAnimationFrame(tick);
  };
  rafId = requestAnimationFrame(tick);
  return () => cancelAnimationFrame(rafId);
}
