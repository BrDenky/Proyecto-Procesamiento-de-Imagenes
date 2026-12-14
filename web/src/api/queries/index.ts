/** Hooks de TanStack Query por recurso (sección 7.2). */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetchJson } from "@/api/client";
import { buildApiVisOverrides } from "@/design/data-palettes";
import type { CandidateFeature } from "@/lib/filters";
import type { SelectedEventItem } from "@/stores/selectionStore";
import type { Feature, FeatureCollection, MultiPolygon, Point, Polygon } from "geojson";

const ONE_HOUR = 60 * 60 * 1000;

export interface EstadoData {
  version: string;
  metodo_congelado: boolean;
  huella_metodo: string;
  diferencias_metodo: string[];
  proyecto_gee: string;
  conexion_gee_ok: boolean;
  gee_error: string | null;
  modo_demo: boolean;
  variante_defecto: string;
  parametros: Record<string, Record<string, unknown>>;
}

export interface AoiData {
  descripcion: string;
  limites: [number, number, number, number];
  centro: [number, number];
  geojson: Polygon | MultiPolygon | Feature | FeatureCollection;
  velo_exterior: Feature<Polygon>;
}

export interface CoberturaItem {
  anio: number;
  n_escenas: number;
  cobertura_al_menos_1: number;
  cobertura_min_obs: number;
  mediana_obs: number | null;
  calidad: string;
}

export interface ParItem {
  id: string;
  etiqueta: string;
  anio_inicio: number;
  anio_fin: number;
  anio_persistencia: number | null;
  calidad: string;
}

export interface CapaItem {
  id: string;
  clave: string;
  nombre: string;
  grupo: "deteccion" | "contexto" | "imagen" | "referencia";
  tipo: "raster" | "vector";
  tiles: string | null;
  datos_url: string | null;
  opacidad: number;
  visible: boolean;
  leyenda: {
    tipo: string;
    unidad?: string;
    trama?: string;
    colores?: string[];
    items: Array<{ etiqueta: string; color: string; trama?: boolean }>;
  };
  solo_investigador: boolean;
}

export interface PairStatsData {
  par: string;
  variante: string;
  total_km2: number;
  variante_a_km2: number;
  sin_evidencia_km2: number;
  fraccion_filtrada: number | null;
  persistencia_verificada: boolean;
  por_confianza_km2: Record<string, number>;
}

export interface BlindPoint {
  id: string;
  par: string;
  lat: number;
  lon: number;
  pendiente_deg: number | null;
  altitud_m: number | null;
  cobertura_codigo: number | null;
  cobertura_nombre: string;
  etiqueta: "deslizamiento" | "no_deslizamiento" | "incierto" | null;
  causa: string;
  interprete: string;
  notas: string;
  version: number;
}

export interface BlindPointsResponse {
  campana: string;
  tipo: "muestra" | "zonas";
  progreso: { total: number; etiquetados: number; pendientes: number };
  causas: string[];
  puntos: BlindPoint[];
}

export interface CampaignSummary {
  id: string;
  nombre: string;
  tipo: "muestra" | "zonas";
  par: string;
  total: number;
  etiquetados: number;
  pendientes: number;
  progreso_pct: number;
  interpretes: string[];
  fecha: string | null;
  metodo_congelado: boolean;
  diferencias_metodo: string[];
  segunda_revision_etiquetados: number;
}

export function useEstado() {
  return useQuery({
    queryKey: ["estado"],
    queryFn: () => apiFetchJson<EstadoData>("/api/estado"),
    staleTime: 5 * 60 * 1000,
  });
}

export function useAoi() {
  return useQuery({
    queryKey: ["aoi"],
    queryFn: () => apiFetchJson<AoiData>("/api/aoi"),
    staleTime: ONE_HOUR,
  });
}

export function useCobertura() {
  return useQuery({
    queryKey: ["cobertura"],
    queryFn: () => apiFetchJson<CoberturaItem[]>("/api/cobertura"),
    staleTime: ONE_HOUR,
  });
}

export function usePares() {
  return useQuery({
    queryKey: ["pares"],
    queryFn: () => apiFetchJson<ParItem[]>("/api/pares"),
    staleTime: ONE_HOUR,
  });
}

export function useCapas(par: string) {
  const visJson = encodeURIComponent(JSON.stringify(buildApiVisOverrides()));
  return useQuery({
    queryKey: ["capas", par],
    queryFn: () => apiFetchJson<CapaItem[]>(`/api/capas?par=${encodeURIComponent(par)}&vis=${visJson}`),
    staleTime: ONE_HOUR,
    enabled: Boolean(par),
  });
}

