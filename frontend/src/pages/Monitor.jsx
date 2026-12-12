import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { AlertTriangle, ArrowLeft, Ban, BellRing, Check, ClipboardCheck, Clock3, FileDown, Flag, MessageSquareWarning, OctagonX, Radio, RotateCcw, ShieldAlert, Users } from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { useLive, useLiveReload } from '../lib/live'
import { useCountdown, useServerPoll } from '../lib/serverClock'
import { cn, fmtDateTime, pct, plural } from '../lib/utils'
import { Avatar, Badge, Button, Callout, Card, EmptyState, ErrorState, Field, PageHeader, Progress, Select, Skeleton, Tabs, Textarea } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { Dialog, useConfirm } from '../components/ui/dialog'
import { AssessmentState } from '../components/status'

export const PERSON_STATUS = {
  not_joined: 'Not joined', absent: 'Absent', writing: 'Writing', away: 'Away from the page', disconnected: 'Disconnected',
  completed: 'Completed', terminated_auto: 'Ended automatically', terminated_manual: 'Ended by trainer',
}
const DOT = { green: 'bg-emerald-500', yellow: 'bg-amber-400', red: 'bg-rose-600', grey: 'bg-navy-300 dark:bg-navy-600' }
const TONE = { green: 'green', yellow: 'amber', red: 'red', grey: 'gray' }
const DECISION = { approved: ['green', 'Approved'], flagged: ['amber', 'Flagged for review'], disqualified: ['red', 'Disqualified'] }
const MODES = { off: 'No monitoring', automatic: 'Automatic', manual: 'Manual', review: 'Review later', hybrid: 'Hybrid' }
export const span = (ms) => { const s = Math.round((ms || 0) / 1000); return s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m` : s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s` }
const clock = (iso) => (iso ? new Date(iso).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: 'numeric', minute: '2-digit', second: '2-digit' }) : '—')

export function ReportButtons({ id, size = 'sm' }) {
  const [busy, setBusy] = useState(null)
  const get = async (fmt) => {
    setBusy(fmt)
    try { await download(`/api/assessments/${id}/report.${fmt}`, `assessment_report_${id}.${fmt}`); toast.success('Report downloaded') } catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }
  return <div className="flex flex-wrap gap-1.5">{[['pdf', 'PDF'], ['xlsx', 'Excel'], ['csv', 'CSV']].map(([f, l]) => <Button key={f} size={size} variant="secondary" icon={FileDown} loading={busy === f} disabled={!!busy} onClick={() => get(f)}>{l} report</Button>)}</div>
}

