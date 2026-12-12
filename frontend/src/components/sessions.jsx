// Reusable assessment sessions (Run again, session history, participants) and authorised rescans.
import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Check, CheckCircle2, Clock3, Download, History, KeyRound, RefreshCw, Search, ShieldCheck, Users, X } from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime, fromLocalInput, pct, relativeTime } from '../lib/utils'
import { Badge, Button, Callout, EmptyState, Field, Input, Select, Skeleton, Tabs, Textarea } from './ui/primitives'
import { Dialog } from './ui/dialog'
import { AssessmentState } from './status'

export const sessionName = (a) => `Session ${a.session_no || 1}${a.session_label ? ` · ${a.session_label}` : ''}`

export function SessionBadge({ a, className }) {
  if (!a || ((a.session_no || 1) === 1 && !a.session_label && (a.session_count || 1) === 1)) return null
  return <Badge tone="violet" className={className}>{sessionName(a)}</Badge>
}

// --------------------------------------------------------------------------- participants
const MODES = [
  { value: 'all', label: 'All interns' },
  { value: 'everyone', label: 'Employees + interns' },
  { value: 'employees', label: 'All employees' },
  { value: 'departments', label: 'Departments' },
  { value: 'batches', label: 'Classes' },
  { value: 'programs', label: 'Programmes' },
  { value: 'people', label: 'Choose people' },
]

export const needsValues = (mode) => !['all', 'everyone', 'employees'].includes(mode)

/** value: { mode, values } */
export function AudiencePicker({ value, onChange }) {
  const opts = useApi('/api/assessment-audience')
  const [q, setQ] = useState('')
  const mode = value.mode === 'interns' ? 'people' : value.mode || 'all'   // 'interns' lists made earlier open in the people picker
  const values = value.values || []
  const toggle = (v) => onChange({ mode, values: values.includes(v) ? values.filter((x) => x !== v) : [...values, v] })
  const list = mode === 'batches' ? opts.data?.batches : mode === 'programs' ? opts.data?.programs : mode === 'departments' ? opts.data?.departments : null
  const interns = useMemo(() => [...(opts.data?.employees || []).map((s) => ({ ...s, intern_code: s.code, batch: s.department || 'Employee' })), ...(opts.data?.interns || []).map((s) => ({ ...s, batch: s.batch ? `Intern, ${s.batch}` : 'Intern' }))]
    .filter((s) => !q || `${s.full_name} ${s.username} ${s.intern_code || ''} ${s.batch || ''}`.toLowerCase().includes(q.toLowerCase())), [opts.data, q])
  return (
    <div className="space-y-3">
      <Select aria-label="Who can take it" value={mode} onChange={(e) => onChange({ mode: e.target.value, values: [] })}>{MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}</Select>
      {mode === 'all' && <p className="text-[13px] text-muted">Every active intern can take this session{opts.data ? ` (${opts.data.interns.length} interns)` : ''}.</p>}
      {mode === 'everyone' && opts.data && <p className="text-[13px] text-muted">Every active employee with an account ({opts.data.employees.length}) and every active intern ({opts.data.interns.length}).</p>}
      {mode === 'employees' && opts.data && <p className="text-[13px] text-muted">Every active employee with an account ({opts.data.employees.length}).</p>}
      {opts.loading && !opts.data && mode !== 'all' && <Skeleton className="h-24" />}
      {list && (list.length === 0 ? <Callout tone="amber">{mode === 'departments' ? 'No employee account has a department yet.' : `No intern has a ${mode === 'batches' ? 'class (batch)' : 'programme'} recorded yet.`} Choose people instead.</Callout> : (
        <div className="flex flex-wrap gap-2">
          {list.map((b) => (
            <button key={b.name} type="button" onClick={() => toggle(b.name)} className={cn('rounded-full border px-3 py-1.5 text-[13px] transition', values.includes(b.name) ? 'border-brand-500 bg-brand-50 text-brand-700 dark:bg-brand-500/15 dark:text-brand-200' : 'border-line hover:bg-subtle')}>
              {values.includes(b.name) && <Check className="-ml-0.5 mr-1 inline size-3.5" />}{b.name} <span className="text-muted">· {b.count}</span>
            </button>
          ))}
        </div>
      ))}
      {mode === 'people' && opts.data && (
        <div className="space-y-2">
          <Input icon={Search} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, ID, class or department" />
          <div className="max-h-56 divide-y divide-line overflow-y-auto rounded-xl border border-line">
            {interns.length === 0 ? <p className="p-3 text-[13px] text-muted">Nobody matches.</p> : interns.map((s) => (
              <label key={s.id} className="flex cursor-pointer items-center gap-3 px-3 py-2 text-[13px] hover:bg-subtle">
                <input type="checkbox" className="size-4 accent-brand-600" checked={values.includes(s.id)} onChange={() => toggle(s.id)} />
                <span className="min-w-0 flex-1 truncate"><b className="font-medium">{s.full_name}</b> <span className="text-muted">{s.intern_code || s.username}{s.batch ? ` · ${s.batch}` : ''}</span></span>
              </label>
            ))}
          </div>
          <p className="text-xs text-muted">{values.length} selected</p>
        </div>
      )}
    </div>
  )
}

