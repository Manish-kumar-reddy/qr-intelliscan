import { CheckCircle2, Circle, Clock, MapPinOff, XCircle } from 'lucide-react'
import { Badge } from './ui/primitives'
import { cn, fmtTime } from '../lib/utils'

export const DAY_STATUS = {
  full: { label: 'Full day', tone: 'green' },
  partial: { label: 'Partial', tone: 'amber' },
  in_progress: { label: 'In progress', tone: 'brand' },
  absent: { label: 'Absent', tone: 'red' },
  pending: { label: 'Not started', tone: 'gray' },
  upcoming: { label: 'Upcoming', tone: 'gray' },
  non_working: { label: 'Non-working day', tone: 'gray' },
  not_joined: { label: '—', tone: 'gray' },
  ended: { label: 'Internship ended', tone: 'gray' },
  outside_internship: { label: 'Outside internship dates', tone: 'gray' },
}
export const DayStatus = ({ status }) => {
  const s = DAY_STATUS[status] || { label: status, tone: 'gray' }
  return <Badge tone={s.tone} dot>{s.label}</Badge>
}

export const ROOM_STATE = {
  available: { label: 'Available now', tone: 'green' },
  reserved: { label: 'Reserved soon', tone: 'amber' },
  occupied: { label: 'Occupied', tone: 'red' },
}
export const RoomState = ({ state }) => <Badge tone={ROOM_STATE[state]?.tone} dot>{ROOM_STATE[state]?.label || state}</Badge>

export const ASSESSMENT_STATE = {
  draft: { label: 'Draft', tone: 'gray' },
  scheduled: { label: 'Scheduled', tone: 'sky' },
  active: { label: 'Live', tone: 'green' },
  ended: { label: 'Ended', tone: 'violet' },
}
export const AssessmentState = ({ state }) => <Badge tone={ASSESSMENT_STATE[state]?.tone} dot>{ASSESSMENT_STATE[state]?.label || state}</Badge>

const CP = {
  completed: { icon: CheckCircle2, cls: 'text-emerald-600 bg-emerald-50 ring-emerald-200 dark:bg-emerald-500/10 dark:ring-emerald-400/20', label: 'Checked in' },
  flagged: { icon: MapPinOff, cls: 'text-amber-600 bg-amber-50 ring-amber-200 dark:bg-amber-500/10 dark:ring-amber-400/20', label: 'Flagged location' },
  open: { icon: Clock, cls: 'text-brand-600 bg-brand-50 ring-brand-200 dark:bg-brand-500/10 dark:ring-brand-400/30 animate-pulse', label: 'Open now' },
  missed: { icon: XCircle, cls: 'text-rose-600 bg-rose-50 ring-rose-200 dark:bg-rose-500/10 dark:ring-rose-400/20', label: 'Missed' },
  upcoming: { icon: Circle, cls: 'text-faint bg-subtle ring-line', label: 'Upcoming' },
  non_working: { icon: Circle, cls: 'text-faint bg-subtle ring-line', label: 'Off day' },
}

const to12 = (hhmm) => { const [h, m] = hhmm.split(':').map(Number); return `${((h + 11) % 12) + 1}:${String(m).padStart(2, '0')} ${h >= 12 ? 'PM' : 'AM'}` }
export const windowRange = (w) => `${to12(w.start)} – ${to12(w.end)}`

export function Checkpoints({ checkpoints = [] }) {
  return (
    <ol className="grid gap-3 sm:grid-cols-3">
      {checkpoints.map((c) => {
        const s = CP[c.state] || CP.upcoming
        return (
          <li key={c.key} className={cn('rounded-xl border border-line bg-surface p-3.5', c.state === 'open' && 'border-brand-300 ring-4 ring-brand-500/10 dark:border-brand-400/40')}>
            <div className="flex items-center gap-2.5">
              <span className={cn('grid size-8 place-items-center rounded-full ring-1', s.cls)}><s.icon className="size-4" /></span>
              <div className="min-w-0">
                <p className="text-[13px] font-semibold">{c.label}</p>
                <p className="text-xs text-muted tabular">{windowRange(c)}</p>
              </div>
            </div>
            <div className="mt-3 flex items-center justify-between text-xs">
              <span className="text-muted">{s.label}</span>
              {c.record && <span className="font-semibold tabular">{fmtTime(c.record.scanned_at)}</span>}
            </div>
          </li>
        )
      })}
    </ol>
  )
}
