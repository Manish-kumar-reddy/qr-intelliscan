import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { AlertTriangle, ArrowLeft, Ban, Camera, CameraOff, LayoutGrid, List, LogIn, BellRing, Check, ClipboardCheck, Clock3, FileDown, Flag, MessageSquareWarning, OctagonX, Radio, RotateCcw, Search, ShieldAlert, Users } from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { useLive, useLiveReload } from '../lib/live'
import { useCountdown, useServerPoll } from '../lib/serverClock'
import { cn, fmtDateTime, pct, plural } from '../lib/utils'
import { Avatar, Badge, Button, Callout, Card, EmptyState, ErrorState, Field, Input, PageHeader, Progress, Select, Skeleton, Tabs, Textarea } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { Dialog, useConfirm } from '../components/ui/dialog'
import { AssessmentState } from '../components/status'
import { LiveBar } from '../components/LiveBar'
import { CameraGrid, COUNTER_LABEL, OVERLAY_LABEL } from '../components/CameraGrid'

export const PERSON_STATUS = {
  not_joined: 'Not joined', absent: 'Absent', writing: 'Writing', away: 'Away from the page', disconnected: 'Disconnected',
  completed: 'Completed', left: 'Left early', terminated_auto: 'Ended automatically', terminated_manual: 'Ended by trainer',
}
const DOT = { green: 'bg-emerald-500', yellow: 'bg-amber-400', red: 'bg-rose-600', grey: 'bg-navy-300 dark:bg-navy-600' }
const TONE = { green: 'green', yellow: 'amber', red: 'red', grey: 'gray' }
const DECISION = { approved: ['green', 'Approved'], flagged: ['amber', 'Flagged for review'], disqualified: ['red', 'Disqualified'] }
const LEVELS = { basic: 'Basic security', advanced: 'Advanced security', proctored: 'Live AI proctoring' }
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

