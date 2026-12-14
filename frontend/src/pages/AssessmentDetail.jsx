import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate, useParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  ArrowLeft, CalendarClock, MonitorCheck, CheckCircle2, Copy, History, KeyRound, Play, RefreshCw, ChevronLeft, ChevronRight, Download, Eye, EyeOff, GraduationCap, Lock, Maximize2,
  Minimize2, Printer, Radio, ScanLine, Target, Timer, Trash2, Trophy, Users, X, XCircle,
} from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime, pct, relativeTime, toLocalInput } from '../lib/utils'
import { Avatar, Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, ErrorState, Field, Input, PageHeader, Progress, Skeleton, StatCard, Tabs } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { Dialog, useConfirm } from '../components/ui/dialog'
import { AssessmentState } from '../components/status'
import { QrImage } from '../components/Qr'
import { axisProps, Legend, useChartTheme } from '../components/charts'
import { fmtDuration, timedApi, useCountdown, useServerPoll } from '../lib/serverClock'
import { AdjustTime, CountdownRing } from '../components/timer'
import { SingleQrStage } from '../components/SingleQrStage'
import { AnswerLayoutSwitch, QrArena, useAnswerLayout } from '../components/QrArena'
import { BrandLogo, PrintBrand } from '../components/Brand'
import { ReportButtons } from './Monitor'
import { AudienceDialog, GrantRescanDialog, RescanManager, RunAgainDialog, SessionBadge, SessionsDialog } from '../components/sessions'

