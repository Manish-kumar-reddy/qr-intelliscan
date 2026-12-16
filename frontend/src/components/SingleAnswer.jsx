import { useCallback, useEffect, useRef, useState } from 'react'
import { CheckCircle2, EyeOff, Hourglass, KeyRound, Lock, ScanLine, TimerOff, XCircle } from 'lucide-react'
import { cn, fmtTime } from '../lib/utils'
import { fmtDuration, timedApi, useCountdown, useServerPoll } from '../lib/serverClock'
import { useLive } from '../lib/live'
import { lettersKey, revealed, screenFor, stillOpen } from '../lib/singleQr'
import { useExamCamera } from '../lib/camera'
import { useQrSession } from '../lib/qrSession'
import { CameraStrip, ScanCameraConsent } from './ExamCamera'
import { CountdownRing } from './timer'
import { QrScanner } from './QrScanner'
import { RequestRescanDialog } from './sessions'
import { Button, Callout, Card, CardBody, Progress, Spinner } from './ui/primitives'

const ERR_MS = 4000
const DONE_MS = 3000

/**
 * Answering with one QR code per question. The phone never shows the camera picture, the question or an answer text:
 *   scanner  ->  letters  ->  confirm  ->  waiting screen  ->  scanner again when the next question starts.
 * Scanning only opens the question. One answer is sent, after a letter was chosen and confirmed. The server decides
 * what is open; this page asks it on every change, and every few seconds in case a message was lost.
 * "Scan first, reveal later":  scanner  ->  ready (nothing about the question)  ->  the trainer reveals  ->  letters.
 * The rear camera stops with the scanner. With front-camera proctoring the front camera runs at all other times.
 */
