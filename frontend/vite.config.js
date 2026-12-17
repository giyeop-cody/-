import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 개발 서버: /api 요청을 FastAPI 백엔드로 프록시한다.
// 배포: `npm run build` 결과(dist/)를 FastAPI가 같은 포트에서 서빙한다.
export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.VITE_BACKEND_ORIGIN || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
});
