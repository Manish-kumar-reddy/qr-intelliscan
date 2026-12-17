// Detects that the assessment page was hidden, left, covered or resized, hides it at once (blackout.js) and reports it.
//
// Confirmed: hidden, left, full screen ended. Suspected: lost focus or a much smaller page while still visible (split
// screen, a floating window, an assistant, a system panel). Reported apart: camera, faces, network, blocked navigation.
// - One absence is one incident with one id, however many browser events it fires (blur + visibilitychange + ...).
// - Each incident is sent at once with sendBeacon (which survives a closing page), kept in storage, and sent again with
//   the next heartbeat until the server has confirmed it. The server ignores repeats by id, so nothing counts twice.
// - The browser cannot tell a tab switch from another app or a locked screen, and never knows what was opened.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { apiOrigin, newRequestId } from './api'
import { cover, covered, setTapHandler, uncover, uncoverAll } from './blackout'
import { serverNow, timedApi } from './serverClock'
import { cameraAsker } from './cameraAsk'

const RANK = { focus_lost: 1, fullscreen_exit: 2, page_left: 3, page_hidden: 4 }
const read = (store, key, fallback) => { try { return JSON.parse(store.getItem(key)) ?? fallback } catch { return fallback } }
const write = (store, key, v) => { try { v == null ? store.removeItem(key) : store.setItem(key, JSON.stringify(v)) } catch { /* private mode */ } }
const uid = () => `${Date.now().toString(36)}-${newRequestId().slice(4)}`
const wire = (e) => ({ uid: e.uid, kind: e.kind, ago_ms: Math.max(0, Date.now() - e.start), duration_ms: e.duration ?? null, ...(e.detail ? { detail: e.detail } : {}) })

export const inFullscreen = () => !!(document.fullscreenElement || document.webkitFullscreenElement)
export const fullscreenSupported = () => !!(document.documentElement.requestFullscreen || document.documentElement.webkitRequestFullscreen)
let wantFull = false                  // entering takes a moment: a leave in between is applied when it has finished
const exitFull = () => { if (inFullscreen()) (document.exitFullscreen || document.webkitExitFullscreen)?.call(document)?.catch?.(() => {}) }
/** Must be called from a tap or click. Returns whether the page is in full screen now. */
export async function enterFullscreen() {
  const el = document.documentElement
  wantFull = true
  try { await (el.requestFullscreen ? el.requestFullscreen({ navigationUI: 'hide' }) : el.webkitRequestFullscreen?.()) } catch { /* refused: the page shows the button again */ }
  if (!wantFull) exitFull()
  return inFullscreen()
}
export const leaveFullscreen = () => { wantFull = false; exitFull() }
/** A running assessment needs full screen: nobody else may end it. */
export const fullscreenRequired = () => !!live?.fullscreen
const trace = (what, detail) => { if (import.meta.env?.VITE_DIAGNOSTICS === 'true') window.dispatchEvent(new CustomEvent('qris:diag', { detail: { what, detail } })) }

/**
 * While the browser shows its own permission question, the page loses focus although nobody left it. Camera requests
 * run inside quiet(): lost focus and size changes are ignored until shortly after the answer (a hidden page still counts).
 */
let quietUntil = 0
let quietNow = 0
export async function quiet(fn) {
  quietNow += 1
  const since = Date.now()
  try { return await fn() } finally { quietNow -= 1; if (Date.now() - since < 120000) quietUntil = Date.now() + 1200 }
}
const isQuiet = () => quietNow > 0 || Date.now() < quietUntil

/** Camera requests: quiet() only while the browser may ask for permission (cameraAsk.js). */
export const { ask: askCamera } = cameraAsker(quiet)

const VIEW_PART = 0.7                                // less than this part of the page left = possibly split screen
const VIEW_MS = 1200
const FOCUS_MS = 700                                 // a real app switch is reported as "hidden" within this time
const typing = () => /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '') || document.activeElement?.isContentEditable

