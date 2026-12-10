import { useCallback, useEffect, useRef, useState } from 'react'
import { motion } from 'framer-motion'
import { Camera, CameraOff, Crosshair, ImageUp, Keyboard, RefreshCw, ScanLine, ShieldAlert, SwitchCamera } from 'lucide-react'
import { cn } from '../lib/utils'
import { detectInFile, scanRegion } from '../lib/qrDetect'
import { Button, Callout, Input, Tabs } from './ui/primitives'

/** Fraction of the visible square that forms the targeting box. Only codes inside it are read. */
export const TARGET = 0.6
const FRAME_MS = 110        // ~9 decodes per second
const STABLE_FRAMES = 2     // the same single code must be seen twice in a row before it counts

/**
 * Camera / image / keyboard-wedge QR scanner.
 * - Camera: getUserMedia (HTTPS or localhost). Each frame, only the central targeting box is decoded, and every
 *   code inside it is found (detect -> mask -> detect again). Exactly one code is accepted; two or more
 *   different codes in the box submit nothing and the student is asked to aim at one QR code.
 * - Upload: the same multi-code check on a photo.
 * - "Scanner device" accepts USB/Bluetooth scanners that type the payload + Enter.
 */
export function QrScanner({ onResult, busy = false, className, hint, defaultMode = 'camera' }) {
  const [mode, setMode] = useState(defaultMode)
  const [status, setStatus] = useState('idle') // idle | starting | scanning | error
  const [aim, setAim] = useState('none')       // none | one | multiple
  const [error, setError] = useState(null)
  const [cameras, setCameras] = useState([])
  const [camIndex, setCamIndex] = useState(-1)
  const [manual, setManual] = useState('')
  const videoRef = useRef(null)
  const streamRef = useRef(null)
  const timerRef = useRef(null)
  const canvasRef = useRef(null)
  const lastRef = useRef({ data: null, n: 0 })
  const lockRef = useRef(false)
  const cbRef = useRef(onResult)
  cbRef.current = onResult

  const secure = window.isSecureContext
  const supported = !!navigator.mediaDevices?.getUserMedia

  const stop = useCallback(async () => {
    clearTimeout(timerRef.current)
    timerRef.current = null
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    if (videoRef.current) videoRef.current.srcObject = null
    lastRef.current = { data: null, n: 0 }
    setAim('none')
    setStatus('idle')
  }, [])

  const emit = useCallback((text) => {
    if (lockRef.current) return
    lockRef.current = true
    if (navigator.vibrate) navigator.vibrate(60)
    stop()
    Promise.resolve(cbRef.current?.(text)).finally(() => { setTimeout(() => { lockRef.current = false }, 800) })
  }, [stop])

  const tick = useCallback(() => {
    const v = videoRef.current
    if (!streamRef.current || !v) return
    if (v.readyState >= 2 && v.videoWidth) {
      const side = Math.min(v.videoWidth, v.videoHeight) * TARGET
      const sx = (v.videoWidth - side) / 2
      const sy = (v.videoHeight - side) / 2
      const out = Math.round(Math.min(side, 560))
      const c = canvasRef.current || (canvasRef.current = document.createElement('canvas'))
      c.width = c.height = out
      const ctx = c.getContext('2d', { willReadFrequently: true })
      ctx.drawImage(v, sx, sy, side, side, 0, 0, out, out)
      const { codes, answer } = scanRegion(ctx.getImageData(0, 0, out, out))
      if (codes.length > 1) { lastRef.current = { data: null, n: 0 }; setAim('multiple') }
      else if (!answer) { lastRef.current = { data: null, n: 0 }; setAim('none') }
      else {
        const last = lastRef.current
        lastRef.current = last.data === answer ? { data: answer, n: last.n + 1 } : { data: answer, n: 1 }
        setAim('one')
        if (lastRef.current.n >= STABLE_FRAMES) { emit(answer); return }
      }
    }
    timerRef.current = setTimeout(tick, FRAME_MS)
  }, [emit])

  const start = useCallback(async (index = camIndex) => {
    setError(null)
    if (!secure) { setStatus('error'); setError('insecure'); return }
    if (!supported) { setStatus('error'); setError('unsupported'); return }
    setStatus('starting')
    try {
      await stop()
      setStatus('starting')
      const video = index >= 0 && cameras[index] ? { deviceId: { exact: cameras[index].deviceId } }
        : { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } }
      const stream = await navigator.mediaDevices.getUserMedia({ video, audio: false })
      streamRef.current = stream
      const v = videoRef.current
      v.srcObject = stream
      v.setAttribute('playsinline', '')
      v.muted = true
      await v.play()
      if (!cameras.length) {
        try { setCameras((await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'videoinput')) } catch { /* ignore */ }
      }
      setStatus('scanning')
      timerRef.current = setTimeout(tick, FRAME_MS)
    } catch (e) {
      const msg = String(e?.name || e?.message || e)
      streamRef.current?.getTracks().forEach((t) => t.stop())
      streamRef.current = null
      setStatus('error')
      setError(/NotAllowed|Permission/i.test(msg) ? 'denied' : /NotFound|Requested device|Overconstrained/i.test(msg) ? 'nocamera' : /NotReadable|in use/i.test(msg) ? 'busy' : msg)
    }
  }, [camIndex, cameras, secure, stop, supported, tick])

  useEffect(() => () => { stop() }, [stop])
  useEffect(() => { if (mode !== 'camera') stop() }, [mode, stop])

  const switchCamera = () => {
    const next = cameras.length ? (camIndex + 1) % cameras.length : -1
    setCamIndex(next)
    start(next)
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

  return (
    <div className={cn('space-y-3', className)}>
      <Tabs value={mode} onChange={setMode} className="w-full [&>button]:flex-1"
        items={[{ value: 'camera', label: 'Camera', icon: Camera }, { value: 'upload', label: 'Upload', icon: ImageUp }, { value: 'device', label: 'Scanner', icon: Keyboard }]} />

      {mode === 'camera' && (
        <div className="relative mx-auto aspect-square w-full max-w-[360px] overflow-hidden rounded-2xl bg-navy-950 ring-1 ring-line">
          <video ref={videoRef} className="absolute inset-0 size-full object-cover" playsInline muted />
          {/* Targeting box: only codes inside it are read; the rest of the frame is dimmed. */}
          {status === 'scanning' && (
            <div className="pointer-events-none absolute inset-0">
              <div data-scan-target className={cn('absolute rounded-2xl transition-colors duration-200',
                aim === 'multiple' ? 'ring-[3px] ring-rose-400' : aim === 'one' ? 'ring-[3px] ring-emerald-400' : 'ring-0')}
                style={{ inset: `${((1 - TARGET) / 2) * 100}%`, boxShadow: '0 0 0 9999px rgb(9 14 34 / 0.55)' }}>
                {['left-0 top-0 border-l-[3px] border-t-[3px] rounded-tl-2xl', 'right-0 top-0 border-r-[3px] border-t-[3px] rounded-tr-2xl',
                  'left-0 bottom-0 border-l-[3px] border-b-[3px] rounded-bl-2xl', 'right-0 bottom-0 border-r-[3px] border-b-[3px] rounded-br-2xl'].map((c) => (
                  <span key={c} className={cn('absolute size-8', c, aim === 'multiple' ? 'border-rose-400' : aim === 'one' ? 'border-emerald-400' : 'border-brand-400')} />
                ))}
                <Crosshair className="absolute left-1/2 top-1/2 size-6 -translate-x-1/2 -translate-y-1/2 text-white/40" />
                {aim === 'none' && (
                  <motion.div className="absolute inset-x-2 h-0.5 rounded-full bg-gradient-to-r from-transparent via-brand-400 to-transparent shadow-[0_0_14px_2px_rgb(129_140_248/0.7)]"
                    initial={{ top: '4%' }} animate={{ top: ['4%', '96%', '4%'] }} transition={{ duration: 2.4, repeat: Infinity, ease: 'easeInOut' }} />
                )}
              </div>
              <div className="absolute inset-x-0 top-3 flex justify-center px-3">
                <span role="status" aria-live="polite" className={cn('rounded-full px-3 py-1 text-[12px] font-medium text-white backdrop-blur',
                  aim === 'multiple' ? 'bg-rose-600/90' : aim === 'one' ? 'bg-emerald-600/90' : 'bg-navy-950/70')}>
                  {aim === 'multiple' ? 'Aim at one QR code — more than one is inside the box' : aim === 'one' ? 'Hold steady…' : 'Place one answer QR inside the box'}
                </span>
              </div>
            </div>
          )}
          {status !== 'scanning' && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-navy-950/85 p-6 text-center text-white">
              {status === 'error' ? <CameraOff className="size-8 text-rose-300" /> : <ScanLine className="size-9 text-brand-300" />}
              <p className="max-w-[240px] text-[13px] text-navy-200">
                {status === 'starting' ? 'Starting camera…' : status === 'error' ? errorText?.title : hint || 'Point your camera at the QR code'}
              </p>
              {status !== 'starting' && (
                <Button onClick={() => start()} loading={busy} icon={status === 'error' ? RefreshCw : Camera} disabled={busy}>
                  {status === 'error' ? 'Try again' : 'Start camera'}
                </Button>
              )}
            </div>
          )}
          {status === 'scanning' && (
            <div className="absolute inset-x-0 bottom-0 flex items-center justify-between gap-2 bg-gradient-to-t from-navy-950/80 to-transparent p-3">
              <span className="flex items-center gap-1.5 text-xs font-medium text-white"><span className="size-2 animate-pulse rounded-full bg-emerald-400" />Scanning</span>
              <div className="flex gap-1.5">
                {cameras.length > 1 && <Button size="icon-sm" variant="secondary" onClick={switchCamera} aria-label="Switch camera"><SwitchCamera className="size-4" /></Button>}
                <Button size="sm" variant="secondary" onClick={stop}>Stop</Button>
              </div>
            </div>
          )}
        </div>
      )}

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