/** Live dashboard of one running (or finished) assessment. */
export default function Monitor() {
  const { id } = useParams()
  const navigate = useNavigate()
  const confirm = useConfirm()
  const { connected, watch } = useLive()
  const { data: d, error, reload } = useServerPoll(`/api/assessments/${id}/monitor`, { interval: connected ? 15000 : 4000 })
  const [filter, setFilter] = useState('all')
  const [openId, setOpenId] = useState(null)
  useEffect(() => watch(id), [watch, id])
  const mine = (m) => m.type === 'monitor' && m.assessment_id === Number(id)
  useLiveReload(mine, reload, 500)
  const { subscribe } = useLive()
  useEffect(() => subscribe((m) => {
    if (!mine(m)) return
    const go = { label: 'Open', onClick: () => setOpenId(m.user_id) }
    if (m.what === 'violation' && m.alert) toast[m.limit_reached ? 'error' : 'warning'](`${m.name}: switch ${m.number}${m.limit ? ` of ${m.limit}` : ''}`, { description: m.label, action: go, id: `v-${m.user_id}` })
    if (m.what === 'ended' && m.reason === 'violation_limit') toast.error(`${m.name}: exam ended automatically`, { description: 'The page-switch limit was reached.', action: go, id: `v-${m.user_id}` })
  }), [subscribe, id]) // eslint-disable-line react-hooks/exhaustive-deps

  const FILTERS = useMemo(() => ({
    all: () => true, attention: (p) => ['red', 'yellow'].includes(p.colour), writing: (p) => ['writing', 'away'].includes(p.status),
    missing: (p) => ['not_joined', 'absent', 'disconnected'].includes(p.status), done: (p) => p.status === 'completed' || p.status.startsWith('terminated'),
  }), [])
  if (error && !d) return <ErrorState error={error} onRetry={reload} />
  if (!d) return <Skeleton className="h-96" />
  const t = d.totals
  const running = d.state === 'active'
  const count = (k) => d.people.filter(FILTERS[k]).length
  const sec = d.settings.security
  const endAll = () => confirm({ title: 'End the whole assessment?', danger: true, confirmLabel: 'End for everyone',
    description: `Everyone’s saved answers are submitted now and no more answers are accepted. ${t.writing + t.disconnected ? `${plural(t.writing + t.disconnected, 'person is', 'people are')} still writing.` : ''}`,
    action: async () => { try { await api(`/api/assessments/${id}/close`, { method: 'POST' }); toast.success('Assessment ended'); reload() } catch (e) { toast.error(e.message); throw e } } })
  const call = async () => { try { const r = await api(`/api/assessments/${id}/announce`, { method: 'POST' }); toast.success(`Called ${plural(r.notified, 'signed-in person', 'signed-in people')}`, { description: `${r.assigned} assigned. Others are taken there when they sign in.` }) } catch (e) { toast.error(e.message) } }

  const cards = [
    ['Assigned', t.assigned], ['Joined', t.joined], ['Writing', t.writing, 'text-emerald-600 dark:text-emerald-400'], [running ? 'Not joined' : 'Absent', running ? t.not_joined : t.absent],
    ['Completed', t.completed], ['Disconnected', t.disconnected], ['With violations', t.with_violations, t.with_violations && 'text-amber-600 dark:text-amber-400'],
    ['Auto-ended', t.auto_terminated, t.auto_terminated && 'text-rose-600 dark:text-rose-400'], ['Ended by trainer', t.manually_terminated, t.manually_terminated && 'text-rose-600 dark:text-rose-400'], ['Total switches', t.total_switches],
  ]
  return (
    <>
      <PageHeader eyebrow="Live monitoring" title={d.title}
        description={<span className="flex flex-wrap items-center gap-2"><AssessmentState state={d.state} />{d.mode === 'mobile' ? 'Mobile exam' : 'QR assessment'} · {d.audience_summary} · {MODES[sec.mode]}{sec.limit && sec.mode !== 'off' ? `, limit ${sec.limit}` : ''}<Badge tone={connected ? 'green' : 'amber'}><Radio className="size-3" />{connected ? 'Live' : 'Refreshing every 4 s'}</Badge></span>}
        actions={<><Button variant="ghost" icon={ArrowLeft} onClick={() => navigate(`/assessments/${id}`)}>Assessment</Button>
          {running && <Button variant="secondary" icon={BellRing} onClick={call} title="Open the assessment on the phones of assigned people who are signed in">Call participants</Button>}
          {running && <Button variant="danger" icon={OctagonX} onClick={endAll}>End assessment</Button>}</>} />
      <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-5">
        {cards.map(([label, value, cls]) => <Card key={label} className="px-4 py-3"><p className="text-xs text-muted">{label}</p><p className={cn('mt-0.5 text-xl font-semibold tabular', cls)} data-testid={`total-${label.toLowerCase().replaceAll(' ', '-')}`}>{value}</p></Card>)}
      </div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <Tabs value={filter} onChange={setFilter} className="max-w-full overflow-x-auto" items={[{ value: 'all', label: 'Everyone', count: d.people.length }, { value: 'attention', label: 'Needs attention', count: count('attention') }, { value: 'writing', label: 'Writing', count: count('writing') }, { value: 'missing', label: 'Missing', count: count('missing') }, { value: 'done', label: 'Finished', count: count('done') }]} />
        <div className="flex flex-wrap items-center gap-2">{running && d.ends_at && <Remaining at={d.ends_at} onExpire={reload} />}<ReportButtons id={id} /></div>
      </div>
      {d.official.valid_results > 0 && !running && (
        <Callout tone="gray" icon={ClipboardCheck} className="mb-3" title="Official result">
          Average {pct(d.official.average_pct, 1)} · highest {d.official.highest}/{d.official.max_marks} · lowest {d.official.lowest} · {d.official.passed} passed, {d.official.failed} failed · {plural(d.official.valid_results, 'valid result')}{d.official.disqualified ? `, ${d.official.disqualified} disqualified (not counted)` : ''}
        </Callout>)}
      <Card>
        <DataTable rows={d.people.filter(FILTERS[filter])} rowKey={(p) => p.user_id} pageSize={25} onRowClick={(p) => setOpenId(p.user_id)} searchKeys={['full_name', 'code', 'username']} searchPlaceholder="Search name or ID…"
          initialSort={{ key: 'colour', dir: 'asc' }} empty={<EmptyState icon={Users} title="Nobody here" />}
          columns={[
            { key: 'full_name', header: 'Participant', cell: (p) => <div className="flex items-center gap-2.5"><span className="relative"><Avatar name={p.full_name} src={p.photo_url} size={32} /><span title={p.online ? 'Online' : 'Offline'} className={cn('absolute -bottom-0.5 -right-0.5 size-2.5 rounded-full ring-2 ring-surface', p.online ? 'bg-emerald-500' : 'bg-navy-300')} /></span><div><p className="font-medium">{p.full_name}</p><p className="text-xs text-muted">{p.code} · {p.online ? 'online' : 'offline'}</p></div></div> },
            { key: 'colour', header: 'Status', sortValue: (p) => ['red', 'yellow', 'green', 'grey'].indexOf(p.colour), cell: (p) => <div className="flex flex-wrap items-center gap-1.5" data-testid={`status-${p.username}`} data-colour={p.colour}><span className={cn('size-2.5 rounded-full', DOT[p.colour])} /><Badge tone={TONE[p.colour]}>{PERSON_STATUS[p.status]}</Badge>{p.decision !== 'none' && <Badge tone={DECISION[p.decision][0]}>{DECISION[p.decision][1]}</Badge>}</div> },
            { key: 'answered', header: 'Progress', cell: (p) => <div className="w-32"><p className="text-xs tabular text-muted">{p.answered} answered · {p.total - p.answered} left</p><Progress className="mt-1" value={p.progress_pct} /></div> },
            { key: 'switches', header: 'Switches', cell: (p) => <span className={cn('tabular', p.switches && 'font-semibold', p.limit_reached && 'text-rose-600')}>{p.switches}{sec.limit && sec.mode !== 'off' ? ` / ${sec.limit}` : ''}</span> },
            { key: 'outside_ms', header: 'Outside', className: 'hidden md:table-cell', cell: (p) => <span className="text-xs tabular">{p.outside_ms ? span(p.outside_ms) : '—'}</span> },
            { key: 'warnings', header: 'Warnings', className: 'hidden md:table-cell', cell: (p) => <span className="tabular">{p.warnings || '—'}</span> },
            { key: 'latest', header: 'Latest event', sortable: false, className: 'hidden xl:table-cell', cell: (p) => (p.latest_violation ? <span className="text-xs text-muted">{clock(p.latest_violation.started_at)} · {p.latest_violation.label.split(' (')[0]}</span> : <span className="text-faint">—</span>) },
            { key: 'score', header: 'Marks', sortValue: (p) => p.result?.marks ?? null, className: 'hidden lg:table-cell', cell: (p) => (p.result ? <span className={cn('text-xs tabular', !p.valid && 'text-faint line-through')}>{p.result.marks}/{p.result.max_marks} · {pct(p.result.percentage)}</span> : <span className="text-faint">—</span>) },
          ]} />
      </Card>
      <p className="mt-3 text-xs text-faint">Green: writing or finished without events. Yellow: warning or interruption. Red: limit reached, ended or disqualified. Grey: not joined or disconnected. A page switch shows that the exam page was hidden or left, not what was opened; it is not proof of cheating.</p>
      <PersonDrawer aid={id} uid={openId} onClose={() => setOpenId(null)} onChanged={reload} sec={sec} />
    </>
  )
}

