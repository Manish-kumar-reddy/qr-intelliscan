import { useEffect, useState } from 'react'
import { Camera, ImageUp, Keyboard, ScanLine, ShieldAlert } from 'lucide-react'
import { cn } from '../lib/utils'
import { decodeImageFile } from '../lib/qrFile'
import { classify } from '../lib/qrLabel'
import { Button, Callout, Input, Tabs } from './ui/primitives'
import { LensScanner } from './LensScanner'

/**
 * The one QR entry point used by every workflow (global scan, attendance, intern attendance, assessment answers,
 * meeting rooms, QR Tools):
 * - Camera: the full-screen LensScanner. Every detected code is outlined with its own pill; nothing happens until the
 *   user taps the code they want. The chosen payload is handed to onResult; the caller keeps its own server-side
 *   checks (and, for assessment answers, its confirmation step).
 * - Upload: a photo is decoded on this device; with several codes the user picks one from a list (never automatic).
 * - Scanner: USB / Bluetooth keyboard-wedge scanners that type the content and press Enter.
 * Frames are processed in memory on this device and never uploaded or stored.
 */
export function QrScanner({ onResult, onProcess, busy = false, className, hint, defaultMode = 'camera', autoStart = false, intent, title, onCancel, locked = false, bar = null, privacy: hidden = false, qrOnly = false, cameraOnly = false, assessmentId = null, single = false }) {
  const privacy = hidden || qrOnly
  const [mode, setMode] = useState(defaultMode)
  const [open, setOpen] = useState(false)
  const [manual, setManual] = useState('')
  const [fileCodes, setFileCodes] = useState(null)   // several codes in an uploaded photo: the user chooses
  const [error, setError] = useState(null)

  useEffect(() => { if (autoStart && mode === 'camera') setOpen(true) }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const emit = (payload) => { setFileCodes(null); setError(null); onResult?.(payload) }

  const onFile = async (file) => {
    if (!file) return
    setError(null); setFileCodes(null)
    try {
      const codes = await decodeImageFile(file)
      if (codes.length === 0) setError('No QR code was found in this photo. Make sure it is sharp, well lit and large enough.')
      else if (codes.length === 1) emit(codes[0])
      else setFileCodes(codes)
    } catch { setError('This image could not be read. Try a JPG or PNG photo.') }
  }

  return (
    <div className={cn('space-y-3', className)}>
      {!locked && !privacy && !cameraOnly && <Tabs value={mode} onChange={(m) => { setMode(m); setFileCodes(null); setError(null) }} className="w-full [&>button]:flex-1"
        items={[{ value: 'camera', label: 'Camera', icon: Camera }, { value: 'upload', label: 'Upload', icon: ImageUp }, { value: 'device', label: 'Scanner', icon: Keyboard }]} />}

      {mode === 'camera' && (
        <div className="relative mx-auto flex w-full max-w-[420px] flex-col items-center justify-center gap-3 overflow-hidden rounded-2xl bg-navy-950 px-6 py-10 text-center text-white ring-1 ring-line">
          <span className="grid size-14 place-items-center rounded-full bg-white/10"><ScanLine className="size-7" /></span>
          <p className="max-w-[300px] text-[13.5px] text-navy-200">{hint || 'Open the full-screen camera. Every QR code it sees is highlighted; tap the one you want.'}</p>
          <Button icon={Camera} loading={busy} disabled={busy} onClick={() => setOpen(true)} data-testid="open-lens">Open camera</Button>
          <p className="text-[11px] text-white/50">Pinch, trackpad or scroll to zoom · nothing opens until you tap</p>
        </div>
      )}

      {mode === 'upload' && (
        <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-line bg-subtle/40 px-6 py-10 text-center transition hover:border-brand-400 hover:bg-brand-50/40 dark:hover:bg-brand-500/5">
          <ImageUp className="size-7 text-muted" />
          <span className="text-sm font-medium">Choose or take a photo of the QR code</span>
          <span className="text-xs text-muted">PNG or JPEG — decoded on this device</span>
          <input type="file" accept="image/*" className="hidden" onChange={(e) => { onFile(e.target.files?.[0]); e.target.value = '' }} />
        </label>
      )}

      {fileCodes && (
        <div className="space-y-2 rounded-xl border border-line p-3" data-testid="file-codes">
          <p className="text-[13px] font-medium">{fileCodes.length} QR codes found in the photo. Choose the one you want:</p>
          {fileCodes.map((c, i) => <Button key={c} variant="secondary" className="w-full justify-start" onClick={() => emit(c)}>{i + 1}. {classify(c).label}</Button>)}
        </div>
      )}

      {mode === 'device' && (
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (manual.trim()) { emit(manual.trim()); setManual('') } }}>
          <Input autoFocus value={manual} onChange={(e) => setManual(e.target.value)} placeholder="Focus here and scan with a USB / Bluetooth scanner, or paste a link" icon={Keyboard} />
          <p className="text-xs text-muted">Keyboard-wedge scanners type the QR content and press Enter automatically. Dedicated hardware support is experimental and has not been validated on physical devices.</p>
          <Button type="submit" className="w-full" loading={busy} disabled={!manual.trim()}>Submit code</Button>
        </form>
      )}

      {error && <Callout tone="amber" icon={ShieldAlert} title="Not read">{error}</Callout>}

      <LensScanner open={open} privacy={privacy} qrOnly={qrOnly} single={single} assessmentId={assessmentId} locked={locked} bar={bar} title={title || 'Scan QR codes'} intent={intent}
        onClose={() => { setOpen(false); onCancel?.() }}
        onSelect={(payload) => {
          // Attendance: the scanner stays open, shows the outcome and closes itself after a success.
          if (onProcess) return onProcess(payload)
          setOpen(false); emit(payload)
        }} />
    </div>
  )
}
