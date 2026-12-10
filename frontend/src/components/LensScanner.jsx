import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ArrowLeft, CheckSquare, DoorOpen, FileQuestion, Flashlight, FlashlightOff, GraduationCap, ImageUp, Link2, Pause, Play, ScanLine, SwitchCamera, Type, UserRound } from 'lucide-react'
import { api } from '../lib/api'
import { classify, refine } from '../lib/qrLabel'

/*
 * Full-screen "Lens" QR scanner used by every camera workflow in IntelliScan.
 *
 * Detection   native BarcodeDetector (Chrome / Edge / Android: many codes per frame, with corner points) or, where it
 *             is missing (Safari, Firefox), a Web Worker running zxing-wasm (ZXing C++ in WebAssembly, multi-symbol).
 *             Frames are processed on this device only; nothing is uploaded.
 * Mapping     each frame is cropped to exactly what is visible on screen (object-fit: cover + digital zoom), so a
 *             point in the detection canvas maps to the screen by one scale factor (mirrored for the front camera).
 * Overlays    every detected code gets a white rounded outline on its real corners and a dark pill. Tracks are
 *             smoothed (lerp) and kept briefly after the last sighting, so nothing flickers.
 * Selection   nothing happens on detection. Only a deliberate tap/click on a pill calls onSelect(payload, info).
 * Zoom        pinch (touch), trackpad pinch (ctrl+wheel / Safari gesture events), mouse wheel, keyboard +/-; hardware
 *             camera zoom when the camera supports it, otherwise digital zoom (crop), with coordinates kept exact.
 */
const MIN_Z = 1
const MAX_DIGITAL = 5
const PILL_H = 38
const ICONS = { employee: UserRound, intern: GraduationCap, room: DoorOpen, answer: CheckSquare, attendance: ScanLine, url: Link2, text: Type, unknown: FileQuestion }

