import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { AlertTriangle, ArrowLeft, ArrowRight, Bookmark, CheckCircle2, Clock3, Eye, Grid3X3, ListChecks, Lock, Maximize, OctagonAlert, Send, ShieldCheck, Timer, X } from 'lucide-react'
import { toast } from 'sonner'
import { useAuth } from '../lib/auth'
import { useExamCamera } from '../lib/camera'
import { useBusyScreen, useLive } from '../lib/live'
import { useApi } from '../lib/hooks'
import { enterFullscreen, fullscreenSupported, leaveFullscreen, useProctor } from '../lib/proctor'
import { timedApi, useCountdown } from '../lib/serverClock'
import { useWakeLock } from '../lib/wakeLock'
import { cn, fmtDateTime, plural } from '../lib/utils'
import { LeaveDialog, NetBadge, OtherTab, OverlayBadge, useAttemptPush, useBackGuard, WakeBadge, WarningOverlay } from '../components/proctor'
import { CameraCheck, CameraLost, CameraPreview } from '../components/ExamCamera'
import { BrandLogo } from '../components/Brand'
import { Avatar, Badge, Button, Callout, Card, CardBody, ErrorState, Progress, Skeleton } from '../components/ui/primitives'
import { useConfirm } from '../components/ui/dialog'

const L = (i) => String.fromCharCode(65 + i)
const unsentKey = (id) => `qris-answers-${id}`
const load = (k) => { try { return JSON.parse(localStorage.getItem(k)) || {} } catch { return {} } }
const save = (k, v) => { try { Object.keys(v).length ? localStorage.setItem(k, JSON.stringify(v)) : localStorage.removeItem(k) } catch { /* private mode */ } }

/** The whole mobile exam. The server owns the clock, the order of the questions, the answers and the result;
 *  closing or refreshing this page never loses or resets anything. */
export default function ExamPage() {
  const { id } = useParams()
  return <Exam key={id} id={id} />          // a new exam starts with a clean page, also when it opens over a finished one
}

function Exam({ id }) {
  const navigate = useNavigate()
  const p = useProctor(id, { strict: true })
  useAttemptPush(id, p.beat)
  const intro = useApi(`/api/exam/${id}`)
  const wake = useWakeLock(p.running)
  const { join } = p
  const started = intro.data?.attempt?.status === 'in_progress'
  // Continue an attempt that is already running (refresh, new login, another device) without asking again.
  const resumed = useRef(false)
  useEffect(() => { if (started && !resumed.current) { resumed.current = true; join() } }, [started, join])

  const { lock, refresh, subscribe } = useLive()
  // The trainer let this person continue after an overlay limit: join again, so that monitoring starts again as well.
  useEffect(() => subscribe((m) => { if (m.type === 'attempt' && m.assessment_id === Number(id) && m.what === 'readmitted') join().then(() => refresh()) }), [subscribe, id, join, refresh])
  const [agreed, setAgreed] = useState(false)
  const settings = p.exam?.settings || intro.data?.settings
  const filmed = !!settings?.camera && !(p.exam?.camera_exempt ?? intro.data?.camera_exempt)
  const checking = filmed && agreed && !p.exam?.attempt && intro.data?.state === 'active'
  // The camera opened for the check stays on when the exam begins, and stops with it.
  const cam = useExamCamera({ aid: Number(id), on: filmed && (checking || p.running), cfg: settings?.camera, report: p.running ? p.report : null, onStatus: p.setCamera })

  const start = async () => {
    const full = intro.data.settings.fullscreen && fullscreenSupported()
    if (full) await enterFullscreen()
    if (await join({ cameraConsent: agreed })) refresh()
    else if (full) leaveFullscreen()
  }
  const locked = lock?.id === Number(id)
  useBackGuard(locked || p.running, 'Use “Submit” to finish, or “Leave” if you have to stop.')
  const over = !!p.exam?.attempt && p.exam.attempt.status !== 'in_progress'
  useEffect(() => { if (over) refresh() }, [over, refresh])
  const [leaving, setLeaving] = useState(false)
  const back = () => navigate(`/assessments/${id}`)
  const status = (p.exam?.attempt || intro.data?.attempt)?.status
  useBusyScreen(intro.data?.state === 'active' && (!status || status === 'in_progress'))
  if (intro.error) return <Frame><ErrorState error={intro.error} onRetry={intro.reload} /><div className="text-center"><Button variant="ghost" icon={ArrowLeft} onClick={() => navigate('/assessments')}>Assessments</Button></div></Frame>
  if (!intro.data || (started && !p.exam && !p.error)) return <Frame><Skeleton className="h-80" /></Frame>
  const attempt = p.exam?.attempt || intro.data.attempt
  if (attempt && attempt.status !== 'in_progress') return <Frame><Finished exam={{ ...intro.data, attempt }} onBack={back} /></Frame>
  if (!p.exam?.questions) return <Frame><Intro d={intro.data} error={p.error} onStart={start} onBack={intro.data.state === 'active' ? () => setLeaving(true) : back} cam={filmed ? cam : null} agreed={agreed} onAgree={setAgreed} />
    <LeaveDialog open={leaving} onClose={() => setLeaving(false)} aid={id} mode="mobile" onLeft={async () => { await refresh(); navigate('/assessments', { replace: true }) }} /></Frame>
  return <Paper key={p.exam.attempt.id} id={id} p={p} wake={wake} cam={filmed ? cam : null} />
}

