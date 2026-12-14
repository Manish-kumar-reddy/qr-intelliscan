// Shared pieces of monitored screens (mobile exam and QR scanner).
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { motion } from 'framer-motion'
import { toast } from 'sonner'
import { AlertTriangle, Layers, LogOut, MonitorSmartphone, OctagonAlert, Smartphone, SmartphoneNfc, Wifi, WifiOff } from 'lucide-react'
import { useLive } from '../lib/live'
import { api } from '../lib/api'
import { leaveFullscreen, noteNavigation } from '../lib/proctor'
import { useQrSession } from '../lib/qrSession'
import { useWakeLock } from '../lib/wakeLock'
import { cn } from '../lib/utils'
import { Dialog } from './ui/dialog'
import { Badge, Button, Callout, Field, Textarea } from './ui/primitives'

const WAKE = {
  on: { tone: 'green', label: 'Screen stays on', title: 'The screen will not turn off by itself while this page is open. You can still lock it yourself.' },
  off: { tone: 'gray', label: 'Screen lock: normal', title: 'Your phone may dim the screen as usual.' },
  blocked: { tone: 'amber', label: 'Screen may turn off', title: 'The browser did not allow keeping the screen on (for example in battery saver). Touch the screen from time to time.' },
  unsupported: { tone: 'amber', label: 'Screen may turn off', title: 'This browser cannot keep the screen on. Increase your phone’s auto-lock time or touch the screen from time to time.' },
}
export function WakeBadge({ status, className }) {
  const w = WAKE[status] || WAKE.off
  return <Badge tone={w.tone} className={className}><span className="inline-flex items-center gap-1" title={w.title} data-testid="wake-status" data-status={status}><Smartphone className="size-3" />{w.label}</span></Badge>
}
export const NetBadge = ({ online }) => <Badge tone={online ? 'green' : 'amber'}><span className="inline-flex items-center gap-1" data-testid="net-status" data-online={online}>{online ? <Wifi className="size-3" /> : <WifiOff className="size-3" />}{online ? 'Online' : 'Offline'}</span></Badge>

/** Full-screen message above everything (also above the camera). */
export function Overlay({ tone = 'amber', icon: Icon = AlertTriangle, title, children, actions, testid }) {
  return createPortal(
    <div className="fixed inset-0 z-[400] grid place-items-center overflow-y-auto bg-navy-950/80 p-5 backdrop-blur-sm" role="alertdialog" aria-modal="true" aria-label={title} data-testid={testid}>
      <motion.div initial={{ scale: 0.95, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} className="w-full max-w-sm rounded-2xl border border-line bg-surface p-6 text-center shadow-pop">
        <div className={cn('mx-auto grid size-14 place-items-center rounded-full', tone === 'red' ? 'bg-rose-100 text-rose-600 dark:bg-rose-500/15' : 'bg-amber-100 text-amber-600 dark:bg-amber-500/15')}><Icon className="size-7" /></div>
        <h2 className="mt-4 text-lg font-semibold">{title}</h2>
        <div className="mt-2 text-[13.5px] text-muted">{children}</div>
        {actions && <div className="mt-5 flex flex-col gap-2">{actions}</div>}
      </motion.div>
    </div>, document.body)
}

export function WarningOverlay({ exam, onSeen }) {
  const w = exam?.warnings?.[0]
  if (!w || exam.attempt?.status !== 'in_progress') return null
  const limit = exam.settings?.limit
  const final = w.kind === 'final_warning'
  const over = exam.settings?.overlay
  return (
    <Overlay testid="exam-warning" tone={final ? 'red' : 'amber'} icon={final ? OctagonAlert : AlertTriangle} title={final ? 'Final warning' : w.by_trainer ? 'Message from your trainer' : 'Warning'}
      actions={<Button size="lg" onClick={() => onSeen(w.id)} autoFocus>I understand</Button>}>
      <p>{w.message}</p>
      {!w.by_trainer && w.about === 'overlay' && over?.limit && <p className="mt-2 font-medium text-fg" data-testid="warning-count">Suspected overlays: {exam.attempt.overlays} of {over.limit}</p>}
      {!w.by_trainer && limit && w.about === 'switch' && exam.attempt.switches > 0 && <p className="mt-2 font-medium text-fg">Page switches: {exam.attempt.switches} of {limit}</p>}
    </Overlay>
  )
}

export const OtherTab = ({ onTake }) => (
  <Overlay testid="other-tab" icon={MonitorSmartphone} title="Open in another tab" actions={<Button size="lg" onClick={onTake}>Continue here</Button>}>
    This assessment was opened in a newer tab or on another device. Only one can be used at a time; your answers and time are shared.
  </Overlay>
)

/** Reload the attempt at once when the server pushes a change (warning, ended by the trainer). */
export function useAttemptPush(aid, beat) {
  const { subscribe } = useLive()
  useEffect(() => subscribe((m) => { if (m.type === 'attempt' && m.assessment_id === Number(aid)) beat() }), [subscribe, aid, beat])
}

/**
 * Keeps the Back button inside the assessment. A browser may skip history entries that were added without a tap, so the
 * entry is added again at the first tap. The system's Home and power buttons cannot be handled by a website.
 */
export function useBackGuard(on, message = 'Use “Emergency exit” if you have to stop.') {
  const text = useRef(message)
  text.current = message
  useEffect(() => {
    if (!on) return undefined
    let tapped = false
    const arm = () => window.history.pushState({ ...window.history.state, qrisGuard: true }, '')
    const pop = () => { arm(); tapped = false; noteNavigation('/back'); toast.info('Please stay in your assessment', { id: 'nav-blocked', description: text.current }) }
    const tap = () => { if (!tapped) { tapped = true; arm() } }
    arm()
    window.addEventListener('popstate', pop)
    document.addEventListener('pointerup', tap, true)
    return () => { window.removeEventListener('popstate', pop); document.removeEventListener('pointerup', tap, true) }
  }, [on])
}

/** Emergency exit: asked twice, recorded, and everything (camera, screen lock, navigation) is released afterwards. */
export function LeaveDialog({ open, onClose, aid, mode, started, before, onLeft }) {
  const [reason, setReason] = useState('')
  const [sure, setSure] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) { setReason(''); setSure(false) } }, [open])
  const leave = async () => {
    setBusy(true)
    try {
      await before?.()
      const r = await api(`/api/exam/${aid}/leave`, { method: 'POST', body: { reason: reason.trim() || null } })
      leaveFullscreen()
      toast.success(r.left === 'left' ? 'You left the assessment' : 'You can open it again from Assessments while it runs')
      onClose()
      await onLeft?.(r)
    } catch (e) { toast.error('Not left yet', { description: e.status === 0 ? 'You are offline. Try again when you are connected.' : e.message }) } finally { setBusy(false) }
  }
  const text = !started ? 'You have not started yet. The website opens again, and you can still start while the assessment is running.'
    : mode === 'mobile' ? 'Your saved answers are submitted now. You cannot continue this assessment afterwards.'
      : 'Your confirmed answers are kept, but you cannot scan any more. Only your trainer can let you back in.'
  return (
    <Dialog open={open} onClose={() => !busy && onClose()} title="Leave the assessment?" icon={LogOut} size="sm" top
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Stay</Button><Button variant="danger" loading={busy} disabled={started && !sure} onClick={leave} data-testid="confirm-leave">{started && mode === 'mobile' ? 'Submit and leave' : 'Leave'}</Button></>}>
      <div className="space-y-4">
        <Callout tone="amber" icon={AlertTriangle}>{text} Your trainer sees that you left, and when.</Callout>
        <Field label="Reason (optional)">{(i) => <Textarea id={i} rows={2} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="For example: feeling unwell" />}</Field>
        {started && <label className="flex items-start gap-2.5 text-[13.5px]"><input type="checkbox" className="mt-0.5 size-4 accent-brand-600" checked={sure} onChange={(e) => setSure(e.target.checked)} data-testid="leave-sure" />I understand and want to leave now.</label>}
      </div>
    </Dialog>
  )
}

