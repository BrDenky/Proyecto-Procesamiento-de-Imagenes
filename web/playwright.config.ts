import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  retries: 0,
  timeout: 45_000,
  expect: {
    timeout: 10_000,
    toHaveScreenshot: {
      maxDiffPixelRatio: 0.002,
      animations: "disabled",
    },
  },
  use: {
    baseURL: "http://127.0.0.1:8011",
    trace: "on-first-retry",
    viewport: { width: 1366, height: 820 },
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1366, height: 820 },
      },
    },
  ],
  webServer: {
    command:
      "..\\.venv\\Scripts\\python.exe -m uvicorn deslizamientos.api.main:create_app --factory --host 127.0.0.1 --port 8011",
    url: "http://127.0.0.1:8011/api/estado",
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
    env: {
      DESLIZAMIENTOS_DEMO: "1",
    },
  },
});
