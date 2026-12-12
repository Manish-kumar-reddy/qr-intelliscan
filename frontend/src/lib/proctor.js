// Detects that the exam page was hidden, left, or lost full screen, and reports it reliably.
//
// - One absence is one incident with one id, however many browser events it fires (blur + visibilitychange + ...).
// - Each incident is sent at once with sendBeacon (which survives a closing page), kept in storage, and sent again with
//   the next heartbeat until the server has confirmed it. The server ignores repeats by id, so nothing counts twice.
// - The browser cannot tell a tab switch from another app or a locked screen, and never knows what was opened.
import { useCallback, useEffect, useRef, useState } from 'react'
import { apiOrigin, newRequestId } from './api'
import { serverNow, timedApi } from './serverClock'

const RANK = { focus_lost: 1, fullscreen_exit: 2, page_left: 3, page_hidden: 4 }
const read = (store, key, fallback) => { try { return JSON.parse(store.getItem(key)) ?? fallback } catch { return fallback } }
const write = (store, key, v) => { try { v == null ? store.removeItem(key) : store.setItem(key, JSON.stringify(v)) } catch { /* private mode */ } }
const uid = () => `${Date.now().toString(36)}-${newRequestId().slice(4)}`
const wire = (e) => ({ uid: e.uid, kind: e.kind, ago_ms: Math.max(0, Date.now() - e.start), duration_ms: e.duration ?? null })

export const inFullscreen = () => !!(document.fullscreenElement || document.webkitFullscreenElement)
export const fullscreenSupported = () => !!(document.documentElement.requestFullscreen || document.documentElement.webkitRequestFullscreen)
export async function enterFullscreen() {
  const el = document.documentElement
  try { await (el.requestFullscreen ? el.requestFullscreen({ navigationUI: 'hide' }) : el.webkitRequestFullscreen?.()) } catch { /* refused: the page shows the button again */ }
}
export const leaveFullscreen = () => { if (inFullscreen()) (document.exitFullscreen || document.webkitExitFullscreen)?.call(document)?.catch?.(() => {}) }

/** Incidents of one attempt. Framework-free so it keeps working while React is unmounting. */
class Monitor {
  constructor({ attemptId, tab, key, fullscreen, send }) {
    Object.assign(this, { attemptId, tab, key, fullscreen, send })
    this.store = `qris-events-${attemptId}`
    this.queue = read(localStorage, this.store, [])
    this.current = null
    this.leaving = false
    this.on = []
    this.listen(document, 'visibilitychange', () => (document.visibilityState === 'hidden' ? !this.leaving && this.begin('page_hidden') : this.back()))
    this.listen(window, 'pagehide', () => { this.leaving = true; this.begin('page_left') })
    this.listen(window, 'pageshow', () => { this.leaving = false; this.back() })
    this.listen(document, 'freeze', () => this.begin('page_hidden'))
    this.listen(window, 'blur', () => { clearTimeout(this.blurT); this.blurT = setTimeout(() => { if (document.visibilityState === 'visible' && !document.hasFocus()) this.begin('focus_lost') }, 400) })
    this.listen(window, 'focus', () => { clearTimeout(this.blurT); this.back() })
    const fs = () => (inFullscreen() ? this.back() : this.fullscreen && this.begin('fullscreen_exit'))
    this.listen(document, 'fullscreenchange', fs)
    this.listen(document, 'webkitfullscreenchange', fs)
  }

  listen(target, type, fn) { target.addEventListener(type, fn); this.on.push(() => target.removeEventListener(type, fn)) }

  begin(kind) {
    if (this.current) {
      if (RANK[kind] <= RANK[this.current.kind]) return
      this.current.kind = kind                       // a stronger signal of the same absence
    } else this.current = { uid: uid(), kind, start: Date.now() }
    this.keep(this.current)
    this.beacon([this.current])
  }

  back() {
    const c = this.current
    if (!c || document.visibilityState !== 'visible' || (c.kind === 'focus_lost' && !document.hasFocus())
      || (c.kind === 'fullscreen_exit' && !inFullscreen())) return
    c.duration = Date.now() - c.start
    this.current = null
    this.keep(c)
    this.send()
  }

  keep(e) { this.queue = [...this.queue.filter((x) => x.uid !== e.uid), { ...e }]; write(localStorage, this.store, this.queue.slice(-100)) }

  confirm(sent) {                                     // remove what the server has, unless it changed meanwhile
    this.queue = this.queue.filter((x) => !sent.some((s) => s.uid === x.uid && s.duration === x.duration && s.kind === x.kind))
    write(localStorage, this.store, this.queue.length ? this.queue : null)
  }

  beacon(events) {
    const url = `${apiOrigin()}/api/exam/report`
    const body = JSON.stringify({ key: this.key, tab: this.tab, events: events.map(wire) })
    // Plain text: no CORS preflight, which a closing page could not complete.
    if (!navigator.sendBeacon?.(url, body)) fetch(url, { method: 'POST', body, keepalive: true }).catch(() => {})
  }

  stop({ left = false } = {}) {
    if (left) this.begin('page_left')
    clearTimeout(this.blurT)
    this.on.forEach((off) => off())
    this.on = []
  }
}

