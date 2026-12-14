/** Formateo de cifras y unidades con Intl.NumberFormat('es-EC') (sección 10.5). */

const cache = new Map<string, Intl.NumberFormat>();

function getFormatter(digits: number): Intl.NumberFormat {
  const key = `es-EC:${digits}`;
  let fmt = cache.get(key);
  if (!fmt) {
    fmt = new Intl.NumberFormat("es-EC", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
    cache.set(key, fmt);
  }
  return fmt;
}

export function formatNumber(value: number | null | undefined, digits = 1): string {
  if (value == null || Number.isNaN(value)) return "—";
  return getFormatter(digits).format(value);
}

export function formatInt(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  return getFormatter(0).format(Math.round(value));
}

export function formatPercent(fraction: number | null | undefined, digits = 1): string {
  if (fraction == null || Number.isNaN(fraction)) return "—";
  return `${formatNumber(fraction * 100, digits)} %`;
}

export function formatPercentRaw(pct: number | null | undefined, digits = 1): string {
  if (pct == null || Number.isNaN(pct)) return "—";
  return `${formatNumber(pct, digits)} %`;
}

export function formatAreaM2(areaM2: number | null | undefined): string {
  if (areaM2 == null || Number.isNaN(areaM2)) return "—";
  if (areaM2 >= 1_000_000) return `${formatNumber(areaM2 / 1e6, 2)} km²`;
  if (areaM2 >= 10_000) return `${formatNumber(areaM2 / 1e4, 2)} ha`;
  return `${formatInt(areaM2)} m²`;
}

export function formatAreaHa(ha: number | null | undefined, digits = 2): string {
  if (ha == null || Number.isNaN(ha)) return "—";
  return `${formatNumber(ha, digits)} ha`;
}

export function formatAreaKm2(km2: number | null | undefined, digits = 2): string {
  if (km2 == null || Number.isNaN(km2)) return "—";
  return `${formatNumber(km2, digits)} km²`;
}

export function formatDistanceM(meters: number | null | undefined): string {
  if (meters == null || Number.isNaN(meters)) return "—";
  if (meters >= 1000) return `${formatNumber(meters / 1000, 2)} km`;
  return `${formatInt(meters)} m`;
}

export function formatDegrees(deg: number | null | undefined, digits = 1): string {
  if (deg == null || Number.isNaN(deg)) return "—";
  return `${formatNumber(deg, digits)}°`;
}

export function formatMeters(m: number | null | undefined, digits = 0): string {
  if (m == null || Number.isNaN(m)) return "—";
  return `${formatNumber(m, digits)} m`;
}

export function formatPairLabel(pairId: string): string {
  return pairId.replace("-", "→");
}

export function formatConfidence(score: number | null | undefined): string {
  if (score === 3) return "Alta (3)";
  if (score === 2) return "Media (2)";
  if (score === 1) return "Baja (1)";
  return "Solo variante A";
}
