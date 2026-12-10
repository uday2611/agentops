import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const apiOrigin = process.env.AGENTOPS_API_ORIGIN || 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: { '/api': { target: apiOrigin, ws: true }, '/healthz': apiOrigin } },
  build: { rollupOptions: { output: { manualChunks: {
    react: ['react', 'react-dom', 'react-router-dom'],
    charts: ['recharts'],
  } } } },
})