function Remaining({ at, onExpire }) {
  const ms = useCountdown(at, { onExpire })
  const s = Math.ceil((ms ?? 0) / 1000)
  return <Badge tone={s < 300 ? 'amber' : 'brand'}><Clock3 className="size-3" /><span className="tabular">{Math.floor(s / 3600) ? `${Math.floor(s / 3600)}:` : ''}{String(Math.floor((s % 3600) / 60)).padStart(2, '0')}:{String(s % 60).padStart(2, '0')} left</span></Badge>
}

const ACTION = { warning: 'Warning', final_warning: 'Final warning', terminated: 'Attempt ended', approved: 'Result approved', flagged: 'Flagged for review', disqualified: 'Disqualified', restored: 'Result restored' }
const REASONS = { warn: ['Please stay on the exam page.', 'Please put other devices away.'], terminate: ['Repeatedly left the exam page', 'Used another device', 'Received help from another person'], disqualify: ['Confirmed copying', 'Used unauthorised help', 'Broke the exam rules'] }
const FORMS = {
  warn: { title: 'Send a warning', label: 'Message shown on their phone', button: 'Send warning', icon: MessageSquareWarning },
  terminate: { title: 'End this attempt?', label: 'Reason', button: 'End attempt', danger: true, icon: OctagonX, text: 'Their saved answers are submitted and the exam locks at once. They see your reason. Other people are not affected. This cannot be undone.' },
  disqualify: { title: 'Disqualify this result?', label: 'Reason', button: 'Disqualify', danger: true, icon: Ban, text: 'The result is removed from rankings, averages and pass/fail. Their marks and answers are kept, and you can restore the result later.' },
  flag: { title: 'Flag for review', label: 'Note (optional)', button: 'Flag', icon: Flag, optional: true },
}

