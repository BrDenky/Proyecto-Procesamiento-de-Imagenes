import { describe, expect, it } from "vitest";
import {
  formatUtm17N,
  formatWgs84,
  googleEarthUrl,
  googleMapsUrl,
  parseCoordinateInput,
  utm17NToWgs84,
  wgs84ToUtm17N,
} from "@/lib/coords";
import {
  DEFAULT_FILTERS,
  filterCandidates,
  summarizeCandidates,
  type CandidateFeature,
} from "@/lib/filters";
import {
  formatAreaHa,
  formatAreaKm2,
  formatAreaM2,
  formatConfidence,
  formatDegrees,
  formatDistanceM,
  formatMeters,
  formatNumber,
  formatPairLabel,
  formatPercent,
} from "@/lib/format";
import { buildMapUrl, decodeCamera, encodeCamera, parseMapSearchParams } from "@/lib/url";
import { useFilterStore } from "@/stores/filterStore";
import { useMapStore } from "@/stores/mapStore";
import { useSelectionStore } from "@/stores/selectionStore";
import type { Polygon } from "geojson";

describe("lib/format", () => {
  it("formatea cifras, áreas, distancias y grados con unidades", () => {
    expect(formatNumber(12.34, 1)).toContain("12");
    expect(formatNumber(null)).toBe("—");
    expect(formatPercent(0.684)).toContain("%");
    expect(formatAreaM2(800)).toContain("m²");
    expect(formatAreaM2(25_000)).toContain("ha");
    expect(formatAreaM2(2_500_000)).toContain("km²");
    expect(formatAreaHa(1.5)).toContain("ha");
    expect(formatAreaKm2(1.42)).toContain("km²");
    expect(formatDistanceM(450)).toContain("m");
    expect(formatDistanceM(2500)).toContain("km");
    expect(formatDegrees(32.5)).toContain("°");
    expect(formatMeters(2450)).toContain("m");
    expect(formatPairLabel("2019-2020")).toBe("2019→2020");
    expect(formatConfidence(3)).toBe("Alta (3)");
    expect(formatConfidence(0)).toBe("Solo variante A");
  });
});

describe("lib/coords (WGS84 ↔ UTM 17N)", () => {
  it("convierte Cotacachi ida y vuelta con error < 2 m", () => {
    const lat = 0.3517;
    const lon = -78.7002;
    const utm = wgs84ToUtm17N(lat, lon);
    expect(utm.zone).toBe("17N");
    expect(utm.easting).toBeGreaterThan(740_000);
    expect(utm.easting).toBeLessThan(770_000);
    expect(utm.northing).toBeGreaterThan(35_000);
    expect(utm.northing).toBeLessThan(45_000);

    const back = utm17NToWgs84(utm.easting, utm.northing);
    expect(Math.abs(back.lat - lat)).toBeLessThan(0.0001);
    expect(Math.abs(back.lon - lon)).toBeLessThan(0.0001);

    expect(formatWgs84(lat, lon)).toBe("0.35170, -78.70020");
    expect(formatUtm17N(lat, lon)).toContain("17N");
    expect(googleEarthUrl(lat, lon)).toContain("earth.google.com");
    expect(googleMapsUrl(lat, lon)).toContain("google.com/maps");
  });

  it("interpreta entradas WGS84 y UTM 17N en la paleta de comandos", () => {
    const wgs = parseCoordinateInput("0.3517, -78.7002");
    expect(wgs?.format).toBe("wgs84");
    expect(wgs?.lat).toBeCloseTo(0.3517, 4);

    const swapped = parseCoordinateInput("-78.7002, 0.3517");
    expect(swapped?.lat).toBeCloseTo(0.3517, 4);

    const utm = parseCoordinateInput("UTM 755940, 38890");
    expect(utm?.format).toBe("utm17n");
    expect(utm?.lat).toBeGreaterThan(0.3);
    expect(utm?.lon).toBeLessThan(-78.5);

    expect(parseCoordinateInput("texto invalido")).toBeNull();
  });
});

