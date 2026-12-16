import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ChevronRight, Eye, Play, Square, Users } from 'lucide-react'
import { toast } from 'sonner'
import { useAuth } from '../lib/auth'
import { useLive, useLiveReload } from '../lib/live'
import { followAssessment } from '../lib/mini'
import { outcome, sendSafely } from '../lib/liveControl'
import { fmtClock, fmtDuration, timedApi, useCountdown, useServerPoll } from '../lib/serverClock'
import { cn } from '../lib/utils'
import { waits } from '../lib/singleQr'
import { Badge, Button, Card, Progress } from './ui/primitives'
import { useConfirm } from './ui/dialog'
import { AdjustTime } from './timer'

const PHASE = { scanning: ['amber', 'Scanning'], running: ['brand', 'Live'], ended: ['green', 'Closed'], pending: ['gray', 'Not started'] }

function Clock({ q, onExpire, untimed }) {
  if (untimed) return <div className="shrink-0 text-center"><p className="text-[22px] font-semibold leading-none" data-testid="bar-clock">{q.phase === 'running' ? 'Open' : q.phase === 'ended' ? 'Closed' : 'Not started'}</p><p className="mt-1 text-[11px] uppercase tracking-wider text-muted">No timer</p></div>
  return <TimedClock q={q} onExpire={onExpire} />
}

function TimedClock({ q, onExpire }) {
  const left = useCountdown(q.phase === 'running' ? q.closes_at : null, { every: 200, onExpire })
  const ms = q.phase === 'running' ? left ?? 0 : q.phase === 'ended' ? 0 : q.duration_s * 1000
  const low = q.phase === 'running' && ms <= 10000
  return <div className="shrink-0 text-center"><p className={cn('text-[34px] font-semibold leading-none tabular', low ? 'text-rose-600 dark:text-rose-400' : q.phase !== 'running' && 'text-muted')} data-testid="bar-clock" role="timer">{fmtClock(ms)}</p><p className="mt-1 text-[11px] text-muted">{q.phase === 'running' ? 'remaining' : q.phase === 'ended' ? 'time is up' : 'set time'}</p></div>
}

/**
 * The running question on the Live Monitoring page: number, text, time left, how many have answered, and the controls a
 * trainer needs while watching the participants. The same server calls as on the live page, so every screen follows.
 */
