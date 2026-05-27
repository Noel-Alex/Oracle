import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8010',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://localhost:8010',
        ws: true,
        changeOrigin: true,
      },
    },
    host: '0.0.0.0',
    allowedHosts: ['localhost', '127.0.0.1', 'fedora', '0.0.0.0', '::1', '*.ts.net'],
    cors: true,
  },
})
