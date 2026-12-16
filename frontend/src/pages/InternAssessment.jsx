import { useNavigate, useParams } from 'react-router-dom'
import { useCallback, useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowLeft, Ban, CheckCircle2, OctagonAlert, Play, Circle, Clock3, EyeOff, Flag, Hourglass, Radio, ScanLine, TimerOff, Trophy, XCircle } from 'lucide-react'
import { fmtDuration, useServerPoll, useCountdown } from '../lib/serverClock'
import { CountdownRing, TimerPill } from '../components/timer'
import { cn, fmtDateTime, fmtTime, pct } from '../lib/utils'
import { trainerPaced } from '../lib/singleQr'
import { Badge, Button, Callout, Card, CardBody, ErrorState, PageHeader, Progress, Skeleton } from '../components/ui/primitives'
import { AssessmentState } from '../components/status'
import { LeaveDialog, QrProctor, useBackGuard } from '../components/proctor'
import { useLive } from '../lib/live'
import { useQrSession } from '../lib/qrSession'
import { RequestRescanDialog, RescanStatus } from '../components/sessions'

export default function InternAssessment() {
  const { id } = useParams()
  const navigate = useNavigate()
  // Live sessions poll faster so a newly started question appears within ~2 s; the countdown itself runs locally on the synced clock.
  const { data: a, error, reload } = useServerPoll(`/api/assessments/${id}/me`, { interval: 2000 })
  const [asking, setAsking] = useState(null)
  const [leaving, setLeaving] = useState(false)
  const { lock, refresh } = useLive()
  const { follow } = useQrSession()
  const locked = lock?.mode === 'qr' && lock.id === Number(id)
  const monitored = !!a && a.mode !== 'mobile' && a.settings.monitored && a.state === 'active' && a.attempt?.status === 'in_progress'
  useEffect(() => { if (monitored) follow(id) }, [monitored, follow, id])
  useBackGuard(locked)
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (!a) return <Skeleton className="h-80" />
  const mobile = a.mode === 'mobile'
  const att = a.attempt
  const ended = att && att.status !== 'in_progress'
  const timed = !mobile && ['timed', 'live'].includes(a.delivery)
  const focus = timed && a.state !== 'ended'          // during a timed assessment only the active question is shown
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader title={a.title} description={<span className="flex flex-wrap items-center gap-2"><AssessmentState state={a.state} />{a.session_label && <Badge tone="violet">{a.session_label}</Badge>}{a.ends_at ? `${a.state === 'ended' ? 'Ended' : 'Closes'} ${fmtDateTime(a.ends_at)}` : ''}</span>}
        actions={<>{locked ? <Button variant="ghost" onClick={() => setLeaving(true)} data-testid="leave-assessment">Emergency exit</Button> : <Button variant="ghost" icon={ArrowLeft} onClick={() => navigate('/assessments')}>Back</Button>}{a.state === 'active' && !ended && (mobile ? <Button icon={Play} onClick={() => navigate(`/assessments/${id}/exam`)}>{att ? 'Continue exam' : 'Join Assessment'}</Button> : <Button icon={ScanLine} onClick={() => navigate(`/scan?assessment=${id}`)}>{att ? 'Scan answer' : 'Join Assessment'}</Button>)}</>} />

      {!mobile && a.settings.monitored && a.state === 'active' && !ended && <QrProctor compact />}
      <LeaveDialog open={leaving} onClose={() => setLeaving(false)} aid={id} mode="qr" started={!!att} onLeft={() => { refresh(); reload() }} />
      {a.disqualified && <Callout tone="red" icon={Ban} className="mb-4" title="Result disqualified">{a.disqualified.reason} Speak to your trainer if you think this is a mistake.</Callout>}
      {att?.status === 'terminated' && <Callout tone="red" icon={OctagonAlert} className="mb-4" title="Your attempt was ended">{att.end_note || att.end_label}. Your saved answers were kept.</Callout>}
      {mobile && att?.status === 'submitted' && <Callout tone="green" icon={Flag} className="mb-4" title="Exam submitted">{att.end_label}, {fmtDateTime(att.finished_at)}. You answered {a.answered} of {a.total} questions.</Callout>}
      <Card className="mb-4">
        <CardBody className="flex flex-col gap-4 sm:flex-row sm:items-center">
          {a.score_visible ? (
            <div className="flex items-center gap-4">
              <div className="grid size-16 place-items-center rounded-2xl bg-amber-50 text-amber-600 dark:bg-amber-500/10"><Trophy className="size-7" /></div>
              <div><p className="text-sm text-muted">Your score</p><p className="text-3xl font-semibold tabular">{a.result ? a.result.marks : a.score}/{a.result ? a.result.max_marks : a.total} <span className="text-lg text-muted">· {pct(a.score_pct)}</span></p>{a.result && <Badge tone={a.result.passed ? 'green' : 'red'}>{a.result.passed ? 'Passed' : 'Not passed'}</Badge>}</div>
            </div>
          ) : (
            <div className="flex items-center gap-3 text-[13.5px] text-muted"><EyeOff className="size-5" />{a.disqualified ? 'This result is not counted.' : 'Results will be visible after your trainer releases them.'}</div>
          )}
          <div className="sm:ml-auto sm:w-56"><div className="mb-1 flex justify-between text-xs text-muted"><span>Answered</span><span className="tabular">{a.answered}/{a.total}</span></div><Progress value={(100 * a.answered) / (a.total || 1)} /></div>
        </CardBody>
      </Card>

      {timed && a.state !== 'ended' && a.live && <LiveCard live={a.live} first={trainerPaced(a.settings.presentation)} scheduled={a.state === 'scheduled'} onScan={() => navigate(`/scan?assessment=${id}`)} onExpire={reload} />}
      {timed && <StatusStrip questions={a.questions} />}
      {timed && a.state === 'ended' && (
        <Callout tone="green" icon={Flag} className="mb-4" title="Assessment completed">
          You answered {a.answered} of {a.total} questions.{a.results_released ? '' : ' Correct answers appear here after your trainer releases the results.'}
        </Callout>
      )}

      {!timed && a.state === 'scheduled' && <Callout tone="brand" icon={Clock3} className="mb-4">This assessment starts {fmtDateTime(a.starts_at)}.</Callout>}

      {focus && a.questions.some((q) => q.answered) && (
        <Card className="mb-4">
          <CardBody className="space-y-2">
            <p className="text-xs font-medium uppercase tracking-wider text-faint">Your submitted answers</p>
            {a.questions.filter((q) => q.answered).map((q) => (
              <div key={q.id} className="flex flex-wrap items-center gap-2 text-[13px]">
                <span className="font-medium">Q{q.number}</span><Badge tone="brand">{q.your_answer.letter}{q.your_answer.text ? ` · ${q.your_answer.text}` : ''}</Badge>
                <RescanControls q={q} onAsk={setAsking} onScan={() => navigate(`/scan?assessment=${id}&rescan=1`)} />
              </div>
            ))}
          </CardBody>
        </Card>
      )}

      {!focus && <div className="space-y-3">
        {a.questions.map((q) => {
          const released = a.answers_released
          const state = !q.answered ? 'none' : released ? (q.is_correct ? 'right' : 'wrong') : 'done'
          const Icon = { none: Circle, done: CheckCircle2, right: CheckCircle2, wrong: XCircle }[state]
          return (
            <Card key={q.id}>
              <CardBody className="flex gap-3">
                <Icon className={cn('mt-0.5 size-5 shrink-0', { none: 'text-faint', done: 'text-brand-600', right: 'text-emerald-500', wrong: 'text-rose-500' }[state])} />
                <div className="min-w-0 flex-1">
                  <p className="flex items-center gap-2 text-xs text-faint">Question {q.number}{q.phase && q.phase !== 'running' && !q.answered && !q.status && <span>· {q.phase === 'ended' ? 'closed' : 'not started'}</span>}</p>
                  <p className="font-medium">{q.text || <span className="text-muted">Shown on the big screen</span>}</p>
                  <div className="mt-2 flex flex-wrap gap-2 text-[13px]">
                    {q.status === 'timed_out' && <Badge tone="amber"><TimerOff className="size-3.5" />Timed out</Badge>}
                    {q.your_answer ? <Badge tone={released ? (q.is_correct ? 'green' : 'red') : 'brand'}>Your answer: {q.your_answer.letter}{q.your_answer.text ? ` · ${q.your_answer.text}` : ''}</Badge> : q.status !== 'timed_out' && <Badge>Not answered</Badge>}
                    {released && q.correct_answer && !q.is_correct && <Badge tone="green">Correct: {q.correct_answer.letter} · {q.correct_answer.text}</Badge>}
                    {q.your_answer && <span className="text-xs text-faint">at {fmtTime(q.your_answer.submitted_at)}</span>}
                    <RescanControls q={q} onAsk={setAsking} onScan={() => navigate(`/scan?assessment=${id}&rescan=1`)} />
                  </div>
                  {released && q.explanation && <p className="mt-2 rounded-lg bg-subtle px-3 py-2 text-[13px] text-muted">{q.explanation}</p>}
                </div>
              </CardBody>
            </Card>
          )
        })}
      </div>}
      <RequestRescanDialog open={!!asking} question={asking} onClose={() => setAsking(null)} onDone={reload} />
    </div>
  )
}

