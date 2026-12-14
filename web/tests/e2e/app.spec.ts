import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("Aplicación web Deslizamientos Cotacachi (E2E + WCAG 2.2 AA)", () => {
  test("Explorar: abrir, seleccionar parroquia como área, filtrar, cambiar par, exportar y enlace de vista", async ({
    page,
  }) => {
    await page.goto("/explorar");
    await expect(page.getByText("Deslizamientos")).toBeVisible();
    await expect(page.getByTestId("filter-count-badge")).toBeVisible();

    // Cambiar de par desde la línea de tiempo
    await page.getByRole("button", { name: "2020→2021" }).click();
    await expect(page).toHaveURL(/par=2020-2021/);

    // Abrir paleta de comandos Ctrl+K y elegir parroquia Apuela como área
    await page.keyboard.press("Control+k");
    const cmdInput = page.getByPlaceholder(/Coordenadas/);
    await expect(cmdInput).toBeVisible();
    await cmdInput.fill("Apuela");
    await page.getByRole("button", { name: /Apuela/ }).first().click();

    // El inspector de área debe aparecer con resumen inmediato
    await expect(page.getByRole("heading", { name: "Área seleccionada" })).toBeVisible();
    await expect(page.getByText("Superficie del área")).toBeVisible();

    // Abrir diálogo de exportación y verificar descarga GeoJSON
    await page.getByRole("button", { name: "Exportar" }).first().click();
    await page.getByRole("radio", { name: "GeoJSON" }).click();
    const downloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: /Descargar \.geojson/ }).click();
    const dl = await downloadPromise;
    expect(dl.suggestedFilename()).toContain(".geojson");
  });

  test("Validar: campañas, ceguera, etiquetar 3 puntos con teclado (D/N/I) y deshacer (Z)", async ({
    page,
  }) => {
    await page.goto("/validar");
    await expect(page.getByRole("heading", { name: /Validación por fotointerpretación/ })).toBeVisible();

    // Abrir campaña B2 vs B2Z
    await page.locator("article", { hasText: "B2 vs B2Z" }).getByRole("button").click();
    await expect(page).toHaveURL(/\/validar\/zonas_b2_b2z/);

    const idEl = page.getByTestId("labeler-point-id");
    await expect(idEl).toBeVisible();
    const firstId = (await idEl.textContent())?.trim();
    expect(firstId).toMatch(/^zb-\d+/);

    // Garantía de ceguera en DOM
    const bodyText = await page.locator("body").innerText();
    expect(bodyText).not.toContain("solo_B2Z");
    expect(bodyText).not.toContain("solo_B2");

    // Etiquetar 3 puntos con teclado D, N, I y luego deshacer con Z
    await page.keyboard.press("d");
    await expect(idEl).not.toHaveText(firstId!);
    const secondId = (await idEl.textContent())?.trim();
    await page.keyboard.press("n");
    await expect(idEl).not.toHaveText(secondId!);
    const thirdId = (await idEl.textContent())?.trim();
    await page.keyboard.press("i");
    await expect(idEl).not.toHaveText(thirdId!);

    // Deshacer el último
    await page.keyboard.press("z");
    await expect(idEl).toHaveText(thirdId!);
  });

  test("Resultados y Datos y método: todas las secciones cargan y «Ver en el mapa» navega", async ({
    page,
  }) => {
    await page.goto("/resultados");
    await expect(page.getByRole("heading", { name: "Resultados" })).toBeVisible();
    await page.getByRole("tab", { name: /Contraste SNGR/ }).click();
    await expect(page.getByText(/Prueba exacta de Fisher/)).toBeVisible();
    await page.getByRole("tab", { name: /B2 vs B2Z/ }).click();
    await page.getByRole("tab", { name: /Serie temporal/ }).click();
    await page.getByRole("tab", { name: /Zonificación/ }).click();

    await page.goto("/datos");
    await expect(page.getByRole("heading", { name: "Datos y método" })).toBeVisible();
    await page.getByRole("tab", { name: /Cobertura/ }).click();
    await page.getByRole("tab", { name: /Precipitación/ }).click();
    await page.getByRole("tab", { name: /Fuentes/ }).click();
    await expect(page.getByRole("cell", { name: /Susceptibilidad IIGE/ })).toBeVisible();
    await page.getByRole("tab", { name: /Metodología/ }).click();
    await expect(page.getByText(/Olofsson/).first()).toBeVisible();

    // «Ver en el mapa» desde Datos -> Explorar
    await page.getByRole("tab", { name: /Zonificación/ }).click();
    await page.getByRole("button", { name: /Ver zonas en el mapa/ }).click();
    await expect(page).toHaveURL(/\/explorar.*capas=zonas/);
  });

  test("Accesibilidad WCAG 2.2 AA (0 violaciones serias/críticas) en tema oscuro Basalto y claro Caliza", async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    const routes = ["/explorar", "/validar", "/resultados", "/datos"];

    for (const theme of ["dark", "light"] as const) {
      for (const route of routes) {
        await page.goto(route);
        await page.evaluate((t) => {
          document.documentElement.dataset.theme = t;
        }, theme);
        await page.waitForTimeout(250);

        const results = await new AxeBuilder({ page })
          .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
          .exclude(".maplibregl-canvas")
          .analyze();

        const serious = results.violations.filter(
          (v) => v.impact === "serious" || v.impact === "critical"
        );
        expect(
          serious,
          `Violaciones axe en ${route} (${theme}): ${JSON.stringify(serious.map((s) => ({ id: s.id, help: s.help, nodes: s.nodes.length })))}`
        ).toEqual([]);
      }
    }
  });
});