/** Live dashboard of one running (or finished) assessment. embedded: as a part of the live assessment page. */
export default function Monitor({ embedded = false }) {
  const { id } = useParams()
  const navigate = useNavigate()
  const confirm = useConfirm()
  const { connected, watch } = useLive()
  const { data: d, error, reload } = useServerPoll(`/api/assessments/${id}/monitor`, { interval: connected ? 15000 : 4000 })
  const [filter, setFilter] = useState('all')
  const [openId, setOpenId] = useState(null)
  const [kind, setKind] = useState('')                      // only people with this kind of incident
  const [view, setView] = useState('grid')                  // mobile exams with live cameras: grid or list
  const [q, setQ] = useState('')
  const [act, setAct] = useState(null)                      // { kind: warn | terminate, person } from a camera card
  useEffect(() => watch(id), [watch, id])
  const mine = (m) => m.type === 'monitor' && m.assessment_id === Number(id)
  useLiveReload(mine, reload, 500)
  const { subscribe } = useLive()
  useEffect(() => subscribe((m) => {
    if (!mine(m)) return
    const go = { label: 'Open', onClick: () => setOpenId(m.user_id) }
    if (m.what === 'violation' && m.alert) toast[m.limit_reached ? 'error' : 'warning'](m.group === 'switch' ? `${m.name}: switch ${m.number}${m.limit ? ` of ${m.limit}` : ''}` : m.group === 'overlay' ? `${m.name}: suspected overlay ${m.number}${m.limit ? ` of ${m.limit}` : ''}` : `${m.name}: ${COUNTER_LABEL[m.group] || 'Event'} (${m.number})`, { description: m.group === 'overlay' && m.limit_reached ? 'The limit is reached. Look at the history before you decide.' : m.label, action: go, id: `v-${m.user_id}-${m.group}` })
    if (m.what === 'ended' && ['violation_limit', 'overlay_limit', 'camera_limit'].includes(m.reason)) toast.error(`${m.name}: ended automatically`, { description: m.reason === 'camera_limit' ? 'The camera stopped too many times.' : m.reason === 'overlay_limit' ? 'The limit for suspected overlays was reached. You can review it and let the person continue.' : 'The page-switch limit was reached.', action: go, id: `v-${m.user_id}` })
  }), [subscribe, id]) // eslint-disable-line react-hooks/exhaustive-deps

  const FILTERS = useMemo(() => ({
    all: () => true, attention: (p) => ['red', 'yellow'].includes(p.colour), writing: (p) => ['writing', 'away'].includes(p.status),
    missing: (p) => ['not_joined', 'absent'].includes(p.status), disconnected: (p) => p.status === 'disconnected', done: (p) => ['completed', 'left'].includes(p.status) || p.status.startsWith('terminated'),
  }), [])
  if (error && !d) return <ErrorState error={error} onRetry={reload} />
  if (!d) return <Skeleton className="h-96" />
  const t = d.totals
  const running = d.state === 'active'
  const answered = d.people.reduce((n, p) => n + p.answered, 0)
  const total = d.people.reduce((n, p) => n + p.total, 0)
  const count = (k) => d.people.filter(FILTERS[k]).length
  const sec = d.settings.security
  const filmed = d.camera_on
  const overMode = sec.mode === 'off' ? 'off' : sec.overlay_mode || sec.mode
  const overLimit = sec.overlay_mode && !['off', 'review'].includes(overMode) ? sec.overlay_limit : null
  const grid = filmed && view === 'grid'
  const shown = d.people.filter((p) => FILTERS[filter](p) && (!kind || (kind === 'switches' ? p.switches : kind === 'overlay' ? p.overlay.count : p.counters[kind]) > 0))
  const found = shown.filter((p) => `${p.full_name} ${p.code} ${p.username}`.toLowerCase().includes(q.trim().toLowerCase()))
  const endAll = () => confirm({ title: 'End the whole assessment?', danger: true, confirmLabel: 'End for everyone',
    description: `Everyone’s saved answers are submitted now and no more answers are accepted. ${t.writing + t.disconnected ? `${plural(t.writing + t.disconnected, 'person is', 'people are')} still writing.` : ''}`,
    action: async () => { try { await api(`/api/assessments/${id}/close`, { method: 'POST' }); toast.success('Assessment ended'); reload() } catch (e) { toast.error(e.message); throw e } } })
  const call = async () => { try { const r = await api(`/api/assessments/${id}/announce`, { method: 'POST' }); toast.success(`Called ${plural(r.notified, 'signed-in person', 'signed-in people')}`, { description: `${r.assigned} assigned. Others are taken there when they sign in.` }) } catch (e) { toast.error(e.message) } }

  const cards = [
    ['Assigned', t.assigned], ['Joined', t.joined], ['Writing', t.writing, 'text-emerald-600 dark:text-emerald-400'], [running ? 'Not joined' : 'Absent', running ? t.not_joined : t.absent],
    ['Completed', t.completed], ['Disconnected', t.disconnected], ['With violations', t.with_violations, t.with_violations && 'text-amber-600 dark:text-amber-400'],
    ['Auto-ended', t.auto_terminated, t.auto_terminated && 'text-rose-600 dark:text-rose-400'], ['Ended by trainer', t.manually_terminated, t.manually_terminated && 'text-rose-600 dark:text-rose-400'], ['Disqualified', t.disqualified, t.disqualified && 'text-rose-600 dark:text-rose-400'],
    ['Left early', t.left], ['Total switches', t.total_switches], ['Suspected overlays', t.counters.overlay],
    ...(t.joined_late ? [['Joined after “Not now”', t.joined_late]] : []),
    ...(filmed ? [['Camera events', t.counters.multi_face + t.counters.no_face + t.counters.obstructed + t.counters.camera]] : []),
  ]
  return (
    <>
      {!embedded && <PageHeader eyebrow="Live monitoring" title={d.title}
        description={<span className="flex flex-wrap items-center gap-2"><AssessmentState state={d.state} />{d.mode === 'mobile' ? 'Mobile exam' : 'QR assessment'} · {d.audience_summary} · {LEVELS[sec.level] || LEVELS.basic}, {MODES[sec.mode].toLowerCase()}{sec.limit && sec.mode !== 'off' ? `, limit ${sec.limit}` : ''} · overlays {MODES[overMode].toLowerCase()}{overLimit ? `, limit ${overLimit}` : ''}<Badge tone={connected ? 'green' : 'amber'}><Radio className="size-3" />{connected ? 'Live' : 'Refreshing every 4 s'}</Badge></span>}
        actions={<><Button variant="ghost" icon={ArrowLeft} onClick={() => navigate(`/assessments/${id}`)}>Assessment</Button>
          {running && <Button variant="secondary" icon={BellRing} onClick={call} title="Open the assessment on the phones of assigned people who are signed in">Call participants</Button>}
          {running && <Button variant="danger" icon={OctagonX} onClick={endAll}>End assessment</Button>}</>} />}
      {!embedded && running && d.mode !== 'mobile' && <LiveBar id={id} />}
      {!embedded && running && total > 0 && <div className="mb-4 flex items-center gap-3 text-[13px] text-muted" data-testid="all-answers"><span className="shrink-0 tabular">All answers: {answered} of {total}</span><Progress className="flex-1" value={(100 * answered) / total} /></div>}
      <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-5">
        {cards.map(([label, value, cls]) => <Card key={label} className="px-4 py-3"><p className="text-xs text-muted">{label}</p><p className={cn('mt-0.5 text-xl font-semibold tabular', cls)} data-testid={`total-${label.toLowerCase().replace(/[“”]/g, '').replaceAll(' ', '-')}`}>{value}</p></Card>)}
      </div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <Tabs value={filter} onChange={setFilter} className="max-w-full overflow-x-auto" items={[{ value: 'all', label: 'Everyone', count: d.people.length }, { value: 'attention', label: 'Needs attention', count: count('attention') }, { value: 'writing', label: 'Writing', count: count('writing') }, { value: 'missing', label: 'Not joined', count: count('missing') }, { value: 'disconnected', label: 'Disconnected', count: count('disconnected') }, { value: 'done', label: 'Finished', count: count('done') }]} />
        <div className="flex flex-wrap items-center gap-2">{running && d.ends_at && <Remaining at={d.ends_at} onExpire={reload} />}<ReportButtons id={id} /></div>
      </div>
      {d.official.valid_results > 0 && !running && (
        <Callout tone="gray" icon={ClipboardCheck} className="mb-3" title="Official result">
          Average {pct(d.official.average_pct, 1)} · highest {d.official.highest}/{d.official.max_marks} · lowest {d.official.lowest} · {d.official.passed} passed, {d.official.failed} failed · {plural(d.official.valid_results, 'valid result')}{d.official.disqualified ? `, ${d.official.disqualified} disqualified (not counted)` : ''}
        </Callout>)}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="w-56"><Select aria-label="Show people with" value={kind} onChange={(e) => setKind(e.target.value)} data-testid="kind-filter"><option value="">All events</option><option value="switches">Page switches ({d.people.filter((p) => p.switches).length})</option>{Object.entries(COUNTER_LABEL).filter(([k]) => filmed || !['multi_face', 'no_face', 'obstructed', 'camera'].includes(k)).map(([k, l]) => <option key={k} value={k}>{l} ({d.people.filter((p) => p.counters[k]).length})</option>)}</Select></div>
        {grid && <div className="w-56"><Input icon={Search} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or ID…" /></div>}
        {filmed && <Tabs value={view} onChange={setView} items={[{ value: 'grid', label: <span className="flex items-center gap-1.5"><LayoutGrid className="size-3.5" />Cameras</span> }, { value: 'list', label: <span className="flex items-center gap-1.5"><List className="size-3.5" />List</span> }]} />}
      </div>
      {grid ? <CameraGrid aid={d.id} people={found} labels={PERSON_STATUS} limit={sec.mode !== 'off' ? sec.limit : null} onOpen={setOpenId} onAct={(k, person) => setAct({ kind: k, person })} /> : <Card>
        <DataTable rows={shown} rowKey={(p) => p.user_id} pageSize={25} onRowClick={(p) => setOpenId(p.user_id)} searchKeys={['full_name', 'code', 'username']} searchPlaceholder="Search name or ID…"
          initialSort={{ key: 'colour', dir: 'asc' }} empty={<EmptyState icon={Users} title="Nobody here" />}
          columns={[
            { key: 'full_name', header: 'Participant', cell: (p) => <div className="flex items-center gap-2.5"><span className="relative"><Avatar name={p.full_name} src={p.photo_url} size={32} /><span title={p.online ? 'Online' : 'Offline'} className={cn('absolute -bottom-0.5 -right-0.5 size-2.5 rounded-full ring-2 ring-surface', p.online ? 'bg-emerald-500' : 'bg-navy-300')} /></span><div><p className="font-medium">{p.full_name}</p><p className="text-xs text-muted">{p.code} · {p.online ? 'online' : 'offline'}</p></div></div> },
            { key: 'colour', header: 'Status', sortValue: (p) => ['red', 'yellow', 'green', 'grey'].indexOf(p.colour), cell: (p) => <div className="flex flex-wrap items-center gap-1.5" data-testid={`status-${p.username}`} data-colour={p.colour}><span className={cn('size-2.5 rounded-full', DOT[p.colour])} /><Badge tone={TONE[p.colour]}>{PERSON_STATUS[p.status]}</Badge>{p.decision !== 'none' && <Badge tone={DECISION[p.decision][0]}>{DECISION[p.decision][1]}</Badge>}{p.released && <Badge tone="violet">{p.released.joined_at ? 'Joined late' : 'Not now'}</Badge>}</div> },
            { key: 'answered', header: 'Progress', cell: (p) => <div className="w-32"><p className="text-xs tabular text-muted">{p.answered} answered · {p.total - p.answered} left</p><Progress className="mt-1" value={p.progress_pct} /></div> },
            { key: 'switches', header: 'Switches', cell: (p) => <span className={cn('tabular', p.switches && 'font-semibold', p.limit_reached && 'text-rose-600')}>{p.switches}{sec.limit && sec.mode !== 'off' ? ` / ${sec.limit}` : ''}</span> },
            { key: 'overlay', header: <span title={OVERLAY_LABEL}>Suspected overlays</span>, sortValue: (p) => p.overlay.count, cell: (p) => <span className={cn('tabular', p.overlay.count && 'font-semibold', p.overlay.limit_reached && 'text-rose-600')} data-testid={`overlays-${p.username}`}>{p.overlay.count}{p.overlay.limit ? ` / ${p.overlay.limit}` : ''}</span> },
            { key: 'counters', header: 'Other events', sortValue: (p) => Object.values(p.counters).reduce((x, y) => x + y, 0), className: 'hidden sm:table-cell', cell: (p) => { const l = Object.entries(p.counters).filter(([k, n]) => n && k !== 'overlay'); return l.length ? <span className="block max-w-[13rem] text-xs text-muted" data-testid={`counters-${p.username}`}>{l.map(([k, n]) => `${COUNTER_LABEL[k]} ${n}`).join(' · ')}</span> : <span className="text-faint">—</span> } },
            { key: 'outside_ms', header: 'Outside', className: 'hidden md:table-cell', cell: (p) => <span className="text-xs tabular">{p.outside_ms ? span(p.outside_ms) : '—'}</span> },
            { key: 'warnings', header: 'Warnings', className: 'hidden md:table-cell', cell: (p) => <span className="tabular">{p.warnings || '—'}</span> },
            { key: 'latest', header: 'Latest event', sortable: false, className: 'hidden xl:table-cell', cell: (p) => (p.latest_violation ? <span className="text-xs text-muted">{clock(p.latest_violation.started_at)} · {p.latest_violation.label.split(' (')[0]}</span> : <span className="text-faint">—</span>) },
            { key: 'score', header: 'Marks', sortValue: (p) => p.result?.marks ?? null, className: 'hidden lg:table-cell', cell: (p) => (p.result ? <span className={cn('text-xs tabular', !p.valid && 'text-faint line-through')}>{p.result.marks}/{p.result.max_marks} · {pct(p.result.percentage)}</span> : <span className="text-faint">—</span>) },
          ]} />
      </Card>}
      <p className="mt-3 text-xs text-faint">Green: writing or finished without events. Yellow: warning or interruption. Red: limit reached, ended or disqualified. Grey: not joined or disconnected. A page switch shows that the exam page was hidden or left, not what was opened; it is not proof of cheating. “{OVERLAY_LABEL}” means that something took the focus or covered part of the page (also a call, a notification or a permission question). It is a suspicion, never proof, and face checks can be wrong.</p>
      <PersonDrawer aid={id} uid={openId} onClose={() => setOpenId(null)} onChanged={reload} sec={sec} camera={filmed ? d.settings.camera : null} running={running} mobile={d.mode === 'mobile'} />
      <ActionForm kind={act?.kind} aid={id} person={act?.person} onClose={() => setAct(null)} onDone={() => { setAct(null); reload() }} />
    </>
  )
}

function Remaining({ at, onExpire }) {
  const ms = useCountdown(at, { onExpire })
  const s = Math.ceil((ms ?? 0) / 1000)
  return <Badge tone={s < 300 ? 'amber' : 'brand'}><Clock3 className="size-3" /><span className="tabular">{Math.floor(s / 3600) ? `${Math.floor(s / 3600)}:` : ''}{String(Math.floor((s % 3600) / 60)).padStart(2, '0')}:{String(s % 60).padStart(2, '0')} left</span></Badge>
}

const ACTION = { warning: 'Warning', final_warning: 'Final warning', terminated: 'Attempt ended', approved: 'Result approved', flagged: 'Flagged for review', disqualified: 'Disqualified', restored: 'Result restored', readmitted: 'Let back in', joined_late: 'Joined after “Not now”' }
const REASONS = { warn: ['Please stay on the exam page.', 'Please put other devices away.'], terminate: ['Repeatedly left the exam page', 'Used another device', 'Received help from another person'], disqualify: ['Confirmed copying', 'Used unauthorised help', 'Broke the exam rules'] }
const FORMS = {
  warn: { title: 'Send a warning', label: 'Message shown on their phone', button: 'Send warning', icon: MessageSquareWarning },
  terminate: { title: 'End this attempt?', label: 'Reason', button: 'End attempt', danger: true, icon: OctagonX, text: 'Their saved answers are submitted and the exam locks at once. They see your reason. Other people are not affected. This cannot be undone.' },
  disqualify: { title: 'Disqualify this result?', label: 'Reason', button: 'Disqualify', danger: true, icon: Ban, text: 'The result is removed from rankings, averages and pass/fail. Their marks and answers are kept, and you can restore the result later.' },
  flag: { title: 'Flag for review', label: 'Note (optional)', button: 'Flag', icon: Flag, optional: true },
}

const CATEGORY = { suspected: 'suspected only', anomaly: 'technical, not a violation', ai: 'automatic face check, not proof', camera: 'camera', navigation: 'inside the website' }
const REVIEW = { reviewed: ['green', 'Reviewed'], dismissed: ['gray', 'False alarm'] }
const facts = (d) => [d?.faces != null && `${d.faces} faces`, d?.low_light && 'low light', d?.reason && { ended: 'camera was stopped', muted: 'camera used by another app or call', denied: 'permission removed', in_use: 'camera busy', page_hidden: 'page was hidden' }[d.reason], d?.path && `tried to open ${d.path}`, d?.size_pct != null && `page reduced to ${d.size_pct}%`].filter(Boolean)

function PersonDrawer({ aid, uid, onClose, onChanged, sec, camera, running: open, mobile }) {
  const { data: p, error, reload } = useApi(`/api/assessments/${aid}/monitor/${uid}`, { enabled: !!uid, interval: 10000 })
  const [form, setForm] = useState(null)
  useLiveReload((m) => m.type === 'monitor' && m.assessment_id === Number(aid) && m.user_id === uid, () => uid && reload(true), 400)
  const done = useCallback(() => { reload(true); onChanged() }, [reload, onChanged])
  const decide = async (action) => { try { await api(`/api/assessments/${aid}/people/${uid}/decision`, { method: 'POST', body: { action } }); toast.success(action === 'restore' ? 'Result restored' : 'Result approved'); done() } catch (e) { toast.error(e.message) } }
  const post = async (path, body, text) => { try { await api(`/api/assessments/${aid}/${path}`, { method: 'POST', body }); if (text) toast.success(text); done() } catch (e) { toast.error(e.message) } }
  const show = p && p.user_id === uid ? p : null
  const back = open && show?.attempt_id && ((show.status === 'left' && !mobile) || show.end_reason === 'overlay_limit')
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
          {show.released && <Callout tone="gray" icon={LogIn} title={show.released.joined_at ? 'Joined after “Not now”' : 'Chose “Not now”'}><span data-testid="released">Declined at {clock(show.released.at)}. Reason: {show.released.reason || 'none given'}.{show.released.joined_at ? ` Joined at ${clock(show.released.joined_at)}.` : ' Can still join while the assessment is running.'}</span></Callout>}
          {show.end_reason === 'overlay_limit' && <Callout tone="amber" icon={ShieldAlert} title="Ended by the overlay limit">A browser cannot say what covered the page. Look at the times below. If it was a false alarm, let the person continue: time, answers and counters stay as they are, and the event that ended the attempt no longer counts.</Callout>}
          {(camera || back) && <div className="flex flex-wrap gap-2">
            {back && <Button size="sm" icon={LogIn} onClick={() => post(`people/${uid}/readmit`, undefined, 'They can continue')} data-testid="readmit">Let them continue</Button>}
            {camera && !show.result && <Button size="sm" variant="secondary" icon={show.camera?.exempt ? Camera : CameraOff} onClick={() => post(`people/${uid}/camera-exempt`, { exempt: !show.camera?.exempt }, show.camera?.exempt ? 'Camera needed again' : 'Allowed without a camera')} data-testid="exempt">{show.camera?.exempt ? 'Require the camera again' : 'Allow without a camera'}</Button>}
          </div>}
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-[13px] sm:grid-cols-3">
            {[['Answered', `${show.answered} of ${show.total}`], ['Switches', `${show.switches}${sec.limit && sec.mode !== 'off' ? ` of ${sec.limit}` : ''}`], ['Time outside', span(show.outside_ms)], ['Warnings', show.warnings], ['Suspected overlays', `${show.overlay.count}${show.overlay.limit ? ` of ${show.overlay.limit}` : ''}${show.overlay.dismissed ? ` (${show.overlay.dismissed} false alarm${show.overlay.dismissed === 1 ? '' : 's'})` : ''}`], ...Object.entries(show.counters).filter(([k, n]) => n && k !== 'overlay').map(([k, n]) => [COUNTER_LABEL[k], n]), ...(camera?.max_warnings ? [['Camera events', `${show.camera_warnings} of ${camera.max_warnings}`]] : []), ['Started', show.started_at ? clock(show.started_at) : '—'], ['Time taken', show.time_taken_s != null ? span(show.time_taken_s * 1000) : '—'],
              ...(show.result ? [['Marks', `${show.result.marks} of ${show.result.max_marks}`], ['Percentage', pct(show.result.percentage, 1)], [show.valid ? 'Rank' : 'Official result', show.valid ? show.rank : 'None']] : [])].map(([k, v]) => <div key={k}><dt className="text-xs text-muted">{k}</dt><dd className="font-medium tabular">{v}</dd></div>)}
          </dl>
          <div>
            <div className="mb-2 flex items-center justify-between"><h3 className="text-sm font-semibold">History</h3><Button size="sm" variant="ghost" icon={FileDown} onClick={() => download(`/api/assessments/${aid}/people/${uid}/report.pdf`, `report_${show.code}.pdf`).catch((e) => toast.error(e.message))}>PDF</Button></div>
            {timeline.length === 0 ? <p className="text-[13px] text-muted">Nothing recorded.</p> : (
              <ol className="space-y-3 border-l border-line pl-4">
                {timeline.map(({ e, a }) => (e ? (
                  <li key={`e${e.id}`} className="relative text-[13px]"><span className={cn('absolute -left-[21px] top-1.5 size-2.5 rounded-full ring-2 ring-surface', e.counted ? 'bg-amber-500' : 'bg-navy-300')} />
                    <p className="font-medium">{e.counted ? `Switch ${e.number}: ` : e.category === 'suspected' && e.tallied && e.number ? `${OVERLAY_LABEL} ${e.number}: ` : ''}{e.label}</p>
                    <p className="text-xs text-muted">{clock(e.started_at)}{e.returned_at ? ` to ${clock(e.returned_at)} · ${span(e.duration_ms)}` : ' · not back yet'}{[e.category === 'suspected' && !e.tallied ? 'too short to count' : CATEGORY[e.category], ...facts(e.details), e.late && 'reported after reconnecting'].filter(Boolean).map((x) => ` · ${x}`).join('')}</p>
                    {e.category !== 'anomaly' && <div className="mt-1 flex flex-wrap items-center gap-2 text-xs">{e.review ? <><Badge tone={REVIEW[e.review][0]}>{REVIEW[e.review][1]}</Badge><button type="button" className="text-muted underline" onClick={() => post(`events/${e.id}/review`, { review: 'open' })}>Undo</button></> : <><button type="button" className="text-brand-600 hover:underline dark:text-brand-300" onClick={() => post(`events/${e.id}/review`, { review: 'reviewed' })}>Mark reviewed</button><button type="button" className="text-muted hover:underline" onClick={() => post(`events/${e.id}/review`, { review: 'dismissed' })}>False alarm</button></>}</div>}</li>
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
    <Dialog open={!!kind && !!person} onClose={() => !busy && onClose()} size="sm" top title={f.title} description={person?.full_name} icon={f.icon || ShieldAlert}
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button><Button variant={f.danger ? 'danger' : 'primary'} loading={busy} disabled={!f.optional && text.trim().length < 3} onClick={run}>{f.button}</Button></>}>
      <div className="space-y-3">
        {f.text && <Callout tone="amber" icon={AlertTriangle}>{f.text}</Callout>}
        {REASONS[kind] && <Select aria-label="Suggested text" value="" onChange={(e) => e.target.value && setText(e.target.value)}><option value="">Choose a suggestion…</option>{REASONS[kind].map((r) => <option key={r}>{r}</option>)}</Select>}
        <Field label={f.label}>{(i) => <Textarea id={i} rows={3} maxLength={kind === 'warn' ? 300 : 500} value={text} onChange={(e) => setText(e.target.value)} />}</Field>
      </div>
    </Dialog>
  )
}