export function usePairStats(par: string, variante: string) {
  return useQuery({
    queryKey: ["estadisticas", par, variante],
    queryFn: () =>
      apiFetchJson<PairStatsData>(
        `/api/pares/${encodeURIComponent(par)}/estadisticas?variante=${encodeURIComponent(variante)}`
      ),
    staleTime: ONE_HOUR,
    enabled: Boolean(par),
  });
}

export function useCandidatos(
  par: string,
  variante: string,
  opts?: { escala?: number; areaMinM2?: number; limite?: number }
) {
  const escala = opts?.escala ?? 10;
  const areaMin = opts?.areaMinM2 ?? 500;
  const limite = opts?.limite ?? 2000;
  return useQuery({
    queryKey: ["candidatos", par, variante, escala, areaMin, limite],
    queryFn: () =>
      apiFetchJson<{ type: "FeatureCollection"; features: CandidateFeature[] }>(
        `/api/pares/${encodeURIComponent(par)}/candidatos?variante=${encodeURIComponent(variante)}&escala=${escala}&area_minima_m2=${areaMin}&limite=${limite}`
      ),
    staleTime: ONE_HOUR,
    enabled: Boolean(par),
  });
}

export function useZonas() {
  return useQuery({
    queryKey: ["zonas"],
    queryFn: () =>
      apiFetchJson<{
        disponible: boolean;
        campo_zona: string;
        resumen: Array<Record<string, unknown>>;
        metadatos: Record<string, unknown> | null;
        geojson: FeatureCollection<Polygon | MultiPolygon>;
      }>("/api/zonas"),
    staleTime: ONE_HOUR,
  });
}

export function useParroquias() {
  return useQuery({
    queryKey: ["parroquias"],
    queryFn: () =>
      apiFetchJson<
        Array<{
          id: string;
          nombre: string;
          lat: number;
          lon: number;
          radio_km: number;
          n_eventos_sngr: number;
          geometria: Polygon;
        }>
      >("/api/parroquias"),
    staleTime: ONE_HOUR,
  });
}

export function useSngrEventos(par?: string, incendios = false) {
  const qs = new URLSearchParams();
  if (par) qs.set("par", par);
  if (incendios) qs.set("incendios", "true");
  return useQuery({
    queryKey: ["sngr-eventos", par ?? "all", incendios],
    queryFn: () => apiFetchJson<FeatureCollection<Point>>(`/api/sngr/eventos?${qs.toString()}`),
    staleTime: ONE_HOUR,
  });
}

export function useEventos() {
  return useQuery({
    queryKey: ["eventos"],
    queryFn: () => apiFetchJson<SelectedEventItem[]>("/api/eventos"),
    staleTime: 15 * 60 * 1000,
  });
}

export function useSavedAreas() {
  return useQuery({
    queryKey: ["areas-guardadas"],
    queryFn: () =>
      apiFetchJson<
        Array<{
          id: string;
          nombre: string;
          creado_utc: string | null;
          area_km2: number;
          geometria: Polygon | MultiPolygon;
        }>
      >("/api/areas"),
    staleTime: 60 * 1000,
  });
}

export function usePointSerie(lat: number | null, lon: number | null) {
  return useQuery({
    queryKey: ["punto-serie", lat, lon],
    queryFn: () =>
      apiFetchJson<{
        lat: number;
        lon: number;
        altitud_m: number | null;
        pendiente_deg: number | null;
        anual: Array<{ anio: number; ndvi: number }>;
        observaciones: Array<{ fecha: string; ndvi: number }>;
      }>(`/api/punto/serie?lat=${lat}&lon=${lon}`),
    enabled: lat != null && lon != null,
    staleTime: ONE_HOUR,
  });
}

export function usePointContext(lat: number | null, lon: number | null, par: string) {
  return useQuery({
    queryKey: ["punto-contexto", lat, lon, par],
    queryFn: () =>
      apiFetchJson<{
        lat: number;
        lon: number;
        par: string;
        pendiente_deg: number | null;
        altitud_m: number | null;
        cobertura_codigo: number | null;
        cobertura_nombre: string;
        zona: number | null;
        zona_nombre: string | null;
        dndvi: number | null;
        dbsi: number | null;
        ndvi_previo: number | null;
        confianza: number;
        quemado: boolean;
        perdida_bosque: boolean;
        umbral_aplicado: {
          modo: string;
          umbral_dndvi: number;
          sigma: number | null;
          k: number | null;
          clase_pendiente?: string;
        };
        lluvia: {
          max_acc_mm?: number;
          max_percentile?: number;
          days_over_p95?: number;
          anomaly_pct?: number;
        } | null;
      }>(`/api/punto/contexto?lat=${lat}&lon=${lon}&par=${encodeURIComponent(par)}`),
    enabled: lat != null && lon != null && Boolean(par),
    staleTime: ONE_HOUR,
  });
}

