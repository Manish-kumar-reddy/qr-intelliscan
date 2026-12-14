import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import {
  ArrowLeft, CheckCircle2, ChevronRight, Eye, EyeOff, Maximize2, Minimize2, Play, Radio, RotateCcw, Square, Timer, Users,
} from 'lucide-react'
import { toast } from 'sonner'
import { cn, fmtDateTime, pct } from '../lib/utils'
import { fmtDuration, timedApi, useCountdown, useServerPoll } from '../lib/serverClock'
import { Badge, Button, Callout, Card, CardBody, CardHeader, ErrorState, PageHeader, Progress, Skeleton } from '../components/ui/primitives'
import { useConfirm } from '../components/ui/dialog'
import { AssessmentState } from '../components/status'
import { SingleQrStage } from '../components/SingleQrStage'
import { AnswerLayoutSwitch, QrArena, useAnswerLayout } from '../components/QrArena'
import { AdjustTime, CountdownRing, DurationButton, DurationPicker, TimerPill } from '../components/timer'
import { BrandLogo } from '../components/Brand'
import { RunAgainDialog, SessionBadge } from '../components/sessions'

const PHASE = { pending: { label: 'Not started', tone: 'gray' }, running: { label: 'Live', tone: 'brand' }, ended: { label: 'Closed', tone: 'green' } }

