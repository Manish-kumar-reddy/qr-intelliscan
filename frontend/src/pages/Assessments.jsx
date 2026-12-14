import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ClipboardList, KeyRound, PlusCircle, ScanLine, Trophy, Wand2 } from 'lucide-react'
import { useAuth } from '../lib/auth'
import { useApi } from '../lib/hooks'
import { fmtDateTime, pct, plural } from '../lib/utils'
import { Badge, Button, Card, CardBody, EmptyState, ErrorState, PageHeader, Progress, Skeleton, Tabs } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { AssessmentState } from '../components/status'
import { SessionBadge } from '../components/sessions'
import { ResultsCell } from '../components/ResultsAction'
import { JoinButton } from '../components/ActiveAssessments'

const MODE = { pdf: { label: 'From PDF', tone: 'sky' }, manual: { label: 'Manual', tone: 'gray' }, ai_assisted: { label: 'AI-assisted', tone: 'violet' }, ai_generated: { label: 'AI-generated', tone: 'brand' } }

export default function Assessments() {
  const { user } = useAuth()
  return ['intern', 'employee'].includes(user.role) ? <InternList /> : <TrainerList />
}

function TrainerList() {
  const navigate = useNavigate()
  const { data, loading, error, reload, setData } = useApi('/api/assessments', { interval: 20000 })
  const pending = useApi('/api/rescans/summary', { interval: 30000 })
  const [tab, setTab] = useState('all')
  const rows = useMemo(() => (data || []).filter((a) => tab === 'all' || a.state === tab), [data, tab])
  if (error) return <ErrorState error={error} onRetry={reload} />
  const count = (s) => (data || []).filter((a) => a.state === s).length
  return (
    <>
      <PageHeader title="Assessments" description="QR live assessments answered by scanning, and secure mobile exams taken on the phone. Write questions yourself, with AI, or from a PDF."
        actions={<><Button variant="ghost" icon={KeyRound} onClick={() => navigate('/assessments/rescans')}>Rescan requests{pending.data?.pending ? <Badge tone="amber" className="ml-1">{pending.data.pending}</Badge> : null}</Button><Button variant="secondary" icon={Wand2} onClick={() => navigate('/assessments/new?mode=ai')}>Generate with AI</Button><Button icon={PlusCircle} onClick={() => navigate('/assessments/new')}>New assessment</Button></>} />
      <Card>
        <div className="border-b border-line p-3">
          <Tabs value={tab} onChange={setTab} items={[{ value: 'all', label: 'All', count: data?.length ?? 0 }, { value: 'active', label: 'Live', count: count('active') }, { value: 'scheduled', label: 'Scheduled', count: count('scheduled') }, { value: 'draft', label: 'Drafts', count: count('draft') }, { value: 'ended', label: 'Ended', count: count('ended') }]} />
        </div>
        <DataTable rows={rows} loading={loading} onRowClick={(a) => navigate(a.status === 'draft' ? `/assessments/${a.id}/edit` : `/assessments/${a.id}`)}
          searchKeys={['title', 'topic']} searchPlaceholder="Search assessments…" initialSort={{ key: 'created_at', dir: 'desc' }}
          empty={<EmptyState icon={ClipboardList} title="No assessments here" action={<Button size="sm" onClick={() => navigate('/assessments/new')}>Create assessment</Button>} />}
          columns={[
            { key: 'title', header: 'Assessment', cell: (a) => <div><p className="flex flex-wrap items-center gap-1.5 font-medium">{a.title}<SessionBadge a={a} /></p><p className="text-xs text-muted">{a.mode === 'mobile' ? 'Mobile exam' : 'QR'} · {a.topic || '—'} · {plural(a.question_count, 'question')}{a.delivery === 'live' && a.live_progress?.started > 0 && a.state !== 'ended' && ` · ${a.live_progress.ended}/${a.live_progress.total} run`}</p></div> },
            { key: 'state', header: 'Status', cell: (a) => <AssessmentState state={a.state} /> },
            { key: 'creation_mode', header: 'Mode', className: 'hidden md:table-cell', cell: (a) => <Badge tone={MODE[a.creation_mode]?.tone}>{MODE[a.creation_mode]?.label}</Badge> },
            { key: 'participant_count', header: 'Participants', cell: (a) => <span className="tabular">{a.participant_count}</span> },
            { key: 'accuracy', header: 'Accuracy', className: 'hidden sm:table-cell', cell: (a) => (a.accuracy === null ? <span className="text-faint">—</span> : <div className="flex w-28 items-center gap-2"><Progress value={a.accuracy} tone={a.accuracy >= 70 ? 'green' : a.accuracy >= 40 ? 'amber' : 'red'} /><span className="text-xs tabular">{pct(a.accuracy)}</span></div>) },
            { key: 'starts_at', header: 'Window', className: 'hidden lg:table-cell', cell: (a) => <span className="text-xs text-muted">{a.starts_at ? fmtDateTime(a.starts_at) : 'Immediately'}{a.ends_at && ` → ${fmtDateTime(a.ends_at)}`}</span> },
            { key: 'results_released', header: 'Results', className: 'hidden lg:table-cell', cell: (a) => <ResultsCell a={a} onDone={(r) => setData((list) => list.map((x) => (x.id === r.id ? { ...x, results_released: r.results_released, actions: r.actions } : x)))} /> },
            { key: 'created_at', header: 'Created', className: 'hidden xl:table-cell', cell: (a) => <span className="text-xs text-muted">{fmtDateTime(a.created_at)}</span> },
          ]} />
      </Card>
    </>
  )
}