/** How many suspected overlays were recorded, with the limit: 0/3, 1/3 … Always visible when there is a limit. */
export function OverlayBadge({ exam }) {
  const o = exam?.settings?.overlay
  const n = exam?.attempt?.overlays || 0
  if (!o || (!o.limit && !n)) return null
  return <Badge tone={o.limit && n >= o.limit ? 'red' : n ? 'amber' : 'gray'}><span className="inline-flex items-center gap-1" title="Suspected Circle to Search / External Overlay" data-testid="overlay-count"><Layers className="size-3" />Overlays {o.limit ? `${n}/${o.limit}` : n}</span></Badge>
}

/** Status of a monitored QR assessment (the monitoring itself runs in lib/qrSession.jsx, above the pages). */
export function QrProctor({ compact }) {
  const { p } = useQrSession()
  const wake = useWakeLock(!!p?.running)
  if (!p?.exam) return p?.error && p.error.data?.reason !== 'other_assessment' ? null : p?.error ? <Callout tone="amber" icon={AlertTriangle} className="mb-4" title="Another assessment is running">{p.error.message}</Callout> : null
  const { attempt: att, settings } = p.exam
  return (
    <>
      {p.running && <div className="mb-3 flex flex-wrap items-center gap-1.5" data-testid="qr-proctor">
        <WakeBadge status={wake} /><NetBadge online={p.online} />
        {settings.monitored && <Badge tone={att.switches ? 'amber' : 'gray'}><SmartphoneNfc className="size-3" /><span data-testid="qr-switches">{att.switches ? `${att.switches}${settings.limit ? ` of ${settings.limit}` : ''} page switch${att.switches === 1 && !settings.limit ? '' : 'es'}` : 'Monitored: stay on this page'}</span></Badge>}
        <OverlayBadge exam={p.exam} />
      </div>}
      {att?.status === 'terminated' && !compact && <Callout tone="red" icon={OctagonAlert} className="mb-4" title="Your assessment was ended">{String(att.end_note || att.end_label || '').replace(/\.$/, '')}. Answers you confirmed earlier are saved; no more are accepted.</Callout>}
      {att?.end_reason === 'left_early' && !compact && <Callout tone="amber" icon={LogOut} className="mb-4" title="You left this assessment">Answers you confirmed earlier are saved. Only your trainer can let you back in.</Callout>}
      <WarningOverlay exam={p.exam} onSeen={p.seen} />
    </>
  )
}
