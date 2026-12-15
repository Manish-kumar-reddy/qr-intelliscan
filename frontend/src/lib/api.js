// Thin fetch wrapper: JWT auth, consistent errors, request ids, timeouts, safe retries and file downloads.
import { noteApiError, reportClientError, reportRecovery } from './monitor'

const BASE = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')
const TOKEN_KEY = 'qris-token'

/** The projector window has its own key (lib/projector.js) and never uses the sign-in of the person who opened it. */
export const IS_PROJECTOR = window.location.pathname.startsWith('/projector/')

/** Last response per GET key, kept in memory only for this tab (never written to storage) so a page you return to
 * shows instantly while it refreshes. Emptied whenever the signed-in user changes or signs out. */
export const responseCache = new Map()

export const tokenStore = {
  get: () => (IS_PROJECTOR ? null : localStorage.getItem(TOKEN_KEY)),
  set: (t) => { responseCache.clear(); localStorage.setItem(TOKEN_KEY, t) },
  clear: () => { responseCache.clear(); localStorage.removeItem(TOKEN_KEY) },
}

export class ApiError extends Error {
  constructor(message, status, data, requestId) {
    super(message)
    this.status = status
    this.data = data || {}
    this.requestId = requestId || data?.request_id || null
  }
}

/** Absolute URL for API-served assets such as QR images and uploads. */
export const assetUrl = (path) => (path ? (/^https?:/.test(path) ? path : BASE + path) : null)

/** Origin of the API: the page's own origin, or the separate API host of the cloud build. */
export const apiOrigin = () => BASE || window.location.origin

/** Random id sent as X-Request-ID so a user's error, the server log and the incident can be matched. */
export function newRequestId() {
  const a = new Uint8Array(8)
  crypto.getRandomValues(a)
  return 'web-' + [...a].map((b) => b.toString(16).padStart(2, '0')).join('')
}

function headers(extra = {}, rid) {
  const h = { 'X-App-Origin': window.location.origin, 'X-Request-ID': rid, ...extra }
  const t = tokenStore.get()
  if (t) h.Authorization = `Bearer ${t}`
  return h
}

async function handle(res, rid) {
  if (res.ok) return res
  let data = {}
  try { data = await res.clone().json() } catch { /* non-JSON (e.g. a proxy error page) */ }
  const requestId = res.headers.get('x-request-id') || data.request_id || rid
  const message = typeof data.detail === 'string' ? data.detail : res.status >= 500
    ? `The server encountered an error. Please try again. (Reference ${requestId})` : `Request failed (${res.status})`
  if (res.status === 403 && data.reason === 'password_change_required') {
    window.dispatchEvent(new CustomEvent('qris:password-change'))
  }
  if (res.status === 423 && data.reason === 'assessment_locked') window.dispatchEvent(new CustomEvent('qris:assessment-locked'))
  if (res.status === 401 && tokenStore.get()) {
    tokenStore.clear()
    window.dispatchEvent(new CustomEvent('qris:unauthorized'))
  }
  if (res.status >= 400 && res.status !== 401 && res.status !== 423) noteApiError({ path: new URL(res.url, window.location.href).pathname, status: res.status, request_id: requestId, message })
  throw new ApiError(message, res.status, data, requestId)
}

// Only GET requests are retried automatically: they are read-only, so repeating them is safe. Writes
// (POST/PATCH/DELETE) are never repeated here - an attendance scan, answer or booking must not be sent twice.
const RETRY_STATUS = new Set([502, 503, 504])
const RETRY_DELAYS = [400, 1200]                 // bounded: at most 2 retries, growing delay + jitter
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
// Never report the reporter. An exam keeps working offline and says so itself, so its calls are not incidents.
const SILENT = ['/api/support/client-errors', '/api/exam/']

// Cold starts: a free cloud instance sleeps when idle and needs up to a minute to wake. Requests slower than
// SLOW_MS raise a 'qris:waking' event so the UI can say so (see WakeNotice) instead of looking frozen.
const SLOW_MS = 1500
let slowCount = 0
const emitWaking = () => window.dispatchEvent(new CustomEvent('qris:waking', { detail: slowCount > 0 }))