function PersonDrawer({ aid, uid, onClose, onChanged, sec }) {
  const { data: p, error, reload } = useApi(`/api/assessments/${aid}/monitor/${uid}`, { enabled: !!uid, interval: 10000 })
  const [form, setForm] = useState(null)
  useLiveReload((m) => m.type === 'monitor' && m.assessment_id === Number(aid) && m.user_id === uid, () => uid && reload(true), 400)
  const done = useCallback(() => { reload(true); onChanged() }, [reload, onChanged])
  const decide = async (action) => { try { await api(`/api/assessments/${aid}/people/${uid}/decision`, { method: 'POST', body: { action } }); toast.success(action === 'restore' ? 'Result restored' : 'Result approved'); done() } catch (e) { toast.error(e.message) } }
  const show = p && p.user_id === uid ? p : null
  const running = show && ['writing', 'away', 'disconnected'].includes(show.status)
  const timeline = show ? [...show.events.map((e) => ({ t: e.started_at, e })), ...show.actions.map((a) => ({ t: a.at, a }))].sort((x, y) => (x.t < y.t ? 1 : -1)) : []
  return (
    <Dialog open={!!uid} onClose={() => !form && onClose()} side title={show?.full_name || 'Participant'} description={show ? `${show.code} · ${PERSON_STATUS[show.status]}` : ''}
      footer={show && <>
        {running && show.attempt_id && <><Button variant="secondary" icon={MessageSquareWarning} onClick={() => setForm('warn')}>Warn</Button><Button variant="danger" icon={OctagonX} onClick={() => setForm('terminate')}>End attempt</Button></>}
        {!running && show.result && (show.decision === 'disqualified' ? <Button icon={RotateCcw} onClick={() => decide('restore')}>Restore result</Button> : <>
          {show.decision !== 'flagged' && <Button variant="secondary" icon={Flag} onClick={() => setForm('flag')}>Flag</Button>}
          {show.decision !== 'approved' && <Button variant="secondary" icon={Check} onClick={() => decide('approve')}>Approve</Button>}
          <Button variant="danger" icon={Ban} onClick={() => setForm('disqualify')}>Disqualify</Button></>)}
      </>}>
      {error ? <ErrorState error={error} onRetry={reload} /> : !show ? <Skeleton className="h-60" /> : (
        <div className="space-y-5">
          <div className="flex items-center gap-3"><Avatar name={show.full_name} src={show.photo_url} size={56} /><div className="space-y-1"><div className="flex flex-wrap gap-1.5"><Badge tone={TONE[show.colour]}>{PERSON_STATUS[show.status]}</Badge><Badge tone={show.online ? 'green' : 'gray'}>{show.online ? 'Online' : 'Offline'}</Badge>{show.decision !== 'none' && <Badge tone={DECISION[show.decision][0]}>{DECISION[show.decision][1]}</Badge>}</div>{show.end_label && <p className="text-[13px] text-muted">{show.end_label}{show.ended_by ? ` (${show.ended_by})` : ''}{show.end_note ? `: ${show.end_note}` : ''}</p>}</div></div>
          {show.decision === 'disqualified' && <Callout tone="red" icon={Ban} title="Disqualified">{show.decision_reason} ({show.decided_by}, {fmtDateTime(show.decided_at)})</Callout>}
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-[13px] sm:grid-cols-3">
            {[['Answered', `${show.answered} of ${show.total}`], ['Switches', `${show.switches}${sec.limit && sec.mode !== 'off' ? ` of ${sec.limit}` : ''}`], ['Time outside', span(show.outside_ms)], ['Warnings', show.warnings], ['Started', show.started_at ? clock(show.started_at) : '—'], ['Time taken', show.time_taken_s != null ? span(show.time_taken_s * 1000) : '—'],
              ...(show.result ? [['Marks', `${show.result.marks} of ${show.result.max_marks}`], ['Percentage', pct(show.result.percentage, 1)], [show.valid ? 'Rank' : 'Official result', show.valid ? show.rank : 'None']] : [])].map(([k, v]) => <div key={k}><dt className="text-xs text-muted">{k}</dt><dd className="font-medium tabular">{v}</dd></div>)}
          </dl>
          <div>
            <div className="mb-2 flex items-center justify-between"><h3 className="text-sm font-semibold">History</h3><Button size="sm" variant="ghost" icon={FileDown} onClick={() => download(`/api/assessments/${aid}/people/${uid}/report.pdf`, `report_${show.code}.pdf`).catch((e) => toast.error(e.message))}>PDF</Button></div>
            {timeline.length === 0 ? <p className="text-[13px] text-muted">Nothing recorded.</p> : (
              <ol className="space-y-3 border-l border-line pl-4">
                {timeline.map(({ e, a }) => (e ? (
                  <li key={`e${e.id}`} className="relative text-[13px]"><span className={cn('absolute -left-[21px] top-1.5 size-2.5 rounded-full ring-2 ring-surface', e.counted ? 'bg-amber-500' : 'bg-navy-300')} />
                    <p className="font-medium">{e.counted ? `Switch ${e.number}: ` : ''}{e.label}</p>
                    <p className="text-xs text-muted">{clock(e.started_at)}{e.returned_at ? ` to ${clock(e.returned_at)} · ${span(e.duration_ms)}` : ' · not back yet'}{e.category === 'suspected' ? ' · suspected only' : e.category === 'anomaly' ? ' · technical, not a violation' : ''}{e.late ? ' · reported after reconnecting' : ''}</p></li>
                ) : (
                  <li key={`a${a.id}`} className="relative text-[13px]"><span className={cn('absolute -left-[21px] top-1.5 size-2.5 rounded-full ring-2 ring-surface', ['terminated', 'disqualified'].includes(a.kind) ? 'bg-rose-600' : 'bg-brand-600')} />
                    <p className="font-medium">{ACTION[a.kind]}{a.automatic ? ' (automatic)' : ` by ${a.by}`}</p><p className="text-xs text-muted">{clock(a.at)}{a.reason ? ` · ${a.reason}` : ''}</p></li>
                )))}
              </ol>)}
          </div>
        </div>)}
      <ActionForm kind={form} aid={aid} person={show} onClose={() => setForm(null)} onDone={() => { setForm(null); done() }} />
    </Dialog>
  )
}

