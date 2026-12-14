// The projector window. It runs outside the rest of the app: no sign-in, no menu, no private connection. Its own key
// opens the presentation of one assessment and nothing else, and the server checks that key on every request.
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, apiOrigin, assetUrl } from './api'
import { noteServerTime } from './serverClock'

export const projectorName = (id) => `qris-projector-${id}`
const slot = (id) => `qris-projector-key-${id}`

/** Trainer: open (or reuse) the projector window. Must run inside the click, or the browser blocks the window. */
export async function openProjector(id) {
  const w = window.open('', projectorName(id), 'popup,width=1280,height=720')
  if (!w) throw new Error('The browser blocked the new window. Allow pop-ups for this site, then try again.')
  let fresh = true
  try { fresh = w.location.href === 'about:blank' } catch { /* another site was opened in that window */ }
  try {
    const { key } = await api(`/api/assessments/${id}/projector`, { method: 'POST' })
    w.location.href = `${window.location.origin}/projector/${id}#k=${key}`
    w.focus()
  } catch (e) {
    if (fresh) w.close()
    throw e
  }
}

/** The key arrives after the #, which is never sent to a server. It moves to this window's storage and out of the address. */
export function takeKey(id) {
  const k = new URLSearchParams(window.location.hash.slice(1)).get('k')
  try {
    if (k) {
      sessionStorage.setItem(slot(id), k)
      window.history.replaceState(null, '', window.location.pathname)
    }
    return k || sessionStorage.getItem(slot(id))
  } catch { return k }
}

const POLL_CONNECTED_MS = 10000          // also tells the trainer that the projector is there
const POLL_MS = 3000

/** { data, status: connecting | live | offline | closed, reload }. The last picture stays while the connection is lost. */
export function useProjectorFeed(id) {
  const [key, setKey] = useState(() => takeKey(id))
  const [data, setData] = useState(null)
  const [status, setStatus] = useState(key ? 'connecting' : 'closed')
  const [socket, setSocket] = useState(false)
  const over = status === 'closed' || data?.state === 'ended'
  const latest = useRef(0)

  useEffect(() => {                       // "Open Projector View" again reuses this window with a new key
    const f = () => { const k = takeKey(id); if (k) { setKey(k); setData(null); setStatus('connecting') } }
    window.addEventListener('hashchange', f)
    return () => window.removeEventListener('hashchange', f)
  }, [id])

  const load = useCallback(async () => {
    if (!key) return
    const n = ++latest.current
    const sent = Date.now()
    const ctrl = new AbortController()
    const limit = setTimeout(() => ctrl.abort(), 15000)
    try {
      const r = await fetch(assetUrl('/api/projector'), { headers: { Authorization: `Bearer ${key}`, 'X-App-Origin': window.location.origin }, cache: 'no-store', signal: ctrl.signal })
      if (n !== latest.current) return                                       // an older answer must not replace a newer one
      if (r.status === 401) { setData(null); setStatus('closed'); return }   // no content without permission
      if (!r.ok) throw new Error(String(r.status))
      const d = await r.json()
      if (n !== latest.current) return
      noteServerTime(d.server_now, sent, Date.now())
      setData(d)
      setStatus('live')
    } catch { if (n === latest.current) setStatus((s) => (s === 'closed' ? s : 'offline')) } finally { clearTimeout(limit) }
  }, [key])

  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (over) return undefined
    const t = setInterval(load, socket && status === 'live' ? POLL_CONNECTED_MS : POLL_MS)
    return () => clearInterval(t)
  }, [load, over, socket, status])

  useEffect(() => {
    if (!key || over) return undefined
    let stopped = false
    let tries = 0
    let timer
    let ping
    let ws
    const connect = () => {
      try { ws = new WebSocket(apiOrigin().replace(/^http/, 'ws') + '/api/projector/ws') } catch { return }
      ws.onopen = () => ws.send(JSON.stringify({ type: 'auth', key }))
      ws.onmessage = (e) => {
        let m
        try { m = JSON.parse(e.data) } catch { return }
        if (m.type === 'hello') { tries = 0; setSocket(true); ping = setInterval(() => ws.readyState === 1 && ws.send('{"type":"ping"}'), 25000) }
        if (m.type === 'hello' || m.type === 'stage') load()
      }
      ws.onclose = () => {
        clearInterval(ping)
        setSocket(false)
        if (stopped) return
        load()                                                               // a refused key ends the session there
        timer = setTimeout(connect, Math.min(15000, 1000 * 2 ** tries) + Math.random() * 500)
        tries += 1
      }
    }
    connect()
    const online = () => { load(); if (ws?.readyState > 1) { clearTimeout(timer); connect() } }
    window.addEventListener('online', online)
    return () => { stopped = true; clearTimeout(timer); clearInterval(ping); window.removeEventListener('online', online); ws?.close() }
  }, [key, over, load])

  useEffect(() => { if (data?.state === 'ended') { try { sessionStorage.removeItem(slot(id)) } catch { /* private mode */ } } }, [data?.state, id])
  return { data, status, reload: load }
}
