import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import {
  AlertOctagon, BarChart3, CheckCircle2, Clock3, Download, Headset, Inbox, LifeBuoy, Lightbulb, RefreshCw, Star, Timer, UserCheck, Users, Wrench,
} from 'lucide-react'
import { toast } from 'sonner'
import { useAuth } from '../lib/auth'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime, relativeTime, roleLabel } from '../lib/utils'
import { Badge, Button, Card, CardBody, CardHeader, EmptyState, ErrorState, PageHeader, Select, Skeleton, StatCard, Tabs, Textarea } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { PriorityBadge, Stars, TEAM_LABEL, TICKET_STATUS, TicketStatus, useSupportMeta } from '../components/support'

export default function SupportDesk() {
  const { user } = useAuth()
  const admin = user.role === 'admin'
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') || (admin ? 'dashboard' : 'queue')
  const items = [
    ...(admin ? [{ value: 'dashboard', label: 'Dashboard', icon: BarChart3 }] : []),
    { value: 'queue', label: user.role === 'trainer' ? 'My assessment tickets' : 'Ticket queue', icon: Inbox },
    ...(admin ? [{ value: 'feedback', label: 'Feedback & requests', icon: Lightbulb }] : []),
  ]
  return (
    <div>
      <PageHeader eyebrow="Help & Support" title="Support desk"
        description={admin ? 'Every ticket, routed automatically. Override assignments, answer users, and track satisfaction.' : user.role === 'tech_support' ? 'Technical tickets: bugs, server, database and integration problems.' : 'Questions from students about assessments you created.'}
        actions={admin && <>
          <Button variant="secondary" icon={Download} onClick={() => download('/api/support/export.csv', 'support-tickets.csv').catch((e) => toast.error(e.message))}>CSV</Button>
          <Button variant="secondary" icon={Download} onClick={() => download('/api/support/export.xlsx', 'support-tickets.xlsx').catch((e) => toast.error(e.message))}>Excel</Button>
        </>} />
      {items.length > 1 && <div className="mb-5"><Tabs value={tab} onChange={(v) => setParams({ tab: v }, { replace: true })} items={items} /></div>}
      {tab === 'dashboard' && admin && <Dashboard />}
      {tab === 'queue' && <Queue />}
      {tab === 'feedback' && admin && <FeedbackReview />}
    </div>
  )
}

