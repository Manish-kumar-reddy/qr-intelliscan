import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { CheckCircle2, ClipboardList, Hourglass, Lock, ScanLine, TimerOff, XCircle } from 'lucide-react'
import { timedApi, useCountdown } from '../lib/serverClock'
import { CountdownRing } from '../components/timer'
import { fmtTime } from '../lib/utils'
import { Button, Callout, Card, CardBody, PageHeader, Progress, Spinner } from '../components/ui/primitives'
import { QrScanner } from '../components/QrScanner'

/** Student answer submission: scan with the in-app camera, or open an option QR with the phone camera (/a/:token). */
export default function ScanAnswer() {
  const { token } = useParams()
  const navigate = useNavigate()
  const [state, setState] = useState(token ? { phase: 'loading' } : { phase: 'scan' })

  const preview = async (payload, channel) => {
    setState({ phase: 'loading' })
    try {
      const p = await timedApi('/api/assessments/scan/preview', { params: { payload } })
      setState({ phase: p.already_answered ? 'locked' : 'confirm', preview: p, payload, channel })
    } catch (e) { setState({ phase: 'error', message: e.message, reason: e.data?.reason }) }
  }

  useEffect(() => { if (token) preview(token, 'link') }, [token]) // eslint-disable-line react-hooks/exhaustive-deps

  const submit = async () => {
    setState((s) => ({ ...s, phase: 'submitting' }))
    try {
      const r = await timedApi('/api/assessments/scan', { method: 'POST', body: { qr_payload: state.payload, channel: state.channel } })
      if (navigator.vibrate) navigator.vibrate([40, 60, 40])
      setState({ phase: 'done', result: r })
    } catch (e) { setState({ phase: 'error', message: e.message, reason: e.data?.reason }) }
  }

  const again = () => { if (token) navigate('/scan', { replace: true }); setState({ phase: 'scan' }) }
  const p = state.preview

  return (
    <div className="mx-auto max-w-lg">
      <PageHeader title="Scan answer" description="Scan the QR code beside the option you choose. Your first submission for each question is final." />
      <Card>
        <CardBody>
          <AnimatePresence mode="wait">
            <motion.div key={state.phase} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
              {state.phase === 'scan' && <QrScanner onResult={(v) => preview(v, 'camera')} hint="Point at the QR beside your chosen answer" />}
              {(state.phase === 'loading' || state.phase === 'submitting') && <div className="flex flex-col items-center gap-3 py-16"><Spinner className="size-7" /><p className="text-sm text-muted">{state.phase === 'loading' ? 'Reading QR code…' : 'Submitting your answer…'}</p></div>}
              {state.phase === 'confirm' && (
                <div className="space-y-5">
                  <div>
                    <p className="text-xs font-medium uppercase tracking-wider text-faint">{p.assessment.title} · Question {p.question.number} of {p.question.total}</p>
                    <p className="mt-1.5 text-[16px] font-semibold leading-snug">{p.question.text}</p>
                  </div>
                  <div className="flex items-center gap-3 rounded-xl border-2 border-brand-500 bg-brand-50/60 p-4 dark:bg-brand-500/10">
                    <span className="grid size-10 place-items-center rounded-xl bg-brand-600 text-lg font-semibold text-white">{p.option.letter}</span>
                    <div><p className="text-xs text-muted">Your selected answer</p><p className="text-[15px] font-semibold">{p.option.text}</p></div>
                  </div>
                  {p.timing ? <ConfirmTimed p={p} again={again} submit={submit} onExpire={() => setState((s) => ({ ...s, phase: 'error', reason: 'time_up', message: `Time is up for question ${p.question.number}. Answers for it are closed.` }))} /> : <>
                    <Callout tone="amber" icon={Lock}>Once submitted, this answer cannot be changed.</Callout>
                    <div className="grid grid-cols-2 gap-2"><Button variant="secondary" size="lg" onClick={again}>Rescan</Button><Button size="lg" onClick={submit} icon={CheckCircle2}>Submit {p.option.letter}</Button></div>
                  </>}
                </div>
              )}
              {state.phase === 'locked' && (
                <Result icon={Lock} tone="amber" title={`Question ${p.question.number} already answered`} text={`You submitted ${p.already_answered.letter} · “${p.already_answered.text}” at ${fmtTime(p.already_answered.submitted_at)}. Answers cannot be changed.`} onAgain={again} />
              )}
              {state.phase === 'done' && (
                <Result icon={CheckCircle2} tone="green" title="Answer submitted" text={`Question ${state.result.question_number}: ${state.result.option.letter} · “${state.result.option.text}” recorded at ${fmtTime(state.result.submitted_at)}.`} onAgain={again}
                  extra={<div className="mx-auto mt-4 max-w-xs"><div className="mb-1 flex justify-between text-xs text-muted"><span>{state.result.assessment.title}</span><span className="tabular">{state.result.progress.answered}/{state.result.progress.total}</span></div><Progress value={(100 * state.result.progress.answered) / state.result.progress.total} tone="green" /></div>}
                  secondary={<Button variant="ghost" icon={ClipboardList} onClick={() => navigate(`/assessments/${state.result.assessment.id}`)}>View progress</Button>} />
              )}
              {state.phase === 'error' && (state.reason === 'time_up' ? <Result icon={TimerOff} tone="red" title="Time’s up" text={state.message} onAgain={again} />
                : state.reason === 'not_started' ? <Result icon={Hourglass} tone="amber" title="Not started yet" text={state.message} onAgain={again} />
                : <Result icon={XCircle} tone="red" title="Could not submit" text={state.message} onAgain={again} />)}
            </motion.div>
          </AnimatePresence>
        </CardBody>
      </Card>
    </div>
  )
}

