import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { AlertOctagon, AlertTriangle, ArrowLeft, Bot, Bug, CheckCircle2, Download, FileText, FlaskConical, History, MessageSquare, RefreshCw, Sparkles, Ticket, Wrench } from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime, relativeTime, roleLabel } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, ErrorState, Field, Input, KeyValue, Select, Skeleton, Textarea } from '../components/ui/primitives'
import { INCIDENT_STATUS, IncidentStatus, SeverityBadge, TicketStatus } from '../components/support'
import { TechTicketDialog } from './SystemHealth'

export default function IncidentDetail() {
  const { id } = useParams()
  const { data: i, loading, error, reload, setData } = useApi(`/api/system/incidents/${id}`, { interval: 30000 })
  const [ticket, setTicket] = useState(false)
  if (error) return error.status === 404 ? <EmptyState title="Incident not found" /> : <ErrorState error={error} onRetry={reload} />
  if (loading && !i) return <div className="space-y-4"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-72 w-full" /></div>
  return (
    <div>
      <Link to="/system?tab=incidents" className="mb-3 inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-fg"><ArrowLeft className="size-4" />Incidents</Link>
      <div className="mb-6 flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <p className="font-mono text-xs text-muted">{i.number}</p>
          <h1 className="mt-0.5 break-words text-[22px] font-semibold tracking-tight">{i.title}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-1.5"><IncidentStatus status={i.status} /><SeverityBadge severity={i.severity} /><Badge>{i.module_label}</Badge><Badge>{i.category.replace(/_/g, ' ')}</Badge>{i.reopen_count > 0 && <Badge tone="red">Reopened {i.reopen_count}×</Badge>}</div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" icon={Download} onClick={() => download(`/api/system/incidents/${i.id}/report.md`, `${i.number}-diagnostic-report.md`).catch((e) => toast.error(e.message))}>Developer report</Button>
          <Button variant="secondary" icon={Ticket} onClick={() => setTicket(true)}>Technical ticket</Button>
        </div>
      </div>
      <div className="grid gap-5 xl:grid-cols-[1fr_360px]">
        <div className="space-y-5">
          <Analysis i={i} onChange={setData} />
          <ErrorsCard i={i} />
          <Timeline i={i} onChange={setData} />
        </div>
        <div className="space-y-5">
          <Facts i={i} />
          <Lifecycle i={i} onChange={setData} />
          <LinkedTickets i={i} />
          {i.recoveries.length > 0 && (
            <Card><CardHeader title="Recovery attempts" icon={RefreshCw} /><CardBody className="space-y-2 pt-3">{i.recoveries.map((r, k) => <div key={k} className="text-[12.5px]"><Badge tone={r.outcome === 'recovered' ? 'green' : 'red'} dot>{r.outcome.replace('_', ' ')}</Badge> <span className="text-muted">{r.kind.replace(/_/g, ' ')} · {r.attempts}× · {relativeTime(r.at)}</span>{r.detail && <p className="mt-0.5 text-xs text-muted">{r.detail}</p>}</div>)}</CardBody></Card>
          )}
        </div>
      </div>
      <TechTicketDialog open={ticket} onClose={() => setTicket(false)} incident={i} />
    </div>
  )
}

function Facts({ i }) {
  return (
    <Card><CardBody className="divide-y divide-line py-2">
      <KeyValue label="Occurrences">{i.occurrences}</KeyValue>
      <KeyValue label="First seen">{fmtDateTime(i.first_seen)}</KeyValue>
      <KeyValue label="Last seen">{fmtDateTime(i.last_seen)}</KeyValue>
      <KeyValue label="Detected by">{i.source}</KeyValue>
      <KeyValue label="Affected versions">{i.affected_versions.join(', ') || '—'}</KeyValue>
      <KeyValue label="Fixed in">{i.fixed_version || '—'}</KeyValue>
      <KeyValue label="Assigned to">{i.assignee ? `${i.assignee.name} · ${roleLabel[i.assignee.role]}` : '—'}</KeyValue>
      {i.per_day.length > 0 && <div className="py-2 text-[13px]"><p className="mb-1.5 text-muted">Occurrences per day</p><div className="flex flex-wrap gap-1">{i.per_day.map(([d, n]) => <span key={d} className="rounded bg-subtle px-1.5 py-0.5 text-[11px] tabular">{d.slice(5)}: {n}</span>)}</div></div>}
    </CardBody></Card>
  )
}

