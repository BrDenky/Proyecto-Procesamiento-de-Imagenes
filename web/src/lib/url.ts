/**
 * Sincronización de vista del mapa en la URL (sección 7.4):
 * /explorar?par=2020-2021&capas=b2,zonas,sngr&cam=0.3517,-78.7002,13.2,60,-20&sel=pol:20192020-B2-0001
 */

export interface CameraState {
  lat: number;
  lon: number;
  zoom: number;
  pitch: number;
  bearing: number;
}

export interface UrlMapState {
  par?: string;
  capas?: string[];
  cam?: CameraState;
  sel?: string;
  evento?: string;
}

export function encodeCamera(cam: CameraState): string {
  return [
    cam.lat.toFixed(4),
    cam.lon.toFixed(4),
    cam.zoom.toFixed(1),
    Math.round(cam.pitch),
    Math.round(cam.bearing),
  ].join(",");
}

export function decodeCamera(raw: string | null): CameraState | undefined {
  if (!raw) return undefined;
  const parts = raw.split(",").map(Number);
  if (parts.length < 3 || parts.some((n) => !Number.isFinite(n))) return undefined;
  const [lat, lon, zoom, pitch = 0, bearing = 0] = parts;
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return undefined;
  return {
    lat,
    lon,
    zoom: Math.max(8, Math.min(18, zoom)),
    pitch: Math.max(0, Math.min(75, pitch)),
    bearing,
  };
}

export function parseMapSearchParams(search: string): UrlMapState {
  const params = new URLSearchParams(search);
  const out: UrlMapState = {};
  const par = params.get("par");
  if (par && /^\d{4}-\d{4}$/.test(par)) out.par = par;

  const capas = params.get("capas");
  if (capas) {
    out.capas = capas
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }
  const cam = decodeCamera(params.get("cam"));
  if (cam) out.cam = cam;

  const sel = params.get("sel");
  if (sel) out.sel = sel;

  const evento = params.get("evento");
  if (evento) out.evento = evento;

  return out;
}

export function buildMapUrl(state: UrlMapState): string {
  const params = new URLSearchParams();
  if (state.par) params.set("par", state.par);
  if (state.capas && state.capas.length > 0) params.set("capas", state.capas.join(","));
  if (state.cam) params.set("cam", encodeCamera(state.cam));
  if (state.sel) params.set("sel", state.sel);
  if (state.evento) params.set("evento", state.evento);
  const qs = params.toString();
  return qs ? `/explorar?${qs}` : "/explorar";
}
