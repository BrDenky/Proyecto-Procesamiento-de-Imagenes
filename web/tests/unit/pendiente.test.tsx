import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PendientePanel, metricaConSoporte } from "@/features/resultados/PendientePanel";

// ECharts necesita canvas real; el gráfico no es objeto de esta prueba.
vi.mock("@/components/EChart", () => ({ EChart: () => null }));

afterEach(() => vi.restoreAllMocks());

const filaPuntos = (particion: string, campo: string, rango: string, orden: number, vp: number, fp: number, fn: number) => ({
  particion,
  campo_pendiente: campo,
  orden,
  rango,
  n_puntos: vp + fp + fn + 2,
  n_inciertos: 1,
  n_evaluados: vp + fp + fn + 1,
  positivos_ref: vp + fn,
  vp,
  fp,
  fn,
  vn: 1,
  precision: vp + fp ? vp / (vp + fp) : null,
  sensibilidad: vp + fn ? vp / (vp + fn) : null,
  f1: null,
});

const respuesta = {
  disponible: true,
  par: "2019→2020",
  campos: { slope: "Pendiente en el punto", slope_p90_30m: "P90 en 30 m" },
  puntos: [
    filaPuntos("todas", "slope", "20–25°", 2, 0, 4, 0),
    filaPuntos("todas", "slope", "40–45°", 6, 0, 0, 2),
    filaPuntos("todas", "slope_p90_30m", "25–30°", 3, 2, 7, 0),
  ],
  area: [
    {
      particion: "todas",
      campo_pendiente: "slope",
      orden: 1,
      rango: "15–20°",
      area_km2: 239.62,
      area_estimable_km2: 239.39,
      estratos_no_estimables: "1",
      completo: false,
      vp_km2: 0.293,
      fp_km2: 0.293,
      fn_km2: 0,
      precision: 0.5,
      sensibilidad: 1,
      f1: 0.67,
    },
  ],
  reglas: {
    disponible: true,
    umbral_vigente: 17,
    umbral_elegido: 17,
    filas: [
      {
        umbral_p90: 30,
        vigente: false,
        elegido: false,
        particion: "calibracion",
        vp: 3,
        fp: 2,
        fn: 6,
        precision_ponderada: 0.6,
        sensibilidad_ponderada: 0.004,
        f1_ponderado: 0.008,
        aciertos_perdidos: 4,
        aciertos_ganados: 0,
        falsas_alarmas_evitadas: 4,
        falsas_alarmas_anadidas: 0,
        aciertos_perdidos_por_falsa_alarma_evitada: 1,
      },
    ],
  },
  nota: "Diferencias descriptivas.",
};

describe("PendientePanel", () => {
  it("muestra cada métrica con su soporte y marca las indeterminadas", () => {
    expect(metricaConSoporte(0.5, 4)).toBe("0,50 (4)");
    expect(metricaConSoporte(null, 0)).toBe("— (0)");
  });

  it("filtra por partición y campo, cambia a área y lista la comparación de umbrales", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(respuesta), { headers: { "Content-Type": "application/json" } })
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <PendientePanel particion="todas" />
      </QueryClientProvider>
    );

    expect(await screen.findByText("20–25°")).toBeInTheDocument();
    expect(screen.getByText("40–45°")).toBeInTheDocument();
    expect(screen.queryByText("25–30°")).not.toBeInTheDocument();
    expect(screen.getByText("0,00 (4)")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: "P90 en 30 m (filtro B2)" }));
    expect(screen.getByText("25–30°")).toBeInTheDocument();
    expect(screen.queryByText("20–25°")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: "Pendiente del punto" }));
    fireEvent.click(screen.getByRole("radio", { name: "Área" }));
    expect(screen.getByText("239,62")).toBeInTheDocument();
    expect(screen.getByText("Estimación parcial")).toBeInTheDocument();
    expect(screen.getByText("solo A")).toBeInTheDocument();

    expect(screen.getByText(/> 30°/)).toBeInTheDocument();
    expect(screen.getByText(/Elegido en calibración: > 17°/)).toBeInTheDocument();
  });
});