let live = null                                      // the monitor of this page (one attempt at a time)
let pending = []                                     // blocked navigation noticed before the monitor started
/** Record that the person tried to open another page of this website. */
export function noteNavigation(path) {
  const clean = /^\/[A-Za-z0-9/_-]*/.exec(path || '/')?.[0].replace(/[A-Za-z0-9_-]{16,}/g, 'link').slice(0, 120) || '/'
  if (live) {
    live.hide('nav', { text: 'This page is not part of your assessment. Taking you back.' })
    live.note('nav_blocked', { path: clean })
    setTimeout(() => uncover('nav'), 900)
  } else pending = [...pending.slice(-4), { path: clean, at: Date.now() }]
}

/** Incidents of one attempt. Framework-free so it keeps working while React is unmounting. */
class Monitor {
  constructor({ attemptId, tab, key, fullscreen, blackout, graceMs = 0, send, leave }) {
    Object.assign(this, { attemptId, tab, key, fullscreen, blackout, graceMs, send, leave })
    this.store = `qris-events-${attemptId}`
    this.queue = read(localStorage, this.store, [])
    this.current = null                              // the open absence (page hidden, left, lost focus, full screen)
    this.side = new Map()                            // open incidents beside it: kind -> event
    this.leaving = false
    this.hadFocus = document.hasFocus()
    this.on = []
    this.resetView()
    this.listen(document, 'visibilitychange', () => {
      if (document.visibilityState !== 'hidden') { this.back(); return }
      this.hide('hidden')
      if (!this.leaving) this.begin('page_hidden')
    })
    this.listen(window, 'pagehide', () => { this.leaving = true; this.hide('hidden'); this.begin('page_left') })
    this.listen(window, 'pageshow', () => { this.leaving = false; this.back() })
    this.listen(document, 'freeze', () => { this.hide('hidden'); this.begin('page_hidden') })
    this.listen(window, 'blur', () => this.lostFocus())
    this.listen(window, 'focus', () => { this.hadFocus = true; this.back() })
    const fs = () => {
      this.resetView()
      if (inFullscreen()) { this.wasFull = true; this.back(); return }
      if (!this.fullscreen) return
      this.gate()
      const left = this.wasFull && wantFull && !isQuiet()          // not: ended by us, or by a permission question
      this.wasFull = false
      // Leaving for another app can end full screen as well, before or after the return: one absence, one incident.
      if (left && document.visibilityState === 'visible' && Date.now() - (this.backAt || 0) > 2000) this.begin('fullscreen_exit')
    }
    this.listen(document, 'fullscreenchange', fs)
    this.listen(document, 'webkitfullscreenchange', fs)
    this.listen(window, 'resize', () => this.checkView())
    if (window.visualViewport) this.listen(window.visualViewport, 'resize', () => this.checkView())
    this.listen(window, 'orientationchange', () => { this.viewPause = Date.now() + 1500; this.resetView() })
    // Three fingers at once is the screenshot gesture of many Android phones. Not an incident, only hidden in time.
    const fingers = (e) => (e.touches.length >= 3 ? this.hide('gesture', { text: 'Use one finger to continue.' }) : uncover('gesture'))
    this.listen(document, 'touchstart', fingers, { passive: true, capture: true })
    this.listen(document, 'touchend', fingers, { passive: true, capture: true })
    this.listen(document, 'touchcancel', fingers, { passive: true, capture: true })
    // Some phones never send "blur" for a floating window: ask for the focus regularly as well.
    let n = 0
    this.poll = setInterval(() => {
      if (document.visibilityState !== 'visible') return
      n += 1
      if (document.hasFocus()) { this.hadFocus = true; if (this.current?.kind === 'focus_lost' || covered('focus')) this.back() } else this.lostFocus()
      if (n % 4 === 0) this.checkView()
    }, 100)
    setTapHandler(() => this.tapped())
    live = this
    this.wasFull = inFullscreen()
    if (this.fullscreen && !this.wasFull) this.gate('start')         // first visit or after a refresh: not an incident
    pending.filter((x) => Date.now() - x.at < 60000).forEach((x) => this.note('nav_blocked', { path: x.path }, x.at))
    pending = []
  }

  listen(target, type, fn, opts) { target.addEventListener(type, fn, opts); this.on.push(() => target.removeEventListener(type, fn, opts)) }

  hide(reason, info) { if (this.blackout) cover(reason, info) }

