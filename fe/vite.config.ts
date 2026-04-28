import path from "path"
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
  ],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    proxy: {
      // REST API → 백엔드
      '/api': {
        target: 'http://192.168.100.230:8000',
        changeOrigin: true,
      },
      // 헬스체크
      '/health': {
        target: 'http://192.168.100.230:8000',
        changeOrigin: true,
      },
      // WebSocket
      '/ws': {
        target: 'ws://192.168.100.230:8000',
        ws: true,
      },
    },
  },
})
