// Realtime channel (WebSocket) with polling as the safety net.
//
// Messages are only hints: a screen that receives one reloads its data from the API. While the socket is down
// (sleeping phone, server restart, blocked network) running assessments are polled instead, so nothing depends on it.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ClipboardList, Radio } from 'lucide-react'
import { toast } from 'sonner'
import { api, apiOrigin, tokenStore } from './api'
import { useAuth } from './auth'
import { Dialog } from '../components/ui/dialog'
import { Button } from '../components/ui/primitives'

const LiveCtx = createContext({ connected: false, active: [], subscribe: () => () => {}, watch: () => () => {} })
export const useLive = () => useContext(LiveCtx)

const POLL_MS = 20000

/** An exam that is open or about to start marks the screen as busy; a finished one does not. */
let busyScreen = 0
export function useBusyScreen(on) {
  useEffect(() => {
    if (!on) return undefined
    busyScreen += 1
    return () => { busyScreen -= 1 }
  }, [on])
}

export function LiveProvider({ children }) {
  const { user } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [connected, setConnected] = useState(false)
  const [active, setActive] = useState([])
  const [choose, setChoose] = useState(null)
  const listeners = useRef(new Set())
  const watching = useRef(new Map())
  const socket = useRef(null)
  const here = useRef(location)
  here.current = location
  const activeRef = useRef(active)
  activeRef.current = active
  const ready = !!user && !user.must_change_password
  const participant = ready && ['employee', 'intern'].includes(user.role)
  const uid = user?.id

  /** Open the assessment page(s) that have started for this person, once each (again when the trainer calls). */
  const open = useCallback((items, again) => {
    const key = (a) => `qris-opened-${uid}-${a.id}`
    const fresh = items.filter((a) => a.auto_open && (again || !sessionStorage.getItem(key(a))))
    if (!fresh.length) return
    fresh.forEach((a) => sessionStorage.setItem(key(a), '1'))
    // Never pull someone away from an exam, or from the scanner of another assessment that is still running.
    const { pathname, search } = here.current
    const scanning = /^\/(scan$|a\/)/.test(pathname)
    const now = scanning && Number(new URLSearchParams(search).get('assessment'))
    const busy = busyScreen > 0 || (scanning && activeRef.current.some((a) => a.mode !== 'mobile' && (now ? a.id === now : true) && !fresh.some((f) => f.id === a.id)))
    if (busy) {
      fresh.forEach((a) => toast.info(`“${a.title}” has started`, { description: 'Finish here first, then open it from the banner or Assessments.', duration: 10000 }))
    } else if (fresh.length === 1) {
      toast.success(`“${fresh[0].title}” has started`, { description: fresh[0].mode === 'mobile' ? 'Opening your exam.' : 'Opening the scanner.' })
      navigate(fresh[0].path)
    } else setChoose(fresh)
  }, [navigate, uid])
  const openRef = useRef(open)
  openRef.current = open

  const refresh = useCallback(async () => {
    if (!participant) return
    try {
      const { items } = await api('/api/exam/active', { retry: false })
      setActive(items)
      openRef.current(items, false)
    } catch { /* offline: the next poll or the reconnect tries again */ }
  }, [participant])

  useEffect(() => {
    if (!ready) { setActive([]); setChoose(null); return undefined }
    let closed = false
    let tries = 0
    let timer
    let ping
    const connect = () => {
      const token = tokenStore.get()
      if (closed || !token) return
      let ws
      try { ws = new WebSocket(apiOrigin().replace(/^http/, 'ws') + '/api/live/ws') } catch { return }
      socket.current = ws
      ws.onopen = () => ws.send(JSON.stringify({ type: 'auth', token }))     // never in the URL, which gets logged
      ws.onmessage = (e) => {
        let m
        try { m = JSON.parse(e.data) } catch { return }
        if (m.type === 'hello') {
          tries = 0
          setConnected(true)
          if (participant) { setActive(m.active || []); openRef.current(m.active || [], false) }
          watching.current.forEach((_, id) => ws.send(JSON.stringify({ type: 'watch', assessment_id: id })))
          clearInterval(ping)
          ping = setInterval(() => ws.readyState === 1 && ws.send('{"type":"ping"}'), 25000)
        } else if (m.type === 'assessment_started') {
          setActive((x) => [...x.filter((a) => a.id !== m.assessment.id), m.assessment])
          openRef.current([m.assessment], m.again)
        }
        listeners.current.forEach((fn) => fn(m))
      }
      ws.onclose = (e) => {
        clearInterval(ping)
        setConnected(false)
        if (closed || socket.current !== ws) return
        if (e.code === 4401) { api('/api/auth/me').catch(() => {}); return } // expired: the API answer signs out
        timer = setTimeout(connect, Math.min(30000, 1000 * 2 ** tries) + Math.random() * 1000)
        tries += 1
      }
    }
    connect()
    const wake = () => {
      if (document.visibilityState !== 'visible') return
      if (!socket.current || socket.current.readyState > 1) { clearTimeout(timer); connect() }
    }
    window.addEventListener('online', wake)
    document.addEventListener('visibilitychange', wake)
    return () => {
      closed = true
      clearTimeout(timer)
      clearInterval(ping)
      window.removeEventListener('online', wake)
      document.removeEventListener('visibilitychange', wake)
      socket.current?.close()
      socket.current = null
      setConnected(false)
    }
  }, [ready, participant, uid])

  // Without the socket, look for started assessments regularly; with it, only drop the ones that have ended.
  useEffect(() => {
    if (!participant) return undefined
    const t = setInterval(() => document.visibilityState === 'visible' && refresh(), connected ? POLL_MS * 4 : POLL_MS)
    return () => clearInterval(t)
  }, [participant, connected, refresh])

  const subscribe = useCallback((fn) => { listeners.current.add(fn); return () => listeners.current.delete(fn) }, [])
  const watch = useCallback((id) => {
    const n = Number(id)
    const send = (type) => socket.current?.readyState === 1 && socket.current.send(JSON.stringify({ type, assessment_id: n }))
    watching.current.set(n, true)
    send('watch')
    return () => { watching.current.delete(n); send('unwatch') }
  }, [])
  const value = useMemo(() => ({ connected, active, refresh, subscribe, watch }), [connected, active, refresh, subscribe, watch])

  return (
    <LiveCtx.Provider value={value}>
      {children}
      <Dialog open={!!choose} onClose={() => setChoose(null)} title="Assessments have started" description="You are assigned to more than one. Choose which to open first." icon={Radio}>
        <div className="space-y-2">
          {(choose || []).map((a) => (
            <Button key={a.id} variant="secondary" size="lg" icon={ClipboardList} className="w-full justify-start" onClick={() => { setChoose(null); navigate(a.path) }}>
              <span className="truncate">{a.title}</span>
            </Button>
          ))}
        </div>
      </Dialog>
    </LiveCtx.Provider>
  )
}

/** Reload `fn` shortly after a matching message (bursts are merged). */
export function useLiveReload(match, fn, delay = 400) {
  const { subscribe } = useLive()
  const ref = useRef({ match, fn })
  ref.current = { match, fn }
  useEffect(() => {
    let t
    const off = subscribe((m) => {
      if (!ref.current.match(m)) return
      clearTimeout(t)
      t = setTimeout(() => ref.current.fn(m), delay)
    })
    return () => { clearTimeout(t); off() }
  }, [subscribe, delay])
}