  lostFocus() {
    if (this.focusT || this.current || isQuiet() || !this.hadFocus || document.hasFocus() || document.visibilityState !== 'visible') return
    this.hide('focus')                               // at once; whether it is an incident is decided a moment later
    const start = Date.now()
    this.focusT = setTimeout(() => {
      this.focusT = null
      if (this.current) return
      if (document.visibilityState === 'visible' && !document.hasFocus() && !isQuiet()) this.begin('focus_lost', start)
      else if (document.visibilityState === 'visible') uncover('focus')
    }, FOCUS_MS)
  }

  /** The black screen was tapped: the page is in front and receives touches, whatever the focus says. */
  tapped() {
    window.focus()
    if (document.visibilityState !== 'visible') return
    clearTimeout(this.focusT)
    this.focusT = null
    this.back(true)
  }

  // ---- size of the page (split screen). The keyboard, zooming and turning the phone are not incidents.
  resetView() { this.view = null; this.viewSince = null; this.viewPause = Math.max(this.viewPause || 0, Date.now() + 600) }

  checkView() {
    if (!window.matchMedia?.('(pointer: coarse)').matches || document.visibilityState !== 'visible') return
    if (Date.now() < this.viewPause || isQuiet() || (window.visualViewport?.scale || 1) > 1.05) { this.viewSince = null; return }
    if (typing()) { this.viewPause = Date.now() + 1000; this.viewSince = null; return }
    const w = window.innerWidth
    const h = window.innerHeight
    const turned = (window.screen?.orientation?.type || (h > w ? 'portrait' : 'landscape')).split('-')[0]
    if (!this.view || this.view.turned !== turned) {
      this.view = { turned, w, h }
      // Opened while the screen was already split: compare with the size of the whole screen.
      const s = window.screen
      if (s?.orientation?.type && (s.width > s.height) === (turned === 'landscape') && (h < s.height * 0.5 || w < s.width * 0.7)) this.view = { turned, w: s.width, h: s.height * 0.85 }
    }
    this.view.w = Math.max(this.view.w, w)
    this.view.h = Math.max(this.view.h, h)
    const part = (w * h) / (this.view.w * this.view.h)
    if (part >= VIEW_PART) { this.viewSince = null; uncover('size'); this.close('viewport_reduced'); return }
    this.hide('size', { text: 'This page became much smaller. Close split screen or the other window to continue. This was recorded.', actions: [{ label: 'Continue at this size', run: () => { this.view = { turned, w, h }; this.viewSince = null; uncover('size'); this.close('viewport_reduced') } }] })
    this.viewSince ||= Date.now()
    if (Date.now() - this.viewSince >= VIEW_MS) this.open('viewport_reduced', { size_pct: Math.round(part * 100) }, this.viewSince)
  }

  // ---- full screen. The cover stays until it is back, whatever the black screen setting says: nothing can be answered.
  gate(step = 'resume') {
    if (covered('fullscreen') && step === 'resume') return
    const stay = () => this.gate('again')
    const enter = async () => { if (!(await enterFullscreen()) && this.fullscreen) this.gate('refused') }
    const exit = { label: 'Emergency exit', quiet: true, run: () => this.gate('leave') }
    cover('fullscreen', {
      start: { title: 'Full screen needed', text: 'This assessment runs in full screen.', actions: [{ label: 'Start in full screen', run: enter }, exit] },
      resume: { text: 'This assessment runs in full screen. The time keeps running.', actions: [{ label: 'Resume Full Screen', run: enter }, exit] },
      again: { text: 'This assessment runs in full screen. The time keeps running.', actions: [{ label: 'Resume Full Screen', run: enter }, exit] },
      refused: { title: 'Full screen was not allowed', text: 'Your browser did not open full screen. Try again, or continue without it. Your trainer can see this.', actions: [{ label: 'Try again', run: enter }, { label: 'Continue without full screen', quiet: true, run: () => this.withoutFull() }, exit] },
      leave: { title: 'Leave the assessment?', text: 'Your saved answers are kept, but you cannot continue. Your trainer sees that you left, and when.', actions: [{ label: 'Stay', run: stay }, { label: 'Leave assessment', quiet: true, run: () => this.exitNow() }] },
      leaving: { title: 'Leaving…', text: 'One moment.', actions: [] },
      failed: { title: 'Not left yet', text: 'The server could not be reached. Check your connection and try again.', actions: [{ label: 'Try again', run: () => this.exitNow() }, { label: 'Stay', quiet: true, run: stay }] },
    }[step])
  }

