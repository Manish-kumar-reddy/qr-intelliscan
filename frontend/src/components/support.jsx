import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { Bell, CheckCheck, ChevronDown, ImagePlus, Info, Route, Send, Star, X } from 'lucide-react'
import { toast } from 'sonner'
import { api, newRequestId } from '../lib/api'
import { collectDiagnostics } from '../lib/monitor'
import { useApi, useDebounced } from '../lib/hooks'
import { cn, relativeTime } from '../lib/utils'
import { Badge, Button, Field, Input, Select, Textarea } from './ui/primitives'

/* ------------------------------------------------------------------ status badges */
export const TICKET_STATUS = {
  open: { label: 'Open', tone: 'sky' },
  assigned: { label: 'Assigned', tone: 'brand' },
  in_progress: { label: 'In progress', tone: 'violet' },
  waiting_user: { label: 'Waiting for user', tone: 'amber' },
  resolved: { label: 'Resolved', tone: 'green' },
  closed: { label: 'Closed', tone: 'gray' },
  reopened: { label: 'Reopened', tone: 'red' },
}
export const TicketStatus = ({ status }) => <Badge tone={TICKET_STATUS[status]?.tone || 'gray'} dot>{TICKET_STATUS[status]?.label || status}</Badge>

const PRIORITY_TONE = { low: 'gray', normal: 'sky', high: 'amber', critical: 'red' }
export const PriorityBadge = ({ priority }) => <Badge tone={PRIORITY_TONE[priority] || 'gray'}>{priority ? priority[0].toUpperCase() + priority.slice(1) : '—'}</Badge>

const SEVERITY_TONE = { low: 'gray', medium: 'sky', high: 'amber', critical: 'red' }
export const SeverityBadge = ({ severity }) => <Badge tone={SEVERITY_TONE[severity] || 'gray'}>{severity ? severity[0].toUpperCase() + severity.slice(1) : '—'}</Badge>

export const INCIDENT_STATUS = {
  open: { label: 'Open', tone: 'red' }, investigating: { label: 'Investigating', tone: 'amber' },
  fix_in_progress: { label: 'Fix in progress', tone: 'violet' }, fixed_pending_verification: { label: 'Fixed - verifying', tone: 'sky' },
  resolved: { label: 'Resolved', tone: 'green' }, closed: { label: 'Closed', tone: 'gray' }, reopened: { label: 'Reopened', tone: 'red' },
}
export const IncidentStatus = ({ status }) => <Badge tone={INCIDENT_STATUS[status]?.tone || 'gray'} dot>{INCIDENT_STATUS[status]?.label || status}</Badge>

export const HEALTH = {
  operational: { label: 'Operational', tone: 'green', dot: 'bg-emerald-500' },
  degraded: { label: 'Degraded', tone: 'amber', dot: 'bg-amber-500' },
  unavailable: { label: 'Unavailable', tone: 'red', dot: 'bg-rose-500' },
  not_configured: { label: 'Not configured', tone: 'gray', dot: 'bg-navy-300 dark:bg-navy-500' },
  unknown: { label: 'Unknown', tone: 'gray', dot: 'bg-navy-300 dark:bg-navy-500' },
}
export const HealthBadge = ({ status }) => <Badge tone={HEALTH[status]?.tone || 'gray'} dot>{HEALTH[status]?.label || status}</Badge>

export const TEAM_LABEL = { admin: 'Admin', trainer: 'Trainer', technical: 'Technical Support', ai: 'AI Support Assistant' }

/* ------------------------------------------------------------------ meta (categories, modules) */
let metaCache = null
export function useSupportMeta() {
  const [meta, setMeta] = useState(metaCache)
  useEffect(() => {
    if (metaCache) return
    api('/api/support/meta').then((m) => { metaCache = m; setMeta(m) }).catch(() => {})
  }, [])
  return meta
}
export const clearSupportMeta = () => { metaCache = null }

