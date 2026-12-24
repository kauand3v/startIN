import { defineConfig, devices } from "@playwright/test";

/**
 * The whole product in a browser: the production build in front of the real
 * backend. Only what is outside startIN is scripted (see e2e/stack.py).
 *
 *     npm run build && npm run e2e
 *
 * E2E_PYTHON names the interpreter that has the backend's dependencies.
 */
const PORT = 3100;

export default defineConfig({
  testDir: "e2e",
  outputDir: "test-results",
  // One backend, and some tests stop it or its model on purpose.
  workers: 1,
  fullyParallel: false,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    // The agents are drawn with WebGL, here without a graphics card.
    launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
  webServer: [
    {
      command: `${process.env.E2E_PYTHON ?? "python3"} e2e/stack.py`,
      url: "http://127.0.0.1:8101/",
      reuseExistingServer: false,
      timeout: 60_000,
      gracefulShutdown: { signal: "SIGTERM", timeout: 15_000 },
    },
    {
      command: "npm start",
      url: `http://127.0.0.1:${PORT}/api/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        PORT: String(PORT),
        HOSTNAME: "127.0.0.1",
        API_URL: "http://127.0.0.1:8100",
        SESSION_SECRET: "only-for-the-browser-tests-0123456789",
      },
    },
  ],
});