/** Trainer/admin console for live timed questions. All timing comes from the server; refresh-safe. */
export default function LiveSession() {
  const { id } = useParams()
  const navigate = useNavigate()
  const confirm = useConfirm()
  const [params, setParams] = useSearchParams()
  const [fast, setFast] = useState(false)
  const live = useServerPoll(`/api/assessments/${id}/live`, { interval: fast ? 1000 : 3000 })
  const d = live.data
  const [busy, setBusy] = useState(null)
  const [reveal, setReveal] = useState(false)
  const [full, setFull] = useState(false)
  const [layoutMode, setLayoutMode] = useAnswerLayout()
  const [runAgain, setRunAgain] = useState(false)
  const stage = useRef(null)

  const running = d?.questions.find((q) => q.phase === 'running')
  useEffect(() => { setFast(!!running) }, [running])

  // Selected question: ?q= (survives refresh) → running → next pending → last.
  const selectedId = Number(params.get('q')) || null
  const q = useMemo(() => {
    if (!d) return null
    return running || d.questions.find((x) => x.id === selectedId) || d.questions.find((x) => x.id === d.next_pending_id) || d.questions.at(-1)
  }, [d, running, selectedId])
  const select = useCallback((qid) => { setReveal(false); setParams((p) => { p.set('q', qid); return p }, { replace: true }) }, [setParams])
  useEffect(() => { if (running && selectedId !== running.id) select(running.id) }, [running, selectedId, select])

  const call = async (path, body, msg, method = 'POST') => {
    setBusy(path)
    try {
      const r = await timedApi(`/api/assessments/${id}/${path}`, { method, body })
      live.setData(r)
      if (msg) toast.success(typeof msg === 'function' ? msg(r) : msg)
      return r
    } catch (e) {
      toast.error(e.message)
      live.reload()
      return null
    } finally { setBusy(null) }
  }

  const onExpire = useCallback(() => {
    // The server decides; re-read shortly after the deadline so every screen flips to "closed" together.
    setTimeout(() => live.reload(), 250)
    setTimeout(() => live.reload(), 1200)
  }, [live])

  // Projector mode puts the whole page in full screen and lets the stage cover it. (Making only the stage element
  // full screen hid every dialog and toast - they render at the end of <body> - so "End now", whose confirmation
  // is a dialog, appeared to do nothing.) Browsers without the Fullscreen API (iPhone Safari) still get the overlay.
  useEffect(() => {
    const onFs = () => { if (!document.fullscreenElement) setFull(false) }
    const onKey = (e) => { if (e.key === 'Escape' && !document.fullscreenElement) setFull(false) }
    document.addEventListener('fullscreenchange', onFs)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('fullscreenchange', onFs); document.removeEventListener('keydown', onKey) }
  }, [])
  useEffect(() => () => { if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {}) }, [])
  const toggleFull = () => {
    if (full) {
      setFull(false)
      if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {})
    } else {
      setFull(true)
      document.documentElement.requestFullscreen?.().catch(() => {})
    }
  }

  if (live.error && !d) return <ErrorState error={live.error} onRetry={live.reload} />
  if (!d || !q) return <Skeleton className="h-[70vh]" />

  const idx = d.questions.findIndex((x) => x.id === q.id)
  const next = d.questions.find((x) => x.phase === 'pending' && x.number > q.number) || d.questions.find((x) => x.phase === 'pending')
  const canRun = d.state === 'active'
  const auto = d.auto
  const adjust = (body, msg) => call('live/adjust', body, msg)
  const start = () => call('live/start', { question_id: q.id, seconds: q.duration_s }, `Question ${q.number} started · ${fmtDuration(q.duration_s)}`)
  const stop = () => confirm({ title: `End question ${q.number} now?`, description: auto ? 'Answers for this question close now and the next question opens immediately.' : 'The countdown stops and no more answers are accepted for this question.', confirmLabel: 'End now', danger: true, action: () => call('live/stop', null, 'Question closed') })
  const setDuration = (seconds) => call(`questions/${q.id}/duration`, { seconds }, `Question ${q.number} timer set to ${fmtDuration(seconds)}`, 'PATCH')
  const applyAll = (seconds) => call('durations', { seconds }, (r) => `${r.updated} question${r.updated === 1 ? '' : 's'} set to ${fmtDuration(seconds)}`)

  return (
    <>
      <PageHeader eyebrow="Live session" title={d.title}
        description={<span className="flex flex-wrap items-center gap-2"><AssessmentState state={d.state} /><SessionBadge a={d} />{d.questions.length} questions · {d.audience_summary} · {d.enrolled} interns · {auto ? `automatic · ${fmtDuration(d.total_duration_s)} in total` : 'trainer-paced'} · timers run on the server, so this page is optional</span>}
        actions={<>
          <Button variant="ghost" icon={ArrowLeft} onClick={() => navigate(`/assessments/${id}`)}>Results</Button>
          <Button variant="secondary" icon={full ? Minimize2 : Maximize2} onClick={toggleFull}>{full ? 'Exit full screen' : 'Projector mode'}</Button>
        </>} />

      {!canRun && (
        <Callout tone="amber" icon={Timer} className="mb-4" title={d.state === 'ended' ? 'This assessment is closed' : d.state === 'scheduled' ? (auto ? `Starts automatically ${fmtDateTime(d.starts_at)}` : 'Not open yet') : 'Publish to run live'}>
          {d.state === 'scheduled' ? (auto ? 'Question 1 opens by itself at the start time and the rest follow automatically. You can still change every question’s timer now.' : 'Questions can be started once the assessment opens. You can still set every question’s timer now.')
            : d.state === 'ended' ? <span className="flex flex-wrap items-center gap-2">All results are kept. To conduct it again (another class or another day), start a new session with the same questions.<Button size="sm" icon={RotateCcw} onClick={() => setRunAgain(true)}>Run again</Button><Button size="sm" variant="secondary" onClick={() => navigate(`/assessments/${id}`)}>View results</Button></span>
            : 'Publish the assessment first. You can still set every question’s timer now.'}
        </Callout>
      )}

      <div className="grid gap-4 xl:grid-cols-[1fr_340px]">
        {/* ---------------------------------------------------------------- stage */}
        <div ref={stage} className={cn('flex flex-col rounded-2xl border border-line bg-surface shadow-card', full && 'fixed inset-0 z-40 h-dvh overflow-hidden rounded-none border-0 bg-canvas p-3')}>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-5 py-3">
            <div className="flex items-center gap-2">
              <BrandLogo className="h-6 shrink-0" fallbackText={false} />
              <Badge tone={PHASE[q.phase].tone} dot={q.phase === 'running'}>{PHASE[q.phase].label}</Badge>
              <span className="text-[13px] font-medium text-muted">Question {q.number} of {d.questions.length}</span>
            </div>
            <div className="flex items-center gap-3">
              {d.qr_format !== 'single' && <AnswerLayoutSwitch value={layoutMode} onChange={setLayoutMode} className="hidden md:inline-flex" />}
              <span className="text-[12px] text-faint">{q.options.length} options · {fmtDuration(q.duration_s)} timer</span>
              {full && <Button size="sm" variant="ghost" icon={Minimize2} onClick={toggleFull}>Exit</Button>}
            </div>
          </div>

          <AnimatePresence mode="wait">
            <motion.div key={q.id} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.25 }}
              className={cn('flex flex-1 flex-col items-center px-3 py-3 sm:px-4', full && 'min-h-0 py-2')}>
              <Stage q={q} total={d.questions.length} reveal={reveal} onExpire={onExpire} full={full} enrolled={d.enrolled} single={d.qr_format === 'single'} layoutMode={layoutMode} />

              {/* ---------------------------------------------------- controls */}
              <div className={cn('mt-3 flex w-full max-w-3xl flex-wrap items-center justify-center gap-2', full && 'mt-2 shrink-0')}>
                {q.phase === 'pending' && <>
                  <DurationButton size="md" value={q.duration_s} title={`Question ${q.number} timer`} onChange={setDuration} onApplyAll={applyAll} applyAllLabel="Apply to all not-started" />
                  {auto ? <span className="text-[13px] text-muted">{d.next_opens_at && d.next_pending_id === q.id ? <>Opens automatically <OpensIn at={d.next_opens_at} /></> : `Opens automatically after question ${q.number - 1}`}</span>
                    : <Button size="lg" icon={Play} disabled={!canRun || !!running} loading={busy === 'live/start'} onClick={start} className="min-w-44">Start Question</Button>}
                </>}
                {q.phase === 'running' && <>
                  <Button size="lg" variant="danger" icon={Square} loading={busy === 'live/stop'} onClick={stop}>{auto ? 'Close question now' : 'End now'}</Button>
                  <AdjustTime onAdjust={adjust} disabled={!!busy} remainingMs={q.remaining_ms} />
                </>}
                {q.phase === 'ended' && <>
                  <Button variant="secondary" icon={reveal ? EyeOff : Eye} onClick={() => setReveal((v) => !v)}>{reveal ? 'Hide answer' : 'Reveal answer'}</Button>
                  {!auto && q.responses === 0 && <Button variant="ghost" icon={RotateCcw} loading={busy === 'live/reset'} onClick={() => confirm({ title: `Reset question ${q.number}?`, description: 'Nobody answered it, so it can be returned to “not started” and run again.', confirmLabel: 'Reset', action: () => call('live/reset', { question_id: q.id }, 'Question reset') })}>Reset</Button>}
                  {next ? (auto ? (running ? <Button variant="secondary" onClick={() => select(running.id)}>Question {running.number} is live <ChevronRight className="size-4" /></Button> : null)
                    : <Button size="lg" onClick={() => select(next.id)}>Next: question {next.number} <ChevronRight className="size-4" /></Button>)
                    : <Badge tone="green" className="h-9 px-3"><CheckCircle2 className="size-4" />All questions done</Badge>}
                </>}
              </div>
              {q.phase === 'pending' && running && <p className="mt-2 text-[12.5px] text-muted">Question {running.number} is still running — end it or wait for 00:00 first.</p>}
            </motion.div>
          </AnimatePresence>
        </div>

        {/* ---------------------------------------------------------------- rail */}
        <div className="space-y-4 xl:sticky xl:top-20 xl:h-fit">
          {q.phase === 'pending' && (
            <Card>
              <CardHeader title={`Question ${q.number} timer`} description="Type or scroll — any duration" icon={Timer} />
              <CardBody>
                <PendingPicker key={q.id} value={q.duration_s} onSave={setDuration} onApplyAll={applyAll} busy={!!busy} />
              </CardBody>
            </Card>
          )}
          <Card>
            <CardHeader title="Questions" description={`${d.questions.filter((x) => x.phase === 'ended').length} of ${d.questions.length} done`} icon={Radio}
              action={<DurationButton value={next?.duration_s || q.duration_s} title="Timer for every not-started question" tooltip="Set the same countdown for every question not started yet" onChange={applyAll} disabled={!d.questions.some((x) => x.phase === 'pending')} />} />
            <div className="max-h-[52vh] divide-y divide-line overflow-y-auto">
              {d.questions.map((x) => (
                <button key={x.id} type="button" onClick={() => select(x.id)} className={cn('flex w-full items-center gap-3 px-4 py-2.5 text-left transition hover:bg-subtle', x.id === q.id && 'bg-brand-50/60 dark:bg-brand-500/10')}>
                  <span className={cn('grid size-7 shrink-0 place-items-center rounded-lg text-xs font-semibold', x.phase === 'ended' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300' : x.phase === 'running' ? 'bg-brand-600 text-white' : 'bg-subtle text-muted')}>{x.number}</span>
                  <span className="min-w-0 flex-1 truncate text-[13px]">{x.text}</span>
                  {x.phase === 'running' ? <RowTimer x={x} /> : <span className="text-[12px] tabular text-muted">{x.phase === 'ended' ? `${x.responses} ans` : fmtDuration(x.duration_s)}</span>}
                </button>
              ))}
            </div>
          </Card>
          {idx >= 0 && q.phase !== 'pending' && <p className="px-1 text-[12px] text-faint">Started {fmtDateTime(q.opened_at)} · {fmtDuration(q.duration_s)} timer{q.phase === 'ended' && ` · ${pct(q.participation_pct)} took part`}</p>}
        </div>
      </div>
      <RunAgainDialog open={runAgain} a={{ ...d, question_count: d.questions.length }} onClose={() => setRunAgain(false)} />
    </>
  )
}