export default function AssessmentDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const confirm = useConfirm()
  const a = useApi(`/api/assessments/${id}`)
  const results = useApi(`/api/assessments/${id}/results`, { interval: 5000 })
  const [tab, setTab] = useState('results')
  const [present, setPresent] = useState(null)
  const [schedOpen, setSchedOpen] = useState(false)
  const [dialog, setDialog] = useState(null)     // runAgain | sessions | audience | grant

  if (a.error) return <ErrorState error={a.error} onRetry={a.reload} />
  if (!a.data) return <Skeleton className="h-96" />
  const d = a.data

  const can = (x) => (d.actions || []).includes(x)
  const prog = d.live_progress || {}
  const duplicate = async () => {
    try { const r = await api(`/api/assessments/${id}/duplicate`, { method: 'POST', body: {} }); toast.success('Copy created', { description: 'Edit the questions, then publish it.' }); navigate(`/assessments/${r.id}/edit`) } catch (e) { toast.error(e.message) }
  }
  const act = async (path, msg, params) => {
    try { a.setData(await api(`/api/assessments/${id}/${path}`, { method: 'POST', params })); toast.success(msg); results.reload(true) } catch (e) { toast.error(e.message); throw e }
  }

  return (
    <>
      <PageHeader eyebrow={d.topic || 'Assessment'} title={d.title}
        description={<span className="flex flex-wrap items-center gap-2"><AssessmentState state={d.state} /><SessionBadge a={d} />{d.mode === 'mobile' ? `Mobile exam, ${d.exam_settings.duration_min} min · ` : ''}{d.questions.length} questions · {d.audience_summary || 'All interns'}{d.delivery !== 'self_paced' && prog.started > 0 && ` · ${prog.ended}/${prog.total} questions done`} · {d.starts_at ? `Starts ${fmtDateTime(d.starts_at)}` : 'Starts on publish'}{d.ends_at && ` · Ends ${fmtDateTime(d.ends_at)}`}</span>}
        actions={<>
          <Button variant="ghost" icon={ArrowLeft} onClick={() => navigate('/assessments')}>Back</Button>
          {can('run_live') && <Button icon={Play} onClick={() => navigate(`/assessments/${id}/live`)} title="Start each question with its own countdown">Run live</Button>}
          {can('resume_live') && <Button icon={Radio} onClick={() => navigate(`/assessments/${id}/live`)} title="Continue with the next question">Resume live · {prog.ended}/{prog.total}</Button>}
          {can('open_live') && <Button icon={Radio} onClick={() => navigate(`/assessments/${id}/live`)}>Open live view</Button>}
          {can('run_again') && <Button icon={RefreshCw} onClick={() => setDialog('runAgain')} title="Same questions, new QR codes, new results">Run again</Button>}
          {can('monitor') && <Button variant={d.mode === 'mobile' && d.state !== 'ended' ? 'primary' : 'secondary'} icon={MonitorCheck} onClick={() => navigate(`/assessments/${id}/monitor`)}>{d.state === 'ended' ? 'Review' : 'Monitor live'}</Button>}
          {d.mode !== 'mobile' && <Button variant="secondary" icon={Maximize2} onClick={() => (d.exam_settings?.qr_format === 'single' && d.exam_settings.presentation === 'scan_first' ? navigate(`/assessments/${id}/live`) : setPresent(0))}>Present QR</Button>}
          <Button variant="secondary" icon={d.results_released ? EyeOff : Eye} onClick={() => confirm({
            title: d.results_released ? 'Hide results from interns?' : 'Release results to interns?',
            description: d.results_released ? 'Interns will no longer see scores or correct answers.' : d.exam_settings && d.exam_settings.show_answers === false ? 'Participants will see their score. Correct answers stay hidden (exam settings).' : `Participants will see their score, the correct answers and explanations.${d.mode === 'mobile' ? '' : ' Rescans are no longer possible once results are released.'}`,
            confirmLabel: d.results_released ? 'Hide results' : 'Release results', action: () => act('release', d.results_released ? 'Results hidden' : 'Results released', { released: !d.results_released }),
          })}>{d.results_released ? 'Hide results' : 'Release results'}</Button>
          {can('close') && <Button variant="secondary" icon={Lock} onClick={() => confirm({ title: 'Close assessment now?', description: 'Interns will no longer be able to submit answers. You can run it again later as a new session.', danger: true, confirmLabel: 'Close assessment', action: () => act('close', 'Assessment closed') })}>Close assessment</Button>}
        </>} />

      {['timed', 'live'].includes(d.delivery) && d.state !== 'draft' && <TimedPanel id={id} onPhase={() => { a.reload(true); results.reload(true) }} openLive={() => navigate(`/assessments/${id}/live`)} />}

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Tabs value={tab} onChange={setTab} items={[{ value: 'results', label: 'Live results' }, { value: 'sheet', label: d.mode === 'mobile' ? 'Questions' : 'Question sheet' }, ...(d.mode === 'mobile' ? [] : [{ value: 'rescans', label: 'Rescans' }])]} />
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" size="sm" icon={History} onClick={() => setDialog('sessions')}>Sessions{d.session_count > 1 ? ` (${d.session_count})` : ''}</Button>
          {d.state !== 'ended' && <Button variant="ghost" size="sm" icon={Users} onClick={() => setDialog('audience')}>Participants</Button>}
          {d.mode !== 'mobile' && <Button variant="ghost" size="sm" icon={KeyRound} onClick={() => setDialog('grant')} disabled={d.results_released}>Grant rescan</Button>}
          <Button variant="ghost" size="sm" icon={Copy} onClick={duplicate}>Duplicate</Button>
          <Button variant="ghost" size="sm" icon={CalendarClock} onClick={() => setSchedOpen(true)}>Schedule</Button>
          <Button variant="ghost" size="sm" icon={Download} title="Every answer, question by question" onClick={() => download(`/api/assessments/${id}/results.csv`, `results_${id}.csv`).then(() => toast.success('Results exported')).catch((e) => toast.error(e.message))}>Export CSV</Button>
          <Button variant="danger-ghost" size="sm" icon={Trash2} onClick={() => confirm({
            title: 'Delete this assessment?', danger: true, confirmLabel: 'Delete permanently',
            description: `This permanently deletes “${d.title}”, its questions and ${d.submission_count} submissions. This cannot be undone.`,
            action: async () => { try { await api(`/api/assessments/${id}`, { method: 'DELETE' }); toast.success('Assessment deleted'); navigate('/assessments') } catch (e) { toast.error(e.message); throw e } },
          })}>Delete</Button>
        </div>
      </div>

      {tab === 'results' && d.state !== 'draft' && <div className="mb-4"><ReportButtons id={id} /></div>}
      {tab === 'results' ? <Results r={results.data} questions={d.questions} /> : tab === 'rescans' ? <Card><CardBody><RescanManager assessmentId={d.id} compact /></CardBody></Card> : d.mode === 'mobile' ? <QuestionList a={d} /> : <QuestionSheet a={d} />}
      <RunAgainDialog open={dialog === 'runAgain'} a={d} onClose={() => setDialog(null)} />
      <SessionsDialog open={dialog === 'sessions'} a={d} onClose={() => setDialog(null)} />
      <AudienceDialog open={dialog === 'audience'} a={d} onClose={() => setDialog(null)} onSaved={(x) => { a.setData(x); setDialog(null); results.reload(true) }} />
      <GrantRescanDialog open={dialog === 'grant'} a={d} onClose={() => setDialog(null)} />

      <AnimatePresence>{present !== null && <PresentMode a={d} index={present} setIndex={setPresent} live={results.data} />}</AnimatePresence>
      <ScheduleDialog open={schedOpen} a={d} onClose={() => setSchedOpen(false)} onSaved={(x) => { a.setData(x); setSchedOpen(false) }} />
    </>
  )
}

