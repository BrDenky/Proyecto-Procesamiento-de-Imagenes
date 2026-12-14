/** Sección Datos y método: 6 apartados completos (sección 8.5). */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { FlaskConical, Lock, Map as MapIcon, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { apiFetchJson } from "@/api/client";
import { useCobertura, useEstado, useZonas } from "@/api/queries";
import { DataTable } from "@/components/DataTable";
import { EChart } from "@/components/EChart";
import {
  Button,
  Select,
  Skeleton,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { zoneColor } from "@/design/data-palettes";
import { formatPercent } from "@/lib/format";
import { buildMapUrl } from "@/lib/url";
import { useMapStore } from "@/stores/mapStore";

function autoCols(rows: Array<Record<string, unknown>>): ColumnDef<Record<string, unknown>, unknown>[] {
  if (!rows.length) return [];
  return Object.keys(rows[0]).map((key) => ({
    accessorKey: key,
    header: key.replace(/_/g, " "),
    cell: ({ getValue }) => {
      const v = getValue();
      if (v == null || v === "") return "—";
      if (typeof v === "boolean") return v ? "sí" : "no";
      return String(v);
    },
  }));
}

export function DatosPage() {
  const { seccion } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const pair = useMapStore((s) => s.pair);
  const researcherMode = useMapStore((s) => s.researcherMode);
  const setMethodDialogOpen = useMapStore((s) => s.setMethodDialogOpen);
  const pushToast = useMapStore((s) => s.pushToast);

  const [tab, setTab] = useState(seccion || "metodo");
  const [auditYear, setAuditYear] = useState("2020");

  // Formulario de nuevo evento (Modo investigador, Tabla 12)
  const [evName, setEvName] = useState("");
  const [evDate, setEvDate] = useState("2024-01-02");
  const [evLat, setEvLat] = useState("0.3480");
  const [evLon, setEvLon] = useState("-78.5200");
  const [evSource, setEvSource] = useState("");

  const { data: estado } = useEstado();
  const { data: cobertura } = useCobertura();
  const { data: zonas } = useZonas();

  const { data: auditData, isLoading: loadingAudit } = useQuery({
    queryKey: ["datos-auditoria", auditYear],
    queryFn: () =>
      apiFetchJson<{
        total: number;
        aceptadas: number;
        descartadas: number;
        mejor_fecha: string | null;
        escenas: Array<Record<string, unknown>>;
      }>(`/api/datos/auditoria?inicio=${auditYear}-01-01&fin=${Number(auditYear) + 1}-01-01`),
  });

  const { data: rainAnnual } = useQuery({
    queryKey: ["lluvia-anual"],
    queryFn: () => apiFetchJson<{ producto: string; filas: Array<Record<string, unknown>> }>("/api/lluvia/anual"),
  });

  const { data: rainClim } = useQuery({
    queryKey: ["lluvia-climatologia"],
    queryFn: () =>
      apiFetchJson<{
        producto_principal: string;
        producto_control: string | null;
        base: [number, number];
        mensual: Array<{ producto: string; mes: number; media_mm: number }>;
        acuerdo: Record<string, unknown> | null;
      }>("/api/lluvia/climatologia"),
  });

  const { data: fuentes } = useQuery({
    queryKey: ["datos-fuentes"],
    queryFn: () => apiFetchJson<Array<Record<string, unknown>>>("/api/datos/fuentes"),
  });

  const { data: metodologia } = useQuery({
    queryKey: ["datos-metodologia"],
    queryFn: () =>
      apiFetchJson<{
        resumen: string;
        formulas: Array<{ nombre: string; ecuacion: string; nota: string }>;
        flujo: string[];
        interpretacion: string[];
        limitaciones: string[];
      }>("/api/datos/metodologia"),
  });

  const covChart = useMemo(() => {
    if (!cobertura?.length) return null;
    return {
      tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: cobertura.map((c) => String(c.anio)) },
      yAxis: { type: "value", name: "% AOI ≥ min_obs", max: 100 },
      series: [
        {
          name: "Cobertura válida (%)",
          type: "bar",
          data: cobertura.map((c) => ({
            value: Number((c.cobertura_min_obs * 100).toFixed(1)),
            itemStyle: {
              color:
                c.calidad === "confiable" ? "#3FA37F" : c.calidad === "precaución" ? "#D9A33E" : "#D4574E",
            },
          })),
        },
      ],
    };
  }, [cobertura]);

  const rainAnnualChart = useMemo(() => {
    const rows = rainAnnual?.filas ?? [];
    if (!rows.length) return null;
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      xAxis: { type: "category", data: rows.map((r) => String(r.anio)) },
      yAxis: [
        { type: "value", name: "mm/año" },
        { type: "value", name: "Eventos SNGR" },
      ],
      series: [
        { name: "Lluvia anual (mm)", type: "bar", data: rows.map((r) => r.total_mm), itemStyle: { color: "#6FA3CF" } },
        {
          name: "Eventos SNGR",
          type: "line",
          yAxisIndex: 1,
          data: rows.map((r) => r.eventos_sngr ?? 0),
          itemStyle: { color: "#F2D16B" },
        },
      ],
    };
  }, [rainAnnual]);

  const rainMonthlyChart = useMemo(() => {
    const rows = rainClim?.mensual ?? [];
    if (!rows.length) return null;
    const months = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];
    const prods = Array.from(new Set(rows.map((r) => r.producto)));
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      xAxis: { type: "category", data: months },
      yAxis: { type: "value", name: "mm/mes" },
      series: prods.map((p, i) => ({
        name: p.toUpperCase(),
        type: "line",
        smooth: true,
        itemStyle: { color: i === 0 ? "#4C9BD6" : "#3FA37F" },
        data: Array.from({ length: 12 }, (_, m) => rows.find((r) => r.producto === p && r.mes === m + 1)?.media_mm ?? 0),
      })),
    };
  }, [rainClim]);

  const handleAddEvent = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetchJson("/api/eventos", {
        method: "POST",
        body: JSON.stringify({
          nombre: evName,
          fecha: evDate,
          lat: Number(evLat),
          lon: Number(evLon),
          fuente: evSource,
        }),
      });
      setEvName("");
      setEvSource("");
      qc.invalidateQueries({ queryKey: ["eventos"] });
      pushToast({ title: "Evento registrado", description: evName, tone: "success" });
    } catch (err) {
      pushToast({ title: "Error al registrar evento", description: err instanceof Error ? err.message : "", tone: "danger" });
    }
  };

  const covRows = (cobertura ?? []).map((c) => ({
    anio: c.anio,
    escenas: c.n_escenas,
    cobertura_1_obs: formatPercent(c.cobertura_al_menos_1),
    cobertura_min_obs: formatPercent(c.cobertura_min_obs),
    mediana_obs: c.mediana_obs ?? "—",
    calidad: c.calidad,
  }));

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mx-auto max-w-6xl space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border)] pb-4">
          <div>
            <h1 className="text-[24px] font-semibold text-[var(--text-1)]">Datos y método</h1>
            <p className="mt-1 text-[13px] text-[var(--text-2)]">
              Especificación del método congelado, cobertura Sentinel-2, precipitación, zonificación ZE, fuentes y metodología.
            </p>
          </div>
          <Button
            size="sm"
            variant="secondary"
            leftIcon={<FlaskConical size={14} />}
            onClick={() => setMethodDialogOpen(true)}
          >
            Ficha del método / Modo investigador
          </Button>
        </div>

        <Tabs value={tab} onValueChange={setTab}>
          <TabsList className="overflow-x-auto">
            <TabsTrigger value="metodo">1. Método congelado</TabsTrigger>
            <TabsTrigger value="cobertura">2. Cobertura</TabsTrigger>
            <TabsTrigger value="precipitacion">3. Precipitación</TabsTrigger>
            <TabsTrigger value="zonificacion">4. Zonificación</TabsTrigger>
            <TabsTrigger value="fuentes">5. Fuentes</TabsTrigger>
            <TabsTrigger value="metodologia">6. Metodología</TabsTrigger>
          </TabsList>

          {/* § 1 Ficha del método congelado */}
          <TabsContent value="metodo" className="pt-4 space-y-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-4">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Lock size={16} className="text-[var(--success)]" />
                  <h2 className="text-[16px] font-semibold">
                    Método congelado v{estado?.version ?? "2.1.0"} (solo lectura)
                  </h2>
                </div>
                <span className="font-mono-tabular text-[12px] text-[var(--text-3)]">
                  Huella: {estado?.huella_metodo ?? "—"}
                </span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-[12px]">
                {Object.entries(estado?.parametros ?? {})
                  .filter(([k]) => ["sentinel2", "calidad", "deteccion", "variante_b2", "precipitacion", "zonificacion"].includes(k))
                  .map(([section, vals]) => (
                    <div key={section} className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-3">
                      <h3 className="text-[13px] font-semibold uppercase tracking-wide text-[var(--accent)] mb-2">
                        {section}
                      </h3>
                      <dl className="grid grid-cols-2 gap-x-3 gap-y-1 font-mono-tabular">
                        {Object.entries(vals).map(([k, v]) => (
                          <div key={k} className="contents">
                            <dt className="text-[var(--text-3)] truncate">{k}</dt>
                            <dd className="text-[var(--text-1)] text-right truncate">
                              {Array.isArray(v) ? v.join(", ") : String(v)}
                            </dd>
                          </div>
                        ))}
                      </dl>
                    </div>
                  ))}
              </div>
            </div>
          </TabsContent>

          {/* § 2 Cobertura de datos y auditoría de escenas */}
          <TabsContent value="cobertura" className="pt-4 space-y-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-[16px] font-semibold">Cobertura válida anual (Sentinel-2)</h2>
                <Button
                  size="sm"
                  variant="secondary"
                  leftIcon={<MapIcon size={13} />}
                  onClick={() => navigate(buildMapUrl({ par: pair, capas: ["n_obs"] }))}
                >
                  Ver capa n_obs en el mapa
                </Button>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <DataTable data={covRows} columns={autoCols(covRows)} exportFilename="cobertura_anual.csv" />
                {covChart && <EChart title="Fracción del AOI con ≥ min_obs observaciones" option={covChart} height={260} exportName="cobertura_sentinel2" />}
              </div>

              <div className="border-t border-[var(--border)] pt-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-[14px] font-semibold">Auditoría de escenas Sentinel-2</h3>
                    {auditData && (
                      <p className="text-[12px] text-[var(--text-3)] font-mono-tabular">
                        {auditData.total} escenas · {auditData.aceptadas} aceptadas · mejor fecha: {auditData.mejor_fecha ?? "—"}
                      </p>
                    )}
                  </div>
                  <Select
                    ariaLabel="Año de auditoría"
                    value={auditYear}
                    onChange={setAuditYear}
                    options={(cobertura ?? [{ anio: 2020 }]).map((c) => ({
                      value: String(c.anio),
                      label: `Año ${c.anio}`,
                    }))}
                  />
                </div>
                {loadingAudit ? (
                  <Skeleton className="h-44" />
                ) : (
                  <DataTable
                    data={auditData?.escenas ?? []}
                    columns={autoCols(auditData?.escenas ?? [])}
                    searchPlaceholder="Buscar por fecha, ID o motivo…"
                    exportFilename={`auditoria_escenas_${auditYear}.csv`}
                  />
                )}
              </div>
            </div>
          </TabsContent>

          {/* § 3 Precipitación */}
          <TabsContent value="precipitacion" className="pt-4 space-y-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-[16px] font-semibold">Precipitación satelital (contexto)</h2>
                  <p className="text-[12px] text-[var(--text-3)]">
                    Producto principal: {rainClim?.producto_principal?.toUpperCase() ?? "CHIRPS"} · Control:{" "}
                    {rainClim?.producto_control?.toUpperCase() ?? "IMERG"} · Base {rainClim?.base?.join("–") ?? "2001–2025"}
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="secondary"
                  leftIcon={<MapIcon size={13} />}
                  onClick={() => navigate(buildMapUrl({ par: pair, capas: ["lluvia"] }))}
                >
                  Ver capa lluvia en el mapa
                </Button>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                {rainAnnualChart && <EChart title="Lluvia anual y eventos SNGR" option={rainAnnualChart} height={260} exportName="lluvia_anual" />}
                {rainMonthlyChart && <EChart title="Climatología mensual (principal vs control)" option={rainMonthlyChart} height={260} exportName="climatologia_mensual" />}
              </div>

              {rainClim?.acuerdo && (
                <div className="space-y-1.5">
                  <h3 className="text-[14px] font-semibold">Acuerdo entre productos satelitales</h3>
                  <DataTable
                    data={[rainClim.acuerdo]}
                    columns={autoCols([rainClim.acuerdo])}
                    exportFilename="acuerdo_productos_lluvia.csv"
                  />
                </div>
              )}
            </div>
          </TabsContent>

          {/* § 4 Zonificación del cantón */}
          <TabsContent value="zonificacion" className="pt-4 space-y-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-[16px] font-semibold">Zonificación física congelada (ZE · 4 zonas)</h2>
                  <p className="text-[12px] text-[var(--text-3)]">
                    {String(zonas?.metadatos?.justificacion ?? "Partición física estable del cantón Cotacachi.")}
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="primary"
                  leftIcon={<MapIcon size={13} />}
                  onClick={() => navigate(buildMapUrl({ par: pair, capas: ["zonas"] }))}
                >
                  Ver zonas en el mapa 3D
                </Button>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {(zonas?.resumen ?? []).map((z) => {
                  const zid = Number(z.zona ?? 1);
                  return (
                    <div
                      key={zid}
                      className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-3.5 space-y-1"
                    >
                      <div className="flex items-center gap-2">
                        <span className="h-3 w-3 rounded-full" style={{ backgroundColor: zoneColor(zid) }} />
                        <h3 className="text-[14px] font-semibold text-[var(--text-1)]">
                          Zona {zid} · {String(z.nombre ?? "")}
                        </h3>
                      </div>
                      <p className="text-[12px] text-[var(--text-2)]">{String(z.descripcion ?? "")}</p>
                      {z.area_km2 != null && (
                        <p className="text-[12px] font-mono-tabular text-[var(--text-3)]">
                          Superficie: {Number(z.area_km2).toFixed(1)} km²
                        </p>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          </TabsContent>

          {/* § 5 Fuentes externas y oficiales */}
          <TabsContent value="fuentes" className="pt-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 space-y-3">
              <h2 className="text-[16px] font-semibold">Fuentes externas y oficiales (SNGR, IIGE y sensores)</h2>
              <DataTable
                data={fuentes ?? []}
                columns={autoCols(fuentes ?? [])}
                searchPlaceholder="Buscar sensor, SNGR, IIGE…"
                exportFilename="fuentes_datos_cotacachi.csv"
                maxHeight="max-h-[480px]"
              />
            </div>
          </TabsContent>

          {/* § 6 Metodología */}
          <TabsContent value="metodologia" className="pt-4 space-y-4">
            <div className="rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-5 space-y-5">
              <div>
                <h2 className="text-[16px] font-semibold">Relación con la revisión de literatura</h2>
                <p className="mt-1.5 text-[13px] text-[var(--text-2)]">{metodologia?.resumen}</p>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {(metodologia?.formulas ?? []).map((f) => (
                  <div key={f.nombre} className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] p-3 space-y-1">
                    <p className="text-[12px] font-semibold text-[var(--text-1)]">{f.nombre}</p>
                    <code className="block overflow-x-auto py-1 font-mono-tabular text-[12px] text-[var(--accent)]">
                      {f.ecuacion}
                    </code>
                    <p className="text-[12px] text-[var(--text-3)]">{f.nota}</p>
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-[13px]">
                <div className="space-y-2">
                  <h3 className="text-[14px] font-semibold">Flujo metodológico</h3>
                  <ul className="space-y-1.5 text-[var(--text-2)]">
                    {(metodologia?.flujo ?? []).map((step) => (
                      <li key={step}>{step}</li>
                    ))}
                  </ul>
                </div>
                <div className="space-y-3">
                  <div className="space-y-1.5">
                    <h3 className="text-[14px] font-semibold">Cómo interpretar</h3>
                    <ul className="list-disc pl-4 space-y-1 text-[var(--text-2)]">
                      {(metodologia?.interpretacion ?? []).map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                  <div className="space-y-1.5">
                    <h3 className="text-[14px] font-semibold">Limitaciones conocidas</h3>
                    <ul className="list-disc pl-4 space-y-1 text-[var(--text-2)]">
                      {(metodologia?.limitaciones ?? []).map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              </div>

              {/* Alta de eventos conocidos (Modo investigador, Tabla 12) */}
              {researcherMode && (
                <form
                  onSubmit={handleAddEvent}
                  className="border-t border-[var(--border)] pt-4 space-y-3"
                >
                  <h3 className="text-[14px] font-semibold flex items-center gap-2">
                    <Plus size={14} className="text-[var(--warning)]" />
                    Agregar evento conocido (Modo investigador)
                  </h3>
                  <div className="grid grid-cols-1 sm:grid-cols-5 gap-2 text-[12px]">
                    <input required placeholder="Nombre / sector" value={evName} onChange={(e) => setEvName(e.target.value)} className="sm:col-span-2 h-8 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2.5 text-[var(--text-1)]" />
                    <input required type="date" value={evDate} onChange={(e) => setEvDate(e.target.value)} className="h-8 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 font-mono-tabular text-[var(--text-1)]" />
                    <input required placeholder="Lat" value={evLat} onChange={(e) => setEvLat(e.target.value)} className="h-8 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 font-mono-tabular text-[var(--text-1)]" />
                    <input required placeholder="Lon" value={evLon} onChange={(e) => setEvLon(e.target.value)} className="h-8 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 font-mono-tabular text-[var(--text-1)]" />
                  </div>
                  <div className="flex gap-2">
                    <input placeholder="Fuente o referencia" value={evSource} onChange={(e) => setEvSource(e.target.value)} className="h-8 flex-1 rounded border border-[var(--border)] bg-[var(--surface-2)] px-2.5 text-[12px] text-[var(--text-1)]" />
                    <Button type="submit" size="sm" variant="primary">Guardar evento</Button>
                  </div>
                </form>
              )}
            </div>
          </TabsContent>
        </Tabs>
      </div>
    </div>
  );
}