const resolveCache = new Map()                       // payload -> Promise (one server lookup per code per session)
function resolveOnce(payload) {
  if (!resolveCache.has(payload)) resolveCache.set(payload, api('/api/qr/resolve', { method: 'POST', body: { payload } }).catch(() => null))
  return resolveCache.get(payload)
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

export function LensScanner({ open, onClose, onSelect, title = 'Scan QR codes', intent, resolve = true }) {
  const rootRef = useRef(null)
  const videoRef = useRef(null)
  const streamRef = useRef(null)
  const workerRef = useRef(null)
  const tracksRef = useRef(new Map())
  const zoomRef = useRef(1)
  const hwRef = useRef(null)            // hardware zoom capability {min, max} or null
  const sizeRef = useRef({ w: 0, h: 0 })
  const frozenRef = useRef(null)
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

  // ---------------------------------------------------------------- tracks
  const ingest = useCallback((codes, toScreen, { replace = false } = {}) => {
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
      if (t) { t.target = pts; t.seen = now } else {
        const info = classify(data)
        const nt = { key: data, data, target: pts, disp: pts, seen: now, born: now, info }
        map.set(data, nt)
        if (resolve && info.app) resolveOnce(data).then((r) => { const cur = tracksRef.current.get(data); if (cur) { cur.info = refine(info, r, intent); tracksRefLen.current = -1 } })
      }
    }
  }, [resolve, intent])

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
        if (!frozenRef.current && now - t.seen > ttl) { map.delete(k); changed = true; continue }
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
  const grab = useCallback((maxSide = 1280) => {
    const v = videoRef.current
    const { w: cw, h: ch } = sizeRef.current
    if (!v || !v.videoWidth || !cw) return null
    const zd = hwRef.current ? 1 : zoomRef.current
    const s0 = Math.max(cw / v.videoWidth, ch / v.videoHeight) * zd
    const sw = cw / s0; const sh = ch / s0
    const sx = (v.videoWidth - sw) / 2; const sy = (v.videoHeight - sh) / 2
    const k = Math.min(1, maxSide / Math.max(sw, sh))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(sw * k)); canvas.height = Math.max(1, Math.round(sh * k))
    canvas.getContext('2d', { willReadFrequently: true }).drawImage(v, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height)
    const scale = cw / canvas.width
    const mirror = facing === 'user'
    return { canvas, toScreen: (p) => ({ x: mirror ? cw - p.x * scale : p.x * scale, y: p.y * scale }) }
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

  const startCamera = useCallback(async (face) => {
    stopCamera()
    setStatus('starting'); setError(null); setTorch(null)
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) { setStatus('error'); setError('Camera needs HTTPS (or localhost) and a supported browser. You can still upload a photo.'); return }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: face }, width: { ideal: 1920 }, height: { ideal: 1080 } } })
      if (stopRef.current) { stream.getTracks().forEach((t) => t.stop()); return }
      streamRef.current = stream
      const track = stream.getVideoTracks()[0]
      const caps = track.getCapabilities?.() || {}
      if (caps.focusMode?.includes('continuous')) track.applyConstraints({ advanced: [{ focusMode: 'continuous' }] }).catch(() => {})
      hwRef.current = caps.zoom && caps.zoom.max > caps.zoom.min ? { min: caps.zoom.min, max: caps.zoom.max } : null
      zoomRef.current = 1; setZoom(1)
      if (hwRef.current) track.applyConstraints({ advanced: [{ zoom: clamp(1, hwRef.current.min, hwRef.current.max) }] }).catch(() => {})
      setTorch(caps.torch ? false : null)
      const v = videoRef.current
      v.srcObject = stream
      await v.play().catch(() => {})
      navigator.mediaDevices.enumerateDevices().then((d) => setCameras(d.filter((x) => x.kind === 'videoinput').length)).catch(() => {})
      setStatus('live')
    } catch (e) {
      setStatus('error')
      setError(e?.name === 'NotAllowedError' ? 'Camera permission was denied. Allow camera access in the browser settings, or upload a photo.'
        : e?.name === 'NotFoundError' || e?.name === 'OverconstrainedError' ? 'No camera was found on this device. You can upload a photo instead.'
          : 'The camera could not be started (it may be in use by another app). You can upload a photo instead.')
    }
  }, [stopCamera])

  // Open / close: fullscreen (with a full-viewport fallback), body scroll lock, camera, worker, cleanup.
  useEffect(() => {
    if (!open) return undefined
    stopRef.current = false
    tracksRef.current.clear(); setTracks([]); setFrozen(null); frozenRef.current = null; setBlocked(null)
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    rootRef.current?.requestFullscreen?.({ navigationUI: 'hide' }).catch(() => {})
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
      if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {})
    }
  }, [open]) // eslint-disable-line react-hooks/exhaustive-deps

  // Container size (orientation changes, window resizes).
  useLayoutEffect(() => {
    if (!open) return undefined
    const measure = () => { const r = rootRef.current?.getBoundingClientRect(); if (r) sizeRef.current = { w: r.width, h: r.height } }
    measure()
    const ro = new ResizeObserver(() => { measure(); tracksRef.current.clear() })
    if (rootRef.current) ro.observe(rootRef.current)
    return () => ro.disconnect()
  }, [open])

  // Live detection loop (paused while frozen, hidden or not live). Backpressure: one frame in flight at a time.
  useEffect(() => {
    if (!open || status !== 'live' || !engine) return undefined
    let timer; let alive = true
    const loop = async () => {
      if (!alive) return
      if (!frozenRef.current && !document.hidden) {
        const g = grab(engine === 'native' ? 1280 : 1100)
        if (g) {
          try { const codes = await detectCanvas(g.canvas); if (alive && !frozenRef.current) ingest(codes, g.toScreen) } catch { /* next frame */ }
        }
      }
      timer = setTimeout(loop, engine === 'native' ? 110 : 60)
    }
    loop()
    return () => { alive = false; clearTimeout(timer) }
  }, [open, status, engine, grab, detectCanvas, ingest])

  // ---------------------------------------------------------------- zoom
  const applyZoom = useCallback((z) => {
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
    if (hw) streamRef.current?.getVideoTracks()[0]?.applyConstraints({ advanced: [{ zoom: next }] }).catch(() => {})
  }, [])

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
      if (e.key === 'Escape') onClose?.()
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
    if (!g) return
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
    t.applyConstraints({ advanced: [{ torch: !torch }] }).then(() => setTorch(!torch)).catch(() => setTorch(null))
  }
  const switchCam = () => { const f = facing === 'environment' ? 'user' : 'environment'; setFacing(f); resume(); tracksRef.current.clear(); startCamera(f) }

  const choose = (t) => {
    if (performance.now() - pinchAt.current < 450) return      // the end of a pinch is not a tap
    if (t.info.unsafe) { setBlocked('This QR code contains an unsafe link (for example javascript: or data:). It was blocked and will not be opened.'); return }
    if (navigator.vibrate) navigator.vibrate(30)
    onSelect?.(t.data, t.info)
  }

  if (!open) return null
  const { w: cw } = sizeRef.current
  const { pills, crowded } = layoutPills(tracks, cw || 360)
  const zd = hwRef.current ? 1 : zoom
  const n = tracks.length
  const hint = status === 'error' ? error : frozen ? (n ? 'Frame frozen · tap the code you want' : 'No QR code found in this frame') : n === 0 ? 'Point the camera at QR codes' : crowded ? 'Codes are close together · zoom in or freeze the frame' : n > 1 ? 'Tap the code you want' : 'Tap the highlighted code to continue'

  return createPortal(
    <div ref={rootRef} role="dialog" aria-modal="true" aria-label={title} data-testid="lens-scanner"
      className="fixed inset-0 z-[200] select-none overflow-hidden bg-black text-white" style={{ touchAction: 'none', overscrollBehavior: 'none' }}>
      <video ref={videoRef} playsInline muted autoPlay className="absolute inset-0 size-full object-cover transition-transform duration-75"
        style={{ transform: `${facing === 'user' ? 'scaleX(-1) ' : ''}scale(${zd})`, visibility: frozen ? 'hidden' : 'visible' }} />
      {frozen && <img src={frozen.src} alt="" className={`absolute inset-0 size-full ${frozen.contain ? 'object-contain' : 'object-cover'}`} />}
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-black/45 via-transparent to-black/55" />

      <svg className="pointer-events-none absolute inset-0 size-full" aria-hidden="true">
        {tracks.map((t) => <path key={t.key} d={outlinePath(t.disp)} fill="rgba(255,255,255,0.06)" stroke="white" strokeWidth="3.5" strokeLinejoin="round" style={{ filter: 'drop-shadow(0 0 6px rgba(0,0,0,.45))' }} data-testid="lens-outline" />)}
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

      {/* top bar */}
      <div data-lens-ui data-lens-bar className="pointer-events-none absolute inset-x-0 top-0 flex items-center justify-between gap-2 p-3 pt-[max(12px,env(safe-area-inset-top))] [&_button]:pointer-events-auto">
        <button type="button" onClick={onClose} aria-label="Close scanner" data-testid="lens-close" className="grid size-11 place-items-center rounded-full bg-black/40 backdrop-blur hover:bg-black/60"><ArrowLeft className="size-5" /></button>
        <div className="min-w-0 flex-1 text-center">
          <p className="truncate text-[15px] font-semibold">{title}</p>
          <p className="text-[12px] text-white/75" data-testid="lens-count">{n ? `${n} QR code${n === 1 ? '' : 's'} detected` : status === 'live' || frozen ? 'Searching…' : status === 'starting' ? 'Starting camera…' : ''}</p>
        </div>
        <div className="flex gap-2">
          {torch !== null && !frozen && <button type="button" onClick={toggleTorch} aria-label={torch ? 'Turn flashlight off' : 'Turn flashlight on'} className="grid size-11 place-items-center rounded-full bg-black/40 backdrop-blur hover:bg-black/60">{torch ? <FlashlightOff className="size-5" /> : <Flashlight className="size-5" />}</button>}
          {cameras > 1 && <button type="button" onClick={switchCam} aria-label="Switch camera" data-testid="lens-switch" className="grid size-11 place-items-center rounded-full bg-black/40 backdrop-blur hover:bg-black/60"><SwitchCamera className="size-5" /></button>}
        </div>
      </div>

      {/* bottom bar */}
      <div data-lens-ui data-lens-bar className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col items-center gap-3 p-4 pb-[max(20px,env(safe-area-inset-bottom))] [&_button]:pointer-events-auto [&_input]:pointer-events-auto">
        <p className="max-w-md rounded-full bg-black/45 px-3 py-1.5 text-center text-[13px] backdrop-blur" role="status" data-testid="lens-hint">{hint}</p>
        <div className="relative flex w-full max-w-sm items-center justify-between">
          <button type="button" onClick={() => fileRef.current?.click()} aria-label="Upload a photo" data-testid="lens-upload" className="grid size-12 place-items-center rounded-full bg-black/40 backdrop-blur hover:bg-black/60"><ImageUp className="size-5" /></button>
          <button type="button" onClick={shutter} disabled={status !== 'live' && !frozen} aria-label={frozen ? 'Resume live scanning' : 'Freeze the frame'} data-testid="lens-shutter"
            className="grid size-[70px] place-items-center rounded-full border-4 border-white/90 bg-white/20 backdrop-blur transition active:scale-95 disabled:opacity-40">
            {frozen ? <Play className="size-7" /> : <Pause className="size-6 opacity-80" />}
          </button>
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
    </div>,
    document.body,
  )
}
