import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true, // never move to another port: `npm run stop` clears old servers
    // Forward API calls to the FastAPI backend, so no CORS setup is needed in development.
    // FLOWBENCH_API_URL lets the e2e tests point at their own backend.
    proxy: {
      '/api': process.env.FLOWBENCH_API_URL ?? 'http://localhost:8000',
    },
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'], // e2e/ is for Playwright
  },
})