describe("lib/url", () => {
  it("serializa y restaura vista exacta (cámara, par, capas y selección)", () => {
    const cam = { lat: 0.3517, lon: -78.7002, zoom: 13.2, pitch: 60, bearing: -20 };
    expect(decodeCamera(encodeCamera(cam))).toEqual(cam);
    expect(decodeCamera("malo")).toBeUndefined();

    const url = buildMapUrl({
      par: "2020-2021",
      capas: ["b2", "zonas", "sngr"],
      cam,
      sel: "pol:20202021-B2-0001",
    });
    const parsed = parseMapSearchParams(url.split("?")[1]);
    expect(parsed.par).toBe("2020-2021");
    expect(parsed.capas).toEqual(["b2", "zonas", "sngr"]);
    expect(parsed.cam).toEqual(cam);
    expect(parsed.sel).toBe("pol:20202021-B2-0001");
  });
});

describe("lib/filters y presupuesto de rendimiento (2000 polígonos ≤ 100 ms)", () => {
  const makeFeature = (i: number): CandidateFeature => {
    const lat = 0.22 + (i % 50) * 0.006;
    const lon = -78.9 + Math.floor(i / 50) * 0.015;
    return {
      type: "Feature",
      geometry: {
        type: "Polygon",
        coordinates: [
          [
            [lon, lat],
            [lon + 0.001, lat],
            [lon + 0.001, lat + 0.001],
            [lon, lat + 0.001],
            [lon, lat],
          ],
        ],
      },
      properties: {
        id: `cand-${i}`,
        lat,
        lon,
        area_m2: 600 + (i % 20) * 1000,
        score_max: (i % 3) + 1,
        slope: 15 + (i % 30),
        zona: (i % 4) + 1,
        landcover: i % 2 === 0 ? 10 : 30,
      },
    };
  };

  const twoThousand = Array.from({ length: 2000 }, (_, i) => makeFeature(i));
  const area: Polygon = {
    type: "Polygon",
    coordinates: [
      [
        [-78.75, 0.25],
        [-78.45, 0.25],
        [-78.45, 0.42],
        [-78.75, 0.42],
        [-78.75, 0.25],
      ],
    ],
  };

  it("filtra 2000 polígonos en menos de 100 ms y resume correctamente", () => {
    const t0 = performance.now();
    const { visible, insideIds } = filterCandidates(
      twoThousand,
      {
        ...DEFAULT_FILTERS,
        minAreaM2: 3000,
        minSlopeDeg: 20,
        confidences: [2, 3],
        zones: [1, 2],
        onlyInSelectedArea: true,
      },
      area
    );
    const elapsed = performance.now() - t0;
    expect(elapsed).toBeLessThan(100);
    expect(visible.length).toBeGreaterThan(0);
    expect(visible.every((f) => insideIds.has(f.properties.id))).toBe(true);

    const summary = summarizeCandidates(visible);
    expect(summary.count).toBe(visible.length);
    expect(summary.totalHa).toBeGreaterThan(0);
  });
});

describe("Zustand stores (mapStore, filterStore, selectionStore)", () => {
  it("actualiza estado sin errores", () => {
    const ms = useMapStore.getState();
    ms.setPair("2021-2022");
    ms.setIs3D(false);
    ms.setLayerVisible("zonas", true);
    ms.setLayerOpacity("zonas", 0.6);
    ms.setResearcherMode(true);
    expect(useMapStore.getState().pair).toBe("2021-2022");
    expect(useMapStore.getState().is3D).toBe(false);
    expect(useMapStore.getState().activeLayers.zonas).toBe(true);

    const fs = useFilterStore.getState();
    fs.setMinAreaM2(2000);
    fs.toggleZone(2);
    fs.toggleLandcover(10);
    expect(useFilterStore.getState().minAreaM2).toBe(2000);
    fs.resetFilters();
    expect(useFilterStore.getState().minAreaM2).toBe(0);

    const ss = useSelectionStore.getState();
    ss.selectPoint(0.35, -78.7);
    expect(useSelectionStore.getState().mode).toBe("point");
    ss.clearSelection();
    expect(useSelectionStore.getState().mode).toBe("none");
  });
});
