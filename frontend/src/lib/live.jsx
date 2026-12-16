// Realtime channel (WebSocket) with polling as the safety net.
//
// Messages are only hints: a screen that receives one reloads its data from the API. While the socket is down
// (sleeping phone, server restart, blocked network) running assessments are polled instead, so nothing depends on it.
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ClipboardList, Radio } from 'lucide-react'
import { toast } from 'sonner'
import { api, apiOrigin, tokenStore } from './api'
import { useAuth } from './auth'
import { leaveFullscreen, noteNavigation } from './proctor'
import { QrSessionProvider } from './qrSession'
import { Dialog } from '../components/ui/dialog'
import { Button } from '../components/ui/primitives'

const LiveCtx = createContext({ connected: false, active: [], subscribe: () => () => {}, watch: () => () => {}, lock: null, send: () => false })
export const useLive = () => useContext(LiveCtx)

const POLL_MS = 20000

/** The lock of the last visit. A refresh shows the assessment at once, also while the server is slow or the phone is
 *  offline. It only decides which page is drawn until the server has answered; the server's answer always replaces it. */
const lockKey = (uid) => `qris-lock-${uid}`
const rememberedLock = (uid) => { try { return (JSON.parse(localStorage.getItem(lockKey(uid))) || []).filter((a) => a.locked && Date.now() - a.at < 12 * 3600000) } catch { return [] } }
const rememberLock = (uid, items) => {
  const locked = items.filter((a) => a.locked).map((a) => ({ ...a, at: Date.now() }))
  try { if (locked.length) localStorage.setItem(lockKey(uid), JSON.stringify(locked)); else localStorage.removeItem(lockKey(uid)) } catch { /* private mode */ }
}

/** An exam that is open or about to start marks the screen as busy; a finished one does not. */
let busyScreen = 0
const busyChanged = () => window.dispatchEvent(new CustomEvent('qris:busy'))
export function useBusyScreen(on) {
  useEffect(() => {
    if (!on) return undefined
    busyScreen += 1
    return () => { busyScreen -= 1; busyChanged() }
  }, [on])
}

