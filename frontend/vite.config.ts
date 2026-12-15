import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the browser talks to Vite, which forwards /api to the backend.
// Same origin, so no CORS setup is needed. Point elsewhere with AEGIS_API_PROXY.
const apiTarget = process.env.AEGIS_API_PROXY ?? 'http://127.0.0.1:8000'
// The API, plus its docs pages so the footer's "API reference" link works in development too.
const backendProxy = Object.fromEntries(['/api', '/docs', '/openapi.json'].map((path) => [path, { target: apiTarget }]))

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: backendProxy,
  },
  preview: {
    port: 4173,
    proxy: backendProxy,
  },
})