function QuestionList({ a }) {
  return (
    <div className="space-y-3">{a.questions.map((q, i) => (
      <Card key={q.id}><CardBody>
        <p className="whitespace-pre-wrap font-medium"><span className="mr-2 text-muted">{i + 1}.</span>{q.text}</p>
        <ul className="mt-2 space-y-1 text-[13.5px]">{q.options.map((o) => <li key={o.id} className={cn('flex gap-2', o.is_correct && 'font-semibold text-emerald-700 dark:text-emerald-400')}>{o.letter}. {o.text}{o.is_correct && <CheckCircle2 className="mt-0.5 size-4" aria-label="correct" />}</li>)}</ul>
        {q.explanation && <p className="mt-2 text-[12.5px] text-muted">{q.explanation}</p>}
      </CardBody></Card>))}</div>
  )
}

function Results({ r, questions }) {
  const t = useChartTheme()
  if (!r) return <Skeleton className="h-80" />
  return (
    <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <StatCard label="Participants" value={`${r.participants}/${r.total_interns}`} icon={Users} hint="took part" />
        <StatCard label="Answers" value={r.submissions} icon={ScanLine} tone="sky" hint="recorded" />
        <StatCard label="Correct" value={r.correct} icon={CheckCircle2} tone="green" hint={`${r.incorrect} incorrect`} />
        <StatCard label="Accuracy" value={pct(r.accuracy_pct)} icon={Target} tone="amber" />
        <StatCard label="Average score" value={pct(r.average_score_pct)} icon={Trophy} tone="violet" />
      </div>
      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Question-wise performance" description="Correct vs incorrect responses · refreshes every 5 s" action={<Legend items={[{ label: 'Correct', color: t.colors.correct }, { label: 'Incorrect', color: t.colors.incorrect }]} />} />
          <CardBody className="h-[260px]">
            {r.submissions === 0 ? <EmptyState icon={ScanLine} title="Waiting for the first scan" description="Results appear here in near real time as interns scan answers." /> : (
              <ResponsiveContainer>
                <BarChart data={r.questions.map((q) => ({ name: `Q${q.position + 1}`, correct: q.correct, incorrect: q.responses - q.correct, text: q.text }))}>
                  <CartesianGrid vertical={false} stroke={t.grid} />
                  <XAxis dataKey="name" {...axisProps(t)} />
                  <YAxis allowDecimals={false} width={28} {...axisProps(t)} />
                  <Tooltip {...t.tooltip} labelFormatter={(l, p) => p?.[0]?.payload.text || l} />
                  <Bar dataKey="correct" name="Correct" stackId="a" fill={t.colors.correct} />
                  <Bar dataKey="incorrect" name="Incorrect" stackId="a" fill={t.colors.incorrect} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Live feed" description="Most recent submissions" />
          <CardBody className="pt-3">
            {r.recent.length === 0 ? <p className="text-[13px] text-muted">No submissions yet.</p> : (
              <ul className="space-y-2.5">
                {r.recent.map((s, i) => (
                  <motion.li key={s.submitted_at + i} initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }} className="flex items-center gap-2.5 text-[13px]">
                    {s.is_correct ? <CheckCircle2 className="size-4 text-emerald-500" /> : <XCircle className="size-4 text-rose-500" />}
                    <span className="flex-1 truncate"><b className="font-medium">{s.full_name}</b> · Q{questions.findIndex((q) => q.id === s.question) + 1} → {s.letter}</span>
                    <span className="text-xs text-faint">{relativeTime(s.submitted_at)}</span>
                  </motion.li>
                ))}
              </ul>
            )}
          </CardBody>
        </Card>
      </div>
      <Card className="mt-4">
        <CardHeader title="Results by participant" description="Selected answers per question · ✓ correct · ✗ incorrect" />
        <div className="mt-3">
          <DataTable rows={r.interns} rowKey={(s) => s.intern_id} searchKeys={['full_name', 'username']} initialSort={{ key: 'score_pct', dir: 'desc' }}
            empty={<EmptyState icon={GraduationCap} title="No interns have answered yet" />}
            columns={[
              { key: 'full_name', header: 'Participant', cell: (s) => <div className="flex items-center gap-2.5"><Avatar name={s.full_name} size={28} /><div><p className="font-medium">{s.full_name}{s.decision === 'disqualified' && <Badge tone="red" className="ml-2">Disqualified</Badge>}</p><p className="text-xs text-muted">{s.username}</p></div></div> },
              ...questions.map((q, i) => ({ key: `q${q.id}`, header: `Q${i + 1}`, sortable: false, cell: (s) => {
                const x = s.answers[q.id]
                return x ? <span className={cn('inline-grid size-7 place-items-center rounded-md text-xs font-semibold', x.is_correct ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300' : 'bg-rose-100 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300')} title={x.text}>{x.letter}</span> : <span className="text-faint">·</span>
              } })),
              { key: 'correct', header: 'Score', cell: (s) => <span className="tabular font-medium">{s.correct}/{questions.length}</span> },
              { key: 'score_pct', header: '%', cell: (s) => <div className="flex w-24 items-center gap-2"><Progress value={s.score_pct} tone={s.score_pct >= 70 ? 'green' : s.score_pct >= 40 ? 'amber' : 'red'} /><span className="text-xs tabular">{pct(s.score_pct)}</span></div> },
              { key: 'accuracy_pct', header: 'Accuracy', className: 'hidden md:table-cell', cell: (s) => <span className="text-xs tabular">{pct(s.accuracy_pct)}</span> },
            ]} />
        </div>
      </Card>
    </>
  )
}

function QuestionSheet({ a }) {
  const single = a.mode !== 'mobile' && a.exam_settings?.qr_format === 'single'
  const live = useServerPoll(single && a.status !== 'draft' ? `/api/assessments/${a.id}/live` : null, { interval: 10000 })
  const code = (q) => live.data?.questions.find((x) => x.id === q.id)?.code
  return (
    <div className="space-y-4">
      {single ? <Callout tone="brand" icon={ScanLine} className="no-print" data-testid="single-sheet">Each question has one QR code. It is created when the question starts and stops working when it ends, so it cannot be printed in advance. {a.status === 'draft' ? 'The codes appear here once the questions have started.' : 'Ended questions show a separate code here, only for rescans you have approved.'} For the class, use the live session or “Present QR”.</Callout>
        : <Callout tone="brand" icon={ScanLine} className="no-print">Display or print this sheet. Interns sign in and scan the QR next to their chosen option. QR codes contain only a random token — never the correct answer.</Callout>}
      {!single && <div className="no-print flex justify-end"><Button variant="secondary" icon={Printer} onClick={() => window.print()}>Print sheet</Button></div>}
      <PrintBrand title={a.title} />
      {a.questions.map((q, i) => (
        <Card key={q.id} className="print-area break-inside-avoid">
          <CardBody>
            <p className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-faint">Question {i + 1} of {a.questions.length}
              {a.delivery === 'live' && <span className="no-print inline-flex items-center gap-1 normal-case tracking-normal text-muted"><Timer className="size-3.5" />{fmtDuration(q.time_limit_s)} timer{q.phase !== 'pending' && ` · ${q.phase === 'running' ? 'running' : q.phase === 'scanning' ? 'scanning' : 'closed'}`}</span>}</p>
            <h3 className="mt-1 text-[17px] font-semibold">{q.text}</h3>
            {single && code(q) && <QrImage src={code(q).image} size={132} alt={`Code of question ${i + 1}`} className="mt-3" />}
            <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {q.options.map((o) => (
                <div key={o.id} className="flex items-center gap-3 rounded-xl border border-line p-3">
                  {o.qr_image && <QrImage src={o.qr_image} size={92} alt={`Option ${o.letter}`} />}
                  <div className="min-w-0"><span className="grid size-7 place-items-center rounded-lg bg-navy-900 text-sm font-semibold text-white dark:bg-brand-600">{o.letter}</span><p className="mt-1.5 text-[13.5px] font-medium">{o.text}</p></div>
                </div>
              ))}
            </div>
            <p className="no-print mt-3 text-xs text-muted">Answer key (trainer only): <b>{q.options.find((o) => o.is_correct)?.letter}</b>{q.explanation && ` — ${q.explanation}`}</p>
          </CardBody>
        </Card>
      ))}
    </div>
  )
}

function PresentMode({ a, index, setIndex, live }) {
  const [layoutMode, setLayoutMode] = useAnswerLayout()
  const timed = ['timed', 'live'].includes(a.delivery)
  const single = a.exam_settings?.qr_format === 'single'
  const clock = useServerPoll(timed || single ? `/api/assessments/${a.id}/live` : null, { interval: 2000, enabled: timed || single })
  const running = clock.data?.questions.find((x) => x.phase === 'running')
  // Automatic timed assessments: the presentation follows the question that is open right now.
  useEffect(() => {
    if (a.delivery === 'timed' && running) {
      const i = a.questions.findIndex((x) => x.id === running.id)
      if (i >= 0 && i !== index) setIndex(i)
    }
  }, [a.delivery, running, a.questions, index, setIndex])
  const q = a.questions[index]
  const t = clock.data?.questions.find((x) => x.id === q.id)
  const stats = live?.questions?.[index]
  const remaining = useCountdown(t?.phase === 'running' ? t.closes_at : null, { onExpire: () => setTimeout(() => clock.reload(), 300) })
  const phase = !timed ? 'open' : t?.phase === 'running' && remaining !== 0 ? 'running' : t?.phase === 'running' ? 'ended' : t?.phase || 'pending'
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'ArrowRight' && index < a.questions.length - 1) setIndex(index + 1)
      if (e.key === 'ArrowLeft' && index > 0) setIndex(index - 1)
      if (e.key === 'Escape') setIndex(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [index, a.questions.length, setIndex])
  const Screen = single ? SingleQrStage : QrArena
  const responses = stats?.responses ?? t?.responses ?? 0
  return createPortal(<PresentFrame>{({ isFull, toggleFull }) => (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="fixed inset-0 z-50 flex flex-col bg-canvas">
      <div className="flex items-center justify-between border-b border-line px-5 py-2">
        <div className="flex min-w-0 items-center gap-3"><BrandLogo className="h-6 shrink-0" fallbackText={false} /><AssessmentState state={a.state} /><p className="truncate font-semibold">{a.title}</p></div>
        <div className="flex items-center gap-2">
          {!single && <AnswerLayoutSwitch value={layoutMode} onChange={setLayoutMode} className="hidden sm:inline-flex" />}
          <Button variant="ghost" size="sm" icon={isFull ? Minimize2 : Maximize2} onClick={toggleFull}>{isFull ? 'Exit full screen' : 'Projector mode'}</Button>
          <Button variant="ghost" size="icon" onClick={() => setIndex(null)} aria-label="Exit"><X className="size-5" /></Button>
        </div>
      </div>
      <div className="min-h-0 flex-1 p-3">
        <Screen key={q.id}
          {...(single ? { code: t?.code } : { layoutMode })}
          options={q.options}
          renderTimer={timed ? (size) => <CountdownRing totalMs={(t?.duration_s ?? q.time_limit_s) * 1000} remainingMs={remaining} phase={phase === 'open' ? 'pending' : phase} size={size} /> : null}
          eyebrow={`Question ${index + 1} / ${a.questions.length}`}
          question={q.text}
          instructions={phase === 'pending' ? (single ? 'The QR code appears when this question starts' : 'QR codes open when this question starts') : phase === 'ended' ? 'Time’s up — answers for this question are closed' : single ? 'Scan the code, then choose your letter on your phone' : 'Sign in to QR IntelliScan and scan the QR beside your answer · first scan is final'}
          footer={<p className="text-[13px] tabular text-muted">{responses} response{responses === 1 ? '' : 's'}</p>}
          locked={phase === 'pending' ? 'Opens on start' : phase === 'ended' ? 'Closed' : single && a.state !== 'active' ? 'Not open' : null}
          responses={responses}
        />
      </div>
      <div className="flex items-center justify-between border-t border-line px-5 py-2">
        <Button variant="secondary" icon={ChevronLeft} disabled={index === 0} onClick={() => setIndex(index - 1)}>Previous</Button>
        <div className="flex gap-1.5">{a.questions.map((_, i) => <button key={i} onClick={() => setIndex(i)} className={cn('h-1.5 rounded-full transition-all', i === index ? 'w-6 bg-brand-600' : 'w-1.5 bg-line')} aria-label={`Question ${i + 1}`} />)}</div>
        <Button variant="secondary" disabled={index === a.questions.length - 1} onClick={() => setIndex(index + 1)}>Next <ChevronRight className="size-4" /></Button>
      </div>
    </motion.div>)}</PresentFrame>,
    document.body,
  )
}

/** Browser full screen for projectors (hides the browser chrome); Esc or the button leaves it. */
function PresentFrame({ children }) {
  const [isFull, setFull] = useState(() => !!document.fullscreenElement)
  useEffect(() => {
    const on = () => setFull(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange', on)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'                // the page behind the presentation must not scroll
    return () => {
      document.removeEventListener('fullscreenchange', on)
      document.body.style.overflow = overflow
      if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {})
    }
  }, [])
  const toggleFull = () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.())?.catch?.(() => {})
  return children({ isFull, toggleFull })
}