export function AudienceDialog({ open, a, onClose, onSaved }) {
  const [v, setV] = useState({ mode: 'all', values: [] })
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) setV(a.audience ? { mode: a.audience.mode, values: a.audience.values } : { mode: 'all', values: [] }) }, [open, a])
  const save = async () => {
    setBusy(true)
    try { onSaved(await api(`/api/assessments/${a.id}/audience`, { method: 'PATCH', body: v })); toast.success('Participants updated') } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} title="Participants" description={`Who can answer ${sessionName(a)} of “${a.title}”`} icon={Users}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={needsValues(v.mode) && !v.values.length} onClick={save}>Save participants</Button></>}>
      <AudiencePicker value={v} onChange={setV} />
    </Dialog>
  )
}

// --------------------------------------------------------------------------- run again
export function RunAgainDialog({ open, a, onClose }) {
  const navigate = useNavigate()
  const [label, setLabel] = useState('')
  const [aud, setAud] = useState({ mode: 'all', values: [] })
  const [delivery, setDelivery] = useState('live')
  const [when, setWhen] = useState('now')
  const [startsAt, setStartsAt] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) { setLabel(''); setAud(a.mode === 'mobile' && a.audience ? { mode: a.audience.mode, values: a.audience.values } : { mode: 'all', values: [] }); setDelivery(a.delivery === 'self_paced' ? 'self_paced' : a.delivery); setWhen('now'); setStartsAt('') } }, [open, a])
  const run = async () => {
    setBusy(true)
    try {
      const body = { label: label.trim() || null, audience: aud, delivery, starts_at: when === 'later' && startsAt ? fromLocalInput(startsAt) : null }
      const r = await api(`/api/assessments/${a.id}/run-again`, { method: 'POST', body })
      toast.success(`${sessionName(r)} created`, { description: 'Same questions, new QR codes. Earlier results are unchanged.' })
      onClose()
      navigate(r.mode === 'mobile' ? `/assessments/${r.id}/monitor` : r.delivery === 'live' && when === 'now' ? `/assessments/${r.id}/live` : `/assessments/${r.id}`)
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} title="Run again" icon={RefreshCw} size="lg"
      description={`A new session of “${a.title}” with the same ${a.questions?.length || a.question_count || ''} questions, fresh QR codes and its own results. Session ${a.session_no || 1} stays exactly as it is.`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={busy} icon={RefreshCw} disabled={(needsValues(aud.mode) && !aud.values.length) || (when === 'later' && !startsAt)} onClick={run}>Create session</Button></>}>
      <div className="space-y-5">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Session name" hint="Optional, e.g. “Class B – Monday”"><Input value={label} maxLength={120} onChange={(e) => setLabel(e.target.value)} placeholder="Class B" /></Field>
          {a.mode !== 'mobile' && <Field label="Delivery">
            <Select value={delivery} onChange={(e) => setDelivery(e.target.value)}>
              <option value="live">Live – trainer starts each question</option>
              <option value="timed">Automatic – questions follow each other</option>
              <option value="self_paced">Self-paced – answer any time while open</option>
            </Select>
          </Field>}
        </div>
        <Field label="Start">
          <div className="flex flex-wrap items-center gap-2">
            <Tabs value={when} onChange={setWhen} items={[{ value: 'now', label: 'Now' }, { value: 'later', label: 'Schedule' }]} />
            {when === 'later' && <Input type="datetime-local" className="w-auto" value={startsAt} onChange={(e) => setStartsAt(e.target.value)} />}
          </div>
        </Field>
        <div><p className="mb-2 text-[13px] font-medium">Participants</p><AudiencePicker value={aud} onChange={setAud} /></div>
      </div>
    </Dialog>
  )
}

