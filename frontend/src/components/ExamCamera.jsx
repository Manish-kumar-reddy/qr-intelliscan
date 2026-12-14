// Camera parts of the mobile exam: notice and consent, the check before starting, and the small preview while writing.
import { useState } from 'react'
import { Camera, CameraOff, CheckCircle2, ChevronDown, ChevronUp, RefreshCw, ShieldCheck, TriangleAlert, VideoOff } from 'lucide-react'
import { cn } from '../lib/utils'
import { Button, Callout } from './ui/primitives'

const HELP = {
  denied: 'The camera is blocked. Open the site settings beside the address (the lock or tune icon), allow the camera, then try again.',
  unavailable: 'No front camera was found, or this browser does not allow it. Ask your trainer to let you take the exam without a camera.',
  interrupted: 'The camera is busy or was stopped. Close other apps that use the camera (calls, recorders), then try again.',
}

/** What the person sees about their own picture. */
export function advice(cam) {
  if (cam.state !== 'live') return { ok: false, text: cam.state === 'starting' ? 'Starting the camera…' : 'Camera off' }
  const s = cam.look
  if (!s) return { ok: false, text: 'Checking…' }
  if (s.contrast < 9 || s.light < 14) return { ok: false, text: 'Camera covered or too dark' }
  if (s.faces == null) return { ok: true, text: 'Camera on' }
  if (s.faces === 0) return { ok: false, text: 'No face visible' }
  if (s.faces > 1) return { ok: false, text: `${s.faces} faces visible` }
  return { ok: true, text: s.light < 45 ? 'Face visible, light is low' : 'Face visible' }
}

export function CameraNotice({ settings }) {
  const c = settings.camera
  return (
    <div className="space-y-2 text-[13px] text-muted" data-testid="camera-notice">
      <p>This exam uses your <b className="text-fg">front camera from start to finish</b>.</p>
      <ul className="list-disc space-y-1 pl-5">
        <li>Only your trainer and administrators can see the live picture, and only while you write.</li>
        <li><b className="text-fg">Nothing is recorded:</b> no video, no pictures, no sound. The microphone stays off.</li>
        <li>Your phone counts how many faces are visible. It does not recognise you and no facial data is created or sent.</li>
        <li>Recorded as text with the time: {[c.multi_face && `more than one face for ${c.multi_face_s} seconds`, c.no_face && `no face for ${c.no_face_s} seconds or a covered camera`, 'a camera that stops'].filter(Boolean).join(', ')}. These checks can be wrong, so your trainer looks at them. They never disqualify you by themselves.</li>
        <li>The camera stops when you submit or leave. If you do not want to be filmed, ask your trainer before starting.</li>
      </ul>
    </div>
  )
}

/** "Scan first" with the front camera: the notice before the first scan. Nothing is filmed before the person agrees. */
export function ScanCameraConsent({ camera: c, busy, error, onAgree }) {
  const [ok, setOk] = useState(false)
  return (
    <div className="space-y-4" data-testid="scan-camera-consent">
      <p className="flex items-center gap-2 text-lg font-semibold"><ShieldCheck className="size-5 text-brand-600" />Front camera after scanning</p>
      <ul className="list-disc space-y-1.5 pl-5 text-[13px] text-muted">
        <li>The <b className="text-fg">rear camera</b> only reads the QR code and stops as soon as the code is accepted. Its picture is never sent anywhere.</li>
        <li>Then your <b className="text-fg">front camera</b> runs while you wait and answer, until the next code has to be scanned or the assessment ends.</li>
        <li>Only your trainer and administrators can see the live picture. <b className="text-fg">Nothing is recorded:</b> no video, no pictures, no sound.</li>
        <li>Your phone counts how many faces are visible. It does not recognise you. Recorded as text with the time: {[c.multi_face && `more than one face for ${c.multi_face_s} seconds`, c.no_face && `no face for ${c.no_face_s} seconds or a covered camera`, 'a camera that stops'].filter(Boolean).join(', ')}. These checks can be wrong and never disqualify you by themselves.</li>
        <li>Switching between the two cameras is part of the assessment and is never recorded against you.</li>
      </ul>
      <p className="text-[13px] text-muted">If you do not want to be filmed, do not agree and tell your trainer. They can allow you to take part without a camera.</p>
      <label className="flex items-start gap-2.5 text-[13.5px] font-medium"><input type="checkbox" className="mt-0.5 size-4 accent-brand-600" checked={ok} onChange={(e) => setOk(e.target.checked)} data-testid="scan-consent-check" />I have read this and agree to the front camera.</label>
      {error && <Callout tone="amber">{error}</Callout>}
      <Button size="lg" className="w-full" icon={Camera} disabled={!ok} loading={busy} onClick={onAgree} data-testid="scan-consent-agree">Agree and scan</Button>
    </div>
  )
}