/** Unsent incidents of an earlier page of this attempt; the open one ended now (we are back). */
function carriedOver(attemptId) {
  return read(localStorage, `qris-events-${attemptId}`, []).map((e) => ({ ...e, duration: e.duration ?? Date.now() - e.start }))
}

/**
 * Joins an attempt and monitors it while mounted.
 * strict (mobile exam): leaving this screen inside the app counts as leaving the page.
 */
export function useProctor(aid, { strict = false } = {}) {
  const [exam, setExam] = useState(null)               // the join answer, merged with every later server state
  const [error, setError] = useState(null)
  const [online, setOnline] = useState(navigator.onLine)
  const [otherTab, setOtherTab] = useState(false)
  const mon = useRef(null)
  const tab = useRef(null)
  const busy = useRef(null)
  const missed = useRef(false)
  if (!tab.current) tab.current = uid()

  const apply = useCallback((state) => {
    setExam((x) => ({ ...(x || {}), ...state }))
    if (state.attempt && state.attempt.status !== 'in_progress') {
      mon.current?.stop()
      mon.current = null
      write(localStorage, `qris-events-${state.attempt.id}`, null)
    }
  }, [])

  /** One place for what every exam call can answer. Returns true when the error was understood. */
  const failed = useCallback((e) => {
    if (e.data?.exam) { apply(e.data.exam); return true }
    if (e.data?.reason === 'other_tab') { setOtherTab(true); mon.current?.stop(); mon.current = null; return true }
    if (e.status === 0 || e.status >= 500) { missed.current = true; setOnline(false); return true }
    return false
  }, [apply])

  const beat = useCallback(async () => {
    const m = mon.current                             // null when monitoring is off: the state is still refreshed
    if (busy.current) return
    const sent = (m?.queue || []).map((x) => ({ ...x }))
    busy.current = true
    try {
      const r = await timedApi(`/api/exam/${aid}/heartbeat`, { method: 'POST', timeout: 15000, body: {
        tab: tab.current, visible: document.visibilityState === 'visible' && !m?.current, open_uids: m?.current ? [m.current.uid] : [], late: missed.current, events: sent.slice(0, 100).map(wire) } })
      m?.confirm(sent)
      missed.current = false
      setOnline(true)
      apply(r)
    } catch (e) { failed(e) } finally {
      busy.current = false
      if (mon.current && mon.current.queue.some((x) => x.duration != null && !sent.some((s) => s.uid === x.uid && s.duration === x.duration)) && !missed.current) setTimeout(() => beatRef.current(), 50)
    }
  }, [aid, apply, failed])
  const beatRef = useRef(beat)
  beatRef.current = beat

  const join = useCallback(async () => {
    setError(null)
    try {
      const known = read(sessionStorage, `qris-attempt-${aid}`, null)
      const carried = known ? carriedOver(known) : []
      const r = await timedApi(`/api/exam/${aid}/join`, { method: 'POST', body: { tab: tab.current, touch_points: navigator.maxTouchPoints || 0, events: carried.slice(0, 100).map(wire) } })
      write(sessionStorage, `qris-attempt-${aid}`, r.attempt.id)
      // Reopened in a new tab: incidents that could not be sent before are queued for the first heartbeat.
      const unsent = known || r.attempt.status !== 'in_progress' ? [] : carriedOver(r.attempt.id)
      write(localStorage, `qris-events-${r.attempt.id}`, unsent.length ? unsent : null)
      setOtherTab(false)
      setOnline(true)
      mon.current?.stop()
      mon.current = r.attempt.status === 'in_progress' && r.settings.monitored
        ? new Monitor({ attemptId: r.attempt.id, tab: tab.current, key: r.report_key, fullscreen: r.settings.fullscreen && fullscreenSupported(), send: () => beatRef.current() }) : null
      setExam(r)
      return r
    } catch (e) { setError(e); return null }
  }, [aid])

  const running = exam?.attempt?.status === 'in_progress' && !otherTab
  const beating = running
  useEffect(() => {
    if (!beating) return undefined
    if (mon.current?.queue.length) beatRef.current()
    const t = setInterval(() => beatRef.current(), (exam.heartbeat_s || 15) * 1000)
    const up = () => beatRef.current()
    const down = () => setOnline(false)
    window.addEventListener('online', up)
    window.addEventListener('offline', down)
    return () => { clearInterval(t); window.removeEventListener('online', up); window.removeEventListener('offline', down) }
  }, [beating, exam?.heartbeat_s])

  useEffect(() => () => { mon.current?.stop({ left: strict }); mon.current = null }, [strict])

  const seen = useCallback(async (id) => {
    setExam((x) => ({ ...x, warnings: x.warnings.filter((w) => w.id !== id) }))
    try { await timedApi(`/api/exam/${aid}/warnings/${id}/seen`, { method: 'POST' }) } catch { /* shown again by the next heartbeat */ }
  }, [aid])

  return { exam, error, online, setOnline, otherTab, running, join, beat, apply, failed, seen, tab: tab.current, now: serverNow }
}