// --------------------------------------------------------------------------- session history
export function SessionsDialog({ open, a, onClose }) {
  const navigate = useNavigate()
  const s = useApi(`/api/assessments/${a.id}/sessions`, { enabled: open })
  useEffect(() => { if (open) s.reload(true) }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Dialog open={open} onClose={onClose} title="Sessions" description={`Every run of “${a.title}”. Each keeps its own questions, answers and results.`} icon={History} size="lg"
      footer={<Button variant="secondary" onClick={onClose}>Close</Button>}>
      {!s.data ? <Skeleton className="h-40" /> : (
        <div className="divide-y divide-line rounded-xl border border-line">
          {s.data.sessions.map((x) => (
            <div key={x.id} className={cn('flex flex-wrap items-center gap-3 px-4 py-3', x.current && 'bg-brand-50/50 dark:bg-brand-500/10')}>
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-center gap-2 text-[13.5px] font-medium">{sessionName(x)} <AssessmentState state={x.state} />{x.results_released && <Badge tone="green">Results released</Badge>}{x.current && <Badge>Viewing</Badge>}</p>
                <p className="mt-0.5 text-xs text-muted">{fmtDateTime(x.published_at || x.created_at)} · {x.audience_summary} · {x.participants}/{x.eligible} took part · {x.submissions} answers · accuracy {x.accuracy === null ? '—' : pct(x.accuracy)}</p>
              </div>
              <div className="flex gap-1.5">
                <Button size="sm" variant="ghost" icon={Download} disabled={!x.can_manage} onClick={() => download(`/api/assessments/${x.id}/results.csv`, `results_${x.id}_session_${x.session_no}.csv`).then(() => toast.success('Results exported')).catch((e) => toast.error(e.message))}>CSV</Button>
                {!x.current && <Button size="sm" variant="secondary" disabled={!x.can_manage} onClick={() => { onClose(); navigate(`/assessments/${x.id}`) }}>Open</Button>}
              </div>
            </div>
          ))}
        </div>
      )}
    </Dialog>
  )
}

// --------------------------------------------------------------------------- rescans (staff)
export const RESCAN = {
  pending: { label: 'Pending', tone: 'amber' }, approved: { label: 'Approved', tone: 'sky' }, rejected: { label: 'Rejected', tone: 'red' },
  expired: { label: 'Expired', tone: 'gray' }, used: { label: 'Used', tone: 'green' }, cancelled: { label: 'Cancelled', tone: 'gray' },
}
export const RescanStatus = ({ status }) => <Badge tone={RESCAN[status]?.tone}>{RESCAN[status]?.label || status}</Badge>

const WINDOWS = [[60, '1 minute'], [120, '2 minutes'], [300, '5 minutes'], [600, '10 minutes'], [1800, '30 minutes']]