function Result({ icon: Icon, tone, title, text, onAgain, extra, secondary }) {
  const cls = { green: 'bg-emerald-100 text-emerald-600 dark:bg-emerald-500/15', red: 'bg-rose-100 text-rose-600 dark:bg-rose-500/15', amber: 'bg-amber-100 text-amber-600 dark:bg-amber-500/15' }[tone]
  return (
    <div className="py-6 text-center">
      <motion.div initial={{ scale: 0.4 }} animate={{ scale: 1 }} transition={{ type: 'spring', bounce: 0.5 }} className={`mx-auto grid size-16 place-items-center rounded-full ${cls}`}><Icon className="size-8" /></motion.div>
      <h3 className="mt-4 text-lg font-semibold">{title}</h3>
      <p className="mx-auto mt-1 max-w-sm text-[13.5px] text-muted">{text}</p>
      {extra}
      <div className="mt-6 flex justify-center gap-2">{secondary}<Button icon={ScanLine} onClick={onAgain}>Scan next answer</Button></div>
    </div>
  )
}

/** Confirm step for a live timed question: the same server-synced countdown, and submit locks at 00:00. */
function ConfirmTimed({ p, again, submit, onExpire }) {
  const remaining = useCountdown(p.timing.closes_at, { onExpire })
  return (
    <>
      <div className="flex items-center gap-4 rounded-xl border border-line bg-subtle/50 p-3">
        <CountdownRing totalMs={p.timing.duration_s * 1000} remainingMs={remaining} phase={remaining === 0 ? 'ended' : 'running'} size={96} label="" />
        <p className="text-[13px] text-muted">Submit before the timer reaches <b className="text-fg">00:00</b>. Once submitted, this answer cannot be changed.</p>
      </div>
      <div className="grid grid-cols-2 gap-2"><Button variant="secondary" size="lg" onClick={again}>Rescan</Button><Button size="lg" onClick={submit} icon={CheckCircle2} disabled={remaining === 0}>Submit {p.option.letter}</Button></div>
    </>
  )
}
