// The front camera during a "Live AI Proctoring" exam: start, keep running, count faces, show it to the trainer, stop.
// No microphone, no recording, no stored picture. Everything stops the moment the exam ends or this page is left.
import { useCallback, useEffect, useRef, useState } from 'react'
import { FaceRules } from './faceRules'
import { useLive } from './live'
import { askCamera } from './proctor'
import { CameraSender } from './rtc'
import { tuneCamera } from './cameraTune'
import { capture, captureSide } from './videoQuality'

const LOOK_MS = 1000
const WANTED = { audio: false, video: { facingMode: { ideal: 'user' }, ...capture(480) } }
const DOWN_MS = 6000                                  // go back to the small size only when nobody needs HD for this long

/**
 * on: the camera should run (checking before the exam, or while it runs).
 * report: { open, close } of the exam monitor; null while only checking.
 * state: off | starting | live | interrupted | denied | unavailable.
 */
export function useExamCamera({ aid, on, cfg, report, onStatus }) {
  const { send, subscribe, connected } = useLive()
  const [state, setState] = useState('off')
  const [look, setLook] = useState(null)                // { faces, light, contrast }
  const [detector, setDetector] = useState('loading')   // loading | ready | missing
  const video = useRef(null)
  const stream = useRef(null)
  const sender = useRef(null)
  const busy = useRef(false)
  const why = useRef(null)
  const reportRef = useRef(report)
  reportRef.current = report
  const size = useRef({ now: 480, want: 480, most: 1080, job: null, down: null, at: 0, fails: 0 })      // what the camera films in (short side)

  /** Filming in HD costs battery and heat, so the camera does it only while a trainer looks at this person in HD. */
  const film = useCallback((level) => {
    const z = size.current
    z.want = Math.min(z.most, captureSide(level))
    if (z.want >= z.now) { clearTimeout(z.down); z.down = null }
    const change = async () => {
      const t = stream.current?.getVideoTracks()[0]
      const to = z.want
      if (!t || t.readyState !== 'live' || to === z.now) return
      z.now = to
      z.at = Date.now()
      await t.applyConstraints(capture(to)).catch(() => {})      // a camera that cannot do it keeps its size
      await tuneCamera(t)
      await sender.current?.retune()
    }
    const run = () => { z.down = null; z.job = (z.job || Promise.resolve()).then(change).catch(() => {}) }
    if (z.want > z.now) run()
    else if (z.want < z.now && !z.down) z.down = setTimeout(run, DOWN_MS)
  }, [])

  const stop = useCallback(() => {
    clearTimeout(size.current.down)
    Object.assign(size.current, { now: 480, want: 480, down: null })
    stream.current?.getTracks().forEach((t) => { t.onended = t.onmute = t.onunmute = null; t.stop() })
    stream.current = null
    if (video.current) video.current.srcObject = null
  }, [])

  const start = useCallback(async () => {
    if (busy.current) return
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) { setState('unavailable'); return }
    busy.current = true
    setState((s) => (s === 'live' ? s : 'starting'))
    try {
      const s = await askCamera(() => navigator.mediaDevices.getUserMedia(WANTED))
      if (!onRef.current) { s.getTracks().forEach((t) => t.stop()); return }
      stop()
      stream.current = s
      const t = s.getVideoTracks()[0]
      tuneCamera(t)
      // Stopped twice right after a change to HD: this phone cannot do it and stays with the small size. Once may be a call.
      t.onended = () => { const z = size.current; if (z.now > 480 && Date.now() - z.at < 8000 && ++z.fails > 1) z.most = 480; why.current = 'ended'; setState('interrupted') }
      const muted = () => { if (t.muted && stream.current === s) { why.current = document.hidden ? 'page_hidden' : 'muted'; setState('interrupted') } }
      t.onmute = () => { if (Date.now() - size.current.at < 2500) setTimeout(muted, 2500); else muted() }      // a change of size may mute for a moment
      t.onunmute = () => setState('live')
      if (video.current) { video.current.srcObject = s; await video.current.play().catch(() => {}) }
      why.current = null
      setState('live')
      sender.current?.replaceTrack()
    } catch (e) {
      const denied = e?.name === 'NotAllowedError'
      why.current = denied ? 'denied' : 'in_use'
      setState(denied ? 'denied' : ['NotFoundError', 'OverconstrainedError'].includes(e?.name) ? 'unavailable' : 'interrupted')
    } finally { busy.current = false }
  }, [stop])
  const onRef = useRef(on)
  onRef.current = on
  useEffect(() => {
    if (!on) return undefined
    start()
    // Switched off on purpose (the exam ended, or the rear camera is needed for the next code): not an interruption.
    return () => { onRef.current = false; reportRef.current?.close('camera_interrupted'); stop(); setState('off'); setLook(null) }
  }, [on, start, stop])

  // A stopped camera is started again by itself (another app used it, a call, the page was hidden).
  useEffect(() => {
    if (!on || state !== 'interrupted') return undefined
    const again = () => { if (document.visibilityState === 'visible' && (why.current !== 'muted' || stream.current?.getVideoTracks()[0]?.readyState !== 'live')) start() }
    const t = setInterval(again, 3000)
    document.addEventListener('visibilitychange', again)
    return () => { clearInterval(t); document.removeEventListener('visibilitychange', again) }
  }, [on, state, start])

  // Longer than the grace period without a picture, while the page is open, is one camera interruption. The time runs
  // on while the camera is tried again (every 3 s), so a camera that another app keeps is recorded after the grace period.
  const live = state === 'live'
  useEffect(() => {
    if (!on || !report) return undefined
    if (live) { reportRef.current.close('camera_interrupted'); return undefined }
    let since = null
    const t = setInterval(() => {
      if (document.visibilityState !== 'visible') { since = null; return }          // already recorded as "page hidden"
      since ??= Date.now()
      if (Date.now() - since >= (cfg?.grace_s || 10) * 1000) { reportRef.current.open('camera_interrupted', { reason: why.current === 'page_hidden' ? 'muted' : why.current || 'ended' }, since); clearInterval(t) }
    }, 500)
    return () => clearInterval(t)
  }, [on, live, !report, cfg?.grace_s]) // eslint-disable-line react-hooks/exhaustive-deps

  // Count faces about once a second. One picture at a time, nothing while the page is hidden.
  const counter = useRef(null)
  useEffect(() => {
    if (!on) return undefined
    let gone = false
    import('./faceDetect').then(async (m) => {
      const c = await m.createFaceCounter({ confidence: cfg?.confidence }).catch((e) => { console.warn('Face check is not available', e); return m.createLightMeter() })
      if (gone) { c.close(); return }
      counter.current = c
      setDetector('ready')
    }).catch(() => setDetector('missing'))
    return () => { gone = true; counter.current?.close(); counter.current = null; setDetector('loading') }
  }, [on, cfg?.confidence])
  useEffect(() => {
    if (!on || state !== 'live' || !cfg) return undefined
    const rules = new FaceRules(cfg)
    const act = (list) => list.forEach((x) => (x.op === 'open' ? reportRef.current?.open(x.kind, x.detail, x.start) : reportRef.current?.close(x.kind)))
    const t = setInterval(() => {
      const v = video.current
      if (document.visibilityState !== 'visible') { act(rules.reset()); return }
      if (!counter.current || !v?.videoWidth || v.paused) return
      let s
      try { s = counter.current.look(v) } catch { return }
      setLook(s)
      if (s.faces == null) setDetector('missing')
      if (reportRef.current) act(rules.push(Date.now(), s))
    }, LOOK_MS)
    return () => { clearInterval(t); act(rules.reset()) }
  }, [on, state, cfg, detector === 'loading']) // eslint-disable-line react-hooks/exhaustive-deps

  // Tell the trainer's dashboard (with the heartbeat) and offer the picture over the socket.
  const faces = state === 'live' ? look?.faces ?? null : null
  useEffect(() => { if (report && state !== 'off') onStatus?.({ state, faces }) }, [state, faces, !report, onStatus]) // eslint-disable-line react-hooks/exhaustive-deps
  const filming = on && !!report && ['live', 'interrupted'].includes(state)
  useEffect(() => {
    if (!filming || !connected) return undefined
    sender.current = new CameraSender({ aid, send, stream: () => stream.current, video: () => video.current, film })
    const off = subscribe((m) => sender.current?.on(m))
    send({ type: 'camera', assessment_id: aid, on: true })
    return () => { off(); sender.current?.stop(); sender.current = null; send({ type: 'camera', assessment_id: aid, on: false }) }
  }, [filming, connected, aid, send, subscribe, film])

  const attach = useCallback((el) => {
    video.current = el
    if (el && stream.current) { el.srcObject = stream.current; el.play().catch(() => {}) }
  }, [])
  return { state, look, detector, start, attach }
}
