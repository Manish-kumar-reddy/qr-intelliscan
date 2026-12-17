import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ArrowLeft, Ban, CheckCircle2, CheckSquare, DoorOpen, FileQuestion, Ticket, Flashlight, FlashlightOff, GraduationCap, ImageUp, Link2, Loader2, Maximize2, Minimize2, Pause, Play, ScanLine, SwitchCamera, Type, UserRound, XCircle } from 'lucide-react'
import { api } from '../lib/api'
import { classify, refine } from '../lib/qrLabel'
import { askCamera, enterFullscreen, fullscreenRequired, leaveFullscreen } from '../lib/proctor'
import { choices, guidance, placeLetters } from '../lib/scanGuide'
import { onCorners, qrPath } from '../lib/qrPath'
import { capabilities, tuneCamera } from '../lib/cameraTune'
import { canFilmMore, Escalation, FarSearch, rear } from '../lib/farSearch'

/*
 * Full-screen "Lens" QR scanner used by every camera workflow in IntelliScan.
 *
 * Detection   native BarcodeDetector (Chrome / Edge / Android: many codes per frame, with corner points) or, where it
 *             is missing (Safari, Firefox), a Web Worker running zxing-wasm (ZXing C++ in WebAssembly, multi-symbol).
 *             Frames are processed on this device only; nothing is uploaded.
 * Distance    between two looks at the whole frame, one part of it is read in full camera resolution; while nothing is found
 *             the camera goes up to 4K, and with one code per question it tries its own zoom (lib/farSearch.js).
 * Mapping     each frame is cropped to exactly what is visible on screen (object-fit: cover + digital zoom), so a
 *             point in the detection canvas maps to the screen by one scale factor (mirrored for the front camera).
 * Overlays    every detected code gets a white rounded outline on its real corners and a dark pill. Tracks are
 *             smoothed (lerp) and kept briefly after the last sighting, so nothing flickers.
 * Modes       general / answer: nothing happens on detection; only a deliberate tap on a pill calls
 *             onSelect(payload, info). attendance: the signed-in user's OWN ID card (confirmed by the server lookup)
 *             is processed automatically, exactly once: onSelect returns a promise {ok, title, message}; the scanner
 *             shows the outcome (green tick and time, or the reason with Try again) and closes itself on success.
 *             Other people's cards and unrelated codes get a non-actionable "Not your ID card" label.
 *             room_entry (door operator): continuous. Every booking-ticket QR is verified automatically, one at a time;
 *             onSelect returns {ok, title, message, details}; the green / red result shows for a few seconds and the
 *             scanner returns to ready by itself. A ticket held in view (or re-read within 4 s) is not sent again.
 * Layout      phones: immersive full screen. Laptops / desktops (fine pointer, wide window): a large centred 16:9
 *             modal over a dimmed, blurred page, with an optional full-screen button.
 * Locked      during an assessment with the navigation lock: no Back, no Escape and no photo upload (the file chooser
 *             would hide the page). `bar` (status and Leave) is shown instead.
 * Privacy     QR assessments: the camera works, but its picture is never drawn (the <video> is one transparent pixel), so
 *             nothing readable from the big screen is on the phone. Black page, green marks where the codes are, and only
 *             the letters. Only codes that the server confirmed for this assessment can be tapped. No frozen frame, no photo.
 * QR-Only     like Privacy; in addition every confirmed code is drawn again from its content (lib/qrPath.js), never from
 *             the camera picture, also not while loading, after an error or after a restart.
 * Question    one code per question: the code opens the question by itself as soon as the server accepts it; nothing is
 *             answered by that. The letters follow on the page (components/SingleAnswer.jsx).
 * Scanner     USB / Bluetooth keyboard-wedge scanners: a fast burst of keys ending in Enter is treated as a scan.
 * Zoom        pinch (touch), trackpad pinch (ctrl+wheel / Safari gesture events), mouse wheel, keyboard +/-; hardware
 *             camera zoom when the camera supports it, otherwise digital zoom (crop), with coordinates kept exact.
 */
const MIN_Z = 1
const MAX_DIGITAL = 5
const PILL_H = 38
const ICONS = { employee: UserRound, intern: GraduationCap, room: DoorOpen, answer: CheckSquare, question: FileQuestion, ticket: Ticket, attendance: ScanLine, reject: Ban, url: Link2, text: Type, unknown: FileQuestion }
const NOT_ID = { kind: 'reject', label: 'Not an ID card', reject: 'This is not an ID card. Scan your own ID card QR to mark attendance.' }
const NOT_TICKET = { kind: 'reject', label: 'Not a booking ticket', reject: 'This is not a meeting-room booking ticket. Ask for the booking QR ticket.' }
const DOOR_COOLDOWN = 4000            // room entry: the same ticket is not re-sent within this time (ms)
const isDesktop = () => typeof window !== 'undefined' && window.matchMedia?.('(pointer: fine)').matches && window.innerWidth >= 768

const resolveCache = new Map()                       // payload -> Promise (one server lookup per code per session)
function resolveOnce(payload) {
  if (!resolveCache.has(payload)) resolveCache.set(payload, api('/api/qr/resolve', { method: 'POST', body: { payload } }).catch(() => null))
  return resolveCache.get(payload)
}

/** Answer codes: their letter and whether they belong to this person's assessment. Only good answers are remembered. */
const letters = new Map()
async function identify(payload, aid) {
  const key = `${aid || ''}|${payload}`
  if (!letters.has(key)) {
    const r = await api('/api/assessments/scan/identify', { method: 'POST', body: { payload, assessment_id: aid ? Number(aid) : null } }).catch(() => null)
    if (!r?.valid || r.type === 'question') return r            // a question's code is valid only for a short time
    letters.set(key, r)
  }
  return letters.get(key)
}

let nativeSupport
async function hasNativeQr() {
  if (nativeSupport !== undefined) return nativeSupport
  try {
    if (localStorage.getItem('qris-qr-engine') === 'jsqr') return (nativeSupport = false)
    nativeSupport = 'BarcodeDetector' in window && (await window.BarcodeDetector.getSupportedFormats()).includes('qr_code')
  } catch { nativeSupport = false }
  return nativeSupport
}

/** Average brightness of the picture, measured on 16 × 16 points: a covered camera or a dark room. */
let tiny = null
function tooDark(canvas) {
  tiny ||= Object.assign(document.createElement('canvas'), { width: 16, height: 16 }).getContext('2d', { willReadFrequently: true })
  tiny.drawImage(canvas, 0, 0, 16, 16)
  const d = tiny.getImageData(0, 0, 16, 16).data
  let sum = 0
  for (let i = 0; i < d.length; i += 4) sum += d[i] * 0.3 + d[i + 1] * 0.59 + d[i + 2] * 0.11
  return sum / (d.length / 4) < 18
}

