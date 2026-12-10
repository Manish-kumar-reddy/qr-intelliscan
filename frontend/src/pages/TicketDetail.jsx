import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  AlertOctagon, ArrowLeft, Bot, CheckCircle2, ClipboardList, Hand, ImagePlus, Link2, Lock, RotateCcw, Send, ShieldAlert, UserCog, XCircle,
} from 'lucide-react'
import { toast } from 'sonner'
import { useAuth } from '../lib/auth'
import { api } from '../lib/api'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime, relativeTime, roleLabel } from '../lib/utils'
import { Avatar, Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, ErrorState, Field, KeyValue, Select, Skeleton, Switch, Textarea } from '../components/ui/primitives'
import { Dialog } from '../components/ui/dialog'
import { PriorityBadge, ScreenshotPicker, Stars, TEAM_LABEL, TICKET_STATUS, TicketStatus, uploadScreenshots, useSupportMeta } from '../components/support'

export default function TicketDetail() {
  const { id } = useParams()
  const { data: t, loading, error, reload, setData } = useApi(`/api/support/tickets/${id}`, { interval: 20000 })
  if (error) return error.status === 404 ? <EmptyState title="Ticket not found" description="It does not exist, or it belongs to someone else." action={<Link to="/help?tab=tickets"><Button variant="secondary">My tickets</Button></Link>} /> : <ErrorState error={error} onRetry={reload} />
  if (loading && !t) return <div className="space-y-4"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-64 w-full" /></div>
  const update = (x) => setData(x)
  return (
    <div>
      <Link to={t.can.manage ? '/support' : '/help?tab=tickets'} className="mb-3 inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-fg"><ArrowLeft className="size-4" />{t.can.manage ? 'Support desk' : 'My tickets'}</Link>
      <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <p className="font-mono text-xs text-muted">{t.number}</p>
          <h1 className="mt-0.5 text-[22px] font-semibold tracking-tight">{t.subject}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-1.5"><TicketStatus status={t.status} /><PriorityBadge priority={t.priority} /><Badge>{t.category_label}</Badge><Badge>{t.module_label}</Badge>{t.escalated && <Badge tone="red">Escalated</Badge>}</div>
        </div>
      </div>
      <div className="grid gap-5 xl:grid-cols-[1fr_340px]">
        <div className="space-y-5">
          <RequesterActions t={t} onChange={update} />
          <Conversation t={t} onChange={update} reload={reload} />
        </div>
        <div className="space-y-5">
          <Details t={t} />
          {t.can.manage && <StaffPanel t={t} onChange={update} />}
          <Attachments t={t} reload={reload} />
          {t.can.manage && <AuditTrail id={t.id} key={t.updated_at} />}
        </div>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ requester: confirm / reopen / rate */
function RequesterActions({ t, onChange }) {
  const [note, setNote] = useState('')
  const [rating, setRating] = useState(0)
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState(false)
  const run = async (fn, ok) => { setBusy(true); try { onChange(await fn()); if (ok) toast.success(ok) } catch (e) { toast.error(e.message) } finally { setBusy(false) } }
  const confirm = (resolved) => run(() => api(`/api/support/tickets/${t.id}/confirm`, { method: 'POST', body: { resolved, note: note || null } }), resolved ? 'Thanks for confirming - ticket closed.' : 'Ticket reopened. Support has been told.')
  const reopen = () => run(() => api(`/api/support/tickets/${t.id}/status`, { method: 'POST', body: { status: 'reopened', note: note || null } }), 'Ticket reopened.')
  const rate = () => run(() => api(`/api/support/tickets/${t.id}/rating`, { method: 'POST', body: { rating, comment: comment || null } }), 'Thanks for rating!')
  if (!t.can.confirm && !t.can.reopen && !t.can.rate && !(t.rating && t.requester?.id)) return null
  return (
    <Card className="border-emerald-200 dark:border-emerald-400/20">
      <CardBody className="space-y-4">
        {t.can.confirm && (
          <div className="space-y-3">
            <p className="flex items-center gap-2 font-semibold"><CheckCircle2 className="size-5 text-emerald-600" />Support marked this as resolved. Is your problem fixed?</p>
            <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} placeholder="Optional: add a note (e.g. what still happens)" aria-label="Note" />
            <div className="flex flex-wrap gap-2">
              <Button variant="success" icon={CheckCircle2} loading={busy} onClick={() => confirm(true)}>Yes, it's fixed</Button>
              <Button variant="secondary" icon={XCircle} loading={busy} onClick={() => confirm(false)}>No, it still happens</Button>
            </div>
          </div>
        )}
        {!t.can.confirm && t.can.reopen && (
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-[13.5px]">Problem came back?</p>
            <Button variant="secondary" size="sm" icon={RotateCcw} loading={busy} onClick={reopen}>Reopen ticket</Button>
          </div>
        )}
        {t.can.rate && (
          <div className="space-y-2 border-t border-line pt-4 first:border-0 first:pt-0">
            <p className="text-[13.5px] font-medium">How was the support you received?</p>
            <Stars value={rating} onChange={setRating} label="Rate the support" />
            {rating > 0 && <>
              <Textarea value={comment} onChange={(e) => setComment(e.target.value)} rows={2} maxLength={1000} placeholder="Optional comment" aria-label="Rating comment" />
              <Button size="sm" loading={busy} onClick={rate}>Send rating</Button>
            </>}
          </div>
        )}
        {t.rating && !t.can.rate && <p className="flex items-center gap-2 text-[13px] text-muted">Rated <Stars value={t.rating} size="sm" />{t.rating_comment && <span>· “{t.rating_comment}”</span>}</p>}
      </CardBody>
    </Card>
  )
}

/* ------------------------------------------------------------------ conversation */
function Conversation({ t, onChange }) {
  const { user } = useAuth()
  const [body, setBody] = useState('')
  const [internal, setInternal] = useState(false)
  const [busy, setBusy] = useState(false)
  const send = async (e) => {
    e.preventDefault()
    if (!body.trim()) return
    setBusy(true)
    try {
      await api(`/api/support/tickets/${t.id}/messages`, { method: 'POST', body: { body: body.trim(), internal } })
      onChange(await api(`/api/support/tickets/${t.id}`)); setBody('')
    } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }
  const aiWaiting = t.team === 'ai' && t.status === 'waiting_user' && t.requester?.id === user.id
  return (
    <Card>
      <CardHeader title="Conversation" icon={ClipboardList} />
      <CardBody className="space-y-4">
        <Message author={t.requester} at={t.created_at} body={t.description} first />
        {t.messages.map((m) => m.kind === 'status' ? (
          <div key={m.id} className="flex items-center gap-3 text-xs text-muted"><span className="h-px flex-1 bg-line" /><span className="max-w-[80%] text-center">{m.body} · {relativeTime(m.created_at)}</span><span className="h-px flex-1 bg-line" /></div>
        ) : <Message key={m.id} author={m.author} at={m.created_at} body={m.body} internal={m.internal} mine={m.author?.id === user.id} />)}
        {t.can.reply ? (
          <form onSubmit={send} className="space-y-2 border-t border-line pt-4">
            {aiWaiting && <Callout tone="brand" icon={Bot}>If the assistant's answer did not help, reply below - an administrator will take over.</Callout>}
            <label htmlFor="reply" className="sr-only">Reply</label>
            <Textarea id="reply" value={body} onChange={(e) => setBody(e.target.value)} rows={3} maxLength={5000} placeholder={internal ? 'Private note - only support staff can see it' : t.status === 'closed' ? 'Closed tickets cannot receive replies' : 'Write a reply… (never include passwords)'}
              disabled={t.status === 'closed' && !t.can.manage} className={cn(internal && 'border-amber-300 bg-amber-50/40 dark:border-amber-400/30 dark:bg-amber-500/5')} />
            <div className="flex flex-wrap items-center justify-between gap-3">
              {t.can.internal_note ? <div className="w-60"><Switch checked={internal} onChange={setInternal} label="Private note" description="Hidden from the requester" /></div> : <span />}
              <Button type="submit" icon={internal ? Lock : Send} loading={busy} disabled={!body.trim() || (t.status === 'closed' && !t.can.manage)}>{internal ? 'Add note' : aiWaiting ? 'Still need help' : 'Send reply'}</Button>
            </div>
          </form>
        ) : null}
      </CardBody>
    </Card>
  )
}

function Message({ author, at, body, internal, first, mine }) {
  const isAssistant = author?.role === 'system' && /AI Support Assistant/.test(body)
  const name = isAssistant || /^AI Support Assistant/.test(body) ? 'AI Support Assistant' : author?.name || 'System'
  return (
    <div className={cn('flex gap-3', internal && 'rounded-xl border border-dashed border-amber-300 bg-amber-50/50 p-3 dark:border-amber-400/30 dark:bg-amber-500/5')}>
      {name === 'AI Support Assistant' ? <div className="grid size-8 shrink-0 place-items-center rounded-full bg-gradient-to-br from-brand-500 to-violet-500 text-white"><Bot className="size-4" /></div> : <Avatar name={name} size={32} />}
      <div className="min-w-0 flex-1">
        <p className="text-[13px]"><span className="font-semibold">{name}</span>{author?.role && !['system', 'guest'].includes(author.role) && <span className="text-muted"> · {roleLabel[author.role] || author.role}</span>}{mine && <span className="text-muted"> (you)</span>}
          {internal && <Badge tone="amber" className="ml-2"><Lock className="size-3" />Private note</Badge>}{first && <Badge className="ml-2">Original request</Badge>}
          <span className="ml-2 text-xs text-faint" title={fmtDateTime(at)}>{relativeTime(at)}</span></p>
        <p className="mt-1 whitespace-pre-wrap break-words text-[13.5px] leading-relaxed">{body}</p>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ side: details */
function Details({ t }) {
  return (
    <Card><CardBody className="divide-y divide-line py-2">
      <KeyValue label="Requester">{t.requester?.name}{t.requester?.role && t.requester.role !== 'guest' ? ` · ${roleLabel[t.requester.role]}` : ''}</KeyValue>
      {t.guest_contact && <KeyValue label="Contact given">{t.guest_contact}</KeyValue>}
      <KeyValue label="Handled by">{t.assignee ? `${t.assignee.name}` : 'Not assigned yet'}<span className="block text-xs font-normal text-muted">{TEAM_LABEL[t.team]}</span></KeyValue>
      {t.routing_reason && <KeyValue label="Routing">{t.routing_reason}</KeyValue>}
      <KeyValue label="Created">{fmtDateTime(t.created_at)}</KeyValue>
      <KeyValue label="Last update">{relativeTime(t.updated_at)}</KeyValue>
      {t.resolved_at && <KeyValue label="Resolved">{fmtDateTime(t.resolved_at)}</KeyValue>}
      {t.reopen_count > 0 && <KeyValue label="Reopened">{t.reopen_count}×</KeyValue>}
      {t.incident && <KeyValue label="Linked incident">{t.can.manage ? <Link className="text-brand-600 hover:underline dark:text-brand-400" to={`/system/incidents/${t.incident.id}`}>{t.incident.number}</Link> : t.incident.number}<span className="block text-xs font-normal text-muted">{t.incident.status}{t.incident.fixed_version ? ` · fixed in ${t.incident.fixed_version}` : ''}</span></KeyValue>}
      {t.diagnostics && <details className="py-2 text-[13px]"><summary className="cursor-pointer text-muted">Technical details</summary><pre className="scrollbar-thin mt-2 max-h-56 overflow-auto rounded-lg bg-subtle p-2 font-mono text-[11px]">{JSON.stringify(t.diagnostics, null, 2)}</pre></details>}
    </CardBody></Card>
  )
}

/* ------------------------------------------------------------------ side: staff controls */
function StaffPanel({ t, onChange }) {
  const { user } = useAuth()
  const meta = useSupportMeta()
  const [status, setStatus] = useState('')
  const [note, setNote] = useState('')
  const [assign, setAssign] = useState({ team: t.team, assignee_id: t.assignee?.id || '' })
  const [esc, setEsc] = useState(false)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { setAssign({ team: t.team, assignee_id: t.assignee?.id || '' }) }, [t.team, t.assignee?.id])
  const run = async (fn, ok) => { setBusy(true); try { onChange(await fn()); if (ok) toast.success(ok) } catch (e) { toast.error(e.message) } finally { setBusy(false) } }
  const staffFor = (team) => (meta?.staff || []).filter((s) => (team === 'technical' ? ['tech_support', 'admin'] : team === 'trainer' ? ['trainer'] : ['admin']).includes(s.role))
  return (
    <Card>
      <CardHeader title="Manage ticket" icon={UserCog} />
      <CardBody className="space-y-5">
        {t.can.statuses.length > 0 && (
          <div className="space-y-2">
            <Field label="Change status">{(id) => <Select id={id} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Choose…</option>{t.can.statuses.map((s) => <option key={s} value={s}>{TICKET_STATUS[s]?.label || s}</option>)}</Select>}</Field>
            {status && <>
              <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} placeholder={status === 'resolved' ? 'What was done to fix it (shown to the requester)' : status === 'waiting_user' ? 'What information do you need?' : 'Optional note'} aria-label="Status note" />
              <Button size="sm" loading={busy} onClick={() => run(() => api(`/api/support/tickets/${t.id}/status`, { method: 'POST', body: { status, note: note || null } }), 'Status updated').then(() => { setStatus(''); setNote('') })}>Update status</Button>
              {status === 'resolved' && <p className="text-xs text-muted">The requester is asked to confirm. Nothing is changed in attendance, marks or accounts by this button.</p>}
            </>}
          </div>
        )}
        {t.can.take && <Button variant="secondary" icon={Hand} className="w-full" loading={busy} onClick={() => run(() => api(`/api/support/tickets/${t.id}/take`, { method: 'POST' }), 'Ticket assigned to you')}>Take this ticket</Button>}
        {t.can.assign && meta?.staff && (
          <div className="space-y-2 border-t border-line pt-4">
            <p className="text-[13px] font-medium">Reassign (administrator override)</p>
            <Select value={assign.team} onChange={(e) => setAssign({ team: e.target.value, assignee_id: '' })} aria-label="Team">
              {Object.entries(TEAM_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </Select>
            {assign.team !== 'ai' && <Select value={assign.assignee_id} onChange={(e) => setAssign({ ...assign, assignee_id: e.target.value })} aria-label="Person">
              <option value="">Anyone in the team</option>
              {staffFor(assign.team).map((s) => <option key={s.id} value={s.id}>{s.name} · {roleLabel[s.role]} ({s.open_tickets} open)</option>)}
            </Select>}
            <Button size="sm" variant="secondary" loading={busy} onClick={() => run(() => api(`/api/support/tickets/${t.id}/assign`, { method: 'POST', body: { team: assign.team, assignee_id: assign.assignee_id ? Number(assign.assignee_id) : null } }), 'Ticket reassigned')}>Save assignment</Button>
          </div>
        )}
        {t.can.escalate && (
          <div className="border-t border-line pt-4">
            <Button variant="danger-ghost" size="sm" icon={AlertOctagon} onClick={() => setEsc(true)}>Escalate</Button>
          </div>
        )}
        {user.role !== 'trainer' && t.category === 'technical' && t.incident && (
          <Link to={`/system/incidents/${t.incident.id}`} className="flex items-center gap-2 text-[13px] text-brand-600 hover:underline dark:text-brand-400"><Link2 className="size-4" />Open incident {t.incident.number}</Link>
        )}
      </CardBody>
      <Dialog open={esc} onClose={() => setEsc(false)} title="Escalate ticket" description="Raises the priority and alerts administrators." icon={ShieldAlert}
        footer={<><Button variant="secondary" onClick={() => setEsc(false)}>Cancel</Button><Button variant="danger" loading={busy} disabled={reason.trim().length < 3} onClick={() => run(() => api(`/api/support/tickets/${t.id}/escalate`, { method: 'POST', body: { reason } }), 'Escalated').then(() => setEsc(false))}>Escalate</Button></>}>
        <Field label="Why does this need escalation?" required>{(id) => <Textarea id={id} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} rows={3} />}</Field>
      </Dialog>
    </Card>
  )
}

/* ------------------------------------------------------------------ attachments (private, auth-only) */
function AttachmentImage({ a }) {
  const [src, setSrc] = useState(null)
  useEffect(() => {
    let url
    let live = true
    api(a.url).then((r) => r.blob()).then((b) => { url = URL.createObjectURL(b); if (live) setSrc(url) }).catch(() => {})
    return () => { live = false; if (url) URL.revokeObjectURL(url) }
  }, [a.url])
  return (
    <a href={src || undefined} target="_blank" rel="noreferrer" className="block overflow-hidden rounded-lg border border-line bg-subtle" title={a.filename}>
      {src ? <img src={src} alt={a.filename} className="aspect-video w-full object-cover" /> : <Skeleton className="aspect-video w-full" />}
      <p className="truncate px-2 py-1 text-[11px] text-muted">{a.filename} · {Math.round(a.size / 1024)} KB</p>
    </a>
  )
}

function Attachments({ t, reload }) {
  const [files, setFiles] = useState([])
  const [busy, setBusy] = useState(false)
  if (!t.attachments.length && !t.can.attach) return null
  const upload = async () => { setBusy(true); const n = await uploadScreenshots(t.id, files); setBusy(false); setFiles([]); if (n) { toast.success(`${n} screenshot${n > 1 ? 's' : ''} added`); reload(true) } }
  return (
    <Card>
      <CardHeader title="Screenshots" description="Private: visible only to you and support staff." icon={ImagePlus} />
      <CardBody className="space-y-3">
        {t.attachments.length > 0 && <div className="grid grid-cols-2 gap-2">{t.attachments.map((a) => <AttachmentImage key={a.id} a={a} />)}</div>}
        {t.can.attach && <>
          <ScreenshotPicker files={files} onChange={setFiles} max={10 - t.attachments.length} />
          {files.length > 0 && <Button size="sm" loading={busy} onClick={upload}>Upload {files.length}</Button>}
        </>}
      </CardBody>
    </Card>
  )
}

function AuditTrail({ id }) {
  const { data } = useApi(`/api/support/tickets/${id}/audit`)
  if (!data?.length) return null
  return (
    <Card>
      <CardHeader title="Audit trail" description="Every action on this ticket." icon={ClipboardList} />
      <CardBody className="pt-3">
        <ol className="space-y-2.5 border-l border-line pl-4">
          {data.map((a, i) => <li key={i} className="relative text-[12.5px]"><span className="absolute -left-[21px] top-1.5 size-2 rounded-full bg-brand-500" /><p>{a.summary}</p><p className="text-xs text-muted">{a.actor}{a.actor_role ? ` · ${roleLabel[a.actor_role] || a.actor_role}` : ''} · {fmtDateTime(a.at)}</p></li>)}
        </ol>
      </CardBody>
    </Card>
  )
}