  /** The browser has the function but refuses it (some in-app browsers): nobody is locked out, the trainer is told. */
  withoutFull() {
    this.fullscreen = false
    this.note('fullscreen_unavailable')
    uncover('fullscreen')
    this.back()
  }

  async exitNow() {
    this.gate('leaving')
    try { await this.leave() } catch { this.gate('failed') }
  }

  // ---- absences
  begin(kind, start = Date.now()) {
    trace('counted', kind)
    clearTimeout(this.focusT)
    this.focusT = null
    if (this.current) {
      if (RANK[kind] <= RANK[this.current.kind]) return
      this.current.kind = kind                       // a stronger signal of the same absence
    } else this.current = { uid: uid(), kind, start }
    this.keep(this.current)
    this.beacon([this.current])
    if (kind === 'focus_lost') this.askAgain(this.current)
  }

  /** The server counts a suspected overlay only after the trainer's grace time. Still covered then: tell it at once. */
  askAgain(e) {
    if (this.graceMs) setTimeout(() => { if (live === this && (this.current === e || this.side.get(e.kind) === e)) this.send() }, Math.max(0, e.start + this.graceMs + 200 - Date.now()))
  }

  back(tapped = false) {
    if (document.visibilityState !== 'visible') return
    uncover('hidden')
    uncover('nav')
    if (tapped || document.hasFocus()) uncover('focus')
    if (!this.fullscreen || inFullscreen()) uncover('fullscreen')
    else this.gate()
    const c = this.current
    if (!c || (c.kind === 'focus_lost' && !document.hasFocus() && !tapped) || (c.kind === 'fullscreen_exit' && this.fullscreen && !inFullscreen())) return
    this.backAt = Date.now()
    c.duration = Date.now() - c.start
    this.current = null
    this.keep(c)
    this.send()
  }

  // ---- incidents beside an absence (camera, faces, size, navigation)
  open(kind, detail = null, start = Date.now()) {
    if (!this.side.has(kind)) trace('counted', kind)
    const e = this.side.get(kind)
    if (e) {                                         // continues: only a higher number of faces is news
      if ((detail?.faces || 0) > (e.detail?.faces || 0)) { e.detail = { ...e.detail, ...detail }; this.keep(e) }
      return
    }
    const x = { uid: uid(), kind, start, detail }
    this.side.set(kind, x)
    this.keep(x)
    this.send()
    if (kind === 'viewport_reduced') this.askAgain(x)
  }

  close(kind) {
    const e = this.side.get(kind)
    if (!e) return
    this.side.delete(kind)
    e.duration = Date.now() - e.start
    this.keep(e)
    this.send()
  }

  note(kind, detail, at = Date.now()) { this.keep({ uid: uid(), kind, start: at, duration: 0, detail }); this.send() }

  openUids() { return [...(this.current ? [this.current.uid] : []), ...[...this.side.values()].map((e) => e.uid)] }

  keep(e) { this.queue = [...this.queue.filter((x) => x.uid !== e.uid), { ...e }]; write(localStorage, this.store, this.queue.slice(-100)) }

