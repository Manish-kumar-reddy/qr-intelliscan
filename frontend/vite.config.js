import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import basicSsl from '@vitejs/plugin-basic-ssl'
import { readFileSync } from 'node:fs'

const pkg = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8'))

// The dev server proxies /api and /uploads to FastAPI, so phones on the same Wi-Fi only need
// to reach this one origin (http(s)://<mac-ip>:5173). No CORS or localhost URLs involved.
export default defineConfig(({ mode }) => {
  const env = { ...process.env, ...loadEnv(mode, process.cwd(), '') }
  const target = env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000'
  const https = env.VITE_HTTPS === 'true'
  return {
    plugins: [react(), tailwindcss(), ...(https ? [basicSsl()] : [])],
    define: { __APP_VERSION__: JSON.stringify(pkg.version) },
    server: {
      host: '0.0.0.0',
      port: 5173,
      proxy: {
        '/api': { target, changeOrigin: true },
        '/uploads': { target, changeOrigin: true },
      },
    },
    preview: { host: '0.0.0.0', port: 4173, proxy: { '/api': target, '/uploads': target } },
    build: {
      chunkSizeWarningLimit: 1200,
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (id.includes('recharts') || id.includes('d3-')) return 'charts'
            if (id.includes('html5-qrcode')) return 'scanner'
            if (id.includes('node_modules')) return 'vendor'
          },
        },
      },
    },
  }
})