function RowTimer({ x }) {
  const rem = useCountdown(x.closes_at)
  return <TimerPill phase="running" remainingMs={rem} />
}

function PendingPicker({ value, onSave, onApplyAll, busy }) {
  const [v, setV] = useState(value)
  useEffect(() => setV(value), [value])
  const dirty = v !== value
  return (
    <div className="space-y-4">
      <DurationPicker value={v} onChange={setV} idPrefix="live-dur" />
      <div className="grid grid-cols-2 gap-2">
        <Button variant="secondary" disabled={busy || v < 1} onClick={() => onApplyAll(v)}>Apply to all</Button>
        <Button disabled={busy || !dirty || v < 1} onClick={() => onSave(v)}>{dirty ? `Set ${fmtDuration(v)}` : 'Saved'}</Button>
      </div>
    </div>
  )
}

/** Countdown (top centre), question (middle), progress (bottom), answer QR codes spread around the edges. */
function Stage({ q, total, reveal, onExpire, full, enrolled, layoutMode, single }) {
  const remaining = useCountdown(q.phase === 'running' ? q.closes_at : null, { onExpire })
  const shownPhase = q.phase === 'running' && remaining === 0 ? 'ended' : q.phase
  const open = shownPhase === 'running'
  const Screen = single ? SingleQrStage : QrArena
  return (
    <div className={cn('w-full', full && 'min-h-0 flex-1')} style={full ? undefined : { height: 'max(520px, calc(100dvh - 340px))' }}>
      <Screen
        {...(single ? { code: q.code } : { layoutMode })}
        options={q.options}
        renderTimer={(size) => <CountdownRing totalMs={q.duration_s * 1000} remainingMs={remaining} phase={shownPhase} size={size} />}
        eyebrow={`Question ${q.number} / ${total}`}
        question={q.text}
        instructions={open ? (single ? 'Scan the code, then choose your letter on your phone' : 'Scan the QR beside your answer now · first scan is final') : shownPhase === 'pending' ? (single ? 'The QR code appears when this question starts' : 'QR codes open when this question starts') : 'Time’s up — answers for this question are closed'}
        footer={<div className="mx-auto flex max-w-sm items-center gap-3 text-[13px] text-muted"><span className="flex items-center gap-1.5 tabular"><Users className="size-4" />{q.responses} / {enrolled} answered</span><Progress className="flex-1" value={q.participation_pct || 0} tone={shownPhase === 'ended' ? 'green' : 'brand'} /></div>}
        locked={open ? null : shownPhase === 'pending' ? 'Opens on start' : 'Closed'}
        reveal={reveal}
        showCounts={shownPhase === 'ended'}
        responses={q.responses}
      />
    </div>
  )
}

function OpensIn({ at }) {
  const rem = useCountdown(at)
  return <b className="tabular text-fg">in {fmtDuration(Math.ceil((rem ?? 0) / 1000))}</b>
}
