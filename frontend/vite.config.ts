import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The dev server sends /api/* to FastAPI. The browser sees one origin,
// so FastAPI needs no CORS setup.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: process.env.VITE_API_TARGET ?? 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