/** Status of the intern's rescan request for one answered question, and the actions it allows. */
function RescanControls({ q, onAsk, onScan }) {
  const g = q.rescan
  if (g && g.status === 'approved') {
    return <span className="inline-flex flex-wrap items-center gap-2"><RescanStatus status="approved" /><Button size="sm" icon={ScanLine} onClick={onScan}>Rescan now{g.window_until ? ` · until ${fmtTime(g.window_until)}` : ''}</Button></span>
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      {g && <span className="inline-flex items-center gap-1 text-xs text-muted">Rescan request <RescanStatus status={g.status} /></span>}
      {q.can_request_rescan && <Button size="sm" variant="ghost" onClick={() => onAsk(q)}>Request rescan</Button>}
    </span>
  )
}

function LiveCard({ live, first, scheduled, onScan, onExpire }) {
  const cur = live?.current
  const scanning = cur?.phase === 'scanning'
  const expire = useCallback(() => { setTimeout(onExpire, 300) }, [onExpire])
  const remaining = useCountdown(cur?.closes_at, { onExpire: expire })
  const phase = cur ? (remaining === 0 ? 'ended' : 'running') : 'pending'
  const opensIn = useCountdown(!cur && live?.next?.opens_at ? live.next.opens_at : null, { onExpire: expire })
  return (
    <Card className="mb-4 overflow-hidden">
      <AnimatePresence mode="wait">
        {cur ? (
          <motion.div key={cur.id} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <CardBody className="flex flex-col items-center gap-4 text-center sm:flex-row sm:text-left">
              <CountdownRing totalMs={cur.duration_s * 1000} remainingMs={remaining} phase={scanning ? 'pending' : phase} size={150} />
              <div className="min-w-0 flex-1">
                <p className="flex items-center justify-center gap-2 text-xs font-medium uppercase tracking-wider text-brand-600 sm:justify-start dark:text-brand-400"><Radio className="size-3.5" />Live · question {cur.number}</p>
                <p className="mt-1 text-[17px] font-semibold leading-snug">{cur.text || (scanning ? 'Scan the QR code on the big screen. The question is revealed afterwards.' : 'Read the question on the big screen')}</p>
                {cur.answered ? <p className="mt-3 flex items-center justify-center gap-1.5 text-[13.5px] font-medium text-emerald-600 sm:justify-start"><CheckCircle2 className="size-4" />Submitted — {live.next ? (live.auto ? `question ${live.next.number} opens automatically at 00:00.` : 'wait for the next question.') : 'that was the last question.'}</p>
                  : phase === 'running' ? <Button className="mt-3" size="lg" icon={ScanLine} onClick={onScan}>{scanning ? 'Scan the code' : first ? 'Open my answer page' : 'Scan your answer'}</Button>
                  : <p className="mt-3 text-[13.5px] font-medium text-rose-600 dark:text-rose-400">Time’s up — answers for this question are closed.</p>}
              </div>
            </CardBody>
          </motion.div>
        ) : (
          <motion.div key="wait" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <CardBody className="flex items-center gap-4">
              <div className="grid size-12 shrink-0 place-items-center rounded-2xl bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-300"><Hourglass className="size-6" /></div>
              <div className="flex-1">
                <p className="font-medium">{live?.auto && live?.next?.opens_at ? `Question ${live.next.number} opens in ${fmtDuration(Math.ceil((opensIn ?? 0) / 1000))}` : scheduled ? 'This assessment has not started yet' : 'Waiting for your trainer to start the next question'}</p>
                <p className="text-[13px] text-muted">{live?.last_ended ? `Question ${live.last_ended.number} is closed.` : live?.auto ? 'Questions open one after another, each with its own countdown.' : 'The countdown appears here the moment a question starts.'}</p></div>
              <TimerPill phase="pending" />
            </CardBody>
          </motion.div>
        )}
      </AnimatePresence>
    </Card>
  )
}

const STATUS = {
  submitted: { label: 'Submitted', cls: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300', icon: CheckCircle2 },
  timed_out: { label: 'Timed out', cls: 'bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300', icon: TimerOff },
  active: { label: 'Now', cls: 'bg-brand-600 text-white', icon: Radio },
  upcoming: { label: 'Upcoming', cls: 'bg-subtle text-muted', icon: Circle },
}

/** One chip per question: submitted / timed out / active / upcoming. */
function StatusStrip({ questions }) {
  if (!questions.some((q) => q.status)) return null
  return (
    <div className="mb-4 flex flex-wrap gap-1.5" aria-label="Question status">
      {questions.map((q) => {
        const s = STATUS[q.status] || STATUS.upcoming
        return (
          <span key={q.id} title={`Question ${q.number}: ${s.label}`} className={cn('inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[12px] font-medium', s.cls)}>
            <s.icon className="size-3.5" />Q{q.number} · {s.label}
          </span>
        )
      })}
    </div>
  )
}
