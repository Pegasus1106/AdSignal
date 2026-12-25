import { defineConfig, devices } from "@playwright/test";

/**
 * Browser delivery tests. They run against a throwaway SQLite backend on port 8001
 * and a Vite server on port 5174, with test-only keys and GTM disabled, so they
 * never touch the dev database or a real GA4 property.
 */
const API_PORT = 8001;
const WEB_PORT = 5174;
export const E2E_KEYS = {
  northwind_outdoor: "e2e-sf-northwind",
  lumen_beauty: "e2e-sf-lumen",
  kestrel_books: "e2e-sf-kestrel",
};

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["json", { outputFile: "test-results/e2e-results.json" }]],
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
  },
  webServer: [
    {
      command:
        `rm -f e2e.sqlite3 && DATABASE_URL=sqlite:///./e2e.sqlite3 ` +
        `ADSIGNAL_API_KEYS_FILE=../frontend/e2e/api_keys.e2e.yaml ` +
        `ADSIGNAL_CORS_ORIGINS=http://127.0.0.1:${WEB_PORT} ` +
        `.venv/bin/uvicorn adsignal.api.main:app --host 127.0.0.1 --port ${API_PORT}`,
      cwd: "../backend",
      url: `http://127.0.0.1:${API_PORT}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      // --bypass-lock: allow this test server (own port) to run next to a normal `npm run dev`.
      command: `npx vite --port ${WEB_PORT} --strictPort --bypass-lock`,
      url: `http://127.0.0.1:${WEB_PORT}`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        VITE_API_BASE_URL: `http://127.0.0.1:${API_PORT}`,
        VITE_STOREFRONT_KEYS: JSON.stringify(E2E_KEYS),
        VITE_GTM_ID: "",
      },
    },
  ],
});