function ActionForm({ kind, aid, person, onClose, onDone }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { setText(kind === 'warn' ? REASONS.warn[0] : '') }, [kind])
  const f = FORMS[kind] || {}
  const run = async () => {
    setBusy(true)
    const base = `/api/assessments/${aid}/people/${person.user_id}`
    try {
      if (kind === 'warn') await api(`${base}/warn`, { method: 'POST', body: { message: text.trim() } })
      else if (kind === 'terminate') await api(`${base}/terminate`, { method: 'POST', body: { reason: text.trim() } })
      else await api(`${base}/decision`, { method: 'POST', body: { action: kind, reason: text.trim() || null } })
      toast.success({ warn: 'Warning sent', terminate: 'Attempt ended', disqualify: 'Result disqualified', flag: 'Flagged for review' }[kind])
      onDone()
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={!!kind && !!person} onClose={() => !busy && onClose()} size="sm" title={f.title} description={person?.full_name} icon={f.icon || ShieldAlert}
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button><Button variant={f.danger ? 'danger' : 'primary'} loading={busy} disabled={!f.optional && text.trim().length < 3} onClick={run}>{f.button}</Button></>}>
      <div className="space-y-3">
        {f.text && <Callout tone="amber" icon={AlertTriangle}>{f.text}</Callout>}
        {REASONS[kind] && <Select aria-label="Suggested text" value="" onChange={(e) => e.target.value && setText(e.target.value)}><option value="">Choose a suggestion…</option>{REASONS[kind].map((r) => <option key={r}>{r}</option>)}</Select>}
        <Field label={f.label}>{(i) => <Textarea id={i} rows={3} maxLength={kind === 'warn' ? 300 : 500} value={text} onChange={(e) => setText(e.target.value)} />}</Field>
      </div>
    </Dialog>
  )
}
