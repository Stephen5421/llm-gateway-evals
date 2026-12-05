import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/health': 'http://127.0.0.1:8010',
      '/stats': 'http://127.0.0.1:8010',
      '/traces': 'http://127.0.0.1:8010',
      '/v1': 'http://127.0.0.1:8010',
      '/cache': 'http://127.0.0.1:8010',
      '/reset': 'http://127.0.0.1:8010',
      '/evals': 'http://127.0.0.1:8010',
      '/redteam': 'http://127.0.0.1:8010'
    }
  }
})
