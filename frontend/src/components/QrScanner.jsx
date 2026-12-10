import { useCallback, useEffect, useRef, useState } from 'react'
import { motion } from 'framer-motion'
import { Camera, CameraOff, Crosshair, Flashlight, FlashlightOff, ImageUp, Keyboard, Minus, Plus, RefreshCw, ScanLine, ShieldAlert, SwitchCamera } from 'lucide-react'
import { cn } from '../lib/utils'
import { decodeCapture, detectInFile, scanRegion } from '../lib/qrDetect'
import { Button, Callout, Input, Spinner, Tabs } from './ui/primitives'

/** Fraction of the visible square that forms the targeting box. Only codes inside it are read. */
export const TARGET = 0.6
const FRAME_MS = 110        // ~9 decodes per second (automatic mode)
const HINT_MS = 300         // aiming hint in capture mode (never submits anything)
const STABLE_FRAMES = 2     // automatic mode: the same single code must be seen twice in a row before it counts
const MAX_DECODE = 1600     // capture: decode the box at up to this many pixels per side (full camera resolution)
const DIGITAL_MAX = 4

const ADVICE = {
  multiple: 'More than one QR code is inside the box. Zoom in or move closer so only the code of your answer is inside it, then capture again.',
  blurry: 'The picture is blurred. Hold the phone steady (rest your elbows), let the camera focus for a moment, then capture again.',
  dark: 'The picture is too dark. Turn on the flashlight if your phone has one, or move towards the light.',
  bright: 'The picture is too bright – a reflection or glare may be hiding the code. Tilt the phone slightly and capture again.',
  notfound: 'No QR code found inside the box. Zoom in until the code fills most of the box, then capture again.',
}

/**
 * Camera / image / keyboard-wedge QR scanner.
 * - Camera: getUserMedia (HTTPS or localhost), rear camera, Full HD where available, continuous focus, hardware zoom
 *   (digital zoom otherwise) and flashlight where the device supports them.
 * - capture=false (attendance, tools): reads continuously; exactly one code inside the box is accepted.
 * - capture=true (assessment answers): nothing is read until the student presses the shutter. Then only the box is
 *   decoded, at full camera resolution with lighting/blur fallbacks; two different codes in it give no result.
 *   A result is only ever handed to the parent, which asks the student to confirm before submitting.
 * - Upload: the same multi-code check on a photo. "Scanner device": USB/Bluetooth scanners that type + Enter.
 * Frames are processed in memory on this device and never uploaded or stored.
 */
