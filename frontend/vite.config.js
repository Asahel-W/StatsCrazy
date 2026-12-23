import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const proxy = {
    '/graphql': {
      target: env.GRAPHQL_PROXY_TARGET || 'http://127.0.0.1:8000',
      changeOrigin: true,
    },
    '/api': {
      target: env.GRAPHQL_PROXY_TARGET || 'http://127.0.0.1:8000',
      changeOrigin: false,
    },
  }

  return {
    plugins: [react()],
    server: {
      proxy,
      watch: { usePolling: env.FRONTEND_WATCH_POLLING === 'true' },
    },
    preview: { proxy },
  }
})