export function LiveBar({ id }) {
  const navigate = useNavigate()
  const confirm = useConfirm()
  const { connected } = useLive()
  const { user } = useAuth()
  const [fast, setFast] = useState(false)
  const live = useServerPoll(`/api/assessments/${id}/live`, { interval: fast ? 1000 : connected ? 5000 : 3000 })
  const [busy, setBusy] = useState(false)
  const d = live.data
  const reload = live.reload
  useLiveReload((m) => m.type === 'stage' && m.assessment_id === Number(id), reload, 30)
  const now = d?.questions.find((q) => ['running', 'scanning'].includes(q.phase))
  useEffect(() => { setFast(!!now); if (now) followAssessment(user.id, id) }, [now, user.id, id])
  const onExpire = useCallback(() => { setTimeout(reload, 250); setTimeout(reload, 1200) }, [reload])
  if (!d || d.state !== 'active' || !['live', 'timed'].includes(d.delivery)) return null
  const next = d.questions.find((q) => q.phase === 'pending')
  const q = now || [...d.questions].reverse().find((x) => x.phase === 'ended') || next
  if (!q) return null
  const first = waits(d.presentation), bare = d.presentation === 'board_letters'
  const call = async (path, body, msg, safe) => {
    setBusy(true)
    try {
      live.setData(await (safe ? sendSafely(`/api/assessments/${id}/${path}`, body) : timedApi(`/api/assessments/${id}/${path}`, { method: 'POST', body })))
      if (msg) toast.success(msg)
    } catch (e) {
      if (!safe) { toast.error(e.message); reload(); return }
      const o = outcome(e, await reload(), safe)           // it may have arrived after all: the server's state decides
      if (o.ok) { if (msg) toast.success(msg) } else toast.error(o.title, { description: o.description, duration: 15000, action: { label: 'Try again', onClick: () => call(path, body, msg, safe) } })
    } finally { setBusy(false) }
  }
  const phaseOf = (r, qid) => r?.questions?.find((x) => x.id === qid)?.phase
  const reveal = () => call('live/reveal', { question_id: q.id }, `Question ${q.number} revealed`, { label: `Question ${q.number} was not revealed`, done: (r) => ['running', 'ended'].includes(phaseOf(r, q.id)) })
  const scanning = q.phase === 'scanning'
  const done = scanning ? q.ready : q.responses
  const [tone, label] = q.phase === 'scanning' && bare ? ['amber', 'Waiting'] : PHASE[q.phase]
  return (
    <Card className="mb-4 p-4" data-testid="live-bar" data-phase={q.phase}>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <Clock q={q} onExpire={onExpire} untimed={!!d.untimed} />
        <div className="min-w-[220px] flex-1">
          <p className="flex items-center gap-2 text-[13px] text-muted"><Badge tone={tone} dot={!!now}>{label}</Badge>Question {q.number} of {d.questions.length}</p>
          <p className="mt-1 line-clamp-2 text-[15px] font-semibold" data-testid="bar-question">{q.text || 'Hidden until revealed'}</p>
          <div className="mt-2 flex items-center gap-3 text-[13px] text-muted"><span className="flex shrink-0 items-center gap-1.5 tabular" data-testid="bar-progress"><Users className="size-4" />{done} of {d.enrolled} {scanning ? (bare ? 'ready' : 'scanned') : 'answered'}</span><Progress className="max-w-xs flex-1" value={d.enrolled ? (100 * done) / d.enrolled : 0} tone={q.phase === 'ended' ? 'green' : 'brand'} /></div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {q.phase === 'running' && <>
            {!d.untimed && <AdjustTime onAdjust={(body, msg) => call('live/adjust', body, msg)} disabled={busy} remainingMs={q.remaining_ms} />}
            <Button size="sm" variant="danger" icon={Square} disabled={busy} onClick={() => confirm({ title: `End question ${q.number} now?`, description: 'No more answers are accepted for this question.', confirmLabel: 'End now', danger: true, action: () => call('live/stop', null, 'Question closed') })}>End question</Button>
          </>}
          {scanning && <Button size="sm" icon={Eye} loading={busy} onClick={() => (q.ready > 0 ? reveal() : bare ? confirm({ title: 'Nobody is ready yet. Reveal anyway?', description: 'Phones that open the assessment while it runs can still answer.', confirmLabel: 'Reveal anyway', action: reveal }) : confirm({ title: 'Nobody has scanned yet. Reveal anyway?', description: 'Scanning ends with the reveal, so nobody could answer this question.', confirmLabel: 'Reveal anyway', danger: true, action: reveal }))}>Reveal Question</Button>}
          {!now && next && d.delivery === 'live' && <Button size="sm" icon={Play} loading={busy} onClick={() => call('live/start', { question_id: next.id, seconds: next.duration_s }, first ? (bare ? `Question ${next.number} is waiting · reveal it when people are ready` : `Scanning is open for question ${next.number}`) : `Question ${next.number} started · ${fmtDuration(next.duration_s)}`, { label: `Question ${next.number}`, done: (r) => ['scanning', 'running', 'ended'].includes(phaseOf(r, next.id)) })}>{first && !bare ? 'Open scanning for' : 'Start'} question {next.number}</Button>}
          <Button size="sm" variant="secondary" onClick={() => navigate(`/assessments/${id}/live`)}>All controls <ChevronRight className="size-4" /></Button>
        </div>
      </div>
    </Card>
  )
}