function InternList() {
  const navigate = useNavigate()
  const { data, loading, error, reload } = useApi('/api/assessments', { interval: 20000 })
  if (error) return <ErrorState error={error} onRetry={reload} />
  const groups = [
    { key: 'active', title: 'Live now', items: (data || []).filter((a) => a.state === 'active') },
    { key: 'scheduled', title: 'Upcoming', items: (data || []).filter((a) => a.state === 'scheduled') },
    { key: 'ended', title: 'Completed', items: (data || []).filter((a) => a.state === 'ended') },
  ]
  return (
    <>
      <PageHeader title="My assessments" description="Mobile exams open on this device. In QR assessments you scan the code of your answer, and your first scan for each question is final." actions={<Button icon={ScanLine} onClick={() => navigate('/scan')}>Scan answer</Button>} />
      {loading && !data ? <Skeleton className="h-40" /> : groups.map((g) => (
        <section key={g.key} className="mb-6">
          <h2 className="mb-3 text-sm font-semibold">{g.title} <span className="text-muted">({g.items.length})</span></h2>
          {g.items.length === 0 ? <Card><EmptyState icon={ClipboardList} title={`No ${g.title.toLowerCase()} assessments`} className="py-8" /></Card> : (
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {g.items.map((a) => (
                <Card key={a.id} className="cursor-pointer transition hover:-translate-y-0.5 hover:shadow-pop" onClick={() => navigate(`/assessments/${a.id}`)}>
                  <CardBody>
                    <div className="flex items-start justify-between gap-2"><p className="font-semibold">{a.title}</p><AssessmentState state={a.state} /></div>
                    {a.session_label && <p className="mt-0.5 text-xs font-medium text-brand-600 dark:text-brand-300">{a.session_label}</p>}
                    <p className="mt-1 text-xs text-muted">{a.created_by} · {plural(a.question_count, 'question')}{a.mode === 'mobile' ? ` · mobile exam, ${a.duration_min} min` : ' · QR scan'}</p>
                    {a.attempt && a.attempt.status !== 'in_progress' && <Badge tone={a.attempt.status === 'terminated' ? 'red' : 'green'} className="mt-3">{a.attempt.status === 'terminated' ? 'Ended' : 'Submitted'}</Badge>}
                    <div className="mt-4 flex items-center gap-3"><Progress value={(100 * a.answered) / (a.question_count || 1)} /><span className="shrink-0 text-xs tabular text-muted">{a.answered}/{a.question_count}</span></div>
                    <div className="mt-3 flex items-center justify-between text-xs text-muted">
                      <span>{a.state === 'scheduled' ? `Starts ${fmtDateTime(a.starts_at)}` : a.ends_at ? `Ends ${fmtDateTime(a.ends_at)}` : 'No end time'}</span>
                      {a.state === 'active' && (!a.attempt || a.attempt.status === 'in_progress') && !(a.mode !== 'mobile' && a.question_count > 0 && a.answered >= a.question_count) && <JoinButton a={a} joined={!!a.attempt} size="sm" />}
                      {a.results_released && <Badge tone="green"><Trophy className="size-3" />Results</Badge>}
                    </div>
                  </CardBody>
                </Card>
              ))}
            </div>
          )}
        </section>
      ))}
    </>
  )
}
