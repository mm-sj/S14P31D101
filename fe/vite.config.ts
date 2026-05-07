import path from "path"
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// 로컬 BE 테스트할 때만 : VITE_LOCAL=true npm run dev   # localhost:8000 으로 연결
// 평소 (Jetson 연결) : npm run dev   # 192.168.100.230:8000 으로 연결 (팀원과 동일)

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const isLocal = mode === 'development' && process.env.VITE_LOCAL === 'true';
  const apiTarget = isLocal ? 'http://localhost:8000' : 'http://192.168.100.230:8000';
  const wsTarget  = isLocal ? 'ws://localhost:8000'  : 'ws://192.168.100.230:8000';

  return {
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
      host: '0.0.0.0',
      proxy: {
        '/api': {
          target: apiTarget,
          changeOrigin: true,
        },
        '/health': {
          target: apiTarget,
          changeOrigin: true,
        },
        '/ws': {
          target: wsTarget,
          ws: true,
        },
      },
    },
  };
});