export function SingleAnswer({ aid, first, locked, bar, cameraOnly, scanner = 'privacy', onKnown, onAnswered, onLeave, onResults }) {
  const { subscribe, connected } = useLive()
  const st = useServerPoll(aid ? `/api/assessments/scan/status?assessment_id=${aid}` : null, { interval: connected ? 10000 : 3000 })
  const { reload, setData } = st
  const s = aid ? st.data : null
  const [view, setView] = useState({ phase: 'idle' })          // idle | opening | choose | submitting | done | error
  const [letter, setLetter] = useState(null)
  const [note, setNote] = useState(null)                       // what happened to the question before
  const [asking, setAsking] = useState(null)
  const busy = useRef(false)
  const { p } = useQrSession()

  useEffect(() => subscribe((m) => { if (['question', 'attempt', 'assessment_started'].includes(m.type) || m.type?.startsWith('rescan')) reload() }), [subscribe, reload])
  const later = useRef(null)
  const soon = useCallback(() => {                        // not every phone at once, and one waiting reload at most
    if (!later.current) later.current = setTimeout(() => { later.current = null; reload() }, 300 + Math.random() * 600)
  }, [reload])
  useEffect(() => () => clearTimeout(later.current), [])
  // Letters closed because their time ran out. Until the server's next answer, the old state still offers them, and
  // opening them again (with a time already over) closed them again at once: an endless loop of reloads.
  const [closed, setClosed] = useState(null)
  const closesAt = s?.timed ? s.current?.closes_at || s.next?.opens_at : null
  useCountdown(closesAt, { onExpire: soon })

  const open = useCallback(async (payload, channel) => {
    if (busy.current) return
    busy.current = true
    setLetter(null); setNote(null)
    setView({ phase: 'opening' })
    try {
      const q = await timedApi('/api/assessments/scan/question', { method: 'POST', body: { payload, assessment_id: aid ? Number(aid) : null } })
      onKnown(String(q.assessment.id))
      if (q.ready) {                                           // "scan first": known, the letters follow after the reveal
        if (navigator.vibrate) navigator.vibrate([40, 60, 40])
        setData((d) => d && d.current?.id === q.question.id ? { ...d, current: { ...d.current, ready: true } } : d)
        setView({ phase: 'idle' })
        reload()
      } else if (q.answer_pass) setView({ phase: 'choose', q, channel })
      else { setView({ phase: 'error', title: `Question ${q.question.number} already answered`, message: `You answered ${q.already_answered.letter}. Answers cannot be changed.` }); reload() }
    } catch (e) {
      if (e.data?.reason === 'camera_consent') { setAskCamera(true); setView({ phase: 'idle' }) } else setView({ phase: 'error', title: 'Not opened', message: e.message })
      reload()
    } finally { busy.current = false }
  }, [aid, onKnown, reload, setData])
  useEffect(() => { if (first) open(first.payload, first.channel) }, [first]) // eslint-disable-line react-hooks/exhaustive-deps

  const submit = async () => {
    if (busy.current || view.phase !== 'choose' || !letter) return            // one request per confirmation
    busy.current = true
    setView((v) => ({ ...v, phase: 'submitting' }))
    try {
      const r = await timedApi('/api/assessments/scan/answer', { method: 'POST', body: { answer_pass: q.answer_pass, letter, channel: view.channel } })
      if (navigator.vibrate) navigator.vibrate([40, 60, 40])
      // Known at once, without waiting for the next state from the server.
      setData((d) => d && { ...d, rescan: null, answer: null, answered: r.progress.answered, current: d.current && { ...d.current, answered: d.current.answered || d.current.id === r.question_id },
        last_answer: { question_id: r.question_id, number: r.question_number, letter: r.option.letter, submitted_at: r.submitted_at } })
      setView({ phase: 'done', r })
      onAnswered(r)
      reload()
    } catch (e) {
      const again = !e.status || e.status >= 500                               // no answer from the server: the choice is kept
      // The first try did arrive, only its reply was lost: the waiting screen shows the stored answer.
      if (view.problem && e.data?.reason === 'duplicate') setView({ phase: 'idle' })
      else setView((v) => (again ? { ...v, phase: 'choose', problem: 'Not sent yet. Check your connection and confirm again.' } : { phase: 'error', title: e.data?.reason === 'time_up' ? 'Time’s up' : 'Not submitted', message: e.message }))
      reload()
    } finally { busy.current = false }
  }

  const back = () => { setLetter(null); setView({ phase: 'idle' }) }
  const missed = (n) => { setClosed(lettersKey(view.q)); setLetter(null); setView({ phase: 'idle' }); setNote(`Time is up for question ${n}. Nothing was submitted.`); soon() }
  // The trainer ended the question, or the next one runs: leave the old letters.
  const gone = view.phase === 'choose' && !stillOpen(view.q, s)
  const screen = screenFor(s, aid)
  // After the reveal the server sends the permission to answer with the state. The newest one is always used.
  const offered = screen === 'answer' ? revealed(s) : null
  const given = offered && lettersKey(offered) !== closed ? offered : null
  const fresh = view.fixed && given?.question.id === view.q?.question.id ? given : view.q
  // The trainer may add or take away time while the letters are on the screen.
  const q = fresh?.timing && !fresh.rescan && s?.current?.id === fresh.question.id && s.current.closes_at ? { ...fresh, timing: { ...fresh.timing, closes_at: s.current.closes_at, duration_s: s.current.duration_s } } : fresh
  useEffect(() => { if (view.phase === 'idle' && given) { setLetter(null); setNote(null); setView({ phase: 'choose', q: given, channel: 'camera', fixed: true }) } }, [view.phase, !given, given?.question.id]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (gone) missed(view.q.question.number) }, [gone]) // eslint-disable-line react-hooks/exhaustive-deps
  const timed = !!s?.timed
  useEffect(() => {
    if (view.phase !== 'error' && view.phase !== 'done') return undefined
    const t = setTimeout(back, view.phase === 'error' ? ERR_MS : timed ? 0 : DONE_MS)        // with a timer the waiting screen says it
    return () => clearTimeout(t)
  }, [view.phase, timed])

  // ---- front camera after scanning (optional, "scan first" only)
  const exam = p && Number(aid) === p.aid ? p.exam : null
  const cfg = exam?.settings?.camera || null
  const filmed = !!cfg && !exam.camera_exempt && p.running && !exam.complete
  const agreed = !!exam?.attempt?.camera_agreed
  const [askCamera, setAskCamera] = useState(false)            // the server asked for it before this page knew
  const [joining, setJoining] = useState(false)
  const scanning = view.phase === 'opening' || (['idle', 'error'].includes(view.phase) && ['scan', 'loading'].includes(screen))
  const noQr = s?.presentation === 'projector'            // projector assessment: no code, the camera notice comes first
  const settling = ['scan_first', 'projector'].includes(s?.presentation) && !exam && !p?.error           // first know whether a camera notice is needed
  const consent = filmed && !agreed && (scanning || askCamera || noQr) && !['opening', 'error'].includes(view.phase) && screen !== 'loading'
  const filming = filmed && agreed && !scanning && !['before', 'ended', 'finished'].includes(screen)
  const cam = useExamCamera({ aid: Number(aid), on: filming, cfg, report: filming ? p.report : null, onStatus: p?.setCamera })
  useEffect(() => { if (filmed && agreed && scanning) p.setCamera({ state: 'scanning', faces: null }) }, [filmed, agreed, scanning]) // eslint-disable-line react-hooks/exhaustive-deps
  const agree = async () => {
    setJoining(true)
    const r = await p.join({ cameraConsent: true })
    setJoining(false)
    if (r) setAskCamera(false)
  }
  useEffect(() => { if (screen === 'scan' && s?.current) setNote(null) }, [screen, s?.current?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const exit = locked && <div className="mt-5 text-center"><button type="button" className="text-[13px] font-medium text-muted underline underline-offset-2" onClick={onLeave} data-testid="leave-assessment">Emergency exit</button></div>
  let body
  if (consent) body = <ScanCameraConsent camera={cfg} busy={joining} error={p.error?.message} onAgree={agree} />
  else if (view.phase === 'opening' || (view.phase === 'idle' && (screen === 'loading' || (settling && screen === 'scan')))) body = st.error && !s ? <Info icon={XCircle} tone="red" title="Not loaded" text={st.error.message} action={<Button onClick={reload}>Try again</Button>} /> : <Busy text={view.phase === 'opening' ? 'Opening the question…' : 'One moment…'} />
  else if (view.phase === 'choose' || view.phase === 'submitting') body = <Letters view={{ ...view, q }} letter={letter} setLetter={setLetter} submit={submit} back={back} untimed={!!s?.untimed} onExpire={() => view.phase === 'choose' && missed(view.q.question.number)} />
  else if (view.phase === 'error') body = <Info icon={XCircle} tone="red" title={view.title} text={view.message} action={<Button icon={ScanLine} onClick={back}>Continue</Button>} />
  else if (view.phase === 'done') body = <Info icon={CheckCircle2} tone="green" title={view.r.replaced ? 'Answer replaced' : 'Answer submitted'} text={`Question ${view.r.question_number}: ${view.r.option.letter}. This answer is final.`} extra={<Done s={view.r.progress} />}
    action={timed || view.r.progress.answered >= view.r.progress.total ? null : <Button icon={ScanLine} onClick={back}>Next question</Button>} />
  else if (screen === 'answer' && !offered) body = <Busy text="One moment…" />
  else if (screen === 'answer') body = <Waiting s={s} screen="wait" note={note} onRescan={setAsking} onResults={onResults} />
  else if (screen === 'ready') body = <div data-testid="ready"><Info icon={CheckCircle2} tone="green" title={`Question ${s.current.number}: you are ready`} text="Your scan is recorded. Keep this page open. The letters appear here as soon as your trainer reveals the question on the big screen." extra={<Done s={s} />} /></div>
  else if (screen === 'missed') body = <div data-testid="missed"><Info icon={EyeOff} tone="amber" title={`Question ${s.current.number} was not scanned in time`} text="Scanning ended when the question was revealed, so you cannot answer it. Please wait: the scanner opens by itself for the next question." extra={<Done s={s} />} /></div>
  else if (screen === 'scan') {
    return (
      <Card><CardBody>
        <QrScanner key={`${locked}-${s?.current?.id || 'free'}`} autoStart locked={locked} privacy={scanner !== 'normal'} qrOnly={scanner === 'qr_only'} single cameraOnly={cameraOnly} assessmentId={aid} intent="answer" title="Scan the question"
          bar={<>{s?.rescan ? <Chip>Rescan of question {s.rescan.question} allowed</Chip> : s?.current && <Chip>{s.current.phase === 'scanning' ? `Question ${s.current.number}` : <Left s={s} />}</Chip>}{bar}</>}
          onResult={(v) => open(v, 'camera')} hint="Point the camera at the QR code on the big screen. Scanning does not submit anything; you choose your answer afterwards." />
        {exit}
      </CardBody></Card>
    )
  } else body = <Waiting s={s} screen={screen} note={note} onRescan={setAsking} onResults={onResults} />
  return (
    <>
      <Card data-testid="single-answer" data-screen={view.phase === 'idle' ? screen : view.phase}><CardBody>{filming && <CameraStrip cam={cam} />}{body}{exit}</CardBody></Card>
      <RequestRescanDialog open={!!asking} question={asking} onClose={() => setAsking(null)} onDone={reload} />
    </>
  )
}

const Chip = ({ children }) => <span className="rounded-full bg-black/55 px-3 py-1.5 text-[13px] font-semibold ring-1 ring-white/25" data-lens-ui data-testid="lens-question">{children}</span>
const Busy = ({ text }) => <div className="flex flex-col items-center gap-3 py-16"><Spinner className="size-7" /><p className="text-sm text-muted">{text}</p></div>
const Done = ({ s }) => <div className="mx-auto mt-4 max-w-xs"><div className="mb-1 flex justify-between text-xs text-muted"><span>Answered</span><span className="tabular">{s.answered}/{s.total}</span></div><Progress value={(100 * s.answered) / (s.total || 1)} tone="green" /></div>

function Left({ s }) {
  const ms = useCountdown(s.current.closes_at)
  return <>Question {s.current.number} · <span className="tabular">{fmtDuration(Math.ceil((ms ?? 0) / 1000))}</span></>
}

function Info({ icon: Icon, tone, title, text, extra, action }) {
  const cls = { green: 'bg-emerald-100 text-emerald-600 dark:bg-emerald-500/15', red: 'bg-rose-100 text-rose-600 dark:bg-rose-500/15', amber: 'bg-amber-100 text-amber-600 dark:bg-amber-500/15', brand: 'bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-300' }[tone]
  return (
    <div className="py-6 text-center" role="status">
      <div className={cn('mx-auto grid size-16 place-items-center rounded-full', cls)}><Icon className="size-8" /></div>
      <h3 className="mt-4 text-lg font-semibold">{title}</h3>
      {text && <p className="mx-auto mt-1 max-w-sm text-[13.5px] text-muted">{text}</p>}
      {extra}
      {action && <div className="mt-6 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  )
}

/** Only letters: choose one, then confirm it. */
function Letters({ view, letter, setLetter, submit, back, onExpire, untimed }) {
  const { q, phase, problem } = view
  const remaining = useCountdown(q.timing?.closes_at, { onExpire })
  const sending = phase === 'submitting'
  const over = !!q.timing && remaining === 0
  return (
    <div className="space-y-5" data-testid="choose-letter">
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="text-lg font-semibold">Question {q.question.number} of {q.question.total}</p>
          <p className="text-[13.5px] text-muted">Read the question and the answers on the big screen. Then choose your letter.</p>
        </div>
        {q.timing && !untimed && <CountdownRing totalMs={q.timing.duration_s * 1000} remainingMs={remaining} phase={over ? 'ended' : 'running'} size={84} label="" />}
      </div>
      {q.rescan && <Callout tone="sky" icon={KeyRound} title="Authorised rescan">{q.already_answered ? <>This replaces your earlier answer <b>{q.already_answered.letter}</b>. </> : null}Your trainer allowed exactly one more answer for this question.</Callout>}
      <div className={cn('grid gap-3', q.letters.length > 4 ? 'grid-cols-3' : 'grid-cols-2')} role="radiogroup" aria-label="Your answer">
        {q.letters.map((l) => (
          <button key={l} type="button" role="radio" aria-checked={letter === l} aria-label={`Answer ${l}`} disabled={sending || over} onClick={() => setLetter(l)} data-testid={`letter-${l}`}
            className={cn('grid h-20 place-items-center rounded-2xl border-2 text-3xl font-bold transition active:scale-95 disabled:opacity-50', letter === l ? 'border-brand-600 bg-brand-600 text-white shadow-lg' : 'border-line bg-surface hover:border-brand-400')}>{l}</button>
        ))}
      </div>
      {problem && <Callout tone="amber" title={problem} />}
      <Button size="lg" className="w-full" icon={CheckCircle2} disabled={!letter || over} loading={sending} onClick={submit} data-testid="confirm-letter">{letter ? `Confirm answer ${letter}` : 'Choose a letter'}</Button>
      <p className="flex items-center justify-center gap-1.5 text-center text-[12.5px] text-muted"><Lock className="size-3.5" />A confirmed answer is final.</p>
      {!sending && !view.fixed && <div className="text-center"><button type="button" className="text-[13px] font-medium text-muted underline underline-offset-2" onClick={back}>Scan again</button></div>}
    </div>
  )
}

function Waiting({ s, screen, note, onRescan, onResults }) {
  const left = useCountdown(s.next?.opens_at)
  const a = s.last_answer
  const cur = s.current?.answered && a && a.number === s.current.number
  const next = s.next ? (s.presentation === 'projector' ? `Your letters appear here by themselves when your trainer starts question ${s.next.number}. Keep this page open.`
    : s.auto && left ? `Question ${s.next.number} opens in ${fmtDuration(Math.ceil(left / 1000))}. The scanner opens by itself.` : `The scanner opens by itself when question ${s.next.number} starts.`) : 'This was the last question. Please wait until your trainer ends the assessment.'
  const t = { before: ['brand', Hourglass, 'Not started yet', 'Keep this page open. The scanner opens by itself when the first question starts.'],
    ended: ['green', CheckCircle2, 'Assessment ended', `You answered ${s.answered} of ${s.total} questions. Your answers are saved.`],
    finished: ['green', CheckCircle2, 'All questions answered', 'Your confirmed answers are saved and final.'] }[screen]
    || (cur ? ['green', CheckCircle2, 'Answer submitted', `Question ${a.number}: ${a.letter}, recorded at ${fmtTime(a.submitted_at)}. This answer is final.`] : note ? ['amber', TimerOff, 'Time’s up', note] : ['brand', Hourglass, 'Waiting for the next question', null])
  return (
    <div data-testid="waiting">
      <Info icon={t[1]} tone={t[0]} title={t[2]} text={t[3]} extra={<>
        {screen === 'wait' && <p className="mx-auto mt-3 max-w-sm text-[14px] font-medium" data-testid="next-info">{next}</p>}
        <Done s={s} />
      </>} action={['ended', 'finished'].includes(screen) ? <Button onClick={onResults}>View my answers</Button> : null} />
      {screen === 'wait' && a && <div className="text-center"><button type="button" className="text-[13px] font-medium text-muted underline underline-offset-2" onClick={() => onRescan({ id: a.question_id, number: a.number, your_answer: { letter: a.letter } })}>Question {a.number}: wrong letter? Ask for a rescan</button></div>}
    </div>
  )
}