/** Approve / reject requests and see the history. assessmentId limits it to one session. */
export function RescanManager({ assessmentId, compact = false }) {
  const [tab, setTab] = useState('pending')
  const r = useApi('/api/rescans', { params: assessmentId ? { assessment_id: assessmentId } : undefined, interval: 8000 })
  const [deciding, setDeciding] = useState(null)
  const rows = (r.data || []).filter((g) => (tab === 'pending' ? g.status === 'pending' : tab === 'open' ? g.status === 'approved' : !['pending', 'approved'].includes(g.status)))
  const count = (f) => (r.data || []).filter(f).length
  return (
    <div className="space-y-3">
      <Tabs value={tab} onChange={setTab} items={[{ value: 'pending', label: 'Requests', count: count((g) => g.status === 'pending') }, { value: 'open', label: 'Approved – not used yet', count: count((g) => g.status === 'approved') }, { value: 'history', label: 'History' }]} />
      {r.error ? <Callout tone="red">{r.error.message}</Callout> : !r.data ? <Skeleton className="h-28" /> : rows.length === 0 ? (
        <EmptyState icon={ShieldCheck} title={tab === 'pending' ? 'No rescan requests' : tab === 'open' ? 'No unused permissions' : 'No rescan history yet'} description={tab === 'pending' ? 'Interns can ask for one more scan after submitting a wrong code by mistake.' : undefined} className="py-8" />
      ) : (
        <div className="divide-y divide-line rounded-xl border border-line">
          {rows.map((g) => (
            <div key={g.id} className="flex flex-wrap items-start gap-3 px-4 py-3">
              <div className="min-w-0 flex-1 text-[13px]">
                <p className="flex flex-wrap items-center gap-2"><b className="font-medium">{g.intern.full_name}</b><span className="text-muted">{g.intern.intern_code || g.intern.username}</span><RescanStatus status={g.status} />{g.origin === 'staff' && <Badge>Granted by staff</Badge>}</p>
                <p className="mt-0.5 text-muted">{!compact && <>{g.assessment.title} · Session {g.assessment.session_no}{g.assessment.session_label ? ` (${g.assessment.session_label})` : ''} · </>}Question {g.question.number} · original answer <b className="text-fg">{g.original ? `${g.original.letter} – ${g.original.text}` : 'none'}</b>{g.replacement && <> → new answer <b className="text-fg">{g.replacement.letter} – {g.replacement.text}</b></>}</p>
                {g.reason && <p className="mt-1 rounded-lg bg-subtle px-2.5 py-1.5 text-[12.5px]">“{g.reason}”</p>}
                <p className="mt-1 text-xs text-faint">Requested {relativeTime(g.requested_at)}{g.decided_at && ` · ${g.status === 'rejected' ? 'rejected' : 'approved'} by ${g.decided_by || '—'} ${relativeTime(g.decided_at)}`}{g.window_until && g.status === 'approved' && ` · window until ${fmtDateTime(g.window_until)}`}{g.decision_note && ` · “${g.decision_note}”`}</p>
              </div>
              {g.status === 'pending' && <div className="flex gap-1.5"><Button size="sm" variant="danger-ghost" icon={X} onClick={() => setDeciding({ g, approve: false })}>Reject</Button><Button size="sm" icon={Check} onClick={() => setDeciding({ g, approve: true })}>Approve</Button></div>}
              {g.status === 'approved' && <Button size="sm" variant="ghost" onClick={() => api(`/api/rescans/${g.id}/cancel`, { method: 'POST' }).then(() => { toast.success('Permission withdrawn'); r.reload(true) }).catch((e) => toast.error(e.message))}>Withdraw</Button>}
            </div>
          ))}
        </div>
      )}
      <DecideDialog d={deciding} onClose={() => setDeciding(null)} onDone={() => { setDeciding(null); r.reload(true) }} />
    </div>
  )
}

