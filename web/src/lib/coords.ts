/**
 * Conversión WGS84 (EPSG:4326) ↔ UTM 17N (EPSG:32617, Ecuador / Cotacachi)
 * y análisis de coordenadas escritas en la paleta de comandos (Ctrl+K).
 */

const WGS84_A = 6378137.0;
const WGS84_F = 1 / 298.257223563;
const WGS84_E2 = WGS84_F * (2 - WGS84_F);
const WGS84_EP2 = WGS84_E2 / (1 - WGS84_E2);
const UTM_K0 = 0.9996;
const ZONE_17_LON0 = ((-81) * Math.PI) / 180; // Meridiano central UTM 17N (-81°)

export interface Utm17N {
  easting: number;
  northing: number;
  zone: "17N";
}

export function wgs84ToUtm17N(lat: number, lon: number): Utm17N {
  const phi = (lat * Math.PI) / 180;
  const lam = (lon * Math.PI) / 180;
  const sinP = Math.sin(phi);
  const cosP = Math.cos(phi);
  const tanP = Math.tan(phi);

  const N = WGS84_A / Math.sqrt(1 - WGS84_E2 * sinP * sinP);
  const T = tanP * tanP;
  const C = WGS84_EP2 * cosP * cosP;
  const A = cosP * (lam - ZONE_17_LON0);

  const M =
    WGS84_A *
    ((1 - WGS84_E2 / 4 - (3 * WGS84_E2 ** 2) / 64 - (5 * WGS84_E2 ** 3) / 256) * phi -
      ((3 * WGS84_E2) / 8 + (3 * WGS84_E2 ** 2) / 32 + (45 * WGS84_E2 ** 3) / 1024) *
        Math.sin(2 * phi) +
      ((15 * WGS84_E2 ** 2) / 256 + (45 * WGS84_E2 ** 3) / 1024) * Math.sin(4 * phi) -
      ((35 * WGS84_E2 ** 3) / 3072) * Math.sin(6 * phi));

  const easting =
    500000 +
    UTM_K0 *
      N *
      (A +
        ((1 - T + C) * A ** 3) / 6 +
        ((5 - 18 * T + T * T + 72 * C - 58 * WGS84_EP2) * A ** 5) / 120);

  const northing =
    UTM_K0 *
    (M +
      N *
        tanP *
        (A ** 2 / 2 +
          ((5 - T + 9 * C + 4 * C * C) * A ** 4) / 24 +
          ((61 - 58 * T + T * T + 600 * C - 330 * WGS84_EP2) * A ** 6) / 720));

  return {
    easting: Math.round(easting),
    northing: Math.round(northing),
    zone: "17N",
  };
}

export function utm17NToWgs84(easting: number, northing: number): { lat: number; lon: number } {
  const x = easting - 500000.0;
  const y = northing;
  const M = y / UTM_K0;
  const mu =
    M /
    (WGS84_A * (1 - WGS84_E2 / 4 - (3 * WGS84_E2 ** 2) / 64 - (5 * WGS84_E2 ** 3) / 256));
  const e1 = (1 - Math.sqrt(1 - WGS84_E2)) / (1 + Math.sqrt(1 - WGS84_E2));

  const phi1 =
    mu +
    ((3 * e1) / 2 - (27 * e1 ** 3) / 32) * Math.sin(2 * mu) +
    ((21 * e1 ** 2) / 16 - (55 * e1 ** 4) / 32) * Math.sin(4 * mu) +
    ((151 * e1 ** 3) / 96) * Math.sin(6 * mu) +
    ((1097 * e1 ** 4) / 512) * Math.sin(8 * mu);

  const sinP = Math.sin(phi1);
  const cosP = Math.cos(phi1);
  const tanP = Math.tan(phi1);

  const N1 = WGS84_A / Math.sqrt(1 - WGS84_E2 * sinP * sinP);
  const T1 = tanP * tanP;
  const C1 = WGS84_EP2 * cosP * cosP;
  const R1 = (WGS84_A * (1 - WGS84_E2)) / Math.pow(1 - WGS84_E2 * sinP * sinP, 1.5);
  const D = x / (N1 * UTM_K0);

  const latRad =
    phi1 -
    ((N1 * tanP) / R1) *
      (D ** 2 / 2 -
        ((5 + 3 * T1 + 10 * C1 - 4 * C1 * C1 - 9 * WGS84_EP2) * D ** 4) / 24 +
        ((61 + 90 * T1 + 298 * C1 + 45 * T1 * T1 - 252 * WGS84_EP2 - 3 * C1 * C1) * D ** 6) /
          720);

  const lonRad =
    ZONE_17_LON0 +
    (D -
      ((1 + 2 * T1 + C1) * D ** 3) / 6 +
      ((5 - 2 * C1 + 28 * T1 - 3 * C1 * C1 + 8 * WGS84_EP2 + 24 * T1 * T1) * D ** 5) / 120) /
      cosP;

  return {
    lat: Number(((latRad * 180) / Math.PI).toFixed(6)),
    lon: Number(((lonRad * 180) / Math.PI).toFixed(6)),
  };
}

/**
 * Interpreta una cadena de coordenadas escrita por el usuario:
 * - WGS84: "0.3517, -78.7002" o "0.3517 -78.7002"
 * - UTM 17N: "755940, 38890" o "UTM 755940 38890"
 */
export function parseCoordinateInput(raw: string): { lat: number; lon: number; format: "wgs84" | "utm17n" } | null {
  const cleaned = raw.trim().replace(/^utm\s*(17n)?\s*/i, "");
  const match = cleaned.match(/^(-?\d+(?:\.\d+)?)\s*[,;\s]+\s*(-?\d+(?:\.\d+)?)$/);
  if (!match) return null;
  const a = Number(match[1]);
  const b = Number(match[2]);
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;

  // UTM 17N típico en Cotacachi: easting ~680000–830000, northing ~15000–70000
  if (a > 100_000 && a < 999_999 && b >= 0 && b < 10_000_000) {
    const pt = utm17NToWgs84(a, b);
    return { ...pt, format: "utm17n" };
  }
  // WGS84: lat en [-90, 90], lon en [-180, 180]
  if (Math.abs(a) <= 90 && Math.abs(b) <= 180) {
    // Si escribió lon, lat en Ecuador (-78.x, 0.x)
    if (a < -60 && Math.abs(b) < 5) {
      return { lat: b, lon: a, format: "wgs84" };
    }
    return { lat: a, lon: b, format: "wgs84" };
  }
  return null;
}

export function formatWgs84(lat: number, lon: number): string {
  return `${lat.toFixed(5)}, ${lon.toFixed(5)}`;
}

export function formatUtm17N(lat: number, lon: number): string {
  const u = wgs84ToUtm17N(lat, lon);
  return `${u.easting} E · ${u.northing} N (17N)`;
}

export function googleEarthUrl(lat: number, lon: number): string {
  return `https://earth.google.com/web/search/${lat.toFixed(6)},${lon.toFixed(6)}/@${lat.toFixed(6)},${lon.toFixed(6)},0a,800d,35y,0h,0t,0r`;
}

export function googleMapsUrl(lat: number, lon: number): string {
  return `https://www.google.com/maps/search/?api=1&query=${lat.toFixed(6)},${lon.toFixed(6)}`;
}