/* ------------------------------------------------------------------ stars */
export function Stars({ value = 0, onChange, size = 'md', label = 'Rating' }) {
  const [hover, setHover] = useState(0)
  const s = size === 'sm' ? 'size-3.5' : 'size-6'
  if (!onChange) {
    return <span className="inline-flex" aria-label={`${value} of 5 stars`}>{[1, 2, 3, 4, 5].map((i) => <Star key={i} className={cn(s, i <= value ? 'fill-amber-400 text-amber-400' : 'text-line')} />)}</span>
  }
  return (
    <div className="inline-flex gap-1" role="radiogroup" aria-label={label} onMouseLeave={() => setHover(0)}>
      {[1, 2, 3, 4, 5].map((i) => (
        <button key={i} type="button" role="radio" aria-checked={value === i} aria-label={`${i} star${i > 1 ? 's' : ''}`}
          onMouseEnter={() => setHover(i)} onClick={() => onChange(i)} className="rounded p-0.5 transition hover:scale-110 focus-visible:outline-2 focus-visible:outline-brand-500">
          <Star className={cn(s, i <= (hover || value) ? 'fill-amber-400 text-amber-400' : 'text-faint')} />
        </button>
      ))}
    </div>
  )
}

/* ------------------------------------------------------------------ screenshot picker */
const IMG_TYPES = ['image/png', 'image/jpeg', 'image/webp']
function Thumb({ file }) {
  const [src, setSrc] = useState(null)
  useEffect(() => { const u = URL.createObjectURL(file); setSrc(u); return () => URL.revokeObjectURL(u) }, [file])
  return src ? <img src={src} alt="" className="size-8 rounded object-cover" /> : <span className="size-8 rounded bg-line" />
}
export function ScreenshotPicker({ files, onChange, max = 5 }) {
  const ref = useRef(null)
  const add = (list) => {
    const next = [...files]
    for (const f of list) {
      if (!IMG_TYPES.includes(f.type)) { toast.error(`${f.name}: only PNG, JPG or WebP screenshots`); continue }
      if (f.size > 5 * 1024 * 1024) { toast.error(`${f.name} is larger than 5 MB`); continue }
      if (next.length >= max) { toast.error(`At most ${max} screenshots`); break }
      next.push(f)
    }
    onChange(next)
  }
  return (
    <div className="space-y-2">
      <input ref={ref} type="file" accept={IMG_TYPES.join(',')} multiple hidden onChange={(e) => { add([...e.target.files]); e.target.value = '' }} />
      {files.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {files.map((f, i) => (
            <li key={i} className="flex items-center gap-2 rounded-lg border border-line bg-subtle px-2 py-1 text-xs">
              <Thumb file={f} />
              <span className="max-w-[140px] truncate">{f.name}</span>
              <button type="button" aria-label={`Remove ${f.name}`} onClick={() => onChange(files.filter((_, j) => j !== i))} className="text-faint hover:text-fg"><X className="size-3.5" /></button>
            </li>
          ))}
        </ul>
      )}
      {files.length < max && <Button variant="secondary" size="sm" icon={ImagePlus} onClick={() => ref.current?.click()}>Add screenshot</Button>}
      <p className="text-xs text-muted">PNG, JPG or WebP up to 5 MB. Hide passwords or personal details before attaching. Photos are re-encoded and their location/camera data removed.</p>
    </div>
  )
}

export async function uploadScreenshots(ticketId, files) {
  let ok = 0
  for (const f of files) {
    const form = new FormData()
    form.append('file', f)
    try { await api(`/api/support/tickets/${ticketId}/attachments`, { method: 'POST', form }); ok += 1 } catch (e) { toast.error(`${f.name}: ${e.message}`) }
  }
  return ok
}