/* ------------------------------------------------------------------ AI analysis */
function Analysis({ i, onChange }) {
  const [busy, setBusy] = useState(false)
  const a = i.ai_analysis
  const run = async () => {
    setBusy(true)
    try { onChange(await api(`/api/system/incidents/${i.id}/analyse`, { method: 'POST' })); toast.success('Analysis ready - review it before acting on it') } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Card>
      <CardHeader title="AI error analysis" description="Gemini free tier, from sanitized evidence only. Suggestions are never applied automatically." icon={Sparkles}
        action={<Button size="sm" variant={a ? 'secondary' : 'primary'} icon={Bot} loading={busy} onClick={run}>{a ? 'Analyse again' : 'Analyse with AI'}</Button>} />
      <CardBody>
        {!a ? <p className="text-[13px] text-muted">No analysis yet. The AI reads the sanitized error messages and stack traces of this incident and suggests a probable cause, a fix and tests. It cannot run commands or change code.</p> : (
          <div className="space-y-4 text-[13.5px]">
            <Callout tone="amber" icon={AlertTriangle} title="Suspected - not verified">Generated by {a.model} on {fmtDateTime(a.generated_at)} with {a.confidence} confidence. Confirm the cause by reproducing it before changing code.</Callout>
            <div className="flex flex-wrap gap-1.5"><Badge tone="violet">Module: {a.affected_module}</Badge><Badge tone={a.severity === 'critical' ? 'red' : a.severity === 'high' ? 'amber' : 'gray'}>Suggested severity: {a.severity}</Badge><Badge tone={a.confidence === 'high' ? 'green' : a.confidence === 'medium' ? 'sky' : 'amber'}>{a.confidence} confidence</Badge></div>
            <Section title="Summary">{a.summary}</Section>
            <Section title="Probable root cause (suspected)">{a.probable_root_cause}</Section>
            <Section title="Troubleshooting steps"><ol className="list-decimal space-y-1 pl-5">{a.troubleshooting_steps.map((s, k) => <li key={k}>{s}</li>)}</ol></Section>
            <Section title="Possible code-level fix" icon={Wrench}><p className="whitespace-pre-wrap rounded-lg bg-subtle p-3 font-mono text-[12px]">{a.possible_code_fix}</p></Section>
            <Section title="Tests to verify the fix" icon={FlaskConical}><ul className="list-disc space-y-1 pl-5">{a.verification_tests.map((s, k) => <li key={k}>{s}</li>)}</ul></Section>
            <Section title="Limitations">{a.limitations}</Section>
            {a.notes?.length > 0 && <p className="text-xs text-faint">{a.notes.join(' ')}</p>}
          </div>
        )}
      </CardBody>
    </Card>
  )
}
const Section = ({ title, children, icon: I }) => <div><p className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-muted">{I && <I className="size-3.5" />}{title}</p><div className="leading-relaxed">{children}</div></div>

/* ------------------------------------------------------------------ errors */
function ErrorsCard({ i }) {
  const [open, setOpen] = useState(0)
  if (!i.errors.length) return null
  return (
    <Card>
      <CardHeader title="Error samples" description={`Newest ${i.errors.length} of ${i.occurrences} occurrences (sanitized).`} icon={Bug} />
      <CardBody className="space-y-2">
        {i.errors.map((e, k) => (
          <div key={e.id} className="rounded-lg border border-line">
            <button type="button" onClick={() => setOpen(open === k ? -1 : k)} aria-expanded={open === k} className="flex w-full flex-wrap items-center gap-2 px-3 py-2 text-left text-[12.5px] hover:bg-subtle/60">
              <span className="text-xs text-muted">{fmtDateTime(e.at)}</span><Badge>{e.source}</Badge><span className="font-mono text-[11px]">{e.method} {e.path}{e.status_code ? ` → ${e.status_code}` : ''}</span><span className="ml-auto font-mono text-[11px] text-faint">{e.request_id}</span>
            </button>
            {open === k && <div className="space-y-2 border-t border-line p-3"><p className="text-[13px]">{e.message}</p><pre className="scrollbar-thin max-h-80 overflow-auto rounded-lg bg-navy-950 p-3 font-mono text-[11px] leading-relaxed text-navy-100">{e.stack || '(no stack trace)'}</pre><p className="text-xs text-muted">Version {e.app_version || '—'} · role {e.user_role || '—'}</p></div>}
          </div>
        ))}
      </CardBody>
    </Card>
  )
}

