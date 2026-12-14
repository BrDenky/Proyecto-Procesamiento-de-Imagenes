import turfArea from "@turf/area";
import turfLength from "@turf/length";
import type { Feature, LineString, MultiPolygon, Point, Polygon } from "geojson";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useImperativeHandle, useRef, useState, forwardRef } from "react";
import {
  TerraDraw,
  TerraDrawCircleMode,
  TerraDrawFreehandMode,
  TerraDrawLineStringMode,
  TerraDrawPolygonMode,
  TerraDrawRectangleMode,
  TerraDrawSelectMode,
} from "terra-draw";
import { TerraDrawMapLibreGLAdapter } from "terra-draw-maplibre-gl-adapter";
import type { AoiData, CapaItem, BlindPoint } from "@/api/queries";
import {
  DATA_PALETTES,
  confidenceColor,
  probabilityColor,
  zoneColor,
} from "@/design/data-palettes";
import { MOTION_DURATIONS, prefersReducedMotion } from "@/design/motion";
import type { CandidateFeature } from "@/lib/filters";
import { useFilterStore } from "@/stores/filterStore";
import { useMapStore, type MapTool } from "@/stores/mapStore";
import { useSelectionStore, type SelectedEventItem } from "@/stores/selectionStore";
import { COTACACHI_BOUNDS, applyBasemap, buildBaseStyle, detectLowPowerHardware } from "./terrain";
import { LightScaleControl } from "./scaleControl";
import {
  EMPTY_FC,
  FIRST_VECTOR_LAYER,
  INTERACTIVE_LAYERS,
  SRC,
  VEC,
  ensureVectorLayers,
  fc,
  setSourceData,
  setVisible,
} from "./vectorLayers";

/**
 * Con terreno 3D, MapLibre congela la elevación del centro al iniciar flyTo/easeTo y solo la libera al
 * terminar si se pasa `freezeElevation: true`. Sin esta opción la cámara conserva la elevación calculada
 * durante el vuelo (0 m si las teselas DEM del destino aún no habían cargado) y queda bajo el relieve:
 * el mapa se ve negro tras seleccionar un candidato o volar a un evento.
 */
const TERRAIN_SAFE = { freezeElevation: true } as const;

export interface MapViewHandle {
  resetExtent: () => void;
  resetNorth: () => void;
}

export interface MapViewProps {
  aoi?: AoiData;
  capas: CapaItem[];
  candidates: CandidateFeature[];
  insideAreaIds: Set<string>;
  zonesGeoJson?: { type: "FeatureCollection"; features: Feature<Polygon | MultiPolygon>[] };
  sngrFeatures: Feature<Point>[];
  validationPoints: BlindPoint[];
  demoMode: boolean;
}

function mapToolToTerraMode(tool: MapTool): string {
  switch (tool) {
    case "polygon":
      return "polygon";
    case "rectangle":
      return "rectangle";
    case "circle":
      return "circle";
    case "lasso":
      return "freehand";
    case "profile":
    case "measure":
      return "linestring";
    default:
      return "static";
  }
}