/* ------------------------------------------------------------------ new ticket */
export function NewTicketForm({ initial = {}, source = 'app', onCreated, onCancel, compact }) {
  const meta = useSupportMeta()
  const navigate = useNavigate()
  const [f, setF] = useState({ subject: '', description: '', category: '', module: '', priority: '', related_assessment_id: '', ...initial })
  const [files, setFiles] = useState([])
  const [busy, setBusy] = useState(false)
  const [showDiag, setShowDiag] = useState(false)
  const token = useMemo(() => newRequestId().replace('web-', 'tkt-'), [])     // idempotency: a double-click makes one ticket
  const diagnostics = useMemo(() => collectDiagnostics(), [])
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  const text = useDebounced(`${f.subject}|${f.description}|${f.category}|${f.module}|${f.related_assessment_id}`, 600)
  const [route, setRoute] = useState(null)

  useEffect(() => {
    if (f.subject.trim().length < 3 && f.description.trim().length < 5) { setRoute(null); return }
    let live = true
    api('/api/support/classify', { method: 'POST', body: { subject: f.subject, description: f.description, category: f.category || null, module: f.module || null, related_assessment_id: f.related_assessment_id ? Number(f.related_assessment_id) : null } })
      .then((r) => live && setRoute(r)).catch(() => {})
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text])

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const t = await api('/api/support/tickets', { method: 'POST', body: {
        subject: f.subject.trim(), description: f.description.trim(), category: f.category || null, module: f.module || null,
        priority: f.priority || null, related_assessment_id: f.related_assessment_id ? Number(f.related_assessment_id) : null,
        diagnostics: { ...diagnostics, ...(initial.diagnostics || {}) }, source, client_token: token,
      } })
      if (files.length) await uploadScreenshots(t.id, files)
      toast.success(`Ticket ${t.number} created`, { description: t.assignee ? `Assigned to ${t.assignee.name}` : TEAM_LABEL[t.team] })
      onCreated ? onCreated(t) : navigate(`/help/tickets/${t.id}`)
    } catch (err) {
      toast.error(err.message)
    } finally { setBusy(false) }
  }

  const showAssessment = (f.category === 'assessment' || route?.category === 'assessment') && meta?.my_assessments?.length > 0
  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Subject" required>{(id) => <Input id={id} value={f.subject} onChange={set('subject')} maxLength={160} minLength={3} required placeholder="e.g. My QR scan says the check-in window is closed" />}</Field>
      <Field label="What happened?" required hint="What were you doing, what did you expect, and what did you see? Never include your password.">
        {(id) => <Textarea id={id} value={f.description} onChange={set('description')} maxLength={5000} minLength={5} required rows={compact ? 4 : 6} />}
      </Field>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Category">{(id) => (
          <Select id={id} value={f.category} onChange={set('category')}>
            <option value="">Let us decide</option>
            {meta && Object.entries(meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>)}</Field>
        <Field label="Area of the app">{(id) => (
          <Select id={id} value={f.module} onChange={set('module')}>
            <option value="">Not sure</option>
            {meta && Object.entries(meta.modules).filter(([k]) => !['backend', 'database', 'storage', 'monitoring', 'frontend'].includes(k)).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>)}</Field>
        <Field label="Priority">{(id) => (
          <Select id={id} value={f.priority} onChange={set('priority')}>
            <option value="">Automatic</option>
            <option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option><option value="critical">Critical (outage)</option>
          </Select>)}</Field>
      </div>
      {showAssessment && (
        <Field label="Which assessment?" hint="The trainer who created it will receive the ticket.">{(id) => (
          <Select id={id} value={f.related_assessment_id} onChange={set('related_assessment_id')}>
            <option value="">Not specific</option>
            {meta.my_assessments.map((a) => <option key={a.id} value={a.id}>{a.title}</option>)}
          </Select>)}</Field>
      )}
      <Field label="Screenshots (optional)"><ScreenshotPicker files={files} onChange={setFiles} /></Field>
      {route && (
        <div className="flex items-start gap-2.5 rounded-xl border border-line bg-subtle/60 p-3 text-[13px]" aria-live="polite">
          <Route className="mt-0.5 size-4 shrink-0 text-brand-600 dark:text-brand-400" />
          <div>
            <p><span className="text-muted">Goes to</span> <span className="font-medium">{route.assignee ? `${route.assignee.name} (${TEAM_LABEL[route.team]})` : TEAM_LABEL[route.team]}</span>
              <span className="text-muted"> · {route.category_label} · {route.module_label} · {route.priority}</span></p>
            <p className="text-xs text-muted">{route.team === 'ai' ? 'The AI Support Assistant answers first; if that does not solve it, an administrator takes over.' : route.reason}</p>
          </div>
        </div>
      )}
      <div className="rounded-xl border border-line text-[13px]">
        <button type="button" onClick={() => setShowDiag((s) => !s)} aria-expanded={showDiag} className="flex w-full items-center gap-2 px-3 py-2 text-left text-muted hover:text-fg">
          <Info className="size-4" />Technical details attached (no personal data)<ChevronDown className={cn('ml-auto size-4 transition', showDiag && 'rotate-180')} />
        </button>
        {showDiag && <pre className="scrollbar-thin max-h-48 overflow-auto border-t border-line bg-subtle/50 px-3 py-2 font-mono text-[11.5px] leading-relaxed">{JSON.stringify({ ...diagnostics, ...(initial.diagnostics || {}) }, null, 2)}</pre>}
      </div>
      <div className="flex justify-end gap-2">
        {onCancel && <Button variant="secondary" onClick={onCancel}>Cancel</Button>}
        <Button type="submit" icon={Send} loading={busy}>Send ticket</Button>
      </div>
    </form>
  )
}