  confirm(sent) {                                     // remove what the server has, unless it changed meanwhile
    this.queue = this.queue.filter((x) => !sent.some((s) => s.uid === x.uid && s.duration === x.duration && s.kind === x.kind && s.detail === x.detail))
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
    clearTimeout(this.focusT)
    clearInterval(this.poll)
    this.on.forEach((off) => off())
    this.on = []
    if (live === this) { live = null; setTapHandler(null); uncoverAll() }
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
  const extra = useRef(null)                           // camera status sent with every heartbeat
  const flush = useRef(null)                           // sends unsaved answers before an emergency exit
  if (!tab.current) tab.current = uid()

  // Warnings this person has closed. A heartbeat that was already on its way still lists them as unread, so they are
  // left out until the server stops sending them; if "read" could not be saved, the warning comes back (seen() below).
  const closed = useRef(new Set())
  const apply = useCallback((state) => {
    const next = Array.isArray(state.warnings) ? { ...state, warnings: state.warnings.filter((w) => !closed.current.has(w.id)) } : state
    setExam((x) => ({ ...(x || {}), ...next }))
    const done = state.attempt && state.attempt.status !== 'in_progress'
    if (done || state.complete) {                      // finished: nothing is hidden, watched or kept in full screen any more
      if (mon.current?.fullscreen) leaveFullscreen()
      mon.current?.stop()
      mon.current = null
    }
    if (done) {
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
        tab: tab.current, visible: document.visibilityState === 'visible' && !m?.current, open_uids: m?.openUids().slice(0, 10) || [], ...(extra.current ? { camera: extra.current } : {}), late: missed.current, events: sent.slice(0, 100).map(wire) } })
      m?.confirm(sent)
      missed.current = false
      setOnline(true)
      apply(r)
    } catch (e) { failed(e) } finally {
      busy.current = false
      if (mon.current && mon.current.queue.some((x) => !sent.some((s) => s.uid === x.uid && s.duration === x.duration && s.detail === x.detail)) && !missed.current) setTimeout(() => beatRef.current(), 50)
    }
  }, [aid, apply, failed])
  const beatRef = useRef(beat)
  beatRef.current = beat

  const join = useCallback(async (opts = {}) => {
    setError(null)
    try {
      const known = read(sessionStorage, `qris-attempt-${aid}`, null)
      const carried = known ? carriedOver(known) : []
      const r = await timedApi(`/api/exam/${aid}/join`, { method: 'POST', body: { tab: tab.current, touch_points: navigator.maxTouchPoints || 0, ...(opts.cameraConsent ? { camera_consent: true } : {}), events: carried.slice(0, 100).map(wire) } })
      write(sessionStorage, `qris-attempt-${aid}`, r.attempt.id)
      // Reopened in a new tab: incidents that could not be sent before are queued for the first heartbeat.
      const unsent = known || r.attempt.status !== 'in_progress' ? [] : carriedOver(r.attempt.id)
      write(localStorage, `qris-events-${r.attempt.id}`, unsent.length ? unsent : null)
      setOtherTab(false)
      setOnline(true)
      mon.current?.stop()
      const full = r.settings.fullscreen && fullscreenSupported()
      mon.current = r.attempt.status === 'in_progress' && !r.complete && (r.settings.monitored || r.settings.blackout || full)
        ? new Monitor({ blackout: r.settings.blackout, graceMs: (r.settings.overlay?.grace_s || 0) * 1000, attemptId: r.attempt.id, tab: tab.current, key: r.report_key, fullscreen: full, send: () => beatRef.current(),
          leave: async () => { await flush.current?.(); const x = await timedApi(`/api/exam/${aid}/leave`, { method: 'POST', body: { reason: null } }); leaveFullscreen(); apply(x) } }) : null
      if (r.settings.fullscreen && !full) mon.current?.note('fullscreen_unavailable')       // iPhones: everything else still applies
      setExam(r)
      return r
    } catch (e) { setError(e); return null }
  }, [aid, apply])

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

  useEffect(() => () => { if (mon.current?.fullscreen) leaveFullscreen(); mon.current?.stop({ left: strict }); mon.current = null }, [strict])

  const seen = useCallback(async (id) => {
    closed.current.add(id)
    setExam((x) => ({ ...x, warnings: x.warnings.filter((w) => w.id !== id) }))
    try { await timedApi(`/api/exam/${aid}/warnings/${id}/seen`, { method: 'POST' }) } catch { closed.current.delete(id) /* shown again by the next heartbeat */ }
  }, [aid])

  /** Camera status for the trainer; camera and face incidents go through report (open / close). */
  const setCamera = useCallback((c) => {
    const changed = extra.current?.state !== c?.state || extra.current?.faces !== c?.faces
    extra.current = c
    if (changed) beatRef.current()
  }, [])
  const report = useMemo(() => ({ open: (...a) => mon.current?.open(...a), close: (k) => mon.current?.close(k) }), [])

  return useMemo(() => ({ aid: Number(aid), flush, setCamera, report, exam, error, online, setOnline, otherTab, running, join, beat, apply, failed, seen, tab: tab.current, now: serverNow }),
    [aid, setCamera, report, exam, error, online, otherTab, running, join, beat, apply, failed, seen])
}