const Frame = ({ children }) => (
  <div className="min-h-dvh bg-canvas px-4 py-6"><div className="mx-auto max-w-lg"><BrandLogo className="mx-auto mb-5 h-8" />{children}</div></div>
)

function Intro({ d, error, onStart, onBack, cam, agreed, onAgree }) {
  const [busy, setBusy] = useState(false)
  const s = d.settings
  const go = async () => { setBusy(true); await onStart(); setBusy(false) }
  const rules = [
    [Timer, `You have ${s.duration_min} minutes. The clock runs on the server and does not stop when you leave.`],
    [ListChecks, `${plural(d.question_count, 'question')}, ${s.marks} mark${s.marks === 1 ? '' : 's'} each${s.negative_marks ? `, ${s.negative_marks} taken off for a wrong answer` : ', no negative marking'}. Pass mark ${s.pass_pct}%.`],
    [CheckCircle2, 'Answers are saved as you choose them. You have one attempt.'],
    ...(s.allow_revisit ? [] : [[Lock, 'You cannot go back: an answer is final when you press Next.']]),
    ...(s.fullscreen && fullscreenSupported() ? [[Maximize, 'The exam runs in full screen. Leaving full screen hides the questions and is recorded.']] : []),
  ]
  return (
    <Card>
      <CardBody className="space-y-5">
        <div><p className="text-xs font-medium uppercase tracking-wider text-brand-600 dark:text-brand-300">{d.topic || 'Assessment'}</p><h1 className="mt-1 text-xl font-semibold leading-snug">{d.title}</h1>{d.description && <p className="mt-1 text-[13.5px] text-muted">{d.description}</p>}{d.created_by && <p className="mt-1 text-xs text-faint">By {d.created_by}</p>}</div>
        <ul className="space-y-2.5">{rules.map(([Icon, text]) => <li key={text} className="flex gap-3 text-[13.5px]"><Icon className="mt-0.5 size-4 shrink-0 text-muted" />{text}</li>)}</ul>
        {s.monitored && (
          <Callout tone="amber" icon={Eye} title="This exam is monitored">
            Stay on this page. It is recorded when the page is hidden or left (for example another tab or app, or a locked screen), with the time and duration. What you open elsewhere cannot be seen. {s.limit ? `After ${plural(s.limit, 'page switch', 'page switches')} the exam is submitted and locked automatically.` : 'Your trainer can see these records.'}{s.overlay?.limit ? ` A suspected overlay over this page (for example Circle to Search) is counted separately: ${s.overlay.ends ? `at ${s.overlay.limit} the exam ends automatically` : `at ${s.overlay.limit} your trainer decides`}.` : ''} Turn on “Do not disturb” and answer calls later.
          </Callout>
        )}
        {s.blackout && <p className="text-[12.5px] text-muted">The questions turn black at once when this page is left, loses focus or becomes much smaller, and come back when you return.</p>}
        {cam && d.state === 'active' && <CameraCheck settings={s} cam={cam} agreed={agreed} onAgree={onAgree} />}
        {error && <Callout tone="red" icon={AlertTriangle} title="Not started">{error.message}</Callout>}
        {d.state === 'scheduled' && <Callout icon={Clock3}>Opens {fmtDateTime(d.starts_at)}.</Callout>}
        {d.state === 'ended' && <Callout tone="red" icon={Lock}>This assessment has ended.</Callout>}
        <div className="flex flex-col gap-2">
          <Button size="lg" loading={busy} disabled={d.state !== 'active' || (cam && cam.state !== 'live')} onClick={go} data-testid="start-exam">Start exam</Button>
          <Button variant="ghost" onClick={onBack}>Not now</Button>
        </div>
      </CardBody>
    </Card>
  )
}