export function QrScanner({ onResult, busy = false, className, hint, defaultMode = 'camera', capture = false, autoStart = false }) {
  const [mode, setMode] = useState(defaultMode)
  const [status, setStatus] = useState('idle') // idle | starting | scanning | error
  const [aim, setAim] = useState('none')       // none | one | multiple
  const [error, setError] = useState(null)
  const [cameras, setCameras] = useState([])
  const [camIndex, setCamIndex] = useState(-1)
  const [manual, setManual] = useState('')
  const [zoom, setZoom] = useState({ hw: null, value: 1 })    // hw: {min,max,step} when the camera zooms itself
  const [torch, setTorch] = useState({ supported: false, on: false })
  const [res, setRes] = useState(null)
  const [reading, setReading] = useState(false)
  const [advice, setAdvice] = useState(null)
  const videoRef = useRef(null)
  const streamRef = useRef(null)
  const timerRef = useRef(null)
  const canvasRef = useRef(null)
  const lastRef = useRef({ data: null, n: 0 })
  const lockRef = useRef(false)
  const zoomRef = useRef(zoom)
  zoomRef.current = zoom
  const cbRef = useRef(onResult)
  cbRef.current = onResult

  const secure = window.isSecureContext
  const supported = !!navigator.mediaDevices?.getUserMedia

  const stop = useCallback(async () => {
    clearTimeout(timerRef.current)
    timerRef.current = null
    streamRef.current?.getTracks().forEach((t) => t.stop())     // releases the camera (and its indicator light)
    streamRef.current = null
    if (videoRef.current) videoRef.current.srcObject = null
    lastRef.current = { data: null, n: 0 }
    setAim('none')
    setTorch({ supported: false, on: false })
    setStatus('idle')
  }, [])

  const emit = useCallback((text) => {
    if (lockRef.current) return
    lockRef.current = true
    if (navigator.vibrate) navigator.vibrate(60)
    stop()
    Promise.resolve(cbRef.current?.(text)).finally(() => { setTimeout(() => { lockRef.current = false }, 800) })
  }, [stop])

  /** Pixels of the targeting box, as the student sees it (digital zoom shrinks it), at up to `max` px per side. */
  const grabBox = useCallback((max) => {
    const v = videoRef.current
    if (!v || v.readyState < 2 || !v.videoWidth) return null
    const digital = zoomRef.current.hw ? 1 : zoomRef.current.value
    const side = (Math.min(v.videoWidth, v.videoHeight) * TARGET) / digital
    const sx = (v.videoWidth - side) / 2
    const sy = (v.videoHeight - side) / 2
    const out = Math.round(Math.min(side, max))
    const c = canvasRef.current || (canvasRef.current = document.createElement('canvas'))
    c.width = c.height = out
    const ctx = c.getContext('2d', { willReadFrequently: true })
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(v, sx, sy, side, side, 0, 0, out, out)
    return ctx.getImageData(0, 0, out, out)
  }, [])

  const tick = useCallback(() => {
    if (!streamRef.current) return
    const img = grabBox(capture ? 420 : 560)
    if (img) {
      const { codes, answer } = scanRegion(img)
      if (codes.length > 1) { lastRef.current = { data: null, n: 0 }; setAim('multiple') }
      else if (!answer) { lastRef.current = { data: null, n: 0 }; setAim('none') }
      else if (capture) setAim('one')                               // hint only: the student decides when to capture
      else {
        const last = lastRef.current
        lastRef.current = last.data === answer ? { data: answer, n: last.n + 1 } : { data: answer, n: 1 }
        setAim('one')
        if (lastRef.current.n >= STABLE_FRAMES) { emit(answer); return }
      }
    }
    timerRef.current = setTimeout(tick, capture ? HINT_MS : FRAME_MS)
  }, [capture, emit, grabBox])

  const setupTrack = useCallback(async (track) => {
    const caps = track.getCapabilities?.() || {}
    const s = track.getSettings?.() || {}
    setRes(s.width && s.height ? `${Math.max(s.width, s.height)}×${Math.min(s.width, s.height)}` : null)
    const advanced = []
    if (caps.focusMode?.includes?.('continuous')) advanced.push({ focusMode: 'continuous' })
    if (advanced.length) { try { await track.applyConstraints({ advanced }) } catch { /* not every camera accepts it */ } }
    if (caps.zoom && caps.zoom.max > (caps.zoom.min || 1)) {
      setZoom({ hw: { min: caps.zoom.min || 1, max: Math.min(caps.zoom.max, 10), step: caps.zoom.step || 0.1 }, value: s.zoom || caps.zoom.min || 1 })
    } else {
      setZoom({ hw: null, value: 1 })
    }
    setTorch({ supported: !!caps.torch, on: false })
  }, [])

  const start = useCallback(async (index = camIndex) => {
    setError(null)
    setAdvice(null)
    if (!secure) { setStatus('error'); setError('insecure'); return }
    if (!supported) { setStatus('error'); setError('unsupported'); return }
    setStatus('starting')
    try {
      await stop()
      setStatus('starting')
      const hd = { width: { ideal: 1920 }, height: { ideal: 1080 }, frameRate: { ideal: 30 } }
      const video = index >= 0 && cameras[index] ? { deviceId: { exact: cameras[index].deviceId }, ...hd } : { facingMode: { ideal: 'environment' }, ...hd }
      let stream
      try { stream = await navigator.mediaDevices.getUserMedia({ video, audio: false }) } catch (e) {
        if (!/Overconstrained|NotReadable/i.test(String(e?.name))) throw e
        stream = await navigator.mediaDevices.getUserMedia({ video: index >= 0 && cameras[index] ? { deviceId: cameras[index].deviceId } : { facingMode: 'environment' }, audio: false })
      }
      streamRef.current = stream
      const v = videoRef.current
      v.srcObject = stream
      v.setAttribute('playsinline', '')
      v.muted = true
      await v.play()
      await setupTrack(stream.getVideoTracks()[0])
      if (!cameras.length) {
        try { setCameras((await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'videoinput')) } catch { /* ignore */ }
      }
      setStatus('scanning')
      timerRef.current = setTimeout(tick, capture ? HINT_MS : FRAME_MS)
    } catch (e) {
      const msg = String(e?.name || e?.message || e)
      streamRef.current?.getTracks().forEach((t) => t.stop())
      streamRef.current = null
      setStatus('error')
      setError(/NotAllowed|Permission/i.test(msg) ? 'denied' : /NotFound|Requested device|Overconstrained/i.test(msg) ? 'nocamera' : /NotReadable|in use/i.test(msg) ? 'busy' : msg)
    }
  }, [camIndex, cameras, capture, secure, setupTrack, stop, supported, tick])

  useEffect(() => () => { stop() }, [stop])
  useEffect(() => { if (mode !== 'camera') stop() }, [mode, stop])
  useEffect(() => {                         // free the camera when the tab or app goes to the background
    const onHide = () => { if (document.hidden && streamRef.current) stop() }
    document.addEventListener('visibilitychange', onHide)
    return () => document.removeEventListener('visibilitychange', onHide)
  }, [stop])
  useEffect(() => { if (autoStart && mode === 'camera' && secure && supported) start() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const switchCamera = () => {
    const next = cameras.length ? (camIndex + 1) % cameras.length : -1
    setCamIndex(next)
    start(next)
  }

  const applyZoom = async (value) => {
    const z = zoomRef.current
    if (z.hw) {
      const v = Math.min(z.hw.max, Math.max(z.hw.min, value))
      setZoom({ ...z, value: v })
      try { await streamRef.current?.getVideoTracks()[0].applyConstraints({ advanced: [{ zoom: v }] }) } catch { /* ignore */ }
    } else {
      setZoom({ hw: null, value: Math.min(DIGITAL_MAX, Math.max(1, value)) })
    }
  }
  const zoomStep = (dir) => applyZoom(zoom.value + dir * (zoom.hw ? Math.max(zoom.hw.step, (zoom.hw.max - zoom.hw.min) / 8) : 0.5))

  const toggleTorch = async () => {
    const on = !torch.on
    try { await streamRef.current?.getVideoTracks()[0].applyConstraints({ advanced: [{ torch: on }] }); setTorch({ supported: true, on }) } catch { setTorch({ supported: false, on: false }) }
  }

  const shoot = () => {
    if (reading) return
    setReading(true)
    setAdvice(null)
    // Let the "reading" state paint before the (synchronous) decode runs.
    setTimeout(() => {
      try {
        const img = grabBox(MAX_DECODE)
        if (!img) { setAdvice('notfound'); return }
        const r = decodeCapture(img)
        if (r.answer) emit(r.answer)
        else setAdvice(r.advice || 'notfound')
      } finally { setReading(false) }
    }, 30)
  }

  const onFile = async (file) => {
    if (!file) return
    setError(null)
    try {
      const codes = await detectInFile(file)
      if (codes.length === 0) setError('nofileqr')
      else if (codes.length > 1) setError('multifile')
      else emit(codes[0])
    } catch {
      setError('nofileqr')
    }
  }

  const errorText = {
    insecure: { title: 'Camera requires a secure connection', body: 'Browsers only allow camera access over HTTPS (or on localhost). Open the HTTPS address of this app, or use “Upload image” / “Scanner device”.' },
    unsupported: { title: 'Camera not supported in this browser', body: 'Use a recent version of Chrome, Safari or Edge — or upload a photo of the QR code instead.' },
    denied: { title: 'Camera permission denied', body: 'Allow camera access for this site in your browser settings (tap the lock icon in the address bar), then try again.' },
    nocamera: { title: 'No camera found', body: 'Connect a camera or use the image upload option.' },
    busy: { title: 'Camera is in use', body: 'Close other apps or tabs using the camera and retry.' },
    nofileqr: { title: 'No QR code detected', body: 'Make sure the QR code is sharp, well lit and fills most of the photo.' },
    multifile: { title: 'More than one QR code in the photo', body: 'Nothing was submitted. Take a photo of just the one answer QR you want to choose.' },
  }[error] || (error ? { title: 'Camera error', body: error } : null)

  const digital = !zoom.hw && zoom.value > 1
  const controls = (
    <>
          {status === 'scanning' && (
            <div className={capture ? 'mx-auto mt-2 w-full max-w-[460px] rounded-2xl bg-navy-950 p-3 ring-1 ring-line' : 'absolute inset-x-0 bottom-0 bg-gradient-to-t from-navy-950/85 via-navy-950/40 to-transparent p-3'}>
              <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2">
                <div className="flex items-center gap-1.5">
                  <Button size="icon-sm" variant="secondary" onClick={() => zoomStep(-1)} disabled={zoom.value <= (zoom.hw?.min || 1)} aria-label="Zoom out"><Minus className="size-4" /></Button>
                  <span className="min-w-12 rounded-md bg-navy-950/60 px-1.5 py-1 text-center text-[12px] tabular text-white" title={zoom.hw ? 'Camera zoom' : 'Digital zoom'}>{zoom.value.toFixed(1)}×</span>
                  <Button size="icon-sm" variant="secondary" onClick={() => zoomStep(1)} disabled={zoom.value >= (zoom.hw?.max || DIGITAL_MAX)} aria-label="Zoom in"><Plus className="size-4" /></Button>
                </div>
                {capture && (
                  <button type="button" onClick={shoot} disabled={reading || busy} aria-label="Capture QR code"
                    className="grid size-16 place-items-center rounded-full border-4 border-white/90 bg-white/20 shadow-lg transition active:scale-95 disabled:opacity-60">
                    <span className={cn('block size-11 rounded-full bg-white transition', reading && 'scale-75 opacity-70')} />
                  </button>
                )}
                {!capture && <span />}
                <div className="flex items-center justify-end gap-1.5">
                  {torch.supported && <Button size="icon-sm" variant="secondary" onClick={toggleTorch} aria-label={torch.on ? 'Turn flashlight off' : 'Turn flashlight on'}>{torch.on ? <FlashlightOff className="size-4" /> : <Flashlight className="size-4" />}</Button>}
                  {cameras.length > 1 && <Button size="icon-sm" variant="secondary" onClick={switchCamera} aria-label="Switch camera"><SwitchCamera className="size-4" /></Button>}
                  {!capture && <Button size="sm" variant="secondary" onClick={stop}>Stop</Button>}
                </div>
              </div>
              {zoom.hw && (
                <input type="range" aria-label="Zoom" className="mt-2 w-full accent-white" min={zoom.hw.min} max={zoom.hw.max} step={zoom.hw.step} value={zoom.value} onChange={(e) => applyZoom(Number(e.target.value))} />
              )}
              <p className="mt-1 text-center text-[10.5px] text-white/60">{res ? `${res} camera` : 'Camera'} · {zoom.hw ? 'optical/camera zoom' : 'digital zoom'}{capture ? ' · nothing is submitted until you confirm' : ''}</p>
            </div>
          )}
    </>
  )
  const cornerCls = aim === 'multiple' ? 'border-rose-400' : aim === 'one' ? 'border-emerald-400' : 'border-brand-400'

  return (
    <div className={cn('space-y-3', className)}>
      <Tabs value={mode} onChange={setMode} className="w-full [&>button]:flex-1"
        items={[{ value: 'camera', label: 'Camera', icon: Camera }, { value: 'upload', label: 'Upload', icon: ImageUp }, { value: 'device', label: 'Scanner', icon: Keyboard }]} />

      {mode === 'camera' && (
        <div className={cn('relative mx-auto aspect-square w-full overflow-hidden rounded-2xl bg-navy-950 ring-1 ring-line', capture ? 'max-w-[460px]' : 'max-w-[360px]')}>
          <video ref={videoRef} className="absolute inset-0 size-full object-cover transition-transform duration-150" style={digital ? { transform: `scale(${zoom.value})` } : undefined} playsInline muted />
          {/* Targeting box: only codes inside it are read; the rest of the frame is dimmed. */}
          {status === 'scanning' && (
            <div className="pointer-events-none absolute inset-0">
              <div data-scan-target className={cn('absolute rounded-2xl transition-colors duration-200',
                aim === 'multiple' ? 'ring-[3px] ring-rose-400' : aim === 'one' ? 'ring-[3px] ring-emerald-400' : 'ring-0')}
                style={{ inset: `${((1 - TARGET) / 2) * 100}%`, boxShadow: '0 0 0 9999px rgb(9 14 34 / 0.6)' }}>
                {['left-0 top-0 border-l-[3px] border-t-[3px] rounded-tl-2xl', 'right-0 top-0 border-r-[3px] border-t-[3px] rounded-tr-2xl',
                  'left-0 bottom-0 border-l-[3px] border-b-[3px] rounded-bl-2xl', 'right-0 bottom-0 border-r-[3px] border-b-[3px] rounded-br-2xl'].map((c) => (
                  <span key={c} className={cn('absolute size-8', c, cornerCls)} />
                ))}
                <Crosshair className="absolute left-1/2 top-1/2 size-6 -translate-x-1/2 -translate-y-1/2 text-white/40" />
                {aim === 'none' && !capture && (
                  <motion.div className="absolute inset-x-2 h-0.5 rounded-full bg-gradient-to-r from-transparent via-brand-400 to-transparent shadow-[0_0_14px_2px_rgb(129_140_248/0.7)]"
                    initial={{ top: '4%' }} animate={{ top: ['4%', '96%', '4%'] }} transition={{ duration: 2.4, repeat: Infinity, ease: 'easeInOut' }} />
                )}
              </div>
              <div className="absolute inset-x-0 top-3 flex justify-center px-3">
                <span role="status" aria-live="polite" className={cn('rounded-full px-3 py-1 text-center text-[12px] font-medium text-white backdrop-blur',
                  aim === 'multiple' ? 'bg-rose-600/90' : aim === 'one' ? 'bg-emerald-600/90' : 'bg-navy-950/70')}>
                  {capture
                    ? (aim === 'multiple' ? 'More than one QR in the box – zoom in on yours' : aim === 'one' ? 'One QR code in the box – press the shutter' : 'Put only your answer’s QR inside the box')
                    : (aim === 'multiple' ? 'Aim at one QR code — more than one is inside the box' : aim === 'one' ? 'Hold steady…' : 'Place one answer QR inside the box')}
                </span>
              </div>
              {reading && <div className="absolute inset-0 grid place-items-center bg-white/20"><span className="flex items-center gap-2 rounded-full bg-navy-950/80 px-3 py-1.5 text-[12px] text-white"><Spinner className="size-4" />Reading the QR code…</span></div>}
            </div>
          )}
          {status !== 'scanning' && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-navy-950/85 p-6 text-center text-white">
              {status === 'error' ? <CameraOff className="size-8 text-rose-300" /> : <ScanLine className="size-9 text-brand-300" />}
              <p className="max-w-[260px] text-[13px] text-navy-200">
                {status === 'starting' ? 'Starting camera…' : status === 'error' ? errorText?.title : hint || 'Point your camera at the QR code'}
              </p>
              {status !== 'starting' && (
                <Button onClick={() => start()} loading={busy} icon={status === 'error' ? RefreshCw : Camera} disabled={busy}>
                  {status === 'error' ? 'Try again' : 'Start camera'}
                </Button>
              )}
            </div>
          )}
          {!capture && controls}
        </div>
      )}
      {mode === 'camera' && capture && controls}

      {mode === 'camera' && capture && advice && <Callout tone={advice === 'multiple' ? 'red' : 'amber'} icon={ShieldAlert} title={advice === 'multiple' ? 'Not captured – more than one QR code' : 'Not captured'}>{ADVICE[advice]}</Callout>}

      {mode === 'upload' && (
        <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-line bg-subtle/40 px-6 py-10 text-center transition hover:border-brand-400 hover:bg-brand-50/40 dark:hover:bg-brand-500/5">
          <ImageUp className="size-7 text-muted" />
          <span className="text-sm font-medium">Choose or take a photo of the QR code</span>
          <span className="text-xs text-muted">PNG or JPEG — decoded on this device</span>
          <input type="file" accept="image/*" capture="environment" className="hidden" onChange={(e) => { onFile(e.target.files?.[0]); e.target.value = '' }} />
        </label>
      )}

      {mode === 'device' && (
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (manual.trim()) { emit(manual.trim()); setManual('') } }}>
          <Input autoFocus value={manual} onChange={(e) => setManual(e.target.value)} placeholder="Focus here and scan with a USB / Bluetooth scanner, or paste a link" icon={Keyboard} />
          <p className="text-xs text-muted">Keyboard-wedge scanners type the QR content and press Enter automatically. Dedicated hardware support is experimental and has not been validated on physical devices.</p>
          <Button type="submit" className="w-full" loading={busy} disabled={!manual.trim()}>Submit code</Button>
        </form>
      )}

      {errorText && mode !== 'camera' && (error === 'nofileqr' || error === 'multifile') && <Callout tone="amber" icon={ShieldAlert} title={errorText.title}>{errorText.body}</Callout>}
      {errorText && mode === 'camera' && status === 'error' && <Callout tone={error === 'insecure' ? 'amber' : 'red'} icon={ShieldAlert} title={errorText.title}>{errorText.body}</Callout>}
    </div>
  )
}