/* ===================================================================== queue */
function Queue() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const meta = useSupportMeta()
  const [f, setF] = useState({ status: 'active', team: user.role === 'tech_support' ? 'technical' : '', priority: '', category: '', assignee_id: '' })
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const { data, loading, error, reload } = useApi('/api/support/tickets', { params: { scope: 'all', ...f }, interval: 30000 })
  if (error) return <ErrorState error={error} onRetry={reload} />
  return (
    <Card>
      <DataTable rows={data} loading={loading && !data} searchKeys={['subject', 'number']} searchPlaceholder="Search tickets…" pageSize={15}
        onRowClick={(t) => navigate(`/help/tickets/${t.id}`)}
        initialSort={{ key: 'updated', dir: 'desc' }}
        filters={<>
          <Select value={f.status} onChange={set('status')} className="w-40" aria-label="Status"><option value="">All statuses</option><option value="active">Not resolved</option>{Object.entries(TICKET_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</Select>
          {user.role !== 'trainer' && <Select value={f.team} onChange={set('team')} className="w-44" aria-label="Team"><option value="">All teams</option>{Object.entries(TEAM_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}
          <Select value={f.priority} onChange={set('priority')} className="w-32" aria-label="Priority"><option value="">Any priority</option>{['critical', 'high', 'normal', 'low'].map((p) => <option key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</option>)}</Select>
          {meta && <Select value={f.category} onChange={set('category')} className="w-48" aria-label="Category"><option value="">All categories</option>{Object.entries(meta.categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}
          {meta?.staff && <Select value={f.assignee_id} onChange={set('assignee_id')} className="w-44" aria-label="Assignee"><option value="">Anyone</option>{meta.staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}
        </>}
        toolbar={<Button variant="ghost" size="icon-sm" onClick={() => reload()} aria-label="Refresh"><RefreshCw className="size-4" /></Button>}
        empty={<EmptyState icon={Inbox} title="No tickets here" description="Nothing matches these filters." />}
        columns={[
          { key: 'number', header: 'Ticket', cell: (t) => <span className="font-mono text-xs">{t.number}</span>, sortValue: (t) => t.id },
          { key: 'subject', header: 'Subject', cell: (t) => <div className="min-w-[220px] max-w-[360px]"><p className="truncate font-medium">{t.subject}</p><p className="truncate text-xs text-muted">{t.requester?.name} · {roleLabel[t.requester_role] || t.requester_role}{t.escalated ? ' · escalated' : ''}</p></div> },
          { key: 'category', header: 'Category', cell: (t) => <span className="text-[13px]">{t.category_label}<span className="block text-xs text-muted">{t.module_label}</span></span> },
          { key: 'priority', header: 'Priority', cell: (t) => <PriorityBadge priority={t.priority} />, sortValue: (t) => ['low', 'normal', 'high', 'critical'].indexOf(t.priority) },
          { key: 'status', header: 'Status', cell: (t) => <TicketStatus status={t.status} /> },
          { key: 'assignee', header: 'Handled by', cell: (t) => <span className="text-[13px]">{t.assignee?.name || <span className="text-muted">Unassigned</span>}<span className="block text-xs text-muted">{TEAM_LABEL[t.team]}</span></span>, sortValue: (t) => t.assignee?.name || '' },
          { key: 'updated', header: 'Updated', cell: (t) => <span className="whitespace-nowrap text-xs text-muted" title={fmtDateTime(t.updated_at)}>{relativeTime(t.updated_at)}</span>, sortValue: (t) => t.updated_at },
        ]} />
    </Card>
  )
}

/* ===================================================================== admin dashboard */
function Bars({ data, labels = {}, tone = 'bg-brand-500' }) {
  const rows = Object.entries(data || {})
  const max = Math.max(1, ...rows.map(([, v]) => v))
  if (!rows.length) return <p className="text-[13px] text-muted">No tickets in this period.</p>
  return (
    <ul className="space-y-2.5">
      {rows.map(([k, v]) => (
        <li key={k} className="text-[13px]">
          <div className="mb-1 flex justify-between gap-2"><span className="truncate">{labels[k] || k}</span><span className="font-medium tabular">{v}</span></div>
          <div className="h-1.5 overflow-hidden rounded-full bg-navy-100 dark:bg-white/10"><div className={cn('h-full rounded-full', tone)} style={{ width: `${(v / max) * 100}%` }} /></div>
        </li>
      ))}
    </ul>
  )
}

function Dashboard() {
  const [days, setDays] = useState(90)
  const meta = useSupportMeta()
  const { data: s, loading, error, reload } = useApi('/api/support/stats', { params: { days }, interval: 60000 })
  if (error) return <ErrorState error={error} onRetry={reload} />
  const hrs = (h) => (h == null ? '—' : h < 1 ? `${Math.round(h * 60)} min` : `${h} h`)
  return (
    <div className="space-y-5">
      <div className="flex justify-end"><Select value={days} onChange={(e) => setDays(Number(e.target.value))} className="w-40" aria-label="Period"><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option><option value={365}>Last year</option></Select></div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatCard label="Total tickets" value={s?.total} icon={LifeBuoy} loading={loading && !s} />
        <StatCard label="Open" value={s?.open} icon={Inbox} tone="sky" loading={loading && !s} hint={s ? ` · ${s.waiting_user} waiting for user` : ''} />
        <StatCard label="Assigned / in progress" value={s ? `${s.assigned} / ${s.in_progress}` : null} icon={UserCheck} tone="violet" loading={loading && !s} />
        <StatCard label="Resolved" value={s?.resolved} icon={CheckCircle2} tone="green" loading={loading && !s} hint={s ? ` · ${s.satisfaction.confirmed_resolved} confirmed by users` : ''} />
        <StatCard label="Critical incidents open" value={s?.critical_incidents} icon={AlertOctagon} tone="red" loading={loading && !s} hint={s ? ` · ${s.open_incidents} open incidents` : ''} />
        <StatCard label="Avg. resolution time" value={s ? hrs(s.avg_resolution_hours) : null} icon={Timer} tone="amber" loading={loading && !s} />
        <StatCard label="Avg. first response" value={s ? hrs(s.avg_first_response_hours) : null} icon={Clock3} tone="sky" loading={loading && !s} />
        <StatCard label="Satisfaction" value={s?.satisfaction.average != null ? `${s.satisfaction.average} / 5` : '—'} icon={Star} tone="amber" loading={loading && !s} hint={s ? ` · ${s.satisfaction.rated} ratings` : ''} />
      </div>
      {s && (
        <>
          <div className="grid gap-5 lg:grid-cols-3">
            <Card><CardHeader title="By category" /><CardBody><Bars data={s.by_category} labels={meta?.categories} /></CardBody></Card>
            <Card><CardHeader title="By requester role" /><CardBody><Bars data={s.by_role} labels={{ ...roleLabel, guest: 'Sign-in page (no account)' }} tone="bg-sky-500" /></CardBody></Card>
            <Card><CardHeader title="By team" /><CardBody><Bars data={s.by_team} labels={TEAM_LABEL} tone="bg-violet-500" /></CardBody></Card>
          </div>
          <div className="grid gap-5 lg:grid-cols-2">
            <Card>
              <CardHeader title="Most frequent problems" description="Area and category with the most tickets." icon={BarChart3} />
              <CardBody>
                {!s.frequent.length ? <p className="text-[13px] text-muted">No tickets in this period.</p> : (
                  <ol className="space-y-2">{s.frequent.map((x, i) => (
                    <li key={i} className="flex items-center gap-3 text-[13px]"><span className="grid size-6 place-items-center rounded-full bg-subtle text-xs font-semibold">{i + 1}</span><span className="flex-1">{x.module_label} <span className="text-muted">· {x.category_label}</span></span><Badge>{x.count}</Badge></li>
                  ))}</ol>
                )}
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Support workload" description="Open and resolved tickets per person." icon={Users} />
              <CardBody className="pt-3">
                {!s.workload.length ? <p className="text-[13px] text-muted">No support staff yet.</p> : (
                  <table className="w-full text-[13px]"><thead><tr className="text-left text-xs text-muted"><th className="py-1.5 font-medium">Person</th><th className="font-medium">Open</th><th className="font-medium">Resolved</th><th className="font-medium">Rating</th></tr></thead>
                    <tbody>{s.workload.map((w) => <tr key={w.id} className="border-t border-line"><td className="py-2">{w.name}<span className="block text-xs text-muted">{roleLabel[w.role]}</span></td><td className="tabular">{w.open}</td><td className="tabular">{w.resolved}</td><td>{w.avg_rating ? <span className="inline-flex items-center gap-1"><Star className="size-3.5 fill-amber-400 text-amber-400" />{w.avg_rating}</span> : '—'}</td></tr>)}</tbody></table>
                )}
                {!meta?.has_tech_support && <p className="mt-3 rounded-lg bg-subtle px-3 py-2 text-xs text-muted"><Wrench className="mr-1 inline size-3.5" />No Technical Support account exists, so administrators receive technical tickets. Create one under Settings → Users (role “Technical Support”).</p>}
              </CardBody>
            </Card>
          </div>
          <div className="grid gap-5 lg:grid-cols-2">
            <Card>
              <CardHeader title="Satisfaction" description="Ratings given after a ticket was resolved." icon={Star} />
              <CardBody className="space-y-3">
                <Bars data={Object.fromEntries(['5', '4', '3', '2', '1'].map((k) => [k, s.satisfaction.distribution[k] || 0]))} labels={{ 5: '★★★★★', 4: '★★★★', 3: '★★★', 2: '★★', 1: '★' }} tone="bg-amber-400" />
                <p className="text-xs text-muted">{s.satisfaction.reopened} ticket(s) were reopened after being resolved.</p>
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Automatic recovery" description="Retries of temporary failures (Google, network, AI fallback)." icon={RefreshCw} />
              <CardBody className="space-y-3 text-[13px]">
                <div className="flex gap-6"><p><span className="text-2xl font-semibold tabular text-emerald-600">{s.recovery.recovered}</span> <span className="text-muted">recovered</span></p><p><span className="text-2xl font-semibold tabular text-rose-600">{s.recovery.failed}</span> <span className="text-muted">gave up</span></p></div>
                {s.recovery.by_kind.length > 0 && <ul className="space-y-1">{s.recovery.by_kind.map((r, i) => <li key={i} className="flex justify-between"><span>{r.kind.replace(/_/g, ' ')} <span className="text-muted">· {r.outcome}</span></span><span className="tabular">{r.count}</span></li>)}</ul>}
              </CardBody>
            </Card>
          </div>
        </>
      )}
      {loading && !s && <Skeleton className="h-64 w-full" />}
    </div>
  )
}

/* ===================================================================== feedback review */
const FB_STATUSES = ['new', 'reviewed', 'planned', 'done', 'declined']
function FeedbackReview() {
  const [kind, setKind] = useState('')
  const [status, setStatus] = useState('')
  const { data, loading, error, reload } = useApi('/api/support/feedback', { params: { kind, status } })
  if (error) return <ErrorState error={error} onRetry={reload} />
  return (
    <div className="grid gap-5 xl:grid-cols-[1fr_300px]">
      <Card>
        <div className="flex flex-wrap gap-2 border-b border-line px-5 py-3.5">
          <Select value={kind} onChange={(e) => setKind(e.target.value)} className="w-44" aria-label="Type"><option value="">Feedback & requests</option><option value="feedback">Feedback</option><option value="feature">Feature requests</option></Select>
          <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-36" aria-label="Status"><option value="">Any status</option>{FB_STATUSES.map((s) => <option key={s} value={s}>{s[0].toUpperCase() + s.slice(1)}</option>)}</Select>
          {data?.avg_rating && <span className="ml-auto flex items-center gap-1.5 text-[13px] text-muted">Average <Stars value={Math.round(data.avg_rating)} size="sm" /> {data.avg_rating}</span>}
        </div>
        {loading && !data ? <div className="space-y-2 p-5">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-20 w-full" />)}</div>
          : !data?.items.length ? <EmptyState icon={Lightbulb} title="No feedback yet" />
            : <ul className="divide-y divide-line">{data.items.map((f) => <FeedbackRow key={f.id} f={f} onSaved={() => reload(true)} />)}</ul>}
      </Card>
      <Card>
        <CardHeader title="Recurring topics" description="Areas people write about most." />
        <CardBody className="pt-3">{!data?.recurring.length ? <p className="text-[13px] text-muted">—</p> : <Bars data={Object.fromEntries(data.recurring.map((r) => [r.module_label, r.count]))} tone="bg-violet-500" />}</CardBody>
      </Card>
    </div>
  )
}

function FeedbackRow({ f, onSaved }) {
  const [status, setStatus] = useState(f.status)
  const [note, setNote] = useState(f.admin_note || '')
  const [busy, setBusy] = useState(false)
  const dirty = status !== f.status || note !== (f.admin_note || '')
  const save = async () => {
    setBusy(true)
    try { await api(`/api/support/feedback/${f.id}`, { method: 'PATCH', body: { status, admin_note: note || null } }); toast.success('Saved'); onSaved() } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <li className="space-y-2 px-5 py-4 text-[13px]">
      <div className="flex flex-wrap items-center gap-1.5"><Badge tone={f.kind === 'feature' ? 'violet' : 'brand'}>{f.kind === 'feature' ? 'Feature request' : 'Feedback'}</Badge><Badge>{f.module_label}</Badge>{f.rating && <Stars value={f.rating} size="sm" />}
        <span className="ml-auto text-xs text-muted">{f.user?.name || '—'} · {roleLabel[f.user_role] || f.user_role} · {fmtDateTime(f.created_at)}</span></div>
      <p className="whitespace-pre-wrap">{f.message}</p>
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start">
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="sm:w-36" aria-label="Review status">{FB_STATUSES.map((s) => <option key={s} value={s}>{s[0].toUpperCase() + s.slice(1)}</option>)}</Select>
        <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={1} maxLength={1000} placeholder="Reply to the user (optional, they will see it)" className="min-h-9" aria-label="Note to the user" />
        <Button size="sm" variant="secondary" disabled={!dirty} loading={busy} onClick={save}>Save</Button>
      </div>
    </li>
  )
}