const clamp = (v, a, b) => Math.min(b, Math.max(a, v))
const center = (pts) => ({ x: pts.reduce((t, p) => t + p.x, 0) / pts.length, y: pts.reduce((t, p) => t + p.y, 0) / pts.length })

/** Rounded closed path through the code's 4 corners, pushed slightly outwards so the outline frames the code. */
function outlinePath(pts) {
  const c = center(pts)
  const q = pts.map((p) => ({ x: c.x + (p.x - c.x) * 1.12, y: c.y + (p.y - c.y) * 1.12 }))
  const side = Math.hypot(q[1].x - q[0].x, q[1].y - q[0].y)
  const r = Math.min(22, side * 0.16)
  let d = ''
  for (let i = 0; i < 4; i++) {
    const p0 = q[(i + 3) % 4]; const p1 = q[i]; const p2 = q[(i + 1) % 4]
    const a = Math.hypot(p1.x - p0.x, p1.y - p0.y) || 1; const b = Math.hypot(p2.x - p1.x, p2.y - p1.y) || 1
    const s = { x: p1.x + ((p0.x - p1.x) * r) / a, y: p1.y + ((p0.y - p1.y) * r) / a }
    const e = { x: p1.x + ((p2.x - p1.x) * r) / b, y: p1.y + ((p2.y - p1.y) * r) / b }
    d += `${i ? 'L' : 'M'}${s.x.toFixed(1)},${s.y.toFixed(1)} Q${p1.x.toFixed(1)},${p1.y.toFixed(1)} ${e.x.toFixed(1)},${e.y.toFixed(1)} `
  }
  return d + 'Z'
}

/** Pill placement: centred on each code; neighbours that would overlap switch to compact pills, then stack. */
let measureCtx = null
/** Real rendered width of a pill label (font matches the pill's 14px/500), so labels are never cut off. */
function textWidth(label) {
  measureCtx ||= document.createElement('canvas').getContext('2d')
  if (!measureCtx) return label.length * 8.5
  measureCtx.font = `500 14px ${getComputedStyle(document.body).fontFamily || 'system-ui, sans-serif'}`
  return measureCtx.measureText(label).width
}

function layoutPills(tracks, cw) {
  // padding 2×14 + icon 16 + gap 8 + small safety margin
  const width = (t, compact) => (compact ? 46 + (t.info.letter ? 10 : 0) : Math.min(cw - 24, Math.ceil(56 + textWidth(t.info.label))))
  const items = tracks.map((t) => ({ t, c: center(t.disp), compact: false }))
  const overlap = (a, b) => Math.abs(a.c.x - b.c.x) < (width(a.t, a.compact) + width(b.t, b.compact)) / 2 + 4 && Math.abs(a.c.y - b.c.y) < PILL_H + 4
  let crowded = false
  for (const a of items) for (const b of items) if (a !== b && overlap(a, b)) { a.compact = b.compact = true; crowded = true }
  items.sort((a, b) => a.c.y - b.c.y)
  for (let i = 0; i < items.length; i++) {
    for (let j = 0; j < i; j++) if (overlap(items[i], items[j])) items[i].c = { ...items[i].c, y: items[j].c.y + PILL_H + 6 }
  }
  return { pills: items.map((it) => ({ ...it, w: width(it.t, it.compact) })), crowded }
}