function Finished({ exam, onBack }) {
  const a = exam.attempt
  const locked = a.status === 'terminated'
  useEffect(() => { leaveFullscreen() }, [])
  return (
    <Card>
      <CardBody className="py-10 text-center" data-testid="exam-finished" data-status={a.status} data-reason={a.end_reason}>
        <div className={cn('mx-auto grid size-16 place-items-center rounded-full', locked ? 'bg-rose-100 text-rose-600 dark:bg-rose-500/15' : 'bg-emerald-100 text-emerald-600 dark:bg-emerald-500/15')}>{locked ? <OctagonAlert className="size-8" /> : <CheckCircle2 className="size-8" />}</div>
        <h1 className="mt-4 text-xl font-semibold">{locked ? 'Your exam was ended' : a.end_reason === 'submitted' ? 'Exam submitted' : a.end_reason === 'left_early' ? 'You left the exam' : a.end_reason === 'time_up' ? 'Time is up' : 'The exam has ended'}</h1>
        <p className="mx-auto mt-2 max-w-sm text-[13.5px] text-muted">{locked ? `${a.end_note || a.end_label || ''} ` : ''}Your saved answers were submitted. {locked ? 'The exam is locked and cannot be continued. Speak to your trainer if you think this is a mistake.' : exam.settings?.show_score === 'immediate' ? 'Your score is on the assessment page.' : 'Results appear after your trainer releases them.'}</p>
        <Button className="mt-6" onClick={onBack}>{locked ? 'Close' : 'View assessment'}</Button>
      </CardBody>
    </Card>
  )
}