export const MapView = forwardRef<MapViewHandle, MapViewProps>(function MapView(
  { aoi, capas, candidates, insideAreaIds, zonesGeoJson, sngrFeatures, validationPoints, demoMode },
  ref
) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  // Datos actuales para resolver clics (las propiedades de queryRenderedFeatures vienen aplanadas)
  const candidatesRef = useRef<Map<string, CandidateFeature>>(new Map());
  const sngrRef = useRef<Feature<Point>[]>([]);
  const validationRef = useRef<BlindPoint[]>([]);
  const drawRef = useRef<TerraDraw | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [webglError, setWebglError] = useState<string | null>(null);

  const resolvedTheme = useMapStore((s) => s.resolvedTheme);
  const basemap = useMapStore((s) => s.basemap);
  const terrainSource = useMapStore((s) => s.terrainSource);
  const is3D = useMapStore((s) => s.is3D);
  const exaggeration = useMapStore((s) => s.exaggeration);
  const extrude3D = useMapStore((s) => s.extrude3D);
  const lowPowerMode = useMapStore((s) => s.lowPowerMode);
  const setLowPowerMode = useMapStore((s) => s.setLowPowerMode);
  const activeLayers = useMapStore((s) => s.activeLayers);
  const layerOpacities = useMapStore((s) => s.layerOpacities);
  const tool = useMapStore((s) => s.tool);
  const setTool = useMapStore((s) => s.setTool);
  const camera = useMapStore((s) => s.camera);
  const setCamera = useMapStore((s) => s.setCamera);
  const flyRequest = useMapStore((s) => s.flyRequest);
  const introPlayed = useMapStore((s) => s.introPlayed);
  const markIntroPlayed = useMapStore((s) => s.markIntroPlayed);
  const pushToast = useMapStore((s) => s.pushToast);

  const colorMode = useFilterStore((s) => s.colorMode);

  const selectedPoint = useSelectionStore((s) => s.point);
  const selectedPolygon = useSelectionStore((s) => s.polygon);
  const selectedArea = useSelectionStore((s) => s.area);
  const profileLine = useSelectionStore((s) => s.profileLine);
  const profileHover = useSelectionStore((s) => s.profileHoverPoint);
  const eventOverlayLayers = useSelectionStore((s) => s.eventOverlayLayers);
  const selectPoint = useSelectionStore((s) => s.selectPoint);
  const selectPolygon = useSelectionStore((s) => s.selectPolygon);
  const selectArea = useSelectionStore((s) => s.selectArea);
  const selectEvent = useSelectionStore((s) => s.selectEvent);
  const setProfileLine = useSelectionStore((s) => s.setProfileLine);
  const setMeasureResult = useSelectionStore((s) => s.setMeasureResult);

  useImperativeHandle(ref, () => ({
    resetExtent: () => {
      const m = mapRef.current;
      if (!m) return;
      const reduced = prefersReducedMotion();
      m.flyTo({
        ...TERRAIN_SAFE,
        center: [-78.605, 0.345],
        zoom: 10.6,
        pitch: is3D ? 55 : 0,
        bearing: -18,
        duration: reduced ? 0 : MOTION_DURATIONS.cameraMs,
      });
    },
    resetNorth: () => {
      const m = mapRef.current;
      if (!m) return;
      m.easeTo({
        ...TERRAIN_SAFE,
        bearing: 0,
        duration: prefersReducedMotion() ? 0 : 450,
      });
    },
  }));

  // 1. Inicializar MapLibre + deck.gl + Terra Draw
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const lowPowerCleanup = detectLowPowerHardware(() => setLowPowerMode(true));

    let map: maplibregl.Map;
    try {
      const reduced = prefersReducedMotion();
      const startPitch = !introPlayed && !reduced ? 0 : is3D ? camera.pitch : 0;
      const startBearing = !introPlayed && !reduced ? 0 : camera.bearing;

      map = new maplibregl.Map({
        container: el,
        style: buildBaseStyle(basemap, resolvedTheme, terrainSource, demoMode),
        center: [camera.lon, camera.lat],
        zoom: camera.zoom,
        pitch: startPitch,
        bearing: startBearing,
        maxPitch: 75,
        minZoom: 9,
        maxZoom: 18,
        maxBounds: COTACACHI_BOUNDS,
        canvasContextAttributes: { antialias: !lowPowerMode },
        // En pantallas de alta densidad el terreno 3D cuesta ~4x más píxeles: limitar mantiene la fluidez
        pixelRatio: Math.min(window.devicePixelRatio || 1, lowPowerMode ? 1 : 2),
        attributionControl: false,
      });
    } catch (err) {
      setWebglError(err instanceof Error ? err.message : "WebGL no disponible en este navegador.");
      return lowPowerCleanup;
    }

    mapRef.current = map;
    // Escala ligera: la ScaleControl de MapLibre usa `unproject`, que con terreno 3D hace una lectura
    // síncrona de la GPU (readPixels) en cada movimiento y congela la animación cientos de ms.
    map.addControl(new LightScaleControl(), "bottom-left");
    map.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-right");

    map.on("load", () => {
      // Con cámara inclinada MapLibre carga muchas teselas hacia el horizonte; subirlas a la GPU es lo que
      // causa los tirones al rotar en 3D. Menos niveles de zoom en pantalla y un tope de teselas más bajo
      // (por defecto 4 y 3) solo reducen el detalle lejano y casi duplican los fps durante la carga.
      map.setSourceTileLodParams(3, 2);
      ensureVectorLayers(map);
      setMapReady(true);

      // Configurar Terra Draw sobre MapLibre 5
      try {
        const td = new TerraDraw({
          adapter: new TerraDrawMapLibreGLAdapter({ map }),
          modes: [
            new TerraDrawSelectMode(),
            new TerraDrawPolygonMode(),
            new TerraDrawRectangleMode(),
            new TerraDrawCircleMode(),
            new TerraDrawFreehandMode(),
            new TerraDrawLineStringMode(),
          ],
        });
        td.start();
        td.on("finish", (id) => {
          const snap = td.getSnapshot();
          const feat = snap.find((f) => f.id === id);
          const curTool = useMapStore.getState().tool;
          if (!feat) return;

          if (curTool === "profile" && feat.geometry.type === "LineString") {
            setProfileLine(feat.geometry as LineString);
            td.clear();
            setTool("select");
          } else if (curTool === "measure") {
            if (feat.geometry.type === "LineString") {
              const meters = turfLength(feat, { units: "kilometers" }) * 1000;
              setMeasureResult({
                type: "distance",
                value: meters,
                coords: feat.geometry.coordinates as number[][],
              });
              pushToast({
                title: "Medición de distancia",
                description:
                  meters >= 1000 ? `${(meters / 1000).toFixed(2)} km` : `${Math.round(meters)} m`,
                tone: "info",
              });
            } else if (feat.geometry.type === "Polygon") {
              const m2 = turfArea(feat);
              setMeasureResult({
                type: "area",
                value: m2,
                coords: feat.geometry.coordinates[0] as number[][],
              });
            }
            td.clear();
            setTool("select");
          } else if (feat.geometry.type === "Polygon") {
            const labelMap: Record<string, string> = {
              polygon: "Polígono dibujado",
              rectangle: "Rectángulo seleccionado",
              circle: "Buffer circular",
              lasso: "Selección a lazo",
            };
            selectArea(feat.geometry as Polygon, labelMap[curTool] ?? "Área dibujada");
            td.clear();
            setTool("select");
          }
        });
        drawRef.current = td;
      } catch {
        // Si Terra Draw no puede inicializar en headless, el mapa sigue operando
      }

      // Animación de apertura 2D -> 3D (60°, rumbo -20° en 1,6 s, una sola vez por sesión, sección 11.2)
      if (!introPlayed && !prefersReducedMotion()) {
        markIntroPlayed();
        map.easeTo({
          ...TERRAIN_SAFE,
          pitch: 60,
          bearing: -20,
          duration: MOTION_DURATIONS.introCameraMs,
        });
      } else {
        markIntroPlayed();
      }
    });

    map.on("moveend", () => {
      const c = map.getCenter();
      setCamera({
        lat: Number(c.lat.toFixed(5)),
        lon: Number(c.lng.toFixed(5)),
        zoom: Number(map.getZoom().toFixed(2)),
        pitch: Math.round(map.getPitch()),
        bearing: Math.round(map.getBearing()),
      });
    });

    const queryInteractive = (point: maplibregl.PointLike) => {
      const layers = INTERACTIVE_LAYERS.filter(
        (id) => map.getLayer(id) && map.getLayoutProperty(id, "visibility") !== "none"
      );
      if (!layers.length) return [];
      const [x, y] = Array.isArray(point) ? point : [point.x, point.y];
      // Caja de ±5 px para que los puntos y polígonos pequeños sean fáciles de tocar
      return map.queryRenderedFeatures(
        [
          [x - 5, y - 5],
          [x + 5, y + 5],
        ],
        { layers }
      );
    };

    // Clic en modo seleccionar: evento SNGR > punto de validación > polígono candidato > inspector de punto
    map.on("click", (e) => {
      if (useMapStore.getState().tool !== "select") return;
      const hits = queryInteractive(e.point);
      const byLayer = (id: string) => hits.find((h) => h.layer.id === id);

      const sngrHit = byLayer(VEC.sngr);
      if (sngrHit) {
        const feat = sngrRef.current[Number(sngrHit.properties?._idx)];
        if (feat) {
          const pr = (feat.properties ?? {}) as Record<string, unknown>;
          const ev: SelectedEventItem = {
            id: `sngr-${pr.id}`,
            origen: "sngr",
            nombre: `SNGR ${pr.id} · ${String(pr.tipo ?? "Movimiento en masa")} · ${String(pr.sector || pr.parroquia || "")}`,
            fecha: String(pr.fecha ?? ""),
            lat: Number(pr.lat),
            lon: Number(pr.lon),
            parroquia: String(pr.parroquia ?? ""),
            sector: String(pr.sector ?? ""),
            zona: pr.zona != null ? Number(pr.zona) : null,
            zona_nombre: pr.zona_nombre ? String(pr.zona_nombre) : null,
          };
          selectEvent(ev);
          return;
        }
      }

      const valHit = byLayer(VEC.validacion);
      if (valHit) {
        const pt = validationRef.current[Number(valHit.properties?._idx)];
        if (pt) {
          selectPoint(pt.lat, pt.lon);
          return;
        }
      }

      const candHit = byLayer(VEC.candExtrusion) ?? byLayer(VEC.candFill);
      const cand = candHit ? candidatesRef.current.get(String(candHit.properties?.id)) : undefined;
      if (cand) {
        selectPolygon(cand);
        map.flyTo({
          ...TERRAIN_SAFE,
          center: [cand.properties.lon, cand.properties.lat],
          zoom: Math.max(map.getZoom(), 14.5),
          duration: prefersReducedMotion() ? 0 : MOTION_DURATIONS.cameraMs,
        });
        return;
      }

      selectPoint(Number(e.lngLat.lat.toFixed(5)), Number(e.lngLat.lng.toFixed(5)));
    });

    // Resaltado al pasar el cursor (feature-state) y cursor de mano sobre objetos seleccionables.
    // Se limita a un cálculo por cuadro para no saturar el hilo principal mientras se mueve el ratón.
    let hoverId: string | null = null;
    let hoverFrame = 0;
    let lastPoint: maplibregl.Point | null = null;
    const clearHover = () => {
      if (hoverId != null && map.getSource(SRC.cand)) {
        map.setFeatureState({ source: SRC.cand, id: hoverId }, { hover: false });
      }
      hoverId = null;
    };
    const updateHover = () => {
      hoverFrame = 0;
      if (!lastPoint) return;
      if (useMapStore.getState().tool !== "select" || map.isMoving()) {
        clearHover();
        return;
      }
      const hits = queryInteractive(lastPoint);
      map.getCanvas().style.cursor = hits.length ? "pointer" : "";
      const cand = hits.find(
        (h) => h.layer.id === VEC.candFill || h.layer.id === VEC.candExtrusion
      );
      const nextId = cand ? String(cand.properties?.id) : null;
      if (nextId === hoverId) return;
      clearHover();
      if (nextId != null) {
        map.setFeatureState({ source: SRC.cand, id: nextId }, { hover: true });
        hoverId = nextId;
      }
    };
    map.on("mousemove", (e) => {
      lastPoint = e.point;
      if (!hoverFrame) hoverFrame = requestAnimationFrame(updateHover);
    });
    // Si la cámara se mueve bajo el cursor (vuelos, rotación), el resaltado quedaría en otro objeto
    map.on("movestart", clearHover);
    map.on("mouseout", () => {
      lastPoint = null;
      clearHover();
      map.getCanvas().style.cursor = "";
    });

    return () => {
      lowPowerCleanup();
      if (hoverFrame) cancelAnimationFrame(hoverFrame);
      try {
        drawRef.current?.stop();
      } catch {
        // ignore
      }
      drawRef.current = null;
      map.remove();
      mapRef.current = null;
      setMapReady(false);
    };
    // Solo recrear mapa cuando cambie el tema o la fuente DEM (el mapa base se alterna en 1b)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resolvedTheme, terrainSource, demoMode]);

  // 1b. Mapa base: se alterna en el estilo cargado en lugar de recrear el mapa (antes, pasar a satélite
  //     destruía el mapa y recargaba terreno, capas GEE, candidatos y la animación de entrada).
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    applyBasemap(map, basemap, resolvedTheme);
  }, [mapReady, basemap, resolvedTheme]);

  // 2. Sincronizar terreno 3D, exageración y cielo (sección 9.1 y 11.2)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    if (is3D) {
      map.setTerrain({ source: "terrain-dem", exaggeration });
      if (!lowPowerMode && typeof map.setSky === "function") {
        map.setSky({
          "sky-color": resolvedTheme === "light" ? "#D6E3EE" : "#151B21",
          "horizon-color": resolvedTheme === "light" ? "#F5F6F4" : "#25303A",
          "sky-horizon-blend": 0.45,
          "fog-color": resolvedTheme === "light" ? "#EEF0ED" : "#0E1216",
          "fog-ground-blend": 0.35,
        });
      }
    } else {
      map.setTerrain(null);
    }
    const targetPitch = is3D ? Math.max(45, camera.pitch || 55) : 0;
    if (Math.abs(map.getPitch() - targetPitch) > 2) {
      map.easeTo({
        ...TERRAIN_SAFE,
        pitch: targetPitch,
        duration: prefersReducedMotion() ? 0 : 1000,
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mapReady, is3D, exaggeration, lowPowerMode, resolvedTheme]);

  // 3. Ejecutar solicitudes de flyTo (paleta de comandos, resultados, selección)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !flyRequest) return;
    const { camera: target } = flyRequest;
    const reduced = prefersReducedMotion();
    map.flyTo({
      ...TERRAIN_SAFE,
      center: [target.lon, target.lat],
      zoom: target.zoom,
      pitch: target.pitch,
      bearing: target.bearing,
      duration: reduced ? 0 : MOTION_DURATIONS.cameraMs,
    });
  }, [flyRequest, mapReady]);

  // 4. Sincronizar modo de dibujo Terra Draw con herramienta activa
  useEffect(() => {
    const td = drawRef.current;
    if (!td) return;
    const mode = mapToolToTerraMode(tool);
    try {
      td.setMode(mode);
    } catch {
      // ignore
    }
  }, [tool]);

  // 5. Velo exterior (60 %) y contorno del cantón Cotacachi + capas ráster proxificadas de GEE
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    // Límite AOI + velo exterior
    if (aoi) {
      if (!map.getSource("aoi-mask")) {
        map.addSource("aoi-mask", { type: "geojson", data: aoi.velo_exterior });
        map.addLayer(
          {
            id: "aoi-mask-fill",
            type: "fill",
            source: "aoi-mask",
            paint: { "fill-color": "#0E1216", "fill-opacity": 0.6 },
          },
          FIRST_VECTOR_LAYER
        );
      }
      if (!map.getSource("aoi-border")) {
        map.addSource("aoi-border", { type: "geojson", data: aoi.geojson });
        map.addLayer(
          {
            id: "aoi-border-line",
            type: "line",
            source: "aoi-border",
            paint: { "line-color": "#E7ECF0", "line-width": 1.6, "line-opacity": 0.85 },
          },
          FIRST_VECTOR_LAYER
        );
      }
    }

    // Capas ráster activas del catálogo + capas temporales de evento
    const wantedRasters = [
      ...capas
        .filter((c) => c.tipo === "raster" && c.tiles && (activeLayers[c.clave] ?? c.visible))
        .map((c) => ({
          id: `gee-${c.id}`,
          tiles: c.tiles!,
          opacity: layerOpacities[c.clave] ?? c.opacidad,
        })),
      ...eventOverlayLayers
        .filter((l) => l.visible)
        .map((l) => ({
          id: `gee-${l.id}`,
          tiles: l.tiles,
          opacity: l.opacidad,
        })),
    ];

    const wantedIds = new Set(wantedRasters.map((r) => r.id));

    // Ocultar/quitar capas ráster ya no activas
    for (const styleLayer of map.getStyle().layers ?? []) {
      if (styleLayer.id.startsWith("gee-") && !wantedIds.has(styleLayer.id)) {
        if (map.getLayer(styleLayer.id)) map.removeLayer(styleLayer.id);
        if (map.getSource(styleLayer.id)) map.removeSource(styleLayer.id);
      }
    }

    // Añadir o actualizar opacidad de capas activas
    const beforeId = map.getLayer("aoi-mask-fill") ? "aoi-mask-fill" : FIRST_VECTOR_LAYER;
    for (const r of wantedRasters) {
      if (!map.getSource(r.id)) {
        map.addSource(r.id, {
          type: "raster",
          tiles: [r.tiles],
          tileSize: 256,
          maxzoom: 15,
        });
      }
      if (!map.getLayer(r.id)) {
        map.addLayer(
          {
            id: r.id,
            type: "raster",
            source: r.id,
            paint: {
              "raster-opacity": r.opacity,
              "raster-fade-duration": 250,
            },
          },
          beforeId
        );
      } else {
        map.setPaintProperty(r.id, "raster-opacity", r.opacity);
      }
    }
  }, [mapReady, aoi, capas, activeLayers, layerOpacities, eventOverlayLayers]);

  // 6. Capas vectoriales nativas de MapLibre (se apoyan sobre el terreno 3D; ver vectorLayers.ts).
  //    Cada fuente se actualiza solo cuando cambian sus propios datos, para no re-teselar en cada render.

  // 6a. Zonas físicas ZE
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const visible = Boolean(activeLayers.zonas) && Boolean(zonesGeoJson?.features?.length);
    if (visible && zonesGeoJson) {
      setSourceData(
        map,
        SRC.zonas,
        fc(
          zonesGeoJson.features.map((f) => ({
            ...f,
            properties: {
              ...(f.properties ?? {}),
              _fill: zoneColor(Number((f.properties as Record<string, unknown>)?.zona ?? 1)),
            },
          }))
        )
      );
    }
    map.setPaintProperty(
      VEC.zonasFill,
      "fill-opacity",
      ((layerOpacities.zonas ?? 0.45) * 140) / 255
    );
    setVisible(map, VEC.zonasFill, visible);
    setVisible(map, VEC.zonasLine, visible);
  }, [mapReady, zonesGeoJson, activeLayers.zonas, layerOpacities.zonas]);

  // 6b. Polígonos candidatos: color por confianza/probabilidad, atenuación fuera del área (25 %) y altura de extrusión
  const extruded = is3D && !lowPowerMode && extrude3D !== "none";
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    candidatesRef.current = new Map(candidates.map((c) => [c.properties.id, c]));
    setSourceData(
      map,
      SRC.cand,
      fc(
        candidates.map((f) => {
          const p = f.properties;
          const fill =
            colorMode === "probabilidad"
              ? probabilityColor(p.prob_deslizamiento)
              : confidenceColor(p.score_max);
          const elev =
            extrude3D === "dndvi" ? Math.abs(p.dNDVI ?? 0.2) * 350 : (p.score_max || 1) * 70;
          return {
            type: "Feature" as const,
            id: p.id,
            geometry: f.geometry,
            properties: {
              id: p.id,
              _fill: fill,
              _dim: selectedArea && !insideAreaIds.has(p.id) ? 0.25 : 1,
              _elev: elev,
            },
          };
        })
      )
    );
  }, [mapReady, candidates, colorMode, selectedArea, insideAreaIds, extrude3D]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const show = (activeLayers.b2 ?? true) || (activeLayers.b2z ?? false);
    const op = ((layerOpacities.b2 ?? 0.85) * 215) / 255;
    map.setPaintProperty(VEC.candFill, "fill-opacity", ["*", ["get", "_dim"], op]);
    map.setPaintProperty(VEC.candExtrusion, "fill-extrusion-opacity", Math.max(op, 0.6));
    setVisible(map, VEC.candFill, show && !extruded);
    setVisible(map, VEC.candExtrusion, show && extruded);
    setVisible(map, VEC.candLine, show);
    setVisible(map, VEC.candSelLine, show);
  }, [mapReady, activeLayers.b2, activeLayers.b2z, layerOpacities.b2, extruded]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    map.setFilter(VEC.candSelLine, [
      "==",
      ["get", "id"],
      selectedPolygon?.properties.id ?? "__ninguno__",
    ]);
  }, [mapReady, selectedPolygon]);

  // 6c. Área seleccionada y línea de perfil
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    setSourceData(
      map,
      SRC.area,
      selectedArea
        ? fc([{ type: "Feature", properties: {}, geometry: selectedArea.geometry }])
        : EMPTY_FC
    );
  }, [mapReady, selectedArea]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    setSourceData(
      map,
      SRC.perfil,
      profileLine ? fc([{ type: "Feature", properties: {}, geometry: profileLine }]) : EMPTY_FC
    );
  }, [mapReady, profileLine]);

  // 6d. Eventos SNGR (círculo #F2D16B con borde #0E1216)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    sngrRef.current = sngrFeatures;
    setSourceData(
      map,
      SRC.sngr,
      fc(sngrFeatures.map((f, i) => ({ ...f, properties: { ...(f.properties ?? {}), _idx: i } })))
    );
  }, [mapReady, sngrFeatures]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    setVisible(map, VEC.sngr, activeLayers.sngr ?? true);
  }, [mapReady, activeLayers.sngr]);

  // 6e. Puntos de validación (rojo/azul/gris, seguro para daltonismo, sin estrato)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    validationRef.current = validationPoints;
    setSourceData(
      map,
      SRC.validacion,
      fc(
        validationPoints.map((p, i) => ({
          type: "Feature" as const,
          properties: {
            _idx: i,
            _fill:
              p.etiqueta === "deslizamiento"
                ? DATA_PALETTES.validationLabels.deslizamiento
                : p.etiqueta === "no_deslizamiento"
                  ? DATA_PALETTES.validationLabels.no_deslizamiento
                  : p.etiqueta === "incierto"
                    ? DATA_PALETTES.validationLabels.incierto
                    : DATA_PALETTES.validationLabels.pendiente,
          },
          geometry: { type: "Point" as const, coordinates: [p.lon, p.lat] },
        }))
      )
    );
  }, [mapReady, validationPoints]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    setVisible(map, VEC.validacion, activeLayers.validacion ?? false);
  }, [mapReady, activeLayers.validacion]);

  // 6f. Marcadores: punto inspeccionado y cursor del perfil topográfico (sincronizado con ECharts)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const pts = [selectedPoint, profileHover].filter(Boolean) as { lat: number; lon: number }[];
    setSourceData(
      map,
      SRC.markers,
      fc(
        pts.map((p) => ({
          type: "Feature" as const,
          properties: {},
          geometry: { type: "Point" as const, coordinates: [p.lon, p.lat] },
        }))
      )
    );
  }, [mapReady, selectedPoint, profileHover]);

  return (
    <div className="relative h-full w-full bg-[var(--bg)]">
      <div
        ref={containerRef}
        data-testid="map-canvas-container"
        className="h-full w-full"
        style={{ cursor: tool === "select" ? "default" : "crosshair" }}
      />
      {webglError && (
        <div className="absolute inset-0 flex items-center justify-center bg-[var(--bg)]/90 p-6 text-center">
          <div className="max-w-md rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4">
            <p className="text-[14px] font-semibold text-[var(--text-1)]">
              Mapa WebGL no disponible en este entorno
            </p>
            <p className="mt-1 text-[12px] text-[var(--text-2)]">{webglError}</p>
          </div>
        </div>
      )}
    </div>
  );
});
