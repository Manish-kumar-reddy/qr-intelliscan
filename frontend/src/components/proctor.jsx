// Shared pieces of monitored screens (mobile exam and QR scanner).
import { useEffect } from 'react'
import { createPortal } from 'react-dom'
import { motion } from 'framer-motion'
import { AlertTriangle, MonitorSmartphone, OctagonAlert, Smartphone, SmartphoneNfc, Wifi, WifiOff } from 'lucide-react'
import { useLive } from '../lib/live'
import { useProctor } from '../lib/proctor'
import { useWakeLock } from '../lib/wakeLock'
import { cn } from '../lib/utils'
import { Badge, Button, Callout } from './ui/primitives'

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
  return (
    <Overlay testid="exam-warning" tone={final ? 'red' : 'amber'} icon={final ? OctagonAlert : AlertTriangle} title={final ? 'Final warning' : w.by_trainer ? 'Message from your trainer' : 'Warning'}
      actions={<Button size="lg" onClick={() => onSeen(w.id)} autoFocus>I understand</Button>}>
      <p>{w.message}</p>
      {!w.by_trainer && limit && <p className="mt-2 font-medium text-fg">Page switches: {exam.attempt.switches} of {limit}</p>}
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

/** Monitoring of a QR assessment while its scanner (or answer page) is open: no answers pass through here. */
export function QrProctor({ aid, compact }) {
  const p = useProctor(aid)
  useAttemptPush(aid, p.beat)
  const wake = useWakeLock(p.running)
  const { join } = p
  useEffect(() => { join() }, [join])
  if (!p.exam) return null
  const att = p.exam.attempt
  return (
    <>
      {p.running && <div className="mb-3 flex flex-wrap items-center gap-1.5" data-testid="qr-proctor">
        <WakeBadge status={wake} /><NetBadge online={p.online} />
        {p.exam.settings.monitored && <Badge tone={att.switches ? 'amber' : 'gray'}><SmartphoneNfc className="size-3" />{att.switches ? `${att.switches} page switch${att.switches === 1 ? '' : 'es'}` : 'Monitored: stay on this page'}</Badge>}
      </div>}
      {att?.status === 'terminated' && !compact && <Callout tone="red" icon={OctagonAlert} className="mb-4" title="Your assessment was ended">{att.end_note || att.end_label}. Answers you confirmed earlier are saved; no more are accepted.</Callout>}
      <WarningOverlay exam={p.exam} onSeen={p.seen} />
    </>
  )
}