function DecideDialog({ d, onClose, onDone }) {
  const [note, setNote] = useState('')
  const [win, setWin] = useState(120)
  const [busy, setBusy] = useState(false)
  useEffect(() => { setNote(''); setWin(120) }, [d])
  if (!d) return null
  const { g, approve } = d
  const submit = async () => {
    setBusy(true)
    try {
      await api(`/api/rescans/${g.id}/decide`, { method: 'POST', body: { approve, note: note.trim() || null, window_s: approve ? win : null } })
      toast.success(approve ? 'Rescan approved' : 'Request rejected', { description: approve ? `${g.intern.full_name} may submit one more answer for question ${g.question.number}.` : undefined })
      onDone()
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open onClose={onClose} size="sm" icon={approve ? CheckCircle2 : X} title={approve ? 'Approve one rescan' : 'Reject request'}
      description={`${g.intern.full_name} · question ${g.question.number}`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button variant={approve ? 'primary' : 'danger'} loading={busy} onClick={submit}>{approve ? 'Approve' : 'Reject'}</Button></>}>
      <div className="space-y-4">
        {approve && <>
          <Callout tone="sky" icon={KeyRound}>The intern gets exactly one more confirmed answer for this question. Nobody else’s answers reopen. Their original answer stays in the history.</Callout>
          <Field label="Answer window" hint="Used if the question has already closed; otherwise the permission lasts while the question is open.">
            <Select value={win} onChange={(e) => setWin(Number(e.target.value))}>{WINDOWS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
          </Field>
        </>}
        <Field label="Note (optional)"><Textarea value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} placeholder={approve ? 'e.g. Neighbour’s code was in view' : 'e.g. The original answer stands'} /></Field>
      </div>
    </Dialog>
  )
}

/** Directly allow one intern to rescan one question (no request needed). */
export function GrantRescanDialog({ open, a, onClose, onDone }) {
  const opts = useApi('/api/assessment-audience', { enabled: open })
  const [internId, setInternId] = useState('')
  const [questionId, setQuestionId] = useState('')
  const [win, setWin] = useState(120)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) { setInternId(''); setQuestionId(a.questions?.[0]?.id || ''); setWin(120); setNote('') } }, [open, a])
  const submit = async () => {
    setBusy(true)
    try {
      await api('/api/rescans/grant', { method: 'POST', body: { assessment_id: a.id, question_id: Number(questionId), intern_id: Number(internId), window_s: win, note: note.trim() || null } })
      toast.success('Rescan permission granted')
      onDone?.()
      onClose()
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} size="md" icon={KeyRound} title="Grant a rescan" description="Let one intern submit one more answer for one question in this session."
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!internId || !questionId} onClick={submit}>Grant permission</Button></>}>
      <div className="space-y-4">
        <Field label="Intern">
          <Select value={internId} onChange={(e) => setInternId(e.target.value)}>
            <option value="">Choose an intern…</option>
            {(opts.data?.interns || []).map((s) => <option key={s.id} value={s.id}>{s.full_name} ({s.intern_code || s.username}{s.batch ? ` · ${s.batch}` : ''})</option>)}
          </Select>
        </Field>
        <Field label="Question">
          <Select value={questionId} onChange={(e) => setQuestionId(e.target.value)}>
            {(a.questions || []).map((q, i) => <option key={q.id} value={q.id}>Question {i + 1}: {q.text.slice(0, 70)}</option>)}
          </Select>
        </Field>
        <Field label="Answer window" hint="Used if the question has already closed; otherwise the permission lasts while it is open.">
          <Select value={win} onChange={(e) => setWin(Number(e.target.value))}>{WINDOWS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
        </Field>
        <Field label="Note (optional)"><Input value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} /></Field>
      </div>
    </Dialog>
  )
}

// --------------------------------------------------------------------------- rescans (intern)
export function RequestRescanDialog({ open, question, onClose, onDone }) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) setReason('') }, [open])
  if (!question) return null
  const submit = async () => {
    setBusy(true)
    try {
      await api('/api/rescans', { method: 'POST', body: { question_id: question.id, reason: reason.trim() } })
      toast.success('Rescan requested', { description: 'Your trainer will review it. Your current answer stays until they approve.' })
      onDone?.()
      onClose()
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} size="sm" icon={Clock3} title={`Request a rescan · question ${question.number}`}
      description="Answers are final. If you submitted the wrong QR code by mistake, your trainer can allow exactly one more scan."
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={reason.trim().length < 5} onClick={submit}>Send request</Button></>}>
      <div className="space-y-3">
        {question.your_answer && <p className="text-[13px] text-muted">Your submitted answer: <b className="text-fg">{question.your_answer.letter} – {question.your_answer.text}</b></p>}
        <Field label="Reason" hint="At least 5 characters" required><Textarea autoFocus value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Another QR code was inside the camera box" /></Field>
      </div>
    </Dialog>
  )
}
