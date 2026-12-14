// Browser-side error detection. Reports are sanitized again on the server; here we only send what is needed to
// find a bug (message, stack, page path, API path, request id, app version) - never form contents or tokens.
const BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')
export const APP_VERSION = typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : 'dev' // eslint-disable-line no-undef

const recent = new Map()          // fingerprint -> last sent (ms): the same error is sent at most once a minute
const sentTimes = []              // at most 15 reports per minute per tab (the server also rate-limits)
const DEDUPE_MS = 60000

const clip = (s, n) => (s == null ? undefined : String(s).slice(0, n))
// Strip query strings and long ids from paths: /e/abc123token -> /e/:token
const cleanPath = (p) => (p ? String(p).split(/[?#]/)[0].replace(/\/[A-Za-z0-9_-]{16,}/g, '/:token').replace(/\/\d+(?=\/|$)/g, '/:id') : undefined)

function token() {
  if (window.location.pathname.startsWith('/projector/')) return null       // has no sign-in (lib/projector.js)
  try { return localStorage.getItem('qris-token') } catch { return null }
}

function send(payload) {
  const now = Date.now()
  while (sentTimes.length && now - sentTimes[0] > 60000) sentTimes.shift()
  if (sentTimes.length >= 15) return
  const key = [payload.kind, payload.api_path, payload.status, (payload.message || '').slice(0, 120), payload.outcome].join('|')
  if (now - (recent.get(key) || 0) < DEDUPE_MS) return
  recent.set(key, now)
  sentTimes.push(now)
  const body = JSON.stringify({ ...payload, page: cleanPath(window.location.pathname), app_version: APP_VERSION })
  const h = { 'Content-Type': 'application/json' }
  const t = token()
  if (t) h.Authorization = `Bearer ${t}`
  // keepalive lets the report finish even if the page is being reloaded by the recovery screen
  fetch(BASE + '/api/support/client-errors', { method: 'POST', headers: h, body, keepalive: body.length < 60000 }).catch(() => {})
}

export function reportClientError({ kind, message, stack, component_stack, api_path, method, status, request_id }) {
  try {
    send({ kind, message: clip(message, 2000) || kind, stack: clip(stack, 8000), component_stack: clip(component_stack, 4000),
      api_path: clip(cleanPath(api_path), 300), method: clip(method, 8), status, request_id: clip(request_id, 40) })
  } catch { /* reporting must never break the app */ }
}

export function reportRecovery({ api_path, method, attempts, outcome, message }) {
  try {
    send({ kind: 'recovery', api_path: clip(cleanPath(api_path), 300), method, attempts: Math.min(attempts || 1, 10), outcome, message: clip(message, 400) })
  } catch { /* ignore */ }
}

let installed = false
/** window.onerror + unhandled promise rejections (the React ErrorBoundary covers render errors). */
export function installGlobalErrorHandlers() {
  if (installed) return
  installed = true
  window.addEventListener('error', (e) => {
    if (!e.error && !e.message) return                       // resource load errors (img/script 404) carry no message
    if (/ResizeObserver loop/.test(e.message || '')) return  // benign browser warning
    reportClientError({ kind: 'script', message: e.message || String(e.error), stack: e.error?.stack })
  })
  window.addEventListener('unhandledrejection', (e) => {
    const r = e.reason
    if (r?.name === 'AbortError') return
    if (r?.name === 'ApiError' || (r && typeof r.status === 'number')) return   // API failures are reported in api.js
    reportClientError({ kind: 'script', message: `Unhandled promise rejection: ${r?.message || String(r)}`, stack: r?.stack })
  })
}

// The last few failed API calls (path, status, request id only) - attached to a ticket's diagnostics so support
// staff can find the matching server log lines. Never request or response bodies.
const lastErrors = []
export function noteApiError({ path, status, request_id, message }) {
  lastErrors.push({ path: cleanPath(path), status, request_id, error: clip(message, 160), at: new Date().toISOString() })
  if (lastErrors.length > 5) lastErrors.shift()
}

/** Sanitized technical context for a ticket: shown to the user before it is sent. */
export function collectDiagnostics(extra = {}) {
  const ua = navigator.userAgent
  const browser = (ua.match(/(Edg|OPR|Chrome|CriOS|Firefox|FxiOS|Version)\/[\d.]+/)?.[0] || 'Browser').replace('Version', 'Safari') +
    (/(iPhone|iPad|Android|Mobile)/.exec(ua)?.[0] ? ` · ${/(iPhone|iPad|Android|Mobile)/.exec(ua)[0]}` : /Mac OS X/.test(ua) ? ' · macOS' : /Windows/.test(ua) ? ' · Windows' : '')
  const last = lastErrors[lastErrors.length - 1]
  return {
    page: cleanPath(extra.page || window.location.pathname), app_version: APP_VERSION, browser,
    screen: `${window.innerWidth}×${window.innerHeight}`, online: navigator.onLine,
    ...(last ? { request_id: last.request_id, status: last.status, path: last.path, error: last.error } : {}),
    ...(lastErrors.length ? { recent_errors: lastErrors.map(({ path, status, request_id }) => ({ path, status, request_id })) } : {}),
  }
}