/** Wake the API as early as possible (called once at start-up; harmless if it is already awake). */
export function wakeServer() {
  fetch(BASE + '/api/health', { cache: 'no-store' }).catch(() => {})
}

async function once(url, { method, body, form, signal, timeout }) {
  const rid = newRequestId()
  const ctrl = new AbortController()
  let timedOut = false
  let slow = false
  const slowTimer = setTimeout(() => { slow = true; slowCount += 1; emitWaking() }, SLOW_MS)
  const timer = setTimeout(() => { timedOut = true; ctrl.abort() }, timeout)
  const onAbort = () => ctrl.abort()
  signal?.addEventListener('abort', onAbort)
  try {
    const res = await fetch(url, {
      method, signal: ctrl.signal,
      headers: headers(form ? {} : body !== undefined ? { 'Content-Type': 'application/json' } : {}, rid),
      body: form || (body !== undefined ? JSON.stringify(body) : undefined),
    })
    return { res, rid }
  } catch (e) {
    if (signal?.aborted) throw e                 // cancelled by the caller: not a failure
    return { failure: timedOut ? 'timeout' : 'network', rid }
  } finally {
    clearTimeout(timer)
    clearTimeout(slowTimer)
    if (slow) { slowCount -= 1; emitWaking() }
    signal?.removeEventListener('abort', onAbort)
  }
}

export async function api(path, { method = 'GET', body, form, params, signal, timeout, retry } = {}) {
  let url = BASE + path
  if (params) {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''))
    if ([...qs].length) url += (url.includes('?') ? '&' : '?') + qs
  }
  const canRetry = retry ?? method === 'GET'
  // Generous limits: AI generation and Google imports can legitimately take a while.
  const limit = timeout ?? (method === 'GET' ? 45000 : 180000)
  const silent = SILENT.some((p) => path.startsWith(p))
  let attempt = 0
  let r
  for (;;) {
    r = await once(url, { method, body, form, signal, timeout: limit })
    const transient = r.failure || RETRY_STATUS.has(r.res.status)
    if (!transient || !canRetry || attempt >= RETRY_DELAYS.length) break
    await sleep(RETRY_DELAYS[attempt] + Math.random() * 250)
    attempt += 1
  }
  if (!silent && attempt > 0) {
    const ok = !r.failure && !RETRY_STATUS.has(r.res.status)
    reportRecovery({ api_path: path, method, attempts: attempt + 1, outcome: ok ? 'recovered' : 'gave_up',
      message: ok ? 'Request succeeded after retrying' : `Still failing after ${attempt + 1} attempts` })
  }
  if (r.failure) {
    noteApiError({ path, status: 0, request_id: r.rid, message: r.failure })
    if (!silent) reportClientError({ kind: r.failure, api_path: path, method, request_id: r.rid,
      message: r.failure === 'timeout' ? `No answer within ${Math.round(limit / 1000)} s` : 'Network request failed' })
    throw new ApiError(r.failure === 'timeout'
      ? 'The server is taking too long to answer. Please try again in a moment.'
      : typeof navigator !== 'undefined' && navigator.onLine === false ? 'You are offline. Check the Wi-Fi or mobile data, then try again.'
        : 'No answer from the server. It may be busy or restarting. Please try again in a moment.', 0, { reason: r.failure }, r.rid)
  }
  const res = r.res
  // Our API stamps every response with X-Request-ID and records its own 5xx errors. A 5xx without it came from a
  // proxy or gateway (backend down or restarting) - only the browser can see that, so report it.
  if (!silent && res.status >= 500 && !res.headers.get('x-request-id')) {
    reportClientError({ kind: 'api', api_path: path, method, status: res.status, request_id: r.rid,
      message: `HTTP ${res.status} from a proxy or gateway` })
  }
  await handle(res, r.rid)
  if (res.status === 204) return null
  const type = res.headers.get('content-type') || ''
  return type.includes('application/json') ? res.json() : res
}

/** Authenticated download of a file (CSV, PNG). */
export async function download(path, filename, opts = {}) {
  const res = await api(path, opts)
  const blob = await res.blob()
  saveBlob(blob, filename)
}

export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

export async function downloadUrl(url, filename) {
  const res = await fetch(assetUrl(url))
  if (!res.ok) throw new ApiError('Download failed', res.status)
  saveBlob(await res.blob(), filename)
}
