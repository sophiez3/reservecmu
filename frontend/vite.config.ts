import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // dev: api.ts calls /api; forward it to the FastAPI backend with the /api prefix removed,
  // so it works with any backend version (the backend also accepts /api itself, which Vercel uses)
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8000', rewrite: (path) => path.replace(/^\/api/, '') } } },
})
