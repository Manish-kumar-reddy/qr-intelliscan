import { useEffect, useMemo, useRef, useState } from 'react'
import { CheckCircle2, Clock3, Hourglass } from 'lucide-react'
import { cn, fmtDateTime } from '../lib/utils'
import { noCode } from '../lib/singleQr'
import { serverNow, useCountdown } from '../lib/serverClock'
import { Badge } from './ui/primitives'
import { BrandLogo } from './Brand'
import { CountdownRing } from './timer'
import { QrArena, useAnswerLayout } from './QrArena'
import { ScanStage, SingleQrStage } from './SingleQrStage'

const STATUS = { scanning: ['amber', 'Scan now'], running: ['brand', 'Answers open'], open: ['brand', 'Answers open'], ended: ['gray', 'Closed'] }

/** Only the ring is drawn again and again, not the whole stage. every: a slower clock for the small preview. */
function Ring({ closesAt, seconds, phase, size, every }) {
  const left = useCountdown(phase === 'running' ? closesAt : null, { every })
  return <CountdownRing totalMs={seconds * 1000} remainingMs={left} phase={phase} size={size} />
}

/** True from the deadline on, without waiting for the server's next answer. */
export function useTimeUp(closesAt, onTimeUp) {
  const [over, setOver] = useState(false)
  const cb = useRef(onTimeUp)
  cb.current = onTimeUp
  useEffect(() => {
    if (!closesAt) { setOver(false); return undefined }
    const left = () => Date.parse(closesAt) - serverNow()
    setOver(left() <= 0)
    if (left() <= 0) return undefined
    let t
    const wait = () => { const ms = left(); if (ms <= 0) { setOver(true); cb.current?.() } else t = setTimeout(wait, Math.min(ms + 5, 30000)) }
    wait()
    return () => clearTimeout(t)
  }, [closesAt])
  return over
}

/**
 * What the projector shows, drawn from the server's presentation data. The projector window and the trainer's small
 * preview use this same component with the same data, so they cannot differ.
 */
export function ProjectorStage({ p, every, onTimeUp, className }) {
  const [layoutMode] = useAnswerLayout()
  const q = p.question
  const timeUp = useTimeUp(q?.phase === 'running' ? q.closes_at : null, onTimeUp)
  const phase = q?.phase === 'running' && timeUp ? 'ended' : q?.phase
  const single = p.format === 'single'
  const first = p.presentation === 'scan_first'
  const noQr = noCode(p.presentation)                   // no code at all
  const board = p.presentation === 'board_question'     // the answers are on the phones; released, only the right one here
  const options = useMemo(() => (q?.options || []).map((o) => ({ ...o, letter: o.letter ?? '✓', id: `${q.number}${o.letter ?? 'ok'}`, qr_image: o.image })), [q?.number, JSON.stringify(q?.options)]) // eslint-disable-line react-hooks/exhaustive-deps
  const [tone, label] = phase === 'scanning' && noQr ? ['amber', 'Get ready'] : STATUS[phase] || []
  const open = phase === 'running' || phase === 'open'
  const Screen = single ? SingleQrStage : QrArena
  return (
    <div className={cn('flex size-full flex-col overflow-hidden bg-canvas text-fg', className)} data-testid="projector-stage" data-phase={phase || (p.state === 'ended' ? 'over' : 'waiting')} data-question={q?.number || ''}>
      <div className="flex shrink-0 items-center gap-4 border-b border-line px-5 py-2.5">
        <BrandLogo className="h-7 shrink-0" fallbackText={false} />
        <p className="min-w-0 flex-1 truncate text-[17px] font-semibold" data-testid="projector-title">{p.title}</p>
        {q && <span className="shrink-0 text-[15px] font-medium tabular text-muted">Question {q.number} of {p.total}</span>}
        {label && <Badge tone={tone} dot={open}>{label}</Badge>}
      </div>
      <div className="min-h-0 flex-1 p-3">
        {!q ? <Waiting p={p} /> : phase === 'scanning' ? <ScanStage number={q.number} total={p.total} code={{ image: q.code }} ready={null} noCode={noQr} /> : (
          <Screen key={q.number}
            {...(single ? { code: q.code && { image: q.code }, noCode: first || noQr } : { layoutMode })}
            options={options}
            renderTimer={q.duration_s && !p.untimed ? (size) => <Ring closesAt={q.closes_at} seconds={q.duration_s} phase={phase} size={size} every={every} /> : null}
            eyebrow={`Question ${q.number} / ${p.total}`}
            question={q.text}
            instructions={q.answer_shown ? 'The correct answer is marked' : !open ? (p.untimed ? 'Answers for this question are closed' : 'Time’s up — answers for this question are closed') : board ? 'Choose your answer on your phone' : first || noQr ? 'Choose your letter on your phone' : single ? 'Scan the code, then choose your letter on your phone' : 'Scan the QR beside your answer now · first scan is final'}
            locked={open ? null : 'Closed'}
            reveal={q.answer_shown}
          />
        )}
      </div>
    </div>
  )
}

function Waiting({ p }) {
  const ended = p.state === 'ended'
  const Icon = ended ? CheckCircle2 : p.opens_at ? Clock3 : Hourglass
  return (
    <div className="grid size-full place-items-center text-center">
      <div className="max-w-4xl px-6">
        <Icon className={cn('mx-auto size-16', ended ? 'text-emerald-500' : 'text-brand-500')} strokeWidth={1.5} />
        <h1 className="mt-6 text-[44px] font-semibold leading-tight tracking-tight [overflow-wrap:anywhere]">{p.title}</h1>
        <p className="mt-4 text-[22px] text-muted" data-testid="projector-message">{ended ? 'This assessment has ended. Thank you.' : p.opens_at ? `Starts ${fmtDateTime(p.opens_at)}` : `${p.total} question${p.total === 1 ? '' : 's'} · please wait for the first one`}</p>
      </div>
    </div>
  )
}