/** Only this small component re-renders while the clock runs. */
const Clock = memo(function Clock({ deadline, onExpire }) {
  const ms = useCountdown(deadline, { onExpire })
  const s = Math.max(0, Math.ceil((ms ?? 0) / 1000))
  const text = `${s >= 3600 ? `${Math.floor(s / 3600)}:` : ''}${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
  return <span role="timer" aria-label={`Time left ${text}`} data-testid="exam-clock" className={cn('tabular rounded-lg px-2.5 py-1 text-[15px] font-semibold', s <= 60 ? 'bg-rose-600 text-white' : s <= 300 ? 'bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200' : 'bg-subtle')}>{text}</span>
})

function Paper({ id, p, wake, cam }) {
  const { user } = useAuth()
  const confirm = useConfirm()
  const { exam, apply, failed, setOnline, tab, beat } = p
  const { settings } = exam
  const questions = exam.questions
  const attemptId = exam.attempt.id
  const key = unsentKey(attemptId)
  const unsent = useRef(load(key))                       // answers the server has not confirmed yet
  const [answers, setAnswers] = useState(() => {
    const m = {}
    questions.forEach((q) => { m[q.id] = { option_id: q.option_id, marked: q.marked, locked: q.locked, ...(q.locked ? {} : unsent.current[q.id]) } })
    return m
  })
  const firstOpen = () => Math.max(0, questions.findIndex((q) => !answers[q.id].option_id && !answers[q.id].locked))
  const [pos, setPos] = useState(firstOpen)
  const [palette, setPalette] = useState(false)
  const [sync, setSync] = useState('saved')              // saved | saving | waiting
  const [submitting, setSubmitting] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const counts = exam.attempt.counters || {}
  const camWarnings = (counts.multi_face || 0) + (counts.no_face || 0) + (counts.obstructed || 0) + (counts.camera || 0)
  const sending = useRef(false)
  const timer = useRef(null)
  const q = questions[pos]
  const a = answers[q.id]
  const live = p.running

  const flush = useCallback(async () => {
    clearTimeout(timer.current)
    const batch = Object.entries(unsent.current)
    if (sending.current || !batch.length) return
    sending.current = true
    setSync('saving')
    try {
      const r = await timedApi(`/api/exam/${id}/answers`, { method: 'PUT', timeout: 15000, body: { tab, items: batch.slice(0, 100).map(([qid, v]) => ({ question_id: Number(qid), option_id: v.option_id ?? null, marked: !!v.marked, final: !!v.final })) } })
      batch.forEach(([qid, v]) => { if (unsent.current[qid] === v) delete unsent.current[qid] })
      save(key, unsent.current)
      r.rejected.filter((x) => x.reason === 'locked').forEach((x) => setAnswers((m) => ({ ...m, [x.question_id]: { ...m[x.question_id], option_id: x.option_id, locked: true } })))
      setOnline(true)
      apply({ attempt: r.attempt, warnings: r.warnings, state: r.state })
      setSync(Object.keys(unsent.current).length ? 'saving' : 'saved')
    } catch (e) {
      setSync('waiting')
      if (!failed(e)) toast.error(e.message)
    } finally {
      sending.current = false
      if (Object.keys(unsent.current).length) timer.current = setTimeout(() => flushRef.current(), 4000)
    }
  }, [id, tab, key, apply, failed, setOnline])
  const flushRef = useRef(flush)
  flushRef.current = flush
  p.flush.current = flush                                   // also before an emergency exit from the full-screen page
  useEffect(() => {
    flushRef.current()                                    // answers kept on this phone while it was offline
    const on = () => flushRef.current()
    window.addEventListener('online', on)
    return () => { window.removeEventListener('online', on); clearTimeout(timer.current) }
  }, [])
  useEffect(() => { if (!live) { clearTimeout(timer.current); if (!p.otherTab) save(key, {}) } }, [live, p.otherTab, key])

  const change = (qid, patch, now) => {
    const next = { ...answers[qid], ...patch }
    setAnswers((m) => ({ ...m, [qid]: next }))
    unsent.current = { ...unsent.current, [qid]: { option_id: next.option_id, marked: next.marked, final: next.locked } }
    save(key, unsent.current)                             // survives a crash or a closed page
    setSync('saving')
    clearTimeout(timer.current)
    timer.current = setTimeout(() => flushRef.current(), now ? 0 : 250)
  }
  const go = (i) => {
    if (!settings.allow_revisit && !a.locked) change(q.id, { locked: true }, true)
    setPos(i)
    setPalette(false)
    window.scrollTo(0, 0)
  }

  const stats = useMemo(() => { const v = Object.values(answers); return { answered: v.filter((x) => x.option_id).length, marked: v.filter((x) => x.marked).length } }, [answers])
  const items = () => Object.entries(unsent.current).slice(0, 100).map(([qid, v]) => ({ question_id: Number(qid), option_id: v.option_id ?? null, marked: !!v.marked, final: !!v.final }))
  const submit = async () => {
    const left = questions.length - stats.answered
    if (!(await confirm({ title: 'Submit the exam?', description: <>{left ? <b className="text-rose-600">{plural(left, 'question')} not answered. </b> : 'All questions are answered. '}{stats.marked ? `${stats.marked} marked for review. ` : ''}You cannot change anything after submitting.</>, confirmLabel: 'Submit exam', cancelLabel: 'Keep writing' }))) return
    setSubmitting(true)
    try { apply(await timedApi(`/api/exam/${id}/submit`, { method: 'POST', body: { tab, items: items() } })) } catch (e) {
      failed(e)
      if (!e.data?.exam) toast.error('Not submitted yet', { description: e.status === 0 ? 'You are offline. Your answers are on this phone; try again when you are connected. If the time ends first, the saved answers are submitted.' : e.message })
    } finally { setSubmitting(false) }
  }
  const expire = useCallback(() => { flushRef.current(); setTimeout(() => beat(), 600); setTimeout(() => beat(), 4000) }, [beat])

  const block = settings.block_copy ? { onCopy: stop, onCut: stop, onContextMenu: stop, onDragStart: stop } : {}
  const last = pos === questions.length - 1
  return (
    <div className={cn('flex min-h-dvh flex-col bg-canvas', settings.block_copy && 'select-none [-webkit-touch-callout:none]')} {...block} data-testid="exam-paper">
      <header className="sticky top-0 z-20 border-b border-line bg-surface/95 backdrop-blur">
        <div className="mx-auto max-w-2xl px-4 pb-2 pt-[max(0.625rem,env(safe-area-inset-top))]">
          <div className="flex items-center gap-3">
            <Avatar name={user.full_name} src={exam.participant?.photo_url} size={32} />
            <div className="min-w-0 flex-1 leading-tight"><p className="truncate text-[14px] font-semibold">{exam.title}</p><p className="truncate text-[11.5px] text-muted">{user.full_name} · {exam.participant?.code}</p></div>
            <Clock deadline={exam.attempt.deadline_at} onExpire={expire} />
          </div>
          <div className="mt-2 flex items-center gap-1.5 overflow-x-auto [scrollbar-width:none]">
            <NetBadge online={p.online} /><WakeBadge status={wake} />
            {settings.monitored && <Badge tone={exam.attempt.switches ? 'amber' : 'gray'}><span className="inline-flex items-center gap-1" data-testid="switch-count"><ShieldCheck className="size-3" />{settings.limit ? `Switches ${exam.attempt.switches}/${settings.limit}` : `Switches ${exam.attempt.switches}`}</span></Badge>}<OverlayBadge exam={exam} />
            {cam && <Badge tone={camWarnings ? 'amber' : 'gray'}><span data-testid="camera-count">Camera {camWarnings}{settings.camera?.max_warnings ? `/${settings.camera.max_warnings}` : ''}</span></Badge>}
            {exam.attempt.warnings > 0 && <Badge tone="amber">{plural(exam.attempt.warnings, 'warning')}</Badge>}
            <button type="button" onClick={() => setLeaving(true)} data-testid="leave-assessment" className="ml-auto shrink-0 text-[12px] font-medium text-muted underline underline-offset-2">Leave</button>
          </div>
          <Progress className="mt-2" value={(100 * stats.answered) / questions.length} />
        </div>
      </header>

      {cam && <CameraPreview cam={cam} />}
      <main className={cn('mx-auto w-full max-w-2xl flex-1 px-4 py-5 pb-32', cam && 'pr-[92px]')}>
        {cam && <CameraLost cam={cam} />}
        <div className="flex items-center justify-between gap-2">
          <p className="text-[13px] font-medium text-muted" data-testid="question-number">Question {pos + 1} of {questions.length}</p>
          <span className={cn('ml-auto shrink-0 text-[11.5px]', sync === 'waiting' ? 'text-amber-600 dark:text-amber-400' : 'text-faint')} role="status" data-testid="sync" data-sync={sync}>{{ saved: 'All saved', saving: 'Saving…', waiting: 'Kept on this phone' }[sync]}</span>
          <Button size="sm" variant={a.marked ? 'primary' : 'secondary'} icon={Bookmark} aria-pressed={!!a.marked} disabled={a.locked} onClick={() => change(q.id, { marked: !a.marked })}>{a.marked ? 'Marked' : 'Mark for review'}</Button>
        </div>
        <h1 id="question" className="mt-3 whitespace-pre-wrap break-words text-[17px] font-semibold leading-relaxed">{q.text}</h1>
        <div role="radiogroup" aria-labelledby="question" className="mt-5 space-y-2.5">
          {q.options.map((o, i) => {
            const on = a.option_id === o.id
            return (
              <button key={o.id} type="button" role="radio" aria-checked={on} disabled={a.locked || !live} onClick={() => change(q.id, { option_id: o.id })}
                className={cn('flex min-h-14 w-full items-center gap-3 rounded-xl border-2 px-3.5 py-3 text-left text-[15px] transition active:scale-[0.99] disabled:opacity-70', on ? 'border-brand-600 bg-brand-50 dark:bg-brand-500/15' : 'border-line bg-surface')}>
                <span className={cn('grid size-8 shrink-0 place-items-center rounded-full text-[13px] font-semibold', on ? 'bg-brand-600 text-white' : 'bg-subtle text-muted')}>{L(i)}</span>
                <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">{o.text}</span>
                {on && <CheckCircle2 className="size-5 shrink-0 text-brand-600" />}
              </button>
            )
          })}
        </div>
        {a.locked ? <p className="mt-3 flex items-center gap-1.5 text-[12.5px] text-muted"><Lock className="size-3.5" />This answer is final.</p>
          : a.option_id && <button type="button" className="mt-3 text-[13px] font-medium text-muted underline underline-offset-2" onClick={() => change(q.id, { option_id: null })}>Clear answer</button>}
      </main>

      <footer className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-surface/95 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3 backdrop-blur">
        <div className="mx-auto flex max-w-2xl items-center gap-2 px-4">
          <Button variant="secondary" size="lg" icon={ArrowLeft} aria-label="Previous question" disabled={pos === 0 || !settings.allow_revisit} onClick={() => go(pos - 1)} />
          <Button variant="secondary" size="lg" icon={Grid3X3} onClick={() => setPalette(true)} aria-label={`Question list, ${stats.answered} of ${questions.length} answered`}>{stats.answered}/{questions.length}</Button>
          {last ? <Button size="lg" className="flex-1" icon={Send} loading={submitting} onClick={submit} data-testid="submit-exam">Submit</Button>
            : <Button size="lg" className="flex-1" onClick={() => go(pos + 1)}>Next<ArrowRight className="size-4" /></Button>}
        </div>
      </footer>

      {palette && <Palette questions={questions} answers={answers} pos={pos} stats={stats} canJump={settings.allow_revisit} onGo={go} onClose={() => setPalette(false)} onSubmit={() => { setPalette(false); submit() }} submitting={submitting} />}
      <LeaveDialog open={leaving} onClose={() => setLeaving(false)} aid={id} mode="mobile" started before={() => flushRef.current()} onLeft={(r) => apply({ attempt: r.attempt })} />
      {p.otherTab && <OtherTab onTake={() => window.location.reload()} />}
      <WarningOverlay exam={exam} onSeen={p.seen} />
    </div>
  )
}

function stop(e) { e.preventDefault() }

function Palette({ questions, answers, pos, stats, canJump, onGo, onClose, onSubmit, submitting }) {
  return (
    <div className="fixed inset-0 z-30 flex flex-col justify-end bg-navy-950/50" onClick={onClose}>
      <div role="dialog" aria-label="Question list" className="max-h-[80dvh] overflow-y-auto rounded-t-2xl bg-surface p-4 pb-[max(1rem,env(safe-area-inset-bottom))]" onClick={(e) => e.stopPropagation()}>
        <div className="mx-auto max-w-2xl">
          <div className="flex items-center justify-between"><h2 className="font-semibold">Questions</h2><Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="Close"><X className="size-4" /></Button></div>
          <p className="mt-1 text-[12.5px] text-muted">{stats.answered} answered · {questions.length - stats.answered} not answered · {stats.marked} marked</p>
          <div className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(44px,1fr))] gap-2">
            {questions.map((q, i) => {
              const a = answers[q.id]
              return (
                <button key={q.id} type="button" disabled={!canJump && i !== pos} onClick={() => onGo(i)} aria-current={i === pos} aria-label={`Question ${i + 1}, ${a.option_id ? 'answered' : 'not answered'}${a.marked ? ', marked for review' : ''}`}
                  className={cn('relative h-11 rounded-lg border text-[14px] font-medium tabular', a.option_id ? 'border-emerald-500 bg-emerald-50 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-200' : 'border-line bg-surface text-muted', i === pos && 'ring-2 ring-brand-600', !canJump && i !== pos && 'opacity-60')}>
                  {i + 1}{a.marked && <Bookmark className="absolute -right-1 -top-1 size-3.5 fill-amber-500 text-amber-500" />}
                </button>
              )
            })}
          </div>
          <Button className="mt-4 w-full" size="lg" icon={Send} loading={submitting} onClick={onSubmit}>Submit exam</Button>
        </div>
      </div>
    </div>
  )
}