export function LiveProvider({ children }) {
  const { user } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [connected, setConnected] = useState(false)
  const [known, setKnown] = useState({ uid: null, items: [] })
  const [choose, setChoose] = useState(null)
  const [, setBusyTick] = useState(0)
  useEffect(() => { const f = () => setBusyTick((n) => n + 1); window.addEventListener('qris:busy', f); return () => window.removeEventListener('qris:busy', f) }, [])
  const listeners = useRef(new Set())
  const watching = useRef(new Map())
  const socket = useRef(null)
  const here = useRef(location)
  here.current = location
  const ready = !!user && !user.must_change_password
  const participant = ready && ['employee', 'intern'].includes(user.role)
  const uid = user?.id
  const remembered = useMemo(() => (participant ? rememberedLock(uid) : []), [participant, uid])
  const loaded = !participant || known.uid === uid        // the server has said what is running
  const active = participant && known.uid !== uid ? remembered : known.items
  const setActive = useCallback((items) => { setKnown({ uid, items }); if (participant) rememberLock(uid, items) }, [participant, uid])

  const activeRef = useRef(active)
  activeRef.current = active

  /** Open the assessment page(s) that have started for this person, once each (again when the trainer calls). */
  const open = useCallback((all, again) => {
    const items = all.filter((a) => !a.locked && !a.complete)             // locked ones are opened by the guard below
    const key = (a) => `qris-opened-${uid}-${a.id}`
    const fresh = items.filter((a) => a.auto_open && (again || !a.declined) && (again || !sessionStorage.getItem(key(a))))
    if (!fresh.length) return
    fresh.forEach((a) => sessionStorage.setItem(key(a), '1'))
    // Never pull someone away from an exam, or from the scanner of another assessment that is still running.
    const { pathname, search } = here.current
    const scanning = /^\/(scan$|[aq]\/)/.test(pathname)
    const now = scanning && Number(new URLSearchParams(search).get('assessment'))
    const busy = busyScreen > 0 || (scanning && activeRef.current.some((a) => a.mode !== 'mobile' && (now ? a.id === now : true) && !fresh.some((f) => f.id === a.id)))
    if (busy) {
      fresh.forEach((a) => toast.info(`“${a.title}” has started`, { description: 'Finish here first, then open it from the banner or Assessments.', duration: 10000 }))
    } else if (fresh.length === 1) {
      toast.success(`“${fresh[0].title}” has started`, { description: fresh[0].mode === 'mobile' ? 'Opening your exam.' : ['projector', 'board_question', 'board_letters'].includes(fresh[0].presentation) ? 'Opening your answer page.' : 'Opening the scanner.' })
      navigate(fresh[0].path)
    } else setChoose(fresh)
  }, [navigate, uid])
  const openRef = useRef(open)
  openRef.current = open

  const refresh = useCallback(async (again) => {
    if (!participant) return
    try {
      const { items } = await api('/api/exam/active', { retry: false })
      setActive(items)
      openRef.current(items, false)
      if (typeof again === 'number') openRef.current(items.filter((a) => a.id === again), true)
    } catch { /* offline: the next poll or the reconnect tries again */ }
  }, [participant, setActive])

  const refreshRef = useRef(refresh)
  refreshRef.current = refresh
  useEffect(() => { refreshRef.current() }, [participant, uid])     // do not wait for the live connection, which some networks block
  useEffect(() => {
    const f = () => refreshRef.current()
    window.addEventListener('qris:assessment-locked', f)      // the server refused another page: find out why
    return () => window.removeEventListener('qris:assessment-locked', f)
  }, [])

  // ---- staying inside the assessment. The server enforces it as well (423); this keeps the screens in step.
  const { pathname, search } = location
  const lockedOnes = participant ? active.filter((a) => a.locked) : []
  const onPage = (a) => (a.mode === 'mobile' ? pathname === a.path : pathname === '/scan' || /^\/[aq]\//.test(pathname))   // QR: the scanner and its confirmation, nothing else
  const picked = useRef(null)
  const lock = lockedOnes.find((a) => a.joined) || lockedOnes.find((a) => a.id === picked.current) || lockedOnes.find((a) => a.mode === 'mobile' && onPage(a)) || (lockedOnes.length === 1 ? lockedOnes[0] : null)
  const inside = !!lock && onPage(lock) && (lock.mode === 'mobile' || pathname !== '/scan' || new URLSearchParams(search).get('assessment') === String(lock.id))
  const visited = useRef(null)
  // Somebody writing another assessment that has no lock is not pulled out of it; they are taken over when it ends.
  const wait = busyScreen > 0 && !inside && !(lock?.joined)
  useLayoutEffect(() => {
    if (!lock || wait) { if (!lock) visited.current = null; return }
    if (inside) { visited.current = lock.id; return }
    if (visited.current === lock.id && !onPage(lock)) {
      noteNavigation(pathname)
      toast.info('Please stay in your assessment', { id: 'nav-blocked', description: 'The rest of the website opens again when you finish or leave it.' })
    } else if (visited.current !== lock.id) toast.success(`“${lock.title}” has started`, { id: 'started', description: lock.mode === 'mobile' ? 'Opening your assessment.' : ['projector', 'board_question', 'board_letters'].includes(lock.presentation) ? 'Opening your answer page.' : 'Opening the scanner.' })
    navigate(lock.path, { replace: true })
  }, [lock?.id, inside, wait, pathname, search]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!ready) { setKnown({ uid: null, items: [] }); setChoose(null); return undefined }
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
          // The message is the same for everybody: ask for this person's own state (locked, started, finished).
          refreshRef.current(m.again && m.assessment.id)
        }
        if (m.type === 'late_join') toast.info(`${m.name} joined after all`, { description: `“${m.title}” · ${m.reason}`, id: `late-${m.assessment_id}-${m.name}`, duration: 10000 })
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
  }, [ready, participant, uid, setActive])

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
    const add = (by) => { const c = (watching.current.get(n) || 0) + by; if (c > 0) watching.current.set(n, c); else watching.current.delete(n); return c }
    if (add(1) === 1) send('watch')                       // a page and the floating preview may watch the same one
    return () => { if (add(-1) <= 0) send('unwatch') }
  }, [])
  /** Send a message over the socket; false while it is down. */
  const send = useCallback((m) => { if (socket.current?.readyState !== 1) return false; socket.current.send(JSON.stringify(m)); return true }, [])
  const lockId = lock && !wait ? lock.id : null
  // Entering full screen needs a tap: the page's own cover asks for it (lib/proctor.js). It always ends with the lock.
  const qrLock = lock?.mode === 'qr' && !!lockId
  useEffect(() => {
    if (!qrLock) return undefined
    return () => leaveFullscreen()
  }, [qrLock])
  const lockRef = useRef(null)
  lockRef.current = lockId ? lock : null
  const value = useMemo(() => ({ connected, active, loaded, refresh, subscribe, watch, send, lock: lockRef.current, inside }), [connected, active, loaded, refresh, subscribe, watch, send, lockId, lock?.joined, inside]) // eslint-disable-line react-hooks/exhaustive-deps
  const several = lockedOnes.length > 1 && !lock && !wait ? lockedOnes : null

  return (
    <LiveCtx.Provider value={value}>
      <QrSessionProvider>{children}</QrSessionProvider>
      <Dialog open={!!(several || choose)} onClose={() => !several && setChoose(null)} title="Assessments have started" description="You are assigned to more than one. Choose which to open first." icon={Radio}>
        <div className="space-y-2">
          {(several || choose || []).map((a) => (
            <Button key={a.id} variant="secondary" size="lg" icon={ClipboardList} className="w-full justify-start" onClick={() => { picked.current = a.id; setChoose(null); navigate(a.path) }}>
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