function ScheduleDialog({ open, a, onClose, onSaved }) {
  const [s, setS] = useState({ starts_at: '', ends_at: '' })
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) setS({ starts_at: a.starts_at ? toLocalInput(a.starts_at) : '', ends_at: a.ends_at ? toLocalInput(a.ends_at) : '' }) }, [open, a])
  const save = async () => {
    setBusy(true)
    try { onSaved(await api(`/api/assessments/${a.id}/schedule`, { method: 'PATCH', body: { starts_at: s.starts_at || null, ends_at: s.ends_at || null } })); toast.success('Schedule updated') } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} title="Assessment schedule" description="Times are in IST. Interns can only submit between start and end." size="sm"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={save} loading={busy}>Save</Button></>}>
      <div className="space-y-4">
        <Field label="Starts">{(i) => <Input id={i} type="datetime-local" value={s.starts_at} onChange={(e) => setS({ ...s, starts_at: e.target.value })} />}</Field>
        <Field label="Ends" hint="Extending the end time re-opens a closed assessment.">{(i) => <Input id={i} type="datetime-local" value={s.ends_at} onChange={(e) => setS({ ...s, ends_at: e.target.value })} />}</Field>
      </div>
    </Dialog>
  )
}

/** Running-timer panel on the results page: the timer works without the Present view being open. */
function TimedPanel({ id, onPhase, openLive }) {
  const confirm = useConfirm()
  const [busy, setBusy] = useState(false)
  const live = useServerPoll(`/api/assessments/${id}/live`, { interval: 2000 })
  const d = live.data
  const cur = d?.questions.find((q) => q.phase === 'running')
  const scanning = d?.questions.find((q) => q.phase === 'scanning')
  const signature = d ? `${d.state}:${cur?.id ?? '-'}` : ''
  useEffect(() => { if (signature) onPhase?.() }, [signature]) // eslint-disable-line react-hooks/exhaustive-deps
  const remaining = useCountdown(cur?.closes_at, { onExpire: () => setTimeout(() => live.reload(), 300) })
  const opensIn = useCountdown(!cur && d?.next_opens_at ? d.next_opens_at : null, { onExpire: () => setTimeout(() => live.reload(), 300) })
  if (!d) return null
  const call = async (path, body, msg) => {
    setBusy(true)
    try { live.setData(await timedApi(`/api/assessments/${id}/${path}`, { method: 'POST', body })); if (msg) toast.success(msg) } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  const done = d.questions.filter((q) => q.phase === 'ended').length
  return (
    <Card className="mb-4 overflow-hidden">
      <CardBody className="flex flex-col items-center gap-5 md:flex-row">
        {cur ? <CountdownRing totalMs={cur.duration_s * 1000} remainingMs={remaining} phase={remaining === 0 ? 'ended' : 'running'} size={148} />
          : <div className="grid size-[148px] shrink-0 place-items-center rounded-full border-[9px] border-line text-center text-[13px] text-muted">{d.state === 'ended' ? 'Completed' : d.next_opens_at ? <span>Starts in<br /><b className="text-2xl tabular text-fg">{fmtDuration(Math.ceil((opensIn ?? 0) / 1000))}</b></span> : 'Waiting'}</div>}
        <div className="min-w-0 flex-1 text-center md:text-left">
          <p className="flex items-center justify-center gap-2 text-xs font-medium uppercase tracking-wider text-brand-600 md:justify-start dark:text-brand-400">
            <Timer className="size-3.5" />{d.auto ? 'Automatic timed questions' : 'Trainer-paced live questions'} · {done}/{d.questions.length} done
          </p>
          {cur ? <>
            <p className="mt-1 text-[17px] font-semibold">Question {cur.number}: {cur.text}</p>
            <div className="mx-auto mt-2 flex max-w-md items-center gap-3 text-[13px] text-muted md:mx-0"><span className="tabular">{cur.responses} / {d.enrolled} answered</span><Progress className="flex-1" value={cur.participation_pct} /></div>
            <div className="mt-3 flex flex-wrap items-center justify-center gap-2 md:justify-start">
              <Button size="sm" variant="danger-ghost" disabled={busy} onClick={() => confirm({ title: `Close question ${cur.number} now?`, description: d.auto ? 'Answers close now and the next question opens immediately.' : 'Answers for this question close now.', confirmLabel: 'Close now', danger: true, action: () => call('live/stop', null, 'Question closed') })}>Close question now</Button>
              <AdjustTime onAdjust={(body, msg) => call('live/adjust', body, msg)} disabled={busy} remainingMs={remaining} />
            </div>
          </> : (
            <p className="mt-1 text-[14px] text-muted">
              {d.state === 'ended' ? `All questions finished${d.auto ? ' and the assessment closed automatically' : ''}. Release results when you are ready.`
                : d.state === 'scheduled' ? `Question 1 opens automatically ${fmtDateTime(d.starts_at)}.`
                : d.auto ? 'The next question opens automatically.' : scanning ? `Question ${scanning.number}: ${scanning.ready} of ${d.enrolled} have scanned. Reveal it in the live session.` : 'Open the live session to start the next question.'}
            </p>
          )}
        </div>
        <Button variant="secondary" icon={Maximize2} onClick={openLive}>{d.auto ? 'Present / monitor' : 'Open live session'}</Button>
      </CardBody>
    </Card>
  )
}
