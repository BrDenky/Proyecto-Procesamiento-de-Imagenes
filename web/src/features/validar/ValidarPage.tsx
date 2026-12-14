import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FlaskConical, Lock, Plus, Users } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { apiFetchJson, subscribeToJob } from "@/api/client";
import { useCampanas } from "@/api/queries";
import {
  Button,
  Dialog,
  ErrorState,
  ProgressBar,
  Skeleton,
} from "@/components/ui";
import { useMapStore } from "@/stores/mapStore";
import { LabelerView } from "./LabelerView";

export function ValidarPage() {
  const { campana } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const researcherMode = useMapStore((s) => s.researcherMode);
  const pair = useMapStore((s) => s.pair);
  const pushToast = useMapStore((s) => s.pushToast);

  const { data: campanas, isLoading, error, refetch } = useCampanas();

  const [newOpen, setNewOpen] = useState(false);
  const [prefijo, setPrefijo] = useState("muestra_investigador");
  const [nAmbas, setNAmbas] = useState(60);
  const [nSoloA, setNSoloA] = useState(40);
  const [nNinguna, setNNinguna] = useState(60);
  const [jobProg, setJobProg] = useState<{ pct: number; msg: string } | null>(null);

  if (campana) {
    return <LabelerView campana={campana} />;
  }

  const handleCreateCampaign = async () => {
    try {
      const job = await apiFetchJson<{ id: string }>("/api/validacion/campanas", {
        method: "POST",
        body: JSON.stringify({
          par: pair,
          prefijo,
          n_ambas: nAmbas,
          n_solo_a: nSoloA,
          n_ninguna: nNinguna,
        }),
      });
      setJobProg({ pct: 10, msg: "Iniciando sorteo estratificado…" });
      subscribeToJob<{ id: string }>(job.id, {
        onProgress: (p, msg) => setJobProg({ pct: Math.round(p * 100), msg }),
        onDone: (res) => {
          setJobProg(null);
          setNewOpen(false);
          qc.invalidateQueries({ queryKey: ["validacion-campanas"] });
          pushToast({ title: "Campaña generada", description: res.id, tone: "success" });
        },
        onError: (e) => {
          setJobProg(null);
          pushToast({ title: "Error al generar campaña", description: e.mensaje, tone: "danger" });
        },
      });
    } catch (err) {
      setJobProg(null);
      pushToast({ title: "Error", description: err instanceof Error ? err.message : "", tone: "danger" });
    }
  };

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mx-auto max-w-5xl space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border)] pb-4">
          <div>
            <h1 className="text-[24px] font-semibold text-[var(--text-1)]">Validación por fotointerpretación</h1>
            <p className="mt-1 text-[13px] text-[var(--text-2)]">
              Campañas ciegas de etiquetado rápido por teclado con escritura atómica y compatibilidad directa con{" "}
              <code className="font-mono-tabular">data/validacion/</code>.
            </p>
          </div>
          {researcherMode && (
            <Button variant="primary" size="sm" leftIcon={<Plus size={14} />} onClick={() => setNewOpen(true)}>
              Nueva campaña (Modo investigador)
            </Button>
          )}
        </div>

        {isLoading ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Skeleton className="h-44" />
            <Skeleton className="h-44" />
            <Skeleton className="h-44" />
            <Skeleton className="h-44" />
          </div>
        ) : error ? (
          <ErrorState message={error.message} onRetry={() => refetch()} />
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {(campanas ?? []).map((c) => (
              <article
                key={c.id}
                className="flex flex-col justify-between rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--surface-1)] p-4 hover:border-[var(--border-strong)] transition-colors"
              >
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <span className="text-[11px] font-mono-tabular uppercase tracking-wider text-[var(--text-3)]">
                        {c.tipo === "zonas" ? "Discrepancias B2 vs B2Z" : "Muestra estratificada"} ·{" "}
                        {c.par.replace("-", "→")}
                      </span>
                      <h2 className="mt-0.5 text-[16px] font-semibold text-[var(--text-1)]">{c.nombre}</h2>
                    </div>
                    {c.metodo_congelado ? (
                      <span className="inline-flex items-center gap-1 rounded-[var(--radius-pill)] bg-[var(--success)]/15 px-2 py-0.5 text-[11px] text-[var(--success)]">
                        <Lock size={11} /> Congelado
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-[var(--radius-pill)] bg-[var(--warning)]/15 px-2 py-0.5 text-[11px] text-[var(--warning)]">
                        <FlaskConical size={11} /> Modificado
                      </span>
                    )}
                  </div>

                  <ProgressBar
                    value={c.progreso_pct}
                    label={`${c.etiquetados} / ${c.total} puntos (${c.pendientes} pendientes)`}
                  />

                  <div className="flex flex-wrap items-center gap-3 text-[12px] text-[var(--text-3)]">
                    <span className="inline-flex items-center gap-1">
                      <Users size={13} />
                      {c.interpretes.length ? c.interpretes.join(", ") : "Sin intérpretes aún"}
                    </span>
                    {c.fecha && <span className="font-mono-tabular">{c.fecha.slice(0, 10)}</span>}
                    {c.segunda_revision_etiquetados > 0 && (
                      <span className="inline-flex items-center gap-1 text-[var(--success)]">
                        <CheckCircle2 size={12} /> 2ª rev: {c.segunda_revision_etiquetados}
                      </span>
                    )}
                  </div>
                </div>

                <div className="mt-4 flex justify-end border-t border-[var(--border)] pt-3">
                  <Button
                    variant={c.pendientes > 0 ? "primary" : "secondary"}
                    size="sm"
                    onClick={() => navigate(`/validar/${c.id}`)}
                  >
                    {c.pendientes > 0 ? "Continuar etiquetado" : "Ver / revisar etiquetas"}
                  </Button>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>

      <Dialog
        open={newOpen}
        onOpenChange={setNewOpen}
        title="Generar nueva campaña de validación"
        description={`Escenario no oficial (Modo investigador) · Par ${pair.replace("-", "→")}`}
      >
        <div className="space-y-3 text-[13px]">
          <label className="block space-y-1">
            <span className="text-[var(--text-2)]">Prefijo del archivo</span>
            <input
              type="text"
              value={prefijo}
              onChange={(e) => setPrefijo(e.target.value)}
              className="h-8 w-full rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 text-[var(--text-1)]"
            />
          </label>
          <div className="grid grid-cols-3 gap-2">
            <label className="space-y-1">
              <span className="text-[12px] text-[var(--text-2)]">Estrato A∩B</span>
              <input type="number" min={0} max={500} value={nAmbas} onChange={(e) => setNAmbas(Number(e.target.value))} className="h-8 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 font-mono-tabular text-[var(--text-1)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[12px] text-[var(--text-2)]">Solo A</span>
              <input type="number" min={0} max={500} value={nSoloA} onChange={(e) => setNSoloA(Number(e.target.value))} className="h-8 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 font-mono-tabular text-[var(--text-1)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[12px] text-[var(--text-2)]">Ninguna</span>
              <input type="number" min={0} max={1000} value={nNinguna} onChange={(e) => setNNinguna(Number(e.target.value))} className="h-8 w-full rounded border border-[var(--border)] bg-[var(--surface-2)] px-2 font-mono-tabular text-[var(--text-1)]" />
            </label>
          </div>
          {jobProg && <ProgressBar value={jobProg.pct} label={jobProg.msg} />}
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" onClick={() => setNewOpen(false)}>Cancelar</Button>
            <Button variant="primary" disabled={jobProg !== null} onClick={handleCreateCampaign}>
              Generar muestra
            </Button>
          </div>
        </div>
      </Dialog>
    </div>
  );
}