export function LensScanner({ open, onClose, onSelect, title = 'Scan QR codes', intent, resolve = true, locked = false, bar = null, privacy: hidden = false, qrOnly = false, assessmentId = null, single = false }) {
  const privacy = hidden || qrOnly       // QR-Only hides the camera picture in exactly the same way
  const privacyRef = useRef(privacy); privacyRef.current = privacy
  const qrOnlyRef = useRef(qrOnly); qrOnlyRef.current = qrOnly
  const singleRef = useRef(single); singleRef.current = single
  const aidRef = useRef(assessmentId); aidRef.current = assessmentId
  const opened = useRef(false)          // one code per question: handed over once
  useEffect(() => { if (open) opened.current = false }, [open])
  const lastSeen = useRef(0)            // privacy: when a code was last in view, and how dark the picture is
  const [dark, setDark] = useState(false)
  const [, setTick] = useState(0)
  const rootRef = useRef(null)
  const lockedRef = useRef(locked); lockedRef.current = locked
  const deniedRef = useRef(false)
  const startingRef = useRef(false)
  const videoRef = useRef(null)
  const streamRef = useRef(null)
  const workerRef = useRef(null)
  const tracksRef = useRef(new Map())
  const zoomRef = useRef(1)
  const hwRef = useRef(null)            // hardware zoom capability {min, max} or null
  const sizeRef = useRef({ w: 0, h: 0 })
  const frozenRef = useRef(null)
  const farRef = useRef(new FarSearch())
  const moreRef = useRef(null)          // Escalation of the open camera
  const farAt = useRef(0)               // a code was last found in full resolution only
  const noMore = useRef(false)          // this camera stopped when it was asked for 4K
  const stopRef = useRef(false)
  const [status, setStatus] = useState('starting')
  const [error, setError] = useState(null)
  const [tracks, setTracks] = useState([])
  const [zoom, setZoom] = useState(1)
  const [torch, setTorch] = useState(null)     // null = unsupported
  const [facing, setFacing] = useState('environment')
  const [cameras, setCameras] = useState(0)
  const [frozen, setFrozen] = useState(null)   // { src, scale, ox, oy }
  const [slider, setSlider] = useState(false)
  const [engine, setEngine] = useState(null)
  const [blocked, setBlocked] = useState(null)
  const fileRef = useRef(null)
  const pinchAt = useRef(0)
  const [proc, setProc] = useState(null)       // attendance: { phase: 'working' | 'ok' | 'fail', title, message }
  const procRef = useRef(false)                // one automatic submission at a time (no repeated API requests)
  const onSelectRef = useRef(onSelect); onSelectRef.current = onSelect
  const onCloseRef = useRef(onClose); onCloseRef.current = onClose
  const [desktop, setDesktop] = useState(isDesktop)
  const [full, setFull] = useState(false)
  const door = intent === 'room_entry'
  const auto = intent === 'attendance' || door
  const doorSeen = useRef(new Map())          // room entry: payload -> last time it was sent

  const fire = useCallback(async (payload, info) => {
    if (procRef.current) return
    if (door) {
      const last = doorSeen.current.get(payload)
      if (last && performance.now() - last < DOOR_COOLDOWN) return
    }
    procRef.current = true
    if (navigator.vibrate) navigator.vibrate(30)
    setProc(door ? { phase: 'working', title: 'Verifying ticket…', message: 'Checking the booking on the server' }
      : { phase: 'working', title: 'Your ID card', message: 'Checking location, time and attendance window…' })
    let r
    try { r = await onSelectRef.current?.(payload, info) } catch (e) { r = { ok: false, message: e?.message || 'Something went wrong.' } }
    if (door) {
      // Continuous door mode: show the outcome, then return to ready (the scanner stays open).
      doorSeen.current.set(payload, performance.now())
      setProc({ phase: r?.ok ? 'ok' : 'fail', title: r?.title || (r?.ok ? 'Access granted' : 'Access denied'), message: r?.message || '', details: r?.details || [] })
      if (navigator.vibrate) navigator.vibrate(r?.ok ? [40, 60, 40] : [200])
      setTimeout(() => { doorSeen.current.set(payload, performance.now()); procRef.current = false; setProc(null) }, r?.ok ? 2600 : 3400)
      return
    }
    if (r?.ok) {
      setProc({ phase: 'ok', title: r.title || 'Attendance recorded', message: r.message || '' })
      if (navigator.vibrate) navigator.vibrate([40, 60, 40])
      setTimeout(() => onCloseRef.current?.({ done: true }), 1700)
    } else {
      setProc({ phase: 'fail', title: r?.title || 'Attendance not recorded', message: r?.message || 'Please try again.' })
    }
  }, [door])
  const retry = () => { procRef.current = false; setProc(null); tracksRef.current.clear(); setTracks([]) }

  // ---------------------------------------------------------------- tracks
  /** Ask the server about an answer code; a failed or negative answer is asked again while the code stays in view. */
  const ask = useCallback((t) => {
    t.askAt = performance.now() + 3000
    identify(t.data, aidRef.current).then((r) => {
      const cur = tracksRef.current.get(t.data)
      if (!cur) return
      if (!r) { cur.askAt = performance.now() + 1500; return }
      cur.info = { ...refine(cur.info, r, intent), checked: true, valid: !!r.valid, question: r.question, options: r.options, aid: r.assessment_id, message: r.message }
      cur.askAt = r.valid ? Infinity : performance.now() + 5000
      tracksRefLen.current = -1
      // One code per question: opening it sends no answer, so no tap is needed. The mark stays visible for a moment.
      if (r.valid && r.type === 'question' && !opened.current) {
        opened.current = true
        if (navigator.vibrate) navigator.vibrate(30)
        setTimeout(() => onSelectRef.current?.(t.data, cur.info), qrOnlyRef.current ? 900 : 350)
      }
    })
  }, [intent])

  const ingest = useCallback((codes, toScreen, { replace = false, far = false } = {}) => {
    const now = performance.now()
    const map = tracksRef.current
    if (replace) map.clear()
    const best = new Map()
    for (const c of codes) {
      if (!c.data || !c.corners || c.corners.length < 4) continue
      const pts = c.corners.slice(0, 4).map(toScreen)
      const area = Math.abs((pts[2].x - pts[0].x) * (pts[3].y - pts[1].y) - (pts[3].x - pts[1].x) * (pts[2].y - pts[0].y))
      if (!best.has(c.data) || best.get(c.data).area < area) best.set(c.data, { pts, area })
    }
    for (const [data, { pts }] of best) {
      const t = map.get(data)
      if (t) { t.target = pts; t.seen = now; t.far = far; if (t.askAt < now) ask(t) } else {
        const base = classify(data)
        const info = door ? (base.kind === 'ticket' ? base : { ...base, ...NOT_TICKET }) : auto && !base.app ? { ...base, ...NOT_ID } : base
        const nt = { key: data, data, target: pts, disp: pts, seen: now, born: now, info, far }
        map.set(data, nt)
        if (door) { if (info.kind === 'ticket') fire(data, info) }          // verified by the server, no tap needed
        else if (intent === 'answer' && resolve) { if (info.app) ask(nt); else { nt.info = { ...info, checked: true, valid: false } } }
        else if (resolve && info.app) {
          resolveOnce(data).then((r) => {
            const cur = tracksRef.current.get(data)
            if (!cur) return
            cur.info = refine(info, r, intent); tracksRefLen.current = -1
            if (auto && cur.info.own) fire(data, cur.info)          // own ID on the Attendance page: no tap needed
          })
        }
      }
    }
    if (best.size) lastSeen.current = now
  }, [resolve, intent, auto, door, fire, ask])

  // Smooth rendering loop: lerp displayed corners toward the latest detection; drop stale tracks.
  useEffect(() => {
    if (!open) return undefined
    let raf
    const tick = () => {
      const now = performance.now()
      const ttl = engine === 'native' ? 550 : 1100
      const map = tracksRef.current
      let changed = false
      for (const [k, t] of map) {
        if (!frozenRef.current && now - t.seen > (t.far ? 1800 : ttl)) { map.delete(k); changed = true; continue }
        const d = t.disp.map((p, i) => ({ x: p.x + (t.target[i].x - p.x) * 0.45, y: p.y + (t.target[i].y - p.y) * 0.45 }))
        if (d.some((p, i) => Math.abs(p.x - t.disp[i].x) > 0.3 || Math.abs(p.y - t.disp[i].y) > 0.3)) changed = true
        t.disp = d
      }
      if (changed || map.size !== tracksRefLen.current) { tracksRefLen.current = map.size; setTracks([...map.values()].map((t) => ({ ...t }))) }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [open, engine])
  const tracksRefLen = useRef(0)

  // ---------------------------------------------------------------- frame grab: exactly the visible region
  const grab = useCallback((maxSide = 1280, choosePart = null) => {       // choosePart(w, h): a part to read in full resolution, or null
    const v = videoRef.current
    const { w: cw, h: ch } = sizeRef.current
    if (!v || !v.videoWidth || !cw) return null
    const zd = hwRef.current ? 1 : zoomRef.current
    // One code per question: the person sees no picture, so the whole frame is read, not only the part that fits the screen.
    const whole = singleRef.current && privacyRef.current
    const s0 = (whole ? Math.min : Math.max)(cw / v.videoWidth, ch / v.videoHeight) * zd
    const sw = whole ? v.videoWidth / zd : cw / s0; const sh = whole ? v.videoHeight / zd : ch / s0
    const sx = (v.videoWidth - sw) / 2; const sy = (v.videoHeight - sh) / 2
    const part = choosePart?.(sw, sh) || null
    const mirror = facing === 'user'
    if (part) {
      const canvas = document.createElement('canvas')
      canvas.width = Math.round(part.w); canvas.height = Math.round(part.h)
      canvas.getContext('2d', { willReadFrequently: true }).drawImage(v, sx + part.x, sy + part.y, part.w, part.h, 0, 0, canvas.width, canvas.height)
      const left = whole ? (cw - sw * s0) / 2 : 0; const top = whole ? (ch - sh * s0) / 2 : 0
      const x = (p) => left + (part.x + p.x) * s0
      return { canvas, part, toScreen: (p) => ({ x: mirror ? cw - x(p) : x(p), y: top + (part.y + p.y) * s0 }) }
    }
    const k = Math.min(1, maxSide / Math.max(sw, sh))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(sw * k)); canvas.height = Math.max(1, Math.round(sh * k))
    canvas.getContext('2d', { willReadFrequently: true }).drawImage(v, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height)
    const scale = whole ? Math.min(cw / canvas.width, ch / canvas.height) : cw / canvas.width
    const ox = whole ? (cw - canvas.width * scale) / 2 : 0; const oy = whole ? (ch - canvas.height * scale) / 2 : 0
    return { canvas, toScreen: (p) => ({ x: mirror ? cw - ox - p.x * scale : ox + p.x * scale, y: oy + p.y * scale }) }
  }, [facing])

  const detectCanvas = useCallback(async (canvas, { thorough = false } = {}) => {
    if (engine === 'native') {
      const det = new window.BarcodeDetector({ formats: ['qr_code'] })
      const r = await det.detect(canvas)
      return r.map((b) => ({ data: b.rawValue, corners: b.cornerPoints }))
    }
    const w = workerRef.current
    if (!w) return []
    const img = canvas.getContext('2d', { willReadFrequently: true }).getImageData(0, 0, canvas.width, canvas.height)
    const id = Math.random()
    return new Promise((res) => {
      const on = ({ data }) => { if (data.id === id) { w.removeEventListener('message', on); res(data.codes) } }
      w.addEventListener('message', on)
      w.postMessage({ id, width: img.width, height: img.height, buffer: img.data.buffer, allTiles: thorough, tilesPerFrame: 3 }, [img.data.buffer])
    })
  }, [engine])

  // ---------------------------------------------------------------- camera
  const stopCamera = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    if (videoRef.current) videoRef.current.srcObject = null
  }, [])

  const startCamera = useCallback(async (face, { silent = false } = {}) => {   // silent: a repeated try keeps the message on the screen
    if (startingRef.current) return                  // one request at a time
    startingRef.current = true
    deniedRef.current = false
    stopCamera()
    if (!silent) { setStatus('starting'); setError(null) }
    setTorch(null)
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) { setStatus('error'); startingRef.current = false; setError(`Camera needs HTTPS (or localhost) and a supported browser.${lockedRef.current ? ' Tell your trainer.' : ' You can still upload a photo.'}`); return }
    try {
      const stream = await askCamera(() => navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: face }, ...rear(false) } }))
      if (stopRef.current) { stream.getTracks().forEach((t) => t.stop()); return }
      streamRef.current = stream
      const track = stream.getVideoTracks()[0]
      const caps = capabilities(track)
      hwRef.current = caps.zoom && caps.zoom.max > caps.zoom.min ? { min: caps.zoom.min, max: caps.zoom.max } : null
      zoomRef.current = 1; setZoom(1)
      tuneCamera(track, hwRef.current ? { zoom: 1 } : {})                   // and continuous focus, exposure and white balance
      const now = performance.now()
      farRef.current = new FarSearch(); farAt.current = now; lastSeen.current = now
      moreRef.current = new Escalation({ more: !noMore.current && face === 'environment' && canFilmMore(caps, navigator.deviceMemory), zoom: singleRef.current ? hwRef.current : null, now })
      // Stopped right after the change to 4K: this phone cannot do it.
      track.addEventListener('ended', () => { const m = moreRef.current; if (m?.high && performance.now() - m.at < 8000) noMore.current = true })
      setTorch(caps.torch ? false : null)
      const v = videoRef.current
      v.srcObject = stream
      await v.play().catch(() => {})
      navigator.mediaDevices.enumerateDevices().then((d) => setCameras(d.filter((x) => x.kind === 'videoinput').length)).catch(() => {})
      setStatus('live'); setError(null)
    } catch (e) {
      setStatus('error')
      deniedRef.current = e?.name === 'NotAllowedError'
      if (lockedRef.current) setError(deniedRef.current ? 'The camera is blocked. Open the site settings beside the address (the lock or tune icon), allow the camera, then tap “Try again”.'
        : e?.name === 'NotFoundError' || e?.name === 'OverconstrainedError' ? 'No camera was found on this device. Tell your trainer.'
          : 'Another app is using the camera. Close it; the scanner continues by itself.')
      else setError(e?.name === 'NotAllowedError' ? 'Camera permission was denied. Allow camera access in the browser settings, or upload a photo.'
        : e?.name === 'NotFoundError' || e?.name === 'OverconstrainedError' ? 'No camera was found on this device. You can upload a photo instead.'
          : 'The camera could not be started (it may be in use by another app). You can upload a photo instead.')
    } finally { startingRef.current = false }
  }, [stopCamera])

  // Open / close: fullscreen (with a full-viewport fallback), body scroll lock, camera, worker, cleanup.
  useEffect(() => {
    if (!open) return undefined
    stopRef.current = false
    tracksRef.current.clear(); setTracks([]); setFrozen(null); frozenRef.current = null; setBlocked(null)
    procRef.current = false; setProc(null)
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const dt = isDesktop(); setDesktop(dt)
    setFull(!!document.fullscreenElement)
    lastSeen.current = performance.now(); setDark(false)
    if (!dt && !lockedRef.current) enterFullscreen()                       // phones: immersive. The whole page, so warnings can appear above the camera
    let cancelled = false
    hasNativeQr().then((n) => {
      if (cancelled) return
      if (!n) workerRef.current = new Worker(new URL('../lib/qrWorker.js', import.meta.url), { type: 'module' })
      setEngine(n ? 'native' : 'wasm')
    })
    startCamera('environment')
    setFacing('environment')
    return () => {
      cancelled = true
      stopRef.current = true
      stopCamera()
      workerRef.current?.terminate(); workerRef.current = null
      document.body.style.overflow = prevOverflow
      if (!lockedRef.current && !fullscreenRequired()) leaveFullscreen()      // in a locked assessment full screen stays between questions
    }
  }, [open]) // eslint-disable-line react-hooks/exhaustive-deps

  // A camera that another app took over, or that stopped, is started again by itself.
  useEffect(() => {
    if (!open || status !== 'live') return undefined
    const track = streamRef.current?.getVideoTracks()[0]
    if (!track) return undefined
    const again = () => document.visibilityState === 'visible' && startCamera(facing)
    const back = () => { if (document.visibilityState === 'visible' && track.readyState === 'ended') startCamera(facing) }
    track.addEventListener('ended', again)
    document.addEventListener('visibilitychange', back)
    return () => { track.removeEventListener('ended', again); document.removeEventListener('visibilitychange', back) }
  }, [open, status, facing, startCamera])

  // In a locked assessment (and with one code per question, where the front camera may just have been released) the camera is the only thing on the screen, so keep trying until it is free again, and wake a
  // picture that Android left frozen or muted after another app (Google Lens, a call) had the camera.
  useEffect(() => {
    if (!open || !(locked || single)) return undefined
    let mutedSince = null
    const check = () => {
      if (document.visibilityState !== 'visible' || startingRef.current) return
      const track = streamRef.current?.getVideoTracks()[0]
      if (!track || track.readyState === 'ended') { if (!deniedRef.current) startCamera(facing, { silent: true }); return }
      if (videoRef.current?.paused && !frozenRef.current) videoRef.current.play().catch(() => {})
      mutedSince = track.muted ? mutedSince || Date.now() : null
      if (mutedSince && Date.now() - mutedSince > 1500) { mutedSince = null; startCamera(facing) }
    }
    const back = () => { if (document.visibilityState === 'visible') setTimeout(check, 150) }
    const t = setInterval(check, 2000)
    document.addEventListener('visibilitychange', back)
    window.addEventListener('pageshow', back)
    // Permission given later in the site settings: continue without a tap.
    let perm = null
    const granted = () => { if (perm?.state === 'granted') { deniedRef.current = false; check() } }
    navigator.permissions?.query({ name: 'camera' }).then((x) => { perm = x; x.addEventListener('change', granted) }).catch(() => {})
    return () => { clearInterval(t); document.removeEventListener('visibilitychange', back); window.removeEventListener('pageshow', back); perm?.removeEventListener('change', granted) }
  }, [open, locked, single, facing, startCamera])

  // Container size (orientation changes, window resizes).
  useLayoutEffect(() => {
    if (!open) return undefined
    const measure = () => { const r = rootRef.current?.getBoundingClientRect(); if (r) sizeRef.current = { w: r.width, h: r.height } }
    measure()
    const ro = new ResizeObserver(() => { measure(); tracksRef.current.clear() })
    if (rootRef.current) ro.observe(rootRef.current)
    return () => ro.disconnect()
  }, [open])

  // ---------------------------------------------------------------- zoom
  const setZoomTo = useCallback((z) => {
    const hw = hwRef.current
    const max = hw ? hw.max : MAX_DIGITAL
    const next = clamp(z, Math.max(MIN_Z, hw ? hw.min : MIN_Z), max)
    const prev = zoomRef.current
    if (Math.abs(next - prev) < 0.005 || frozenRef.current) return
    zoomRef.current = next
    setZoom(next)
    // Keep overlays on their codes until the next detection: scale around the screen centre like the camera does.
    const { w, h } = sizeRef.current
    const f = next / prev
    for (const t of tracksRef.current.values()) {
      const m = (p) => ({ x: w / 2 + (p.x - w / 2) * f, y: h / 2 + (p.y - h / 2) * f })
      t.target = t.target.map(m); t.disp = t.disp.map(m)
    }
    if (hw) tuneCamera(streamRef.current?.getVideoTracks()[0], { zoom: next })
  }, [])
  const applyZoom = useCallback((z) => { if (moreRef.current) moreRef.current.zoom = null; setZoomTo(z) }, [setZoomTo])       // by hand: no more steps by itself

  /** Nothing found for a while: a sharper picture, or the camera's own zoom. */
  const tryMore = useCallback((now) => {
    const track = streamRef.current?.getVideoTracks()[0]
    const r = track && moreRef.current?.push({ now, idle: now - lastSeen.current, farIdle: now - farAt.current, slow: farRef.current.slow })
    if (!r) return
    if (r.zoom) { setZoomTo(r.zoom); return }
    track.applyConstraints(rear(r.high)).catch(() => {}).then(() => tuneCamera(track))
  }, [setZoomTo])

  // Live detection loop (paused while frozen, hidden or not live). Backpressure: one frame in flight at a time.
  useEffect(() => {
    if (!open || status !== 'live' || !engine) return undefined
    let timer; let alive = true; let looked = 0
    const loop = async () => {
      if (!alive) return
      const search = farRef.current
      if (!frozenRef.current && !document.hidden) {
        const from = performance.now()
        const whole = singleRef.current ? 1600 : engine === 'native' ? 1280 : 1100
        const g = grab(whole, (w, h) => search.next(w, h, whole, engine === 'native' ? 1280 : 960, performance.now()))
        if (g && !g.part && privacyRef.current && performance.now() - looked > 1000) { looked = performance.now(); setDark(tooDark(g.canvas)); setTick((n) => n + 1) }
        if (g) {
          try {
            const codes = await detectCanvas(g.canvas)
            const now = performance.now()
            search.saw(g.part, codes, now - from, now)
            if (codes.length && g.part) farAt.current = now
            if (alive && !frozenRef.current) { ingest(codes, g.toScreen, { far: !!g.part }); tryMore(now) }
          } catch { /* next frame */ }
        }
      }
      timer = setTimeout(loop, search.rest(engine === 'native' ? 110 : 60))
    }
    loop()
    return () => { alive = false; clearTimeout(timer) }
  }, [open, status, engine, grab, detectCanvas, ingest, tryMore])

  // Optional full screen on laptops; keep the state in step with Esc / browser controls.
  useEffect(() => {
    if (!open) return undefined
    const on = () => setFull(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange', on)
    return () => document.removeEventListener('fullscreenchange', on)
  }, [open])
  const toggleFull = () => (document.fullscreenElement ? document.exitFullscreen?.() : rootRef.current?.requestFullscreen?.())?.catch?.(() => {})

  // Keyboard-wedge scanners type the whole payload within milliseconds and press Enter.
  const wedge = useRef({ buf: '', last: 0 })
  useEffect(() => {
    if (!open) return undefined
    const onKey = (e) => {
      const w = wedge.current; const now = performance.now()
      if (e.key === 'Enter') {
        const v = w.buf.trim(); w.buf = ''
        if (v.length >= 6) { e.preventDefault(); const info = classify(v); if (info.unsafe) setBlocked('This QR code contains an unsafe link. It was blocked.'); else if (auto) fire(v, info); else onSelectRef.current?.(v, info) }
        return
      }
      if (e.key.length !== 1) return
      w.buf = now - w.last > 60 ? e.key : w.buf + e.key
      w.last = now
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [open, auto, fire])

  // Gestures: pinch (pointer events), trackpad pinch (ctrl+wheel; Safari gesture events), mouse wheel, keyboard.
  useEffect(() => {
    const el = rootRef.current
    if (!open || !el) return undefined
    const pts = new Map(); let pinch = null; let gz = 1
    const onDown = (e) => { if (e.target.closest('[data-lens-bar]')) return; pts.set(e.pointerId, e); if (pts.size === 2) { pinchAt.current = performance.now(); const [a, b] = [...pts.values()]; pinch = { d: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY), z: zoomRef.current } } }
    const onMove = (e) => {
      if (!pts.has(e.pointerId)) return
      pts.set(e.pointerId, e)
      if (pinch && pts.size === 2) { pinchAt.current = performance.now(); const [a, b] = [...pts.values()]; applyZoom(pinch.z * (Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) / (pinch.d || 1))) }
    }
    const onUp = (e) => { pts.delete(e.pointerId); if (pts.size < 2) pinch = null }
    const onWheel = (e) => { e.preventDefault(); applyZoom(zoomRef.current * Math.exp(-e.deltaY * (e.ctrlKey ? 0.012 : 0.0018))) }
    const onGStart = (e) => { e.preventDefault(); gz = zoomRef.current }
    const onGChange = (e) => { e.preventDefault(); applyZoom(gz * e.scale) }
    const onKey = (e) => {
      if (performance.now() - wedge.current.last < 60 && e.key !== 'Escape') return   // part of a scanner burst
      if (e.key === 'Escape') { if (!document.fullscreenElement && !lockedRef.current) onClose?.() }
      else if (e.key === '+' || e.key === '=') applyZoom(zoomRef.current * 1.2)
      else if (e.key === '-') applyZoom(zoomRef.current / 1.2)
      else if (e.key === '0') applyZoom(1)
    }
    el.addEventListener('pointerdown', onDown); el.addEventListener('pointermove', onMove)
    el.addEventListener('pointerup', onUp); el.addEventListener('pointercancel', onUp)
    el.addEventListener('wheel', onWheel, { passive: false })
    el.addEventListener('gesturestart', onGStart); el.addEventListener('gesturechange', onGChange)
    window.addEventListener('keydown', onKey)
    return () => {
      el.removeEventListener('pointerdown', onDown); el.removeEventListener('pointermove', onMove)
      el.removeEventListener('pointerup', onUp); el.removeEventListener('pointercancel', onUp)
      el.removeEventListener('wheel', onWheel); el.removeEventListener('gesturestart', onGStart); el.removeEventListener('gesturechange', onGChange)
      window.removeEventListener('keydown', onKey)
    }
  }, [open, applyZoom, onClose])

  // ---------------------------------------------------------------- freeze, upload, torch, switch
  const freezeOn = async (canvas, map) => {
    frozenRef.current = true
    videoRef.current?.pause()
    setFrozen({ src: canvas.toDataURL('image/jpeg', 0.92), ...map })
    const codes = await detectCanvas(canvas, { thorough: true }).catch(() => [])
    ingest(codes, (p) => ({ x: map.ox + p.x * map.scale, y: map.oy + p.y * map.scale }), { replace: true })
  }
  const shutter = () => {
    if (frozen) { resume(); return }
    const g = grab(2048)
    if (!g || privacyRef.current) return                       // a frozen frame would show the picture
    const { w } = sizeRef.current
    const mirror = facing === 'user'
    if (mirror) { const c = document.createElement('canvas'); c.width = g.canvas.width; c.height = g.canvas.height; const x = c.getContext('2d'); x.translate(c.width, 0); x.scale(-1, 1); x.drawImage(g.canvas, 0, 0); g.canvas = c }
    freezeOn(g.canvas, { scale: w / g.canvas.width, ox: 0, oy: 0, contain: false })
  }
  const resume = () => {
    frozenRef.current = null; setFrozen(null); tracksRef.current.clear()
    if (videoRef.current?.srcObject) videoRef.current.play().catch(() => {})
  }
  const upload = async (file) => {
    if (!file) return
    try {
      const bmp = await createImageBitmap(file)
      const k = Math.min(1, 2048 / Math.max(bmp.width, bmp.height))
      const c = document.createElement('canvas'); c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k)
      c.getContext('2d', { willReadFrequently: true }).drawImage(bmp, 0, 0, c.width, c.height)
      const { w, h } = sizeRef.current
      const scale = Math.min(w / c.width, h / c.height)
      await freezeOn(c, { scale, ox: (w - c.width * scale) / 2, oy: (h - c.height * scale) / 2, contain: true })
    } catch { setBlocked('This image could not be read. Try a JPG or PNG photo.') }
  }
  const toggleTorch = () => {
    const t = streamRef.current?.getVideoTracks()[0]
    if (!t || torch === null) return
    tuneCamera(t, { torch: !torch }, { strict: true }).then(() => setTorch(!torch)).catch(() => setTorch(null))
  }
  const switchCam = () => { const f = facing === 'environment' ? 'user' : 'environment'; setFacing(f); resume(); tracksRef.current.clear(); startCamera(f) }

  const choose = (t) => {
    if (performance.now() - pinchAt.current < 450) return      // the end of a pinch is not a tap
    if (t.info.unsafe) { setBlocked('This QR code contains an unsafe link (for example javascript: or data:). It was blocked and will not be opened.'); return }
    if (t.info.reject) { setBlocked(t.info.reject); return }
    if (door) { if (t.info.kind === 'ticket') { doorSeen.current.delete(t.data); fire(t.data, t.info) } else setBlocked(NOT_TICKET.reject); return }
    if (auto) { if (t.info.own) fire(t.data, t.info); else setBlocked('Checking this code… scan your own ID card to mark attendance.'); return }
    if (t.info.kind === 'question' && intent === 'answer') return                 // opens by itself once it is confirmed
    if (privacy && (!t.info.valid || !tracksRef.current.has(t.data))) return       // only confirmed codes that are in view now
    if (navigator.vibrate) navigator.vibrate(30)
    onSelect?.(t.data, t.info)
  }

  if (!open) return null
  const { w: cw } = sizeRef.current
  const pick = privacy ? choices(tracks) : null
  const found = privacy ? tracks.find((t) => t.info.kind === 'question' && t.info.valid) : null
  const { pills, crowded } = privacy ? { pills: [], crowded: false } : layoutPills(tracks, cw || 360)
  const zd = hwRef.current ? 1 : zoom
  const n = tracks.length
  const hint = privacy ? guidance({ single, found: found?.info.question, refused: tracks.find((t) => t.info.message)?.info.message, status, error, dark, ...pick, size: sizeRef.current, idle: performance.now() - lastSeen.current,
    others: tracks.some((t) => t.info.checked && !t.info.valid), checking: tracks.some((t) => !t.info.checked) }) : status === 'error' ? error : door && !frozen ? 'Show the booking ticket QR · it is verified automatically' : auto && !frozen ? (n ? 'Hold your own ID card steady · it is recorded automatically' : 'Point the camera at your own ID card') : frozen ? (n ? 'Frame frozen · tap the code you want' : 'No QR code found in this frame') : single && intent === 'answer' ? (n ? 'Hold the phone steady · the question opens by itself' : 'Point the camera at the large QR code on the big screen') : n === 0 ? 'Point the camera at QR codes' : crowded ? 'Codes are close together · zoom in or freeze the frame' : n > 1 ? 'Tap the code you want' : 'Tap the highlighted code to continue'

  const modal = desktop && !full && !privacy
  const box = (
    <div ref={rootRef} role="dialog" aria-modal="true" aria-label={title} data-testid="lens-scanner" data-layout={modal ? 'modal' : 'fullscreen'}
      className={modal ? 'relative select-none overflow-hidden rounded-3xl bg-black text-white shadow-2xl ring-1 ring-white/10' : 'fixed inset-0 z-[200] select-none overflow-hidden bg-black text-white'}
      style={{ touchAction: 'none', overscrollBehavior: 'none', ...(modal ? { width: 'min(82vw, calc(82vh * 16 / 9))', aspectRatio: '16 / 9' } : {}) }}>
      <video ref={videoRef} playsInline muted autoPlay disablePictureInPicture disableRemotePlayback aria-hidden={privacy || undefined} className={privacy ? 'pointer-events-none absolute left-0 top-0 size-px opacity-0' : 'absolute inset-0 size-full object-cover transition-transform duration-75'}
        style={privacy ? { clipPath: 'inset(50%)' } : { transform: `${facing === 'user' ? 'scaleX(-1) ' : ''}scale(${zd})`, visibility: frozen ? 'hidden' : 'visible' }} />
      {frozen && !privacy && <img src={frozen.src} alt="" className={`absolute inset-0 size-full ${frozen.contain ? 'object-contain' : 'object-cover'}`} />}
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-black/45 via-transparent to-black/55" />

      <svg className="pointer-events-none absolute inset-0 size-full" aria-hidden="true">
        {privacy && [...pick.list, ...(found ? [found] : [])].map((t) => <path key={t.key} d={outlinePath(t.disp)} fill="rgba(34,197,94,0.16)" stroke="#22c55e" strokeWidth="3.5" strokeLinejoin="round" data-testid="lens-outline" />)}
        {qrOnly && [...pick.list, ...(found ? [found] : [])].map((t) => {
          const q = qrPath(t.data)
          return q && <g key={`q${t.key}`} transform={onCorners(t.disp, q)} data-testid="lens-qr"><rect width={q.n} height={q.n} rx="1" fill="#fff" /><path d={q.d} fill="#000" shapeRendering="crispEdges" /></g>
        })}
        {!privacy && tracks.map((t) => <path key={t.key} d={outlinePath(t.disp)} fill="rgba(255,255,255,0.06)" stroke="white" strokeWidth="3.5" strokeLinejoin="round" style={{ filter: 'drop-shadow(0 0 6px rgba(0,0,0,.45))' }} data-testid="lens-outline" />)}
      </svg>
      {pills.map(({ t, c, w, compact }) => {
        const Icon = ICONS[t.info.kind] || FileQuestion
        return (
          <button key={t.key} type="button" data-lens-ui data-testid="lens-pill" data-payload-kind={t.info.kind} onClick={() => choose(t)} title={t.info.label}
            aria-label={t.info.label}
            className="absolute flex items-center justify-center gap-2 rounded-full bg-neutral-900/90 px-3.5 text-[14px] font-medium text-white shadow-[0_4px_18px_rgba(0,0,0,.45)] ring-1 ring-white/15 backdrop-blur transition-[transform,opacity] duration-150 hover:bg-neutral-800 active:scale-95"
            style={{ left: clamp(c.x - w / 2, 8, (cw || 360) - w - 8), top: c.y - PILL_H / 2, width: w, height: PILL_H }}>
            <Icon className="size-4 shrink-0" />
            {compact ? (t.info.letter ? <span className="font-semibold">{t.info.letter}</span> : null) : <span className="truncate">{t.info.label}</span>}
          </button>
        )
      })}

      {privacy && !pick.list.length && !found && <div className="pointer-events-none absolute inset-0 grid place-items-center pb-24" aria-hidden="true"><div className={`size-56 max-w-[60vw] rounded-3xl border-2 border-dashed ${status === 'live' ? 'animate-pulse border-emerald-500/50' : 'border-white/15'}`} /></div>}
      {privacy && placeLetters(pick.list, sizeRef.current).map(({ t, x, y }) => (
        <button key={t.key} type="button" data-lens-ui data-testid="lens-letter" onClick={() => choose(t)} aria-label={`Choose answer ${t.info.letter}`}
          className="absolute grid size-14 place-items-center rounded-full bg-emerald-600 text-[22px] font-bold text-white shadow-[0_0_0_4px_rgba(0,0,0,.6)] active:scale-95"
          style={{ left: x - 28, top: y - 28 }}>{t.info.letter}</button>
      ))}

      {/* top bar */}
      <div data-lens-ui data-lens-bar className="pointer-events-none absolute inset-x-0 top-0 flex items-center justify-between gap-2 p-3 pt-[max(12px,env(safe-area-inset-top))] [&_button]:pointer-events-auto">
        {locked ? <span className="size-11" /> : <button type="button" onClick={onClose} aria-label="Close scanner" data-testid="lens-close" className="grid size-11 place-items-center rounded-full bg-black/40 backdrop-blur hover:bg-black/60"><ArrowLeft className="size-5" /></button>}
        <div className="min-w-0 flex-1 text-center">
          <p className="truncate text-[15px] font-semibold">{title}</p>
          <p className="text-[12px] text-white/75" data-testid="lens-count">{privacy && status === 'live' ? (pick.question ? `Question ${pick.question}` : qrOnly ? 'Only QR codes are shown' : 'The camera picture is hidden') : n ? `${n} QR code${n === 1 ? '' : 's'} detected` : status === 'live' || frozen ? 'Searching…' : status === 'starting' ? 'Starting camera…' : ''}</p>
        </div>
        <div className="flex gap-2">
          {torch !== null && !frozen && <button type="button" onClick={toggleTorch} aria-label={torch ? 'Turn flashlight off' : 'Turn flashlight on'} className="grid size-11 place-items-center rounded-full bg-black/40 backdrop-blur hover:bg-black/60">{torch ? <FlashlightOff className="size-5" /> : <Flashlight className="size-5" />}</button>}
          {desktop && !locked && <button type="button" onClick={toggleFull} aria-label={full ? 'Exit full screen' : 'Full screen'} data-testid="lens-fullscreen" className="grid size-11 place-items-center rounded-full bg-black/40 backdrop-blur hover:bg-black/60">{full ? <Minimize2 className="size-5" /> : <Maximize2 className="size-5" />}</button>}
          {cameras > 1 && <button type="button" onClick={switchCam} aria-label="Switch camera" data-testid="lens-switch" className="grid size-11 place-items-center rounded-full bg-black/40 backdrop-blur hover:bg-black/60"><SwitchCamera className="size-5" /></button>}
        </div>
      </div>

      {/* bottom bar */}
      <div data-lens-ui data-lens-bar className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col items-center gap-3 p-4 pb-[max(20px,env(safe-area-inset-bottom))] [&_button]:pointer-events-auto [&_input]:pointer-events-auto">
        {bar}
        {privacy && pick.options > 0 && (
          <div className="flex max-w-md flex-wrap justify-center gap-2" role="group" aria-label="Answers in view" data-testid="lens-answers">
            {Array.from({ length: pick.options }, (_, i) => String.fromCharCode(65 + i)).map((l) => {
              const t = pick.list.find((x) => x.info.letter === l)
              return <button key={l} type="button" disabled={!t} onClick={() => t && choose(t)} aria-label={t ? `Choose answer ${l}` : `Answer ${l} is not in view`} className={`size-12 rounded-xl text-[18px] font-bold ${t ? 'bg-emerald-600 text-white active:scale-95' : 'border border-white/20 text-white/35'}`}>{l}</button>
            })}
          </div>
        )}
        <p className={`max-w-md ${status === 'error' ? 'rounded-2xl' : 'rounded-full'} bg-black/45 px-3 py-1.5 text-center text-[13px] backdrop-blur`} role="status" data-testid="lens-hint">{hint}</p>
        {locked && status === 'error' && <button type="button" onClick={() => startCamera(facing)} className="rounded-full bg-white px-5 py-2 text-[14px] font-semibold text-black" data-testid="lens-again">Try again</button>}
        <div className="relative flex w-full max-w-sm items-center justify-between">
          {locked || privacy ? <span className="size-12" /> : <button type="button" onClick={() => fileRef.current?.click()} aria-label="Upload a photo" data-testid="lens-upload" className="grid size-12 place-items-center rounded-full bg-black/40 backdrop-blur hover:bg-black/60"><ImageUp className="size-5" /></button>}
          {!privacy && <button type="button" onClick={shutter} disabled={status !== 'live' && !frozen} aria-label={frozen ? 'Resume live scanning' : 'Freeze the frame'} data-testid="lens-shutter"
            className="grid size-[70px] place-items-center rounded-full border-4 border-white/90 bg-white/20 backdrop-blur transition active:scale-95 disabled:opacity-40">
            {frozen ? <Play className="size-7" /> : <Pause className="size-6 opacity-80" />}
          </button>}
          <div className="relative">
            <button type="button" onClick={() => setSlider((s) => !s)} onDoubleClick={() => { applyZoom(1); setSlider(false) }} aria-label={`Zoom ${zoom.toFixed(1)}×. Double-click to reset`} data-testid="lens-zoom"
              className="grid h-12 min-w-12 place-items-center rounded-full bg-black/40 px-2 text-[13px] font-semibold tabular-nums backdrop-blur hover:bg-black/60">{zoom.toFixed(1)}×</button>
            {slider && !frozen && (
              <div className="absolute bottom-14 right-0 flex items-center gap-2 rounded-full bg-black/60 px-3 py-2 backdrop-blur">
                <input type="range" aria-label="Zoom" min={hwRef.current ? hwRef.current.min : 1} max={hwRef.current ? hwRef.current.max : MAX_DIGITAL} step="0.1" value={zoom} onChange={(e) => applyZoom(Number(e.target.value))} className="w-36 accent-white" />
              </div>
            )}
          </div>
        </div>
        <p className="text-[11px] text-white/55">{engine === 'native' ? 'On-device detection' : engine ? 'On-device detection (compatibility mode)' : ''} · pinch or scroll to zoom</p>
      </div>
      <input ref={fileRef} type="file" accept="image/*" hidden onChange={(e) => { upload(e.target.files?.[0]); e.target.value = '' }} />
      {blocked && (
        <div data-lens-ui className="absolute inset-x-4 top-20 mx-auto max-w-md rounded-2xl bg-neutral-900/95 p-4 text-[14px] shadow-xl ring-1 ring-white/10">
          <p>{blocked}</p>
          <button type="button" className="mt-3 rounded-full bg-white px-4 py-1.5 text-[13px] font-semibold text-black" onClick={() => setBlocked(null)}>OK</button>
        </div>
      )}
      {proc && (
        <div data-lens-ui data-testid="lens-result" data-phase={proc.phase} className="absolute inset-0 z-10 grid place-items-center bg-black/70 p-6 text-center backdrop-blur-sm">
          <div className="max-w-sm">
            <div className={`mx-auto grid size-20 place-items-center rounded-full ${proc.phase === 'ok' ? 'bg-emerald-500' : proc.phase === 'fail' ? 'bg-rose-500' : 'bg-white/15'}`}>
              {proc.phase === 'ok' ? <CheckCircle2 className="size-11" /> : proc.phase === 'fail' ? <XCircle className="size-11" /> : <Loader2 className="size-9 animate-spin" />}
            </div>
            <p className="mt-4 text-lg font-semibold">{proc.title}</p>
            {proc.message && <p className="mt-1 text-[14px] text-white/80" data-testid="lens-result-message">{proc.message}</p>}
            {proc.details?.length > 0 && <dl className="mx-auto mt-4 grid max-w-xs grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-left text-[13px]" data-testid="lens-result-details">
              {proc.details.map(([k, v]) => <div key={k} className="contents"><dt className="text-white/60">{k}</dt><dd className="font-medium">{v}</dd></div>)}
            </dl>}
            {door && proc.phase !== 'working' && <p className="mt-4 text-[12px] text-white/55">Ready for the next ticket in a moment…</p>}
            {proc.phase === 'fail' && !door && <div className="mt-5 flex justify-center gap-2">
              <button type="button" className="rounded-full bg-white/15 px-4 py-2 text-[13px] font-semibold" onClick={() => onClose?.()}>Close</button>
              <button type="button" className="rounded-full bg-white px-4 py-2 text-[13px] font-semibold text-black" onClick={retry} data-testid="lens-retry">Try again</button>
            </div>}
          </div>
        </div>
      )}
    </div>
  )
  return createPortal(
    modal ? (
      <div className="fixed inset-0 z-[200] grid place-items-center bg-black/55 p-4 backdrop-blur-md" data-testid="lens-backdrop"
        onMouseDown={(e) => { if (e.target === e.currentTarget && !procRef.current && !locked) onClose?.() }}>{box}</div>
    ) : box,
    document.body,
  )
}