/** My own picture while waiting and answering: one line, so that it never covers the letters. */
export function CameraStrip({ cam }) {
  const a = advice(cam)
  const lost = !['live', 'starting', 'off'].includes(cam.state)
  return (
    <div className={cn('mb-4 flex items-center gap-3 rounded-xl border p-2 text-[12.5px]', lost && 'flex-wrap', lost ? 'border-rose-300 bg-rose-50 dark:border-rose-500/30 dark:bg-rose-500/10' : 'border-line')} data-testid="camera-strip" data-state={cam.state} data-faces={cam.look?.faces ?? ''}>
      <Picture cam={cam} className="h-14 w-11" />
      <div className="min-w-0 flex-1">
        <p className="flex items-center gap-1.5 font-medium"><span className={cn('size-2 shrink-0 rounded-full', cam.state === 'live' ? 'animate-pulse bg-rose-500' : 'bg-navy-300')} />Front camera: {a.text}</p>
        <p className="text-muted">{lost ? `${HELP[cam.state]} Your trainer has been informed. You can still answer.` : 'Live for your trainer only. Nothing is recorded.'}</p>
      </div>
      {lost && <Button size="sm" variant="secondary" className="w-full" icon={RefreshCw} onClick={cam.start}>Try again</Button>}
    </div>
  )
}

/** Before the exam: agree, then test the camera. */
export function CameraCheck({ settings, cam, agreed, onAgree }) {
  const a = advice(cam)
  return (
    <div className="space-y-3 rounded-xl border border-line p-4" data-testid="camera-check" data-state={cam.state}>
      <p className="flex items-center gap-2 text-[14px] font-semibold"><ShieldCheck className="size-4 text-brand-600" />Live camera</p>
      <CameraNotice settings={settings} />
      <label className="flex items-start gap-2.5 text-[13.5px] font-medium"><input type="checkbox" className="mt-0.5 size-4 accent-brand-600" checked={agreed} onChange={(e) => onAgree(e.target.checked)} data-testid="camera-consent" />I have read this and agree to the live camera for this exam.</label>
      {agreed && (
        <div className="flex items-center gap-3">
          <Picture cam={cam} className="h-32 w-24" />
          <div className="min-w-0 flex-1 text-[13px]">
            {cam.state === 'live' ? <>
              <p className={cn('flex items-center gap-1.5 font-medium', a.ok ? 'text-emerald-600 dark:text-emerald-400' : 'text-amber-600 dark:text-amber-400')} data-testid="camera-advice">{a.ok ? <CheckCircle2 className="size-4" /> : <TriangleAlert className="size-4" />}{a.text}</p>
              <p className="mt-1 text-xs text-muted">Put the phone where your whole face is visible, with light in front of you and nobody behind you (also no portraits).</p>
              {cam.detector === 'missing' && <p className="mt-1 text-xs text-muted">This browser cannot count faces. The live picture still works.</p>}
            </> : cam.state === 'starting' ? <p className="text-muted">Please allow the camera when your browser asks.</p> : <>
              <p className="text-amber-700 dark:text-amber-300">{HELP[cam.state]}</p>
              <Button size="sm" variant="secondary" icon={RefreshCw} className="mt-2" onClick={cam.start}>Try again</Button>
            </>}
          </div>
        </div>
      )}
    </div>
  )
}

const Picture = ({ cam, className }) => (
  <div className={cn('relative shrink-0 overflow-hidden rounded-lg bg-black', className)}>
    <video ref={cam.attach} playsInline muted autoPlay className={cn('size-full object-cover [transform:scaleX(-1)]', cam.state !== 'live' && 'opacity-0')} data-testid="camera-preview" />
    {cam.state !== 'live' && <span className="absolute inset-0 grid place-items-center text-white/70"><VideoOff className="size-6" /></span>}
  </div>
)

/** Small preview in the corner. It can be folded, but the camera keeps running and says so. */
export function CameraPreview({ cam }) {
  const [small, setSmall] = useState(false)
  const a = advice(cam)
  return (
    <div className="fixed right-2 top-[118px] z-[15] w-[76px] select-none" data-testid="camera-tile" data-state={cam.state} data-faces={cam.look?.faces ?? ''}>
      <div className={cn('overflow-hidden rounded-xl border-2 bg-black shadow-pop', a.ok ? 'border-emerald-500' : 'border-amber-500')}>
        <div className={small ? 'h-0 overflow-hidden' : ''}><Picture cam={cam} className="h-[92px] w-full rounded-none" /></div>
        <button type="button" onClick={() => setSmall((s) => !s)} aria-label={small ? 'Show my camera' : 'Hide my camera picture'} className="flex w-full items-center justify-center gap-1 bg-navy-950 px-1 py-0.5 text-center text-[10px] font-medium leading-tight text-white"><span className="size-1.5 shrink-0 animate-pulse rounded-full bg-rose-500" /><span className="min-w-0 flex-1">{a.text}</span>{small ? <ChevronDown className="size-3" /> : <ChevronUp className="size-3" />}</button>
      </div>
    </div>
  )
}

/** Shown while the camera does not work. Writing stays possible: the time is running, and the trainer is informed. */
export function CameraLost({ cam }) {
  if (['live', 'starting', 'off'].includes(cam.state)) return null
  return (
    <Callout tone="red" icon={CameraOff} className="mb-4" title="Your camera is off">
      <p data-testid="camera-lost">{HELP[cam.state]} Your trainer has been informed.</p>
      <Button size="sm" className="mt-2" icon={Camera} onClick={cam.start}>Turn camera on</Button>
    </Callout>
  )
}
