// End-to-end tests in the installed Microsoft Edge (no browser download). They start their own
// backend (:8099) and frontend (:5199) on small generated demo data and a copy of workflows/, so
// they don't clash with `npm run dev` or touch your files. Run with `npm run e2e`.
import { resolve } from 'node:path'

import { defineConfig } from '@playwright/test'

const here = import.meta.dirname
const results = resolve(here, 'e2e-results')
const API_PORT = 8099
const WEB_PORT = 5199

export default defineConfig({
  testDir: 'e2e',
  outputDir: resolve(results, 'artifacts'),
  timeout: 60_000,
  expect: { timeout: 15_000 },
  workers: 1,
  reporter: [['list'], ['html', { outputFolder: resolve(results, 'report'), open: 'never' }]],
  use: {
    channel: 'msedge',
    baseURL: `http://localhost:${WEB_PORT}`,
    // A 1366×768 laptop screen minus the browser's own bars.
    viewport: { width: 1366, height: 657 },
    locale: 'en-US',
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: `node e2e/prepare.mjs && uv run --directory ../backend uvicorn app.main:app --port ${API_PORT}`,
      url: `http://localhost:${API_PORT}/api/health`,
      env: {
        FLOWBENCH_DATA_DIR: resolve(results, 'data'),
        FLOWBENCH_WORKFLOWS_DIR: resolve(results, 'workflows'),
      },
      reuseExistingServer: false,
      timeout: 180_000,
    },
    {
      // --bypass-lock: allowed next to your own `npm run dev`; this one has its own port and backend.
      command: `npx vite --port ${WEB_PORT} --strictPort --bypass-lock`,
      url: `http://localhost:${WEB_PORT}`,
      env: { FLOWBENCH_API_URL: `http://localhost:${API_PORT}` },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
})
