/**
 * Barra de escala sin lecturas de GPU.
 *
 * La ScaleControl de MapLibre convierte dos píxeles a coordenadas con `unproject`; con terreno 3D eso
 * lee el búfer de coordenadas de la GPU (readPixels), una operación síncrona que bloquea el hilo
 * principal hasta que la GPU termina todo el trabajo pendiente. Aquí la escala se calcula a partir
 * del zoom y la latitud del centro (proyección Web Mercator), igual que en 2D, y se actualiza como
 * mucho una vez por cuadro.
 */

import type maplibregl from "maplibre-gl";

const EARTH_CIRCUMFERENCE_M = 40075016.686;
const MAX_WIDTH_PX = 100;

function roundDistance(meters: number): number {
  const pow10 = 10 ** (`${Math.floor(meters)}`.length - 1);
  const d = meters / pow10;
  const nice = d >= 10 ? 10 : d >= 5 ? 5 : d >= 3 ? 3 : d >= 2 ? 2 : d >= 1 ? 1 : 0.5;
  return pow10 * nice;
}

export class LightScaleControl implements maplibregl.IControl {
  private map: maplibregl.Map | null = null;
  private container: HTMLDivElement | null = null;
  private frame = 0;

  onAdd(map: maplibregl.Map): HTMLElement {
    this.map = map;
    const el = document.createElement("div");
    el.className = "maplibregl-ctrl maplibregl-ctrl-scale";
    this.container = el;
    map.on("move", this.schedule);
    this.update();
    return el;
  }

  onRemove(): void {
    this.map?.off("move", this.schedule);
    if (this.frame) cancelAnimationFrame(this.frame);
    this.container?.remove();
    this.map = null;
    this.container = null;
  }

  private schedule = () => {
    if (!this.frame) this.frame = requestAnimationFrame(this.update);
  };

  private update = () => {
    this.frame = 0;
    const map = this.map;
    const el = this.container;
    if (!map || !el) return;
    const lat = map.getCenter().lat;
    // MapLibre usa teselas de 512 px por nivel de zoom
    const metersPerPx =
      (EARTH_CIRCUMFERENCE_M * Math.cos((lat * Math.PI) / 180)) / (512 * 2 ** map.getZoom());
    const maxMeters = metersPerPx * MAX_WIDTH_PX;
    const meters = roundDistance(maxMeters);
    const widthPx = Math.round((MAX_WIDTH_PX * meters) / maxMeters);
    el.style.width = `${widthPx}px`;
    el.textContent = meters >= 1000 ? `${meters / 1000} km` : `${meters} m`;
  };
}