/* ------------------------------------------------------------------ lifecycle */
function Lifecycle({ i, onChange }) {
  const [f, setF] = useState({})
  const [status, setStatus] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const { data: staff } = useApi('/api/system/staff')
  useEffect(() => { setF({ root_cause: i.root_cause || '', resolution_notes: i.resolution_notes || '', fixed_version: i.fixed_version || '', verification_evidence: i.verification_evidence || '', severity: i.severity, assignee_id: i.assignee?.id || '' }) }, [i.id, i.root_cause, i.resolution_notes, i.fixed_version, i.verification_evidence, i.severity, i.assignee?.id])
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const save = async (extra = {}) => {
    const body = {}
    for (const k of ['root_cause', 'resolution_notes', 'fixed_version', 'verification_evidence']) if ((f[k] || '') !== (i[k] || '')) body[k] = f[k] || null
    if (f.severity !== i.severity) body.severity = f.severity
    if (String(f.assignee_id || '') !== String(i.assignee?.id || '')) body.assignee_id = f.assignee_id ? Number(f.assignee_id) : null
    Object.assign(body, extra)
    if (!Object.keys(body).length) { toast.info('Nothing changed'); return }
    setBusy(true)
    try { onChange(await api(`/api/system/incidents/${i.id}`, { method: 'PATCH', body })); toast.success('Incident updated'); setStatus(''); setNote('') } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  const resolving = status === 'resolved'
  const missing = resolving && ['resolution_notes', 'fixed_version', 'verification_evidence'].filter((k) => !f[k]?.trim())
  return (
    <Card>
      <CardHeader title="Investigation & fix" description="Recorded by people. Resolving needs notes, the fixed version and evidence." icon={CheckCircle2} />
      <CardBody className="space-y-3">
        <div className="grid grid-cols-2 gap-2">
          <Field label="Severity">{(id) => <Select id={id} value={f.severity || ''} onChange={set('severity')}>{['low', 'medium', 'high', 'critical'].map((s) => <option key={s} value={s}>{s[0].toUpperCase() + s.slice(1)}</option>)}</Select>}</Field>
          <Field label="Assignee">{(id) => <Select id={id} value={f.assignee_id || ''} onChange={set('assignee_id')}><option value="">Nobody</option>{(staff || []).map((u) => <option key={u.id} value={u.id}>{u.name} · {roleLabel[u.role]}</option>)}</Select>}</Field>
        </div>
        <Field label="Verified root cause">{(id) => <Textarea id={id} value={f.root_cause || ''} onChange={set('root_cause')} rows={2} maxLength={4000} placeholder="Only what was confirmed, e.g. by reproducing it" />}</Field>
        <Field label="Resolution notes">{(id) => <Textarea id={id} value={f.resolution_notes || ''} onChange={set('resolution_notes')} rows={2} maxLength={4000} placeholder="What was changed (file, commit, configuration)" />}</Field>
        <Field label="Fixed in version">{(id) => <Input id={id} value={f.fixed_version || ''} onChange={set('fixed_version')} maxLength={32} placeholder="e.g. 2.2.1" />}</Field>
        <Field label="Verification evidence">{(id) => <Textarea id={id} value={f.verification_evidence || ''} onChange={set('verification_evidence')} rows={2} maxLength={4000} placeholder="Test run, steps re-tested, how long without recurrence" />}</Field>
        <Button variant="secondary" size="sm" loading={busy} onClick={() => save()}>Save details</Button>
        {i.transitions.length > 0 && (
          <div className="space-y-2 border-t border-line pt-4">
            <Field label="Move to">{(id) => <Select id={id} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Choose a status…</option>{i.transitions.map((s) => <option key={s} value={s}>{INCIDENT_STATUS[s]?.label || s}</option>)}</Select>}</Field>
            {status && <>
              <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={4000} placeholder="Note for the timeline (optional)" aria-label="Status note" />
              {resolving && missing.length > 0 && <p className="text-xs text-rose-600">Fill in: {missing.map((k) => k.replace(/_/g, ' ')).join(', ')}. An AI suggestion alone never resolves an incident.</p>}
              {resolving && !missing.length && <p className="text-xs text-muted">Linked tickets move to Resolved and their requesters are asked to confirm.</p>}
              <Button size="sm" loading={busy} disabled={resolving && missing.length > 0} onClick={() => save({ status, note: note || null })}>Move to {INCIDENT_STATUS[status]?.label}</Button>
            </>}
          </div>
        )}
      </CardBody>
    </Card>
  )
}

/* ------------------------------------------------------------------ timeline + notes */
const NOTE_ICON = { note: MessageSquare, status: History, fix: Wrench, verification: FlaskConical, ai: Sparkles, system: AlertOctagon }
function Timeline({ i, onChange }) {
  const [body, setBody] = useState('')
  const [busy, setBusy] = useState(false)
  const add = async () => { setBusy(true); try { onChange(await api(`/api/system/incidents/${i.id}/notes`, { method: 'POST', body: { body } })); setBody('') } catch (e) { toast.error(e.message) } finally { setBusy(false) } }
  return (
    <Card>
      <CardHeader title="Timeline" description="Every status change, note, fix and verification." icon={FileText} />
      <CardBody className="space-y-4">
        <ol className="space-y-3">
          {i.notes.map((n) => { const I = NOTE_ICON[n.kind] || MessageSquare; return (
            <li key={n.id} className="flex gap-3 text-[13px]"><span className={cn('mt-0.5 grid size-7 shrink-0 place-items-center rounded-full bg-subtle text-muted', n.kind === 'ai' && 'bg-violet-50 text-violet-600 dark:bg-violet-500/10', n.kind === 'verification' && 'bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10')}><I className="size-3.5" /></span>
              <div className="min-w-0"><p className="whitespace-pre-wrap break-words">{n.body}</p><p className="text-xs text-muted">{n.author} · {fmtDateTime(n.at)}</p></div></li>
          ) })}
          {!i.notes.length && <p className="text-[13px] text-muted">No notes yet.</p>}
        </ol>
        <div className="flex flex-col gap-2 border-t border-line pt-4 sm:flex-row sm:items-end">
          <Textarea value={body} onChange={(e) => setBody(e.target.value)} rows={2} maxLength={4000} placeholder="Add an investigation note" aria-label="Investigation note" />
          <Button loading={busy} disabled={body.trim().length < 2} onClick={add}>Add note</Button>
        </div>
      </CardBody>
    </Card>
  )
}

function LinkedTickets({ i }) {
  return (
    <Card>
      <CardHeader title="Linked tickets" description="User reports grouped into this incident - each keeps its own conversation." icon={Ticket} />
      <CardBody className="pt-3">
        {!i.linked_tickets.length ? <p className="text-[13px] text-muted">No user tickets linked.</p> : (
          <ul className="space-y-2">{i.linked_tickets.map((t) => (
            <li key={t.id}><Link to={`/help/tickets/${t.id}`} className="block rounded-lg border border-line p-2.5 transition hover:border-brand-300">
              <p className="truncate text-[13px] font-medium">{t.subject}</p>
              <div className="mt-1 flex items-center gap-2 text-xs text-muted"><span className="font-mono">{t.number}</span><TicketStatus status={t.status} /><span>{roleLabel[t.requester_role] || t.requester_role}</span></div>
            </Link></li>
          ))}</ul>
        )}
      </CardBody>
    </Card>
  )
}