/* ------------------------------------------------------------------ notification bell */
export function NotificationBell() {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const { data: count, reload: reloadCount } = useApi('/api/support/notifications/unread-count', { interval: 30000 })
  const { data: items, reload, loading } = useApi('/api/support/notifications', { params: { limit: 20 }, enabled: open })
  const ref = useRef(null)
  const unread = count?.unread || 0

  useEffect(() => {
    if (!open) return
    const onDoc = (e) => { if (!ref.current?.contains(e.target)) setOpen(false) }
    const onKey = (e) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDoc); document.removeEventListener('keydown', onKey) }
  }, [open])

  const markAll = async () => { await api('/api/support/notifications/read', { method: 'POST', body: { all: true } }).catch(() => {}); reload(true); reloadCount(true) }
  const openItem = async (n) => {
    if (!n.read) await api('/api/support/notifications/read', { method: 'POST', body: { ids: [n.id] } }).catch(() => {})
    setOpen(false); reloadCount(true)
    if (n.link) navigate(n.link)
  }

  return (
    <div className="relative" ref={ref}>
      <Button variant="ghost" size="icon-sm" onClick={() => setOpen((o) => !o)} aria-label={unread ? `Notifications, ${unread} unread` : 'Notifications'} aria-expanded={open} title="Notifications">
        <Bell className="size-4" />
        {unread > 0 && <span className="absolute right-0.5 top-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-rose-500 px-1 text-[10px] font-semibold leading-none text-white tabular">{unread > 99 ? '99+' : unread}</span>}
      </Button>
      <AnimatePresence>
        {open && (
          <motion.div initial={{ opacity: 0, y: -4, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -4, scale: 0.98 }} transition={{ duration: 0.15 }}
            className="fixed inset-x-3 top-14 z-50 overflow-hidden rounded-xl border border-line bg-surface shadow-pop sm:absolute sm:inset-x-auto sm:right-0 sm:top-10 sm:w-[380px]" role="dialog" aria-label="Notifications">
            <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
              <p className="text-sm font-semibold">Notifications</p>
              {unread > 0 && <Button variant="ghost" size="sm" icon={CheckCheck} onClick={markAll}>Mark all read</Button>}
            </div>
            <div className="scrollbar-thin max-h-[60vh] overflow-y-auto">
              {loading && !items ? <p className="p-6 text-center text-[13px] text-muted">Loading…</p>
                : !items?.length ? <p className="p-8 text-center text-[13px] text-muted">No notifications yet. Ticket updates and alerts appear here.</p>
                  : items.map((n) => (
                    <button key={n.id} type="button" onClick={() => openItem(n)} className={cn('flex w-full gap-3 border-b border-line px-4 py-3 text-left last:border-0 hover:bg-subtle', !n.read && 'bg-brand-50/50 dark:bg-brand-500/5')}>
                      <span className={cn('mt-1.5 size-2 shrink-0 rounded-full', n.read ? 'bg-transparent' : 'bg-brand-500')} />
                      <span className="min-w-0 flex-1">
                        <span className="block text-[13px] font-medium">{n.title}</span>
                        {n.body && <span className="line-clamp-2 block text-xs text-muted">{n.body}</span>}
                        <span className="mt-0.5 block text-[11px] text-faint">{relativeTime(n.created_at)}</span>
                      </span>
                    </button>
                  ))}
            </div>
            <div className="border-t border-line px-4 py-2 text-[11px] text-faint">In-app notifications only. No e-mail or SMS is sent.</div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
