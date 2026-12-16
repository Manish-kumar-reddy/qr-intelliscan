import { useCallback, useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { CheckCircle2, ClipboardList, Hourglass, KeyRound, Lock, ScanLine, TimerOff, X, XCircle } from 'lucide-react'
import { timedApi, useCountdown } from '../lib/serverClock'
import { CountdownRing } from '../components/timer'
import { useWakeLock } from '../lib/wakeLock'
import { fmtTime } from '../lib/utils'
import { noCode } from '../lib/singleQr'
import { Button, Callout, Card, CardBody, PageHeader, Progress, Spinner } from '../components/ui/primitives'
import { QrScanner } from '../components/QrScanner'
import { SingleAnswer } from '../components/SingleAnswer'
import { classify } from '../lib/qrLabel'
import { LeaveDialog, QrProctor, useBackGuard } from '../components/proctor'
import { useLive } from '../lib/live'
import { useQrSession } from '../lib/qrSession'
import { RequestRescanDialog } from '../components/sessions'

/**
 * Intern answer submission, never automatic:
 *   1. full-screen camera: every answer QR in view is highlighted; nothing happens until the intern taps one;
 *   2. the captured QR is described by the server (assessment, question, option, time left), but not submitted;
 *   3. only "Confirm answer" submits - the server re-checks the session, timer, participant and QR token;
 *   4. success screen. A confirmed answer is final; a wrong scan can only be corrected through a rescan request.
 * Opening an option QR with the phone's own camera (/a/:token) starts at step 2.
 * Assessments with one code per question (/q/:token, or the setting) are handled by components/SingleAnswer.jsx.
 */
export default function ScanAnswer() {
  const { token } = useParams()
  const navigate = useNavigate()
  const byQuestion = useLocation().pathname.startsWith('/q/')
  const [params] = useSearchParams()
  // Known when the trainer's start opened this page, or from the first code scanned.
  const [aid, setAid] = useState(/^\d+$/.test(params.get('assessment') || '') ? params.get('assessment') : null)
  const wanted = params.get('assessment')
  useEffect(() => { if (/^\d+$/.test(wanted || '')) setAid(wanted) }, [wanted])   // the next assessment started while the scanner was open
  const [state, setState] = useState(token && !byQuestion ? { phase: 'loading' } : { phase: 'scan' })
  const [asking, setAsking] = useState(null)
  const [leaving, setLeaving] = useState(false)
  const { lock, refresh, active, loaded } = useLive()
  const { p: session, follow } = useQrSession()
  useEffect(() => { if (aid) follow(aid) }, [aid, follow])       // monitoring starts with the assessment, not with a page
  const locked = lock?.mode === 'qr'
  const att = session?.exam?.attempt
  // Until it is certain that the trainer chose the normal scanner, the camera picture is not shown.
  const rule = session?.exam?.settings?.scanner || (lock ? lock.scanner || 'privacy' : active.find((x) => x.mode === 'qr' && x.id === Number(aid))?.scanner) || null
  const scanner = rule || (!loaded || (!!session && !session.error) || active.some((x) => x.mode === 'qr' && x.scanner !== 'normal') ? 'privacy' : 'normal')
  const privacy = scanner !== 'normal'
  // One code per question: known from the assessment, from the opened link, or from the first code that was scanned.
  const [scanned, setScanned] = useState(null)
  const format = session?.exam?.settings?.qr_format || lock?.qr_format || active.find((x) => x.id === Number(aid))?.qr_format
  const single = byQuestion || !!scanned || format === 'single'
  const presentation = session?.exam?.settings?.presentation || lock?.presentation || active.find((x) => x.id === Number(aid))?.presentation
  const noQr = noCode(presentation)
  // An assessment is open but its kind is not known yet: wait for it, so that no scanner (and no rear camera) starts for
  // an assessment without codes. After 15 s without an answer the scanner comes as before.
  const [late, setLate] = useState(false)
  const unknown = !!aid && !token && !byQuestion && !scanned && !format && !late && (!loaded || !session || (!session.exam && !session.error))
  useEffect(() => { if (!unknown) return undefined; const t = setTimeout(() => setLate(true), 15000); return () => clearTimeout(t) }, [unknown])
  const first = useMemo(() => (byQuestion ? { payload: `/q/${token}`, channel: 'link' } : scanned), [byQuestion, token, scanned])
  const known = useCallback((id) => setAid(id), [])
  const over = !!att && att.status !== 'in_progress'
  // Everything is answered: the page was drawn again with the normal menu, so say so instead of opening the camera.
  const [more, setMore] = useState(params.get('rescan') === '1')
  const complete = !locked && !more && state.phase === 'scan' && !over && !!(session?.exam?.complete || active.find((x) => x.id === Number(aid))?.complete)
  useBackGuard(locked)
  useWakeLock(!session)                                    // with a known assessment, QrProctor keeps the screen on

  const preview = async (payload, channel) => {
    setState({ phase: 'loading' })
    try {
      const p = await timedApi('/api/assessments/scan/preview', { params: { payload } })
      setAid(String(p.assessment.id))
      setState({ phase: p.already_answered && !p.rescan ? 'locked' : 'confirm', preview: p, payload, channel })
    } catch (e) { setState({ phase: 'error', message: e.message, reason: e.data?.reason }) }
  }

  useEffect(() => { if (token && !byQuestion) preview(token, 'link') }, [token, byQuestion]) // eslint-disable-line react-hooks/exhaustive-deps

  const submit = async () => {
    if (state.phase !== 'confirm') return                  // one request per confirmation
    setState((s) => ({ ...s, phase: 'submitting' }))
    try {
      const r = await timedApi('/api/assessments/scan', { method: 'POST', body: { qr_payload: state.payload, channel: state.channel } })
      if (navigator.vibrate) navigator.vibrate([40, 60, 40])
      setState({ phase: 'done', result: r })
      if (r.progress.answered >= r.progress.total) { refresh(); session?.beat() }     // everything answered: the website opens again
    } catch (e) { setState({ phase: 'error', message: e.message, reason: e.data?.reason }) }
  }

  const camera = () => { if (token) navigate(aid ? `/scan?assessment=${aid}` : '/scan', { replace: true }); setState({ phase: 'scan' }) }
  const p = state.preview
  // During a locked assessment the scanner comes back by itself, so nobody is left on a page with nothing to do.
  const auto = locked && (state.phase === 'done' ? state.result.progress.answered < state.result.progress.total : state.phase === 'error')
  useEffect(() => {
    if (!auto) return undefined
    const t = setTimeout(() => camera(), state.phase === 'done' ? 3000 : 5000)
    return () => clearTimeout(t)
  }, [auto, state.phase]) // eslint-disable-line react-hooks/exhaustive-deps
  const bar = locked && (
    <div className="flex flex-wrap items-center justify-center gap-2" data-lens-ui>
      {att && <span className="rounded-full bg-black/55 px-3 py-1.5 text-[12px] font-medium" data-testid="lens-switches">{session.online ? '' : 'Offline · '}{session.exam.settings.monitored ? `Monitored · ${att.switches}${session.exam.settings.limit ? ` of ${session.exam.settings.limit}` : ''} switches${session.exam.settings.overlay?.limit ? ` · overlays ${att.overlays}/${session.exam.settings.overlay.limit}` : ''}` : 'Assessment'}</span>}
      <button type="button" onClick={() => setLeaving(true)} data-testid="leave-assessment" className="rounded-full bg-black/55 px-3 py-1.5 text-[12px] font-semibold ring-1 ring-white/25">Emergency exit</button>
    </div>
  )

  return (
    <div className="mx-auto max-w-lg">
      <PageHeader title={noQr ? 'Your answer' : 'Scan answer'} description={presentation === 'board_question' ? 'Read the question on the big screen, then choose your answer here. Nothing is submitted before you confirm; a confirmed answer is final.' : noQr ? 'Read the question on the big screen, then choose your letter here. Nothing is submitted before you confirm; a confirmed answer is final.' : single ? 'Scan the QR code of the question, then choose your letter. Nothing is submitted before you confirm; a confirmed answer is final.' : "Point at the answer QR codes and tap the one beside your answer. You confirm before anything is submitted; a confirmed answer is final."} />
      {aid && <QrProctor />}
      {over ? (
        <Card><CardBody><Result icon={Lock} tone={att.status === 'terminated' ? 'red' : 'amber'} title={att.status === 'terminated' ? 'Assessment ended' : 'Assessment finished'} text="The scanner is closed. Your confirmed answers are saved." primary={<Button icon={ClipboardList} onClick={() => navigate(`/assessments/${aid}`)}>View my answers</Button>} /></CardBody></Card>
      ) : complete ? (
        <Card><CardBody><Result icon={CheckCircle2} tone="green" title="All questions answered" text="Your confirmed answers are saved and final." primary={<Button icon={ClipboardList} onClick={() => navigate(`/assessments/${aid}`)}>View my answers</Button>} secondary={<Button variant="secondary" icon={ScanLine} onClick={() => setMore(true)}>Open the scanner</Button>} /></CardBody></Card>
      ) : unknown ? (
        <Card><CardBody><div className="flex flex-col items-center gap-3 py-16" data-testid="scan-kind-loading"><Spinner className="size-7" /><p className="text-sm text-muted">One moment…</p></div></CardBody></Card>
      ) : single ? (
        <SingleAnswer aid={aid || (locked ? String(lock.id) : null)} first={first} locked={locked} bar={bar} cameraOnly={!!session?.exam?.settings?.fullscreen} scanner={scanner} onKnown={known} onLeave={() => setLeaving(true)} onResults={() => navigate(`/assessments/${aid || lock?.id}`)}
          onAnswered={(r) => { if (r.progress.answered >= r.progress.total) { refresh(); session?.beat() } }} />
      ) : <Card>
        <CardBody>
          <AnimatePresence mode="wait">
            <motion.div key={state.phase} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
              {state.phase === 'scan' && <QrScanner key={locked ? 'locked' : 'free'} single={privacy && active.some((x) => x.qr_format === 'single')} autoStart locked={locked} privacy={privacy} qrOnly={scanner === 'qr_only'} cameraOnly={!!session?.exam?.settings?.fullscreen} assessmentId={aid || (locked ? lock.id : null)} bar={bar} intent="answer" title={privacy ? 'Choose your answer' : 'Tap the QR of your answer'} onResult={(v) => (classify(v).kind === 'question' ? setScanned({ payload: v, channel: 'camera' }) : preview(v, 'camera'))} hint="The camera highlights every answer QR it sees. Tap the one beside your chosen answer; you confirm before anything is submitted." />}
              {(state.phase === 'loading' || state.phase === 'submitting') && <div className="flex flex-col items-center gap-3 py-16"><Spinner className="size-7" /><p className="text-sm text-muted">{state.phase === 'loading' ? 'Checking the QR code…' : 'Submitting your answer…'}</p></div>}
              {state.phase === 'confirm' && (
                <div className="space-y-5">
                  <div>
                    <p className="text-xs font-medium uppercase tracking-wider text-faint">{p.assessment.title}{p.assessment.session_label ? ` · ${p.assessment.session_label}` : ''}</p>
                    <p className="mt-1 text-[13px] font-semibold text-brand-600 dark:text-brand-300">Question {p.question.number} of {p.question.total}</p>
                    {p.question.text ? <p className="mt-1 text-[16px] font-semibold leading-snug">{p.question.text}</p> : <p className="mt-1 text-[14px] text-muted">Compare the number and the letter with the big screen.</p>}
                  </div>
                  <div className="flex items-center gap-3 rounded-xl border-2 border-brand-500 bg-brand-50/60 p-4 dark:bg-brand-500/10">
                    <span className="grid size-11 shrink-0 place-items-center rounded-xl bg-brand-600 text-lg font-semibold text-white">{p.option.letter}</span>
                    <div className="min-w-0"><p className="text-xs text-muted">Your selected answer</p><p className="break-words text-[15px] font-semibold">{p.option.text ? `${p.option.letter} — ${p.option.text}` : `Option ${p.option.letter}`}</p></div>
                  </div>
                  {p.rescan && <Callout tone="sky" icon={KeyRound} title="Authorised rescan">{p.already_answered ? <>This replaces your earlier answer <b>{p.already_answered.letter}{p.already_answered.text ? ` — ${p.already_answered.text}` : ''}</b>. </> : null}Your trainer allowed exactly one more answer for this question.</Callout>}
                  {p.timing ? <ConfirmTimed p={p} cancel={camera} submit={submit} onExpire={() => setState((s) => ({ ...s, phase: 'error', reason: 'time_up', message: `Time is up for question ${p.question.number}. Nothing was submitted.` }))} /> : <>
                    <Callout tone="amber" icon={Lock} title="Your confirmed answer is final">Check the question number and the letter above. Cancel to go back to the camera without recording anything.</Callout>
                    <ConfirmButtons cancel={camera} submit={submit} letter={p.option.letter} />
                  </>}
                </div>
              )}
              {state.phase === 'locked' && (
                <Result icon={Lock} tone="amber" title={`Question ${p.question.number} already answered`} text={`You submitted ${p.already_answered.letter}${p.already_answered.text ? ` · “${p.already_answered.text}”` : ''} at ${fmtTime(p.already_answered.submitted_at)}. Answers cannot be changed. If you submitted the wrong code by mistake, ask your trainer for one rescan.`}
                  primary={<Button icon={ScanLine} onClick={camera}>Scan another question</Button>}
                  secondary={<Button variant="secondary" icon={KeyRound} onClick={() => setAsking({ id: p.question.id, number: p.question.number, your_answer: p.already_answered })}>Request rescan</Button>} />
              )}
              {state.phase === 'done' && (
                <Result icon={CheckCircle2} tone="green" title={state.result.replaced ? 'Answer replaced' : 'Answer submitted'} text={`Question ${state.result.question_number}: ${state.result.option.letter}${state.result.option.text ? ` · “${state.result.option.text}”` : ''} recorded at ${fmtTime(state.result.submitted_at)}. This answer is final.`}
                  extra={<div className="mx-auto mt-4 max-w-xs"><div className="mb-1 flex justify-between text-xs text-muted"><span>{state.result.assessment.title}</span><span className="tabular">{state.result.progress.answered}/{state.result.progress.total}</span></div><Progress value={(100 * state.result.progress.answered) / state.result.progress.total} tone="green" /></div>}
                  primary={state.result.progress.answered < state.result.progress.total ? <Button icon={ScanLine} onClick={camera}>Next question</Button> : null}
                  secondary={locked && auto ? null : <Button variant="secondary" icon={ClipboardList} onClick={() => navigate(`/assessments/${state.result.assessment.id}`)}>View my answers</Button>} />
              )}
              {state.phase === 'error' && (state.reason === 'time_up' ? <Result icon={TimerOff} tone="red" title="Time’s up" text={state.message} primary={<Button icon={ScanLine} onClick={camera}>Back to camera</Button>} />
                : state.reason === 'not_started' ? <Result icon={Hourglass} tone="amber" title="Not started yet" text={state.message} primary={<Button icon={ScanLine} onClick={camera}>Back to camera</Button>} />
                : <Result icon={XCircle} tone="red" title="Not submitted" text={state.message} primary={<Button icon={ScanLine} onClick={camera}>Back to camera</Button>} />)}
            </motion.div>
          </AnimatePresence>
          {locked && state.phase !== 'scan' && <div className="mt-4 text-center"><button type="button" className="text-[13px] font-medium text-muted underline underline-offset-2" onClick={() => setLeaving(true)} data-testid="leave-assessment">Emergency exit</button></div>}
        </CardBody>
      </Card>}
      <LeaveDialog open={leaving} onClose={() => setLeaving(false)} aid={aid || lock?.id} mode="qr" started={!!att} onLeft={async () => { await refresh(); navigate(`/assessments/${aid || lock?.id}`, { replace: true }) }} />
      <RequestRescanDialog open={!!asking} question={asking} onClose={() => setAsking(null)} />
    </div>
  )
}

function ConfirmButtons({ cancel, submit, letter, disabled }) {
  return <div className="grid grid-cols-2 gap-2"><Button variant="secondary" size="lg" icon={X} onClick={cancel}>Cancel</Button><Button size="lg" onClick={submit} icon={CheckCircle2} disabled={disabled}>Confirm answer {letter}</Button></div>
}

function Result({ icon: Icon, tone, title, text, extra, primary, secondary }) {
  const cls = { green: 'bg-emerald-100 text-emerald-600 dark:bg-emerald-500/15', red: 'bg-rose-100 text-rose-600 dark:bg-rose-500/15', amber: 'bg-amber-100 text-amber-600 dark:bg-amber-500/15' }[tone]
  return (
    <div className="py-6 text-center">
      <motion.div initial={{ scale: 0.4 }} animate={{ scale: 1 }} transition={{ type: 'spring', bounce: 0.5 }} className={`mx-auto grid size-16 place-items-center rounded-full ${cls}`}><Icon className="size-8" /></motion.div>
      <h3 className="mt-4 text-lg font-semibold">{title}</h3>
      <p className="mx-auto mt-1 max-w-sm text-[13.5px] text-muted">{text}</p>
      {extra}
      <div className="mt-6 flex flex-wrap justify-center gap-2">{secondary}{primary}</div>
    </div>
  )
}

/** Confirm step for a timed question (or an individual rescan window): the server-synced countdown; confirming
 *  locks at 00:00 and the server rejects anything later anyway. */
function ConfirmTimed({ p, cancel, submit, onExpire }) {
  const remaining = useCountdown(p.timing.closes_at, { onExpire })
  return (
    <>
      <div className="flex items-center gap-4 rounded-xl border border-line bg-subtle/50 p-3">
        <CountdownRing totalMs={p.timing.duration_s * 1000} remainingMs={remaining} phase={remaining === 0 ? 'ended' : 'running'} size={96} label="" />
        <p className="text-[13px] text-muted">{p.timing.individual ? 'Your rescan window' : 'Time left'}: confirm before <b className="text-fg">00:00</b>. <b className="text-fg">Your confirmed answer is final.</b> Cancel returns to the camera without recording anything.</p>
      </div>
      <ConfirmButtons cancel={cancel} submit={submit} letter={p.option.letter} disabled={remaining === 0} />
    </>
  )
}