export function useWaybackCaptures(lat: number | null, lon: number | null, desde = 2016) {
  return useQuery({
    queryKey: ["wayback", lat, lon, desde],
    queryFn: () =>
      apiFetchJson<{
        lat: number;
        lon: number;
        capturas: Array<{
          fecha: string;
          resolucion_m: number;
          proveedor: string;
          release_fecha: string;
          tile_url: string;
          recorte_url: string;
        }>;
      }>(`/api/imagenes/wayback?lat=${lat}&lon=${lon}&desde=${desde}`),
    enabled: lat != null && lon != null,
    staleTime: ONE_HOUR,
  });
}

export function useCampanas() {
  return useQuery({
    queryKey: ["validacion-campanas"],
    queryFn: () => apiFetchJson<CampaignSummary[]>("/api/validacion/campanas"),
    staleTime: 0,
  });
}

export function useCampanaPuntos(campana: string, onlyPending: boolean) {
  return useQuery({
    queryKey: ["validacion-puntos", campana, onlyPending ? 1 : 0],
    queryFn: () =>
      apiFetchJson<BlindPointsResponse>(
        `/api/validacion/${encodeURIComponent(campana)}/puntos?pendientes=${onlyPending ? 1 : 0}`
      ),
    enabled: Boolean(campana),
    staleTime: 0,
  });
}

/** Mutación optimista para guardar una etiqueta sin esperar latencia del servidor (sección 7.2). */
export function useGuardarEtiqueta(campana: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: {
      pointId: string;
      etiqueta: "deslizamiento" | "no_deslizamiento" | "incierto" | null;
      causa: string;
      interprete: string;
      notas: string;
      version: number;
    }) =>
      apiFetchJson<{ punto: BlindPoint; progreso: { total: number; etiquetados: number; pendientes: number } }>(
        `/api/validacion/${encodeURIComponent(campana)}/puntos/${encodeURIComponent(vars.pointId)}`,
        {
          method: "PUT",
          body: JSON.stringify({
            etiqueta: vars.etiqueta,
            causa: vars.causa,
            interprete: vars.interprete,
            notas: vars.notas,
            version: vars.version,
          }),
        }
      ),
    onMutate: async (vars) => {
      await qc.cancelQueries({ queryKey: ["validacion-puntos", campana] });
      const prevPending = qc.getQueryData<BlindPointsResponse>(["validacion-puntos", campana, 1]);
      const prevAll = qc.getQueryData<BlindPointsResponse>(["validacion-puntos", campana, 0]);

      const patchList = (data: BlindPointsResponse | undefined, filterOut: boolean) => {
        if (!data) return data;
        const wasUnlabeled = data.puntos.find((p) => p.id === vars.pointId)?.etiqueta == null;
        const delta = wasUnlabeled && vars.etiqueta != null ? 1 : 0;
        const updated = data.puntos
          .map((p) =>
            p.id === vars.pointId
              ? {
                  ...p,
                  etiqueta: vars.etiqueta,
                  causa: vars.causa,
                  interprete: vars.interprete,
                  notas: vars.notas,
                  version: p.version + 1,
                }
              : p
          )
          .filter((p) => !(filterOut && p.id === vars.pointId && vars.etiqueta != null));
        return {
          ...data,
          progreso: {
            ...data.progreso,
            etiquetados: Math.min(data.progreso.total, data.progreso.etiquetados + delta),
            pendientes: Math.max(0, data.progreso.pendientes - delta),
          },
          puntos: updated,
        };
      };

      if (prevPending) qc.setQueryData(["validacion-puntos", campana, 1], patchList(prevPending, true));
      if (prevAll) qc.setQueryData(["validacion-puntos", campana, 0], patchList(prevAll, false));
      return { prevPending, prevAll };
    },
    onError: (_err, _vars, ctx) => {
      if (ctx?.prevPending) qc.setQueryData(["validacion-puntos", campana, 1], ctx.prevPending);
      if (ctx?.prevAll) qc.setQueryData(["validacion-puntos", campana, 0], ctx.prevAll);
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["validacion-puntos", campana] });
      qc.invalidateQueries({ queryKey: ["validacion-campanas"] });
      qc.invalidateQueries({ queryKey: ["validacion-resultados", campana] });
    },
  });
}
