import { useNavigate } from 'react-router-dom'
import { Award, ClipboardList, Hourglass, Trophy } from 'lucide-react'
import { useApi } from '../lib/hooks'
import { fmtDateTime, pct } from '../lib/utils'
import { Badge, Card, EmptyState, ErrorState, PageHeader, Progress, StatCard } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'

/** Scores of every assessment this person took; a score appears once the trainer releases results. */
export default function AssessmentResults() {
  const navigate = useNavigate()
  const { data, loading, error, reload } = useApi('/api/assessments/my-results')
  if (error) return <ErrorState error={error} onRetry={reload} />
  const released = (data || []).filter((r) => r.percentage !== null && r.percentage !== undefined)
  const avg = released.length ? released.reduce((t, r) => t + (r.percentage || 0), 0) / released.length : null
  const best = released.reduce((b, r) => (b === null || r.percentage > b ? r.percentage : b), null)
  return (
    <>
      <PageHeader title="Assessment results" description="Scores appear here when your trainer releases the results." />
      <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
        <StatCard label="Results released" value={released.length} icon={Trophy} loading={!data} hint={data && `${data.length - released.length} awaiting results`} />
        <StatCard label="Average score" value={avg === null ? '—' : pct(Math.round(avg * 10) / 10)} icon={Award} tone="green" loading={!data} />
        <StatCard label="Best score" value={best === null ? '—' : pct(best)} icon={Award} tone="sky" loading={!data} />
      </div>
      <Card>
        <DataTable rows={data} loading={loading} onRowClick={(r) => navigate(`/assessments/${r.id}`)} searchKeys={['title', 'topic']} searchPlaceholder="Search assessments…"
          initialSort={{ key: 'starts_at', dir: 'desc' }}
          empty={<EmptyState icon={ClipboardList} title="No results yet" description="Assessments you take will appear here." />}
          columns={[
            { key: 'title', header: 'Assessment', cell: (r) => <div><p className="font-medium">{r.title}</p><p className="text-xs text-muted">{[r.session_label, r.topic].filter(Boolean).join(' · ') || '—'}</p></div> },
            { key: 'starts_at', header: 'Date', className: 'hidden sm:table-cell', cell: (r) => <span className="text-xs text-muted">{r.starts_at ? fmtDateTime(r.starts_at) : '—'}</span> },
            { key: 'answered', header: 'Answered', cell: (r) => <span className="tabular">{r.answered}/{r.question_count}</span> },
            { key: 'percentage', header: 'Score', sortValue: (r) => r.percentage ?? -1, cell: (r) => r.disqualified ? <Badge tone="red">Disqualified</Badge> : r.percentage !== null && r.percentage !== undefined
              ? <div className="flex w-36 items-center gap-2"><Progress value={r.percentage || 0} tone={r.percentage >= 70 ? 'green' : r.percentage >= 40 ? 'amber' : 'red'} /><span className="text-xs tabular">{r.marks ?? r.score}/{r.max_marks ?? r.question_count} · {pct(r.percentage)}</span></div>
              : <Badge tone="gray"><Hourglass className="size-3" />Awaiting results</Badge> },
          ]} />
      </Card>
    </>
  )
}
