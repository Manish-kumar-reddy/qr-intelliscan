import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { api, responseCache } from './api'

/** Fetch JSON from the API with loading/error state; optional polling for near-real-time views.
 * A page visited earlier in this tab starts from its last response (shown at once, refreshed immediately). */
export function useApi(path, { params, interval, enabled = true } = {}) {
  const key = path + JSON.stringify(params || {})
  const [data, setDataState] = useState(() => (enabled ? responseCache.get(key) ?? null : null))
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(enabled && !responseCache.has(key))
  const keyRef = useRef(key)
  keyRef.current = key

  const setData = useCallback((v) => {
    setDataState((prev) => {
      const next = typeof v === 'function' ? v(prev) : v
      if (next !== null && next !== undefined && typeof next === 'object' && !(next instanceof Response)) responseCache.set(keyRef.current, next)
      return next
    })
  }, [])

  const load = useCallback(async (silent = false) => {
    if (!enabled || !path) return
    const cached = responseCache.has(key)
    if (cached) setDataState(responseCache.get(key))
    if (!silent && !cached) setLoading(true)
    try {
      const r = await api(path, { params })
      if (keyRef.current === key) { setData(r); setError(null) }
      return r
    } catch (e) {
      if (keyRef.current === key) setError(e)
    } finally {
      if (keyRef.current === key) setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled])

  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (!interval || !enabled) return
    const t = setInterval(() => { if (document.visibilityState === 'visible') load(true) }, interval)
    return () => clearInterval(t)
  }, [interval, load, enabled])

  return { data, error, loading, reload: load, setData }
}

/** Wrap an async action with a busy flag and toast feedback. */
export function useAction() {
  const [busy, setBusy] = useState(false)
  const run = useCallback(async (fn, { success, error } = {}) => {
    setBusy(true)
    try {
      const r = await fn()
      if (success) toast.success(typeof success === 'function' ? success(r) : success)
      return r
    } catch (e) {
      toast.error(error || e.message || 'Something went wrong')
      throw e
    } finally {
      setBusy(false)
    }
  }, [])
  return [busy, run]
}

export function useDebounced(value, delay = 250) {
  const [v, setV] = useState(value)
  useEffect(() => { const t = setTimeout(() => setV(value), delay); return () => clearTimeout(t) }, [value, delay])
  return v
}

export function useNow(ms = 30000) {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => { const t = setInterval(() => setNow(new Date()), ms); return () => clearInterval(t) }, [ms])
  return now
}

export function useMediaQuery(q) {
  const [m, setM] = useState(() => window.matchMedia(q).matches)
  useEffect(() => {
    const mq = window.matchMedia(q)
    const fn = () => setM(mq.matches)
    mq.addEventListener('change', fn)
    return () => mq.removeEventListener('change', fn)
  }, [q])
  return m
}
