import { ArrowRight, CheckCircle2, ClipboardList } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useLive } from '../lib/live'
import { fmtTime } from '../lib/utils'
import { Badge, Button, Card, CardBody, CardHeader } from './ui/primitives'

const path = (a) => a.path || (a.mode === 'mobile' ? `/assessments/${a.id}/exam` : `/scan?assessment=${a.id}`)

/** The way into a running assessment, also after "Not now". The server decides whether the person may still join;
 *  joining late never gives time back and never opens an earlier question again. */
export function JoinButton({ a, joined, size = 'md', className }) {
  const navigate = useNavigate()
  return <Button size={size} icon={ArrowRight} className={className} onClick={(e) => { e.stopPropagation(); navigate(path(a)) }} data-testid={`join-${a.id}`}>{joined ? 'Continue assessment' : 'Join Assessment'}</Button>
}

/** Every assessment that is running for me. Several are simply listed: opening one does not start the others. */
export function ActiveAssessments({ className }) {
  const { active } = useLive()
  const items = active.filter((a) => !a.complete)
  if (!items.length) return null
  return (
    <Card className={className} data-testid="active-assessments">
      <CardHeader title={items.length === 1 ? 'Active assessment' : `Active assessments (${items.length})`} description={items.length === 1 ? 'It is running now' : 'They are running now. Choose which one to open.'} icon={ClipboardList} />
      <CardBody className="space-y-3">
        {items.map((a) => (
          <div key={a.id} className="flex flex-col gap-3 rounded-xl border border-brand-200 bg-brand-50/60 p-4 sm:flex-row sm:items-center dark:border-brand-400/20 dark:bg-brand-500/10">
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-2 font-semibold"><span className="size-2 shrink-0 animate-pulse rounded-full bg-rose-500" />{a.title}{a.session_label && <Badge tone="violet">{a.session_label}</Badge>}</p>
              <p className="mt-0.5 text-xs text-muted">{a.mode === 'mobile' ? 'Mobile exam' : 'QR assessment'}{a.created_by ? ` · ${a.created_by}` : ''}{a.started_at ? ` · started ${fmtTime(a.started_at)}` : ''}</p>
              {a.joined ? <p className="mt-1 flex items-center gap-1 text-xs text-muted"><CheckCircle2 className="size-3.5 text-emerald-600" />You have already joined.</p>
                : a.declined && <p className="mt-1 text-xs text-muted">You chose “Not now”. You can still join while it is running. Time and questions that have passed are not given back.</p>}
            </div>
            <JoinButton a={a} joined={a.joined} size="lg" className="w-full sm:w-auto" />
          </div>
        ))}
      </CardBody>
    </Card>
  )
}
