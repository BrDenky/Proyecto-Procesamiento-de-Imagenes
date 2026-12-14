import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CoordinateText } from "@/components/CoordinateText";
import { Kpi } from "@/components/Kpi";
import { Legend } from "@/components/Legend";
import { FiltersSection } from "@/features/explorar/filters/FiltersSection";
import { LabelerView } from "@/features/validar/LabelerView";
import { useFilterStore } from "@/stores/filterStore";

afterEach(() => {
  vi.restoreAllMocks();
  useFilterStore.getState().resetFilters();
});

describe("Componentes base y filtros", () => {
  it("renderiza CoordinateText (WGS84 + UTM 17N), Kpi y Legend con trama", () => {
    render(
      <div>
        <CoordinateText lat={0.3517} lon={-78.7002} />
        <Kpi label="Área candidata" value={1.42} unit="km²" digits={2} animate={false} />
        <Legend
          tipo="categorica"
          items={[{ etiqueta: "Sin evidencia", color: "#7D8792", trama: true }]}
        />
      </div>
    );
    expect(screen.getByText("0.35170, -78.70020")).toBeInTheDocument();
    expect(screen.getByText(/17N/)).toBeInTheDocument();
    expect(screen.getByText("Área candidata")).toBeInTheDocument();
    expect(screen.getByText("Sin evidencia")).toBeInTheDocument();
  });

  it("FiltersSection actualiza filtros al pulsar chips de confianza y zona", () => {
    render(<FiltersSection totalCount={24} visibleCount={12} hasArea={true} />);
    expect(screen.getByTestId("filter-count-badge")).toHaveTextContent("12/24");

    const altaBtn = screen.getByRole("button", { name: "Alta" });
    fireEvent.click(altaBtn);
    expect(useFilterStore.getState().confidences).not.toContain(3);

    const z1 = screen.getByRole("button", { name: "Intag bajo" });
    fireEvent.click(z1);
    expect(useFilterStore.getState().zones).toContain(1);
  });
});

describe("LabelerView (teclado D/N/I, 1–9, ceguera)", () => {
  it("etiqueta por teclado sin exponer estrato y avanza al siguiente punto", async () => {
    const putCalls: Array<{ url: string; body: string }> = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/puntos?pendientes=")) {
        return new Response(
          JSON.stringify({
            campana: "zonas_b2_b2z",
            tipo: "zonas",
            progreso: { total: 2, etiquetados: 0, pendientes: 2 },
            causas: ["sin cambio visible", "quema", "deslizamiento"],
            puntos: [
              {
                id: "zb-001",
                par: "2020-2021",
                lat: 0.35,
                lon: -78.7,
                pendiente_deg: 31,
                altitud_m: 2100,
                cobertura_codigo: 10,
                cobertura_nombre: "árboles",
                etiqueta: null,
                causa: "",
                interprete: "",
                notas: "",
                version: 0,
              },
              {
                id: "zb-002",
                par: "2021-2022",
                lat: 0.36,
                lon: -78.6,
                pendiente_deg: 28,
                altitud_m: 1950,
                cobertura_codigo: 30,
                cobertura_nombre: "pastizal",
                etiqueta: null,
                causa: "",
                interprete: "",
                notas: "",
                version: 0,
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.includes("/api/imagenes/wayback")) {
        return new Response(
          JSON.stringify({
            lat: 0.35,
            lon: -78.7,
            capturas: [
              { fecha: "2019-09-03", resolucion_m: 0.5, proveedor: "Maxar", release_fecha: "2019-11-01", tile_url: "demo://a", recorte_url: "/demo_a.jpg" },
              { fecha: "2021-07-22", resolucion_m: 0.5, proveedor: "Maxar", release_fecha: "2021-10-01", tile_url: "demo://b", recorte_url: "/demo_b.jpg" },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.includes("/kappa")) {
        return new Response(
          JSON.stringify({ disponible: false, n_objetivo: 0, n_completados: 0, reporte: null }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (init?.method === "PUT") {
        putCalls.push({ url, body: String(init.body) });
        return new Response(
          JSON.stringify({
            punto: { id: "zb-001", etiqueta: "deslizamiento", version: 1 },
            progreso: { total: 2, etiquetados: 1, pendientes: 1 },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LabelerView campana="zonas_b2_b2z" />
        </MemoryRouter>
      </QueryClientProvider>
    );

    await waitFor(() => expect(screen.getByTestId("labeler-point-id")).toHaveTextContent("zb-001"));
    // Ceguera: nunca debe mencionar estrato ni solo_B2/solo_B2Z
    expect(document.body.textContent).not.toMatch(/solo_B2|solo_B2Z/);

    // Seleccionar causa 2 (quema) y etiquetar D -> PUT enviado
    fireEvent.keyDown(window, { key: "2" });
    fireEvent.keyDown(window, { key: "d" });

    await waitFor(() => expect(putCalls.length).toBe(1));
    expect(putCalls[0].url).toContain("/zb-001");
    expect(JSON.parse(putCalls[0].body).etiqueta).toBe("deslizamiento");
  });
});
