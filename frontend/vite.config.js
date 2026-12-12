import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import basicSsl from '@vitejs/plugin-basic-ssl'
import { readFileSync } from 'node:fs'

const pkg = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8'))

// When the API is on another origin (cloud build), open the connection and start waking the API from the HTML
// itself, before the JavaScript bundle has even downloaded. It runs only when a person opens the site.
function earlyApiWake(apiUrl) {
  const url = (apiUrl || '').replace(/\/$/, '')
  return {
    name: 'early-api-wake',
    transformIndexHtml() {
      if (!/^https:\/\//.test(url)) return []
      return [
        { tag: 'link', attrs: { rel: 'preconnect', href: url, crossorigin: '' }, injectTo: 'head-prepend' },
        { tag: 'script', children: `fetch(${JSON.stringify(url + '/api/health')},{cache:'no-store',mode:'cors'}).catch(function(){})`, injectTo: 'head' },
      ]
    },
  }
}

// The dev server proxies /api and /uploads to FastAPI, so phones on the same Wi-Fi only need
// to reach this one origin (http(s)://<mac-ip>:5173). No CORS or localhost URLs involved.
export default defineConfig(({ mode }) => {
  const env = { ...process.env, ...loadEnv(mode, process.cwd(), '') }
  const target = env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000'
  const https = env.VITE_HTTPS === 'true'
  return {
    plugins: [react(), tailwindcss(), ...(https ? [basicSsl()] : []), earlyApiWake(env.VITE_API_URL)],
    define: { __APP_VERSION__: JSON.stringify(pkg.version) },
    server: {
      host: '0.0.0.0',
      port: 5173,
      proxy: {
        '/api': { target, changeOrigin: true, ws: true },
        '/uploads': { target, changeOrigin: true },
      },
    },
    preview: { host: '0.0.0.0', port: 4173, proxy: { '/api': { target, ws: true }, '/uploads': target } },
    build: {
      chunkSizeWarningLimit: 1200,
      rollupOptions: {
        output: {
          // Only React itself is grouped (needed on every page). Everything else - charts, animation, QR decoding,
          // image export - is split per page, so a scanned QR profile or the login page never downloads chart code.
          manualChunks(id) {
            if (/node_modules\/(react|react-dom|scheduler|react-router|react-router-dom)\//.test(id)) return 'react'
          },
        },
      },
    },
  }
})
