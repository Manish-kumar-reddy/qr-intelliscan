import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  Activity, AlertOctagon, Bot, Bug, Cpu, Database, Download, FileText, Gauge, HardDrive, HeartPulse, LayoutTemplate, ListTree, MonitorCheck,
  Play, QrCode, RadioTower, RefreshCw, ScrollText, Server, Sheet, ClipboardList, Ticket, Timer, Plus, Wrench,
} from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime, relativeTime } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, ErrorState, Field, Input, PageHeader, Select, Skeleton, StatCard, Switch, Tabs, Textarea } from '../components/ui/primitives'
import { Dialog } from '../components/ui/dialog'
import { DataTable } from '../components/ui/table'
import { axisProps, useChartTheme } from '../components/charts'
import { HEALTH, HealthBadge, IncidentStatus, INCIDENT_STATUS, SeverityBadge } from '../components/support'

const ICONS = { frontend: LayoutTemplate, backend: Server, database: Database, gemini: Bot, google_sheets: Sheet, google_forms: ClipboardList, qr: QrCode, storage: HardDrive, background: Cpu, monitor: MonitorCheck }

export default function SystemHealth() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') || 'overview'
  return (
    <div>
      <PageHeader eyebrow="System" title="System health & diagnostics" description="Measured status of every part of QR IntelliScan, errors, incidents and automatic recovery. Nothing on this page changes application data." />
      <div className="scrollbar-thin -mx-1 mb-5 overflow-x-auto px-1">
        <Tabs value={tab} onChange={(v) => setParams({ tab: v }, { replace: true })} items={[
          { value: 'overview', label: 'Overview', icon: HeartPulse }, { value: 'incidents', label: 'Incidents', icon: AlertOctagon },
          { value: 'errors', label: 'Errors', icon: Bug }, { value: 'logs', label: 'Logs', icon: ScrollText },
          { value: 'recoveries', label: 'Recovery', icon: RefreshCw }, { value: 'monitor', label: 'Monitor', icon: RadioTower },
        ]} />
      </div>
      {tab === 'overview' && <Overview />}
      {tab === 'incidents' && <Incidents />}
      {tab === 'errors' && <Errors />}
      {tab === 'logs' && <Logs />}
      {tab === 'recoveries' && <Recoveries />}
      {tab === 'monitor' && <Monitor />}
    </div>
  )
}

const uptime = (s) => { if (s == null) return '—'; const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60); return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : `${m} min` }

/* ===================================================================== overview */
function Overview() {
  const { data: h, loading, error, reload, setData } = useApi('/api/system/health', { interval: 30000 })
  const [running, setRunning] = useState(false)
  const [liveAi, setLiveAi] = useState(false)
  const [ticket, setTicket] = useState(false)
  const t = useChartTheme()
  const run = async () => {
    setRunning(true)
    try {
      const r = await api('/api/system/diagnostics', { method: 'POST', body: { live_ai: liveAi, deep: true } })
      toast.success(`Diagnostics finished: ${HEALTH[r.overall]?.label || r.overall}`, { description: `${r.components.filter((c) => c.status === 'operational').length} of ${r.components.length} components operational${r.monitor_events_imported ? ` · ${r.monitor_events_imported} monitor events imported` : ''}` })
      reload(true)
    } catch (e) { toast.error(e.message) } finally { setRunning(false) }
  }
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (loading && !h) return <div className="space-y-4"><Skeleton className="h-24 w-full" /><div className="grid gap-3 md:grid-cols-3">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-32" />)}</div></div>
  const m = h.metrics
  const banner = { operational: 'border-emerald-200 bg-emerald-50/60 dark:border-emerald-400/20 dark:bg-emerald-500/5', degraded: 'border-amber-200 bg-amber-50/60 dark:border-amber-400/20 dark:bg-amber-500/5', unavailable: 'border-rose-200 bg-rose-50/60 dark:border-rose-400/20 dark:bg-rose-500/5' }[h.overall]
  return (
    <div className="space-y-5">
      <div className={cn('flex flex-col gap-4 rounded-2xl border p-5 lg:flex-row lg:items-center', banner)}>
        <div className="flex items-center gap-4">
          <span className="relative grid size-12 place-items-center rounded-full bg-surface shadow-card"><span className={cn('size-3.5 rounded-full', HEALTH[h.overall]?.dot)} /><span className={cn('absolute size-3.5 animate-ping rounded-full opacity-40', HEALTH[h.overall]?.dot)} /></span>
          <div>
            <p className="text-lg font-semibold tracking-tight">{h.overall === 'operational' ? 'All systems operational' : h.overall === 'degraded' ? 'Some components need attention' : 'A core component is unavailable'}</p>
            <p className="text-[13px] text-muted">Version {h.version} · {h.environment} · API up {uptime(h.uptime_s)} (since {fmtDateTime(h.started_at)})</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 lg:ml-auto">
          <div className="w-56"><Switch checked={liveAi} onChange={setLiveAi} label="Live Gemini test" description="Uses 1 free-tier request" /></div>
          <Button icon={Play} loading={running} onClick={run}>Run diagnostics</Button>
          <Button variant="secondary" icon={Download} onClick={() => download('/api/system/report.md', 'system-diagnostic-report.md').catch((e) => toast.error(e.message))}>Report</Button>
          <Button variant="secondary" icon={Ticket} onClick={() => setTicket(true)}>Technical ticket</Button>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {h.components.map((c) => {
          const I = ICONS[c.key] || Activity
          return (
            <Card key={c.key} className="flex flex-col p-4">
              <div className="flex items-start justify-between gap-2"><div className="flex items-center gap-2"><I className="size-4 text-muted" /><p className="text-[13.5px] font-semibold">{c.name}</p></div></div>
              <div className="mt-2"><HealthBadge status={c.status} /></div>
              <p className="mt-2 line-clamp-3 flex-1 text-xs text-muted" title={c.detail}>{c.detail}</p>
              <div className="mt-3 space-y-0.5 border-t border-line pt-2 text-[11px] text-faint">
                <p>Checked {c.checked_at ? relativeTime(c.checked_at) : 'never'}{c.latency_ms != null ? ` · ${Math.round(c.latency_ms)} ms` : ''}</p>
                <p>Last OK {c.last_success_at ? relativeTime(c.last_success_at) : '—'}{c.availability_24h_pct != null ? ` · ${c.availability_24h_pct}% (24 h)` : ''}</p>
              </div>
            </Card>
          )
        })}
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="API requests (1 h)" value={m.requests} icon={Activity} hint={` · ${m.requests_15m} in 15 min`} />
        <StatCard label="Server error rate" value={m.error_rate_pct == null ? '—' : `${m.error_rate_pct}%`} icon={Bug} tone={m.server_errors ? 'red' : 'green'} hint={` · ${m.server_errors} errors (5xx)`} />
        <StatCard label="Response time p50 / p95" value={m.p50_ms == null ? '—' : `${Math.round(m.p50_ms)} / ${Math.round(m.p95_ms)} ms`} icon={Timer} tone="sky" />
        <StatCard label="Open incidents" value={h.incidents.open} icon={AlertOctagon} tone={h.incidents.critical_open ? 'red' : 'amber'} hint={` · ${h.incidents.critical_open} critical · ${h.errors_24h} errors in 24 h`} />
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader title="Incidents per day" description="New incidents over the last 14 days." icon={AlertOctagon} />
          <CardBody>
            <div className="h-48">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={h.incidents.per_day.map((d) => ({ ...d, day: d.date.slice(5) }))} margin={{ left: -24, right: 4, top: 4 }}>
                  <CartesianGrid vertical={false} stroke={t.grid} />
                  <XAxis dataKey="day" {...axisProps(t)} interval={1} />
                  <YAxis allowDecimals={false} {...axisProps(t)} />
                  <Tooltip {...t.tooltip} formatter={(v) => [v, 'Incidents']} />
                  <Bar dataKey="count" fill={t.colors.brand} radius={[4, 4, 0, 0]} maxBarSize={22} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <p className="mt-2 text-xs text-muted">Automatic recovery in the last 24 h: {Object.keys(h.recoveries_24h).length ? Object.entries(h.recoveries_24h).map(([k, v]) => `${v} ${k.replace('_', ' ')}`).join(' · ') : 'none needed'}.</p>
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Slowest and busiest endpoints" description="Measured in this API process over the last hour." icon={Gauge} />
          <CardBody className="pt-3">
            {!m.by_endpoint.length ? <p className="text-[13px] text-muted">No requests measured yet.</p> : (
              <div className="scrollbar-thin overflow-x-auto"><table className="w-full text-[12.5px]"><thead><tr className="text-left text-xs text-muted"><th className="py-1.5 font-medium">Endpoint group</th><th className="font-medium">Requests</th><th className="font-medium">5xx</th><th className="font-medium">p95</th></tr></thead>
                <tbody>{m.by_endpoint.map((e) => <tr key={e.group} className="border-t border-line"><td className="py-1.5 font-mono text-[11.5px]">{e.group}</td><td className="tabular">{e.requests}</td><td className={cn('tabular', e.errors && 'font-semibold text-rose-600')}>{e.errors}</td><td className="tabular">{e.p95_ms == null ? '—' : `${Math.round(e.p95_ms)} ms`}</td></tr>)}</tbody></table></div>
            )}
          </CardBody>
        </Card>
      </div>
      <TechTicketDialog open={ticket} onClose={() => setTicket(false)} />
    </div>
  )
}

function TechTicketDialog({ open, onClose, incident }) {
  const navigate = useNavigate()
  const [f, setF] = useState({ subject: incident ? `${incident.number}: ${incident.title}`.slice(0, 160) : '', description: '', priority: 'high' })
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    setBusy(true)
    try {
      const t = await api('/api/system/tickets', { method: 'POST', body: { ...f, incident_id: incident?.id || null } })
      toast.success(`Technical ticket ${t.number} created`); onClose(); navigate(`/help/tickets/${t.id}`)
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} title="Create a technical ticket" description="Goes to Technical Support (or administrators when no Technical Support account exists)." icon={Wrench}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={f.subject.length < 3 || f.description.length < 5} onClick={submit}>Create ticket</Button></>}>
      <div className="space-y-4">
        <Field label="Subject" required>{(id) => <Input id={id} value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} maxLength={160} />}</Field>
        <Field label="Description" required>{(id) => <Textarea id={id} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} rows={5} maxLength={5000} placeholder="What is wrong, since when, and what you already checked" />}</Field>
        <Field label="Priority">{(id) => <Select id={id} value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })}>{['low', 'normal', 'high', 'critical'].map((p) => <option key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</option>)}</Select>}</Field>
      </div>
    </Dialog>
  )
}
export { TechTicketDialog }

/* ===================================================================== incidents */
function Incidents() {
  const navigate = useNavigate()
  const [status, setStatus] = useState('active')
  const [severity, setSeverity] = useState('')
  const [create, setCreate] = useState(false)
  const { data, loading, error, reload } = useApi('/api/system/incidents', { params: { status, severity }, interval: 30000 })
  if (error) return <ErrorState error={error} onRetry={reload} />
  return (
    <Card>
      <DataTable rows={data} loading={loading && !data} searchKeys={['title', 'number', 'module']} searchPlaceholder="Search incidents…" pageSize={15}
        onRowClick={(i) => navigate(`/system/incidents/${i.id}`)}
        filters={<>
          <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-44" aria-label="Status"><option value="active">Not resolved</option><option value="">All</option>{Object.entries(INCIDENT_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</Select>
          <Select value={severity} onChange={(e) => setSeverity(e.target.value)} className="w-36" aria-label="Severity"><option value="">Any severity</option>{['critical', 'high', 'medium', 'low'].map((s) => <option key={s} value={s}>{s[0].toUpperCase() + s.slice(1)}</option>)}</Select>
        </>}
        toolbar={<Button size="sm" icon={Plus} onClick={() => setCreate(true)}>Open incident</Button>}
        empty={<EmptyState icon={AlertOctagon} title="No incidents" description={status === 'active' ? 'Nothing is currently broken. Recurring errors open incidents automatically.' : 'No incidents match these filters.'} />}
        columns={[
          { key: 'number', header: 'Incident', cell: (i) => <span className="font-mono text-xs">{i.number}</span>, sortValue: (i) => i.id },
          { key: 'title', header: 'Problem', cell: (i) => <div className="min-w-[240px] max-w-[420px]"><p className="truncate font-medium">{i.title}</p><p className="text-xs text-muted">{i.module_label} · {i.category.replace(/_/g, ' ')} · {i.source}</p></div> },
          { key: 'severity', header: 'Severity', cell: (i) => <SeverityBadge severity={i.severity} />, sortValue: (i) => ['low', 'medium', 'high', 'critical'].indexOf(i.severity) },
          { key: 'status', header: 'Status', cell: (i) => <IncidentStatus status={i.status} /> },
          { key: 'occurrences', header: 'Seen', cell: (i) => <span className="tabular">{i.occurrences}×{i.tickets ? <span className="block text-xs text-muted">{i.tickets} ticket(s)</span> : null}</span> },
          { key: 'last_seen', header: 'Last seen', cell: (i) => <span className="whitespace-nowrap text-xs text-muted" title={fmtDateTime(i.last_seen)}>{relativeTime(i.last_seen)}</span> },
        ]} />
      <CreateIncident open={create} onClose={() => setCreate(false)} />
    </Card>
  )
}

export function CreateIncident({ open, onClose, fromError }) {
  const navigate = useNavigate()
  const [f, setF] = useState({ title: fromError ? fromError.message.slice(0, 180) : '', module: fromError?.module || 'backend', severity: 'medium', description: '' })
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    setBusy(true)
    try { const i = await api('/api/system/incidents', { method: 'POST', body: { ...f, from_error_id: fromError?.id || null } }); toast.success(`${i.number} opened`); onClose(); navigate(`/system/incidents/${i.id}`) } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} title="Open an incident" description="Track a problem from detection to a verified fix." icon={AlertOctagon}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={f.title.length < 5} onClick={submit}>Open incident</Button></>}>
      <div className="space-y-4">
        <Field label="Title" required>{(id) => <Input id={id} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} maxLength={200} />}</Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Module">{(id) => <Select id={id} value={f.module} onChange={(e) => setF({ ...f, module: e.target.value })}>{['backend', 'frontend', 'database', 'attendance', 'assessments', 'rooms', 'qr', 'login', 'onboarding', 'google', 'ai', 'id_cards', 'employees', 'storage', 'monitoring', 'help', 'general'].map((m) => <option key={m} value={m}>{m}</option>)}</Select>}</Field>
          <Field label="Severity">{(id) => <Select id={id} value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value })}>{['low', 'medium', 'high', 'critical'].map((s) => <option key={s} value={s}>{s[0].toUpperCase() + s.slice(1)}</option>)}</Select>}</Field>
        </div>
        <Field label="What is known so far">{(id) => <Textarea id={id} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} rows={4} maxLength={4000} />}</Field>
      </div>
    </Dialog>
  )
}

/* ===================================================================== errors */
function Errors() {
  const [source, setSource] = useState('')
  const [open, setOpen] = useState(null)
  const { data, loading, error, reload } = useApi('/api/system/errors', { params: { source, limit: 300 }, interval: 30000 })
  if (error) return <ErrorState error={error} onRetry={reload} />
  return (
    <Card>
      <DataTable rows={data} loading={loading && !data} dense searchKeys={['message', 'path', 'category', 'request_id']} searchPlaceholder="Search message, path or request id…" pageSize={20}
        onRowClick={(e) => setOpen(e.id)}
        filters={<Select value={source} onChange={(e) => setSource(e.target.value)} className="w-40" aria-label="Source"><option value="">All sources</option><option value="backend">Backend</option><option value="frontend">Browser</option><option value="integration">Integrations</option><option value="monitor">Monitor</option><option value="health">Health checks</option></Select>}
        empty={<EmptyState icon={Bug} title="No errors recorded" description="Errors are kept for the configured retention period, then deleted automatically." />}
        columns={[
          { key: 'at', header: 'When', cell: (e) => <span className="whitespace-nowrap text-xs text-muted" title={fmtDateTime(e.at)}>{relativeTime(e.at)}</span> },
          { key: 'category', header: 'Type', cell: (e) => <span className="text-[12.5px]"><Badge tone={e.severity === 'critical' ? 'red' : e.severity === 'high' ? 'amber' : 'gray'}>{e.category}</Badge><span className="mt-0.5 block text-xs text-muted">{e.source} · {e.module}</span></span> },
          { key: 'message', header: 'Message', cell: (e) => <p className="line-clamp-2 max-w-[460px] text-[12.5px]">{e.message}</p> },
          { key: 'path', header: 'Request', cell: (e) => <span className="font-mono text-[11px]">{e.method} {e.path}{e.status_code ? ` → ${e.status_code}` : ''}</span> },
          { key: 'incident_id', header: 'Incident', cell: (e) => e.incident_id ? <Link onClick={(ev) => ev.stopPropagation()} to={`/system/incidents/${e.incident_id}`} className="text-xs text-brand-600 hover:underline dark:text-brand-400">view</Link> : <span className="text-xs text-faint">—</span> },
        ]} />
      {open && <ErrorDialog id={open} onClose={() => setOpen(null)} />}
    </Card>
  )
}

function ErrorDialog({ id, onClose }) {
  const { data: e } = useApi(`/api/system/errors/${id}`)
  const [create, setCreate] = useState(false)
  return (
    <Dialog open onClose={onClose} size="xl" title={e ? `${e.category} · ${e.module}` : 'Error'} description={e ? `${fmtDateTime(e.at)} · version ${e.app_version || '—'} · request ${e.request_id || '—'}` : ''} icon={Bug}
      footer={e && (e.incident_id ? <Link to={`/system/incidents/${e.incident_id}`}><Button>Open incident</Button></Link> : <Button icon={Plus} onClick={() => setCreate(true)}>Open incident from this error</Button>)}>
      {!e ? <Skeleton className="h-40 w-full" /> : (
        <div className="space-y-3 text-[13px]">
          <p className="font-medium">{e.message}</p>
          <p className="font-mono text-xs text-muted">{e.method} {e.path} {e.status_code ? `→ HTTP ${e.status_code}` : ''} · role {e.user_role || '—'} · source {e.source}</p>
          <pre className="scrollbar-thin max-h-[50vh] overflow-auto rounded-lg bg-navy-950 p-3 font-mono text-[11.5px] leading-relaxed text-navy-100">{e.stack || '(no stack trace)'}</pre>
          <p className="text-xs text-muted">Stack traces are sanitized: secrets, personal data and absolute paths are removed.</p>
        </div>
      )}
      {create && e && <CreateIncident open onClose={() => setCreate(false)} fromError={e} />}
    </Dialog>
  )
}

/* ===================================================================== logs */
const LEVEL_TONE = { INFO: 'gray', WARNING: 'amber', ERROR: 'red', CRITICAL: 'red' }
function Logs() {
  const [level, setLevel] = useState('')
  const [q, setQ] = useState('')
  const { data, loading, error, reload } = useApi('/api/system/logs', { params: { level, limit: 300 } })
  if (error) return <ErrorState error={error} onRetry={reload} />
  const rows = (data || []).filter((r) => !q || `${r.msg} ${r.logger} ${r.request_id}`.toLowerCase().includes(q.toLowerCase()))
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-3.5">
        <Select value={level} onChange={(e) => setLevel(e.target.value)} className="w-36" aria-label="Level"><option value="">All levels</option>{Object.keys(LEVEL_TONE).map((l) => <option key={l} value={l}>{l}</option>)}</Select>
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by text or request id" className="max-w-xs" aria-label="Filter logs" />
        <Button variant="ghost" size="icon-sm" onClick={() => reload()} aria-label="Refresh" className="ml-auto"><RefreshCw className="size-4" /></Button>
      </div>
      {loading && !data ? <Skeleton className="m-5 h-64" /> : !rows.length ? <EmptyState icon={ScrollText} title="No log lines" description="The structured log (logs/app.jsonl) is empty or nothing matches." /> : (
        <div className="scrollbar-thin max-h-[65vh] overflow-auto">
          <table className="w-full font-mono text-[11.5px]"><tbody>{rows.map((r, i) => (
            <tr key={i} className="border-b border-line align-top last:border-0">
              <td className="whitespace-nowrap px-4 py-1.5 text-faint">{r.ts?.replace('T', ' ')}</td>
              <td className="px-2 py-1.5"><Badge tone={LEVEL_TONE[r.level]}>{r.level}</Badge></td>
              <td className="whitespace-nowrap px-2 py-1.5 text-muted">{r.logger}</td>
              <td className="px-2 py-1.5"><span className="break-all">{r.msg}</span>{r.exc && <details className="mt-1"><summary className="cursor-pointer text-muted">traceback</summary><pre className="whitespace-pre-wrap text-[11px]">{r.exc}</pre></details>}</td>
              <td className="whitespace-nowrap px-4 py-1.5 text-faint">{r.request_id && r.request_id !== '-' ? r.request_id : ''}</td>
            </tr>
          ))}</tbody></table>
        </div>
      )}
      <p className="border-t border-line px-5 py-2 text-[11px] text-faint">Log lines are sanitized when written and again when shown. The newest 300 lines are listed.</p>
    </Card>
  )
}

/* ===================================================================== recoveries */
function Recoveries() {
  const { data, loading, error, reload } = useApi('/api/system/recoveries', { params: { limit: 300 }, interval: 30000 })
  if (error) return <ErrorState error={error} onRetry={reload} />
  return (
    <div className="space-y-4">
      <Callout tone="gray" icon={RefreshCw} title="What recovers automatically">Temporary failures only: Gemini falls back to the next free-tier model; Google Sheets and read-only page requests are retried with growing delays (at most 3 tries); the independent monitor restarts a crashed API a limited number of times. Nothing is retried that could create a duplicate attendance record, answer, booking or account, and no data is ever changed or deleted to "recover".</Callout>
      <Card>
        <DataTable rows={data} loading={loading && !data} dense pageSize={20} searchKeys={['kind', 'component', 'detail']}
          empty={<EmptyState icon={RefreshCw} title="No recovery events yet" description="They appear when a temporary failure was retried." />}
          columns={[
            { key: 'at', header: 'When', cell: (r) => <span className="whitespace-nowrap text-xs text-muted" title={fmtDateTime(r.at)}>{relativeTime(r.at)}</span> },
            { key: 'kind', header: 'Mechanism', cell: (r) => <span className="text-[13px]">{r.kind.replace(/_/g, ' ')}<span className="block text-xs text-muted">{r.component}</span></span> },
            { key: 'outcome', header: 'Outcome', cell: (r) => <Badge tone={r.outcome === 'recovered' ? 'green' : 'red'} dot>{r.outcome.replace('_', ' ')}</Badge> },
            { key: 'attempts', header: 'Attempts', cell: (r) => <span className="tabular">{r.attempts}</span> },
            { key: 'detail', header: 'Detail', cell: (r) => <p className="line-clamp-2 max-w-[480px] text-xs text-muted">{r.detail}</p> },
            { key: 'incident_id', header: 'Incident', cell: (r) => r.incident_id ? <Link to={`/system/incidents/${r.incident_id}`} className="text-xs text-brand-600 hover:underline dark:text-brand-400">view</Link> : '—' },
          ]} />
      </Card>
    </div>
  )
}

/* ===================================================================== monitor */
const EVENT_TONE = { outage_detected: 'red', gave_up: 'red', restart_failed: 'red', restart_attempted: 'amber', restart_succeeded: 'green', recovered: 'green', monitor_started: 'sky', monitor_stopped: 'gray' }
function Monitor() {
  const { data, loading, error, reload } = useApi('/api/system/monitor', { interval: 15000 })
  const [busy, setBusy] = useState(false)
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (loading && !data) return <Skeleton className="h-64 w-full" />
  const st = data.state
  const age = st ? Date.now() / 1000 - st.heartbeat_at : null
  const alive = st && age < Math.max(90, (st.interval_s || 30) * 3)
  const sync = async () => { setBusy(true); try { const r = await api('/api/system/monitor/sync', { method: 'POST' }); toast.success(`Imported ${r.imported} event(s)`); reload(true) } catch (e) { toast.error(e.message) } finally { setBusy(false) } }
  const ts = (s) => (s ? fmtDateTime(new Date(s * 1000)) : '—')
  return (
    <div className="space-y-5">
      <div className="grid gap-5 lg:grid-cols-[1fr_1fr]">
        <Card>
          <CardHeader title="Independent monitor" description="A separate process that watches the API and restarts it after a crash (with limits)." icon={RadioTower}
            action={<Button size="sm" variant="secondary" icon={RefreshCw} loading={busy} onClick={sync}>Sync events</Button>} />
          <CardBody className="space-y-2 text-[13px]">
            {!st ? <Callout tone="amber" title="Not running">The monitor has never written its state file. Start it with the commands on the right.</Callout> : (
              <>
                <div className="flex items-center gap-2"><HealthBadge status={alive ? (st.status === 'up' ? 'operational' : 'degraded') : 'unavailable'} /><span className="text-muted">{alive ? `heartbeat ${Math.round(age)} s ago` : `no heartbeat for ${Math.round(age / 60)} min - the monitor itself is stopped`}</span></div>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 pt-2">
                  <dt className="text-muted">Watching</dt><dd className="truncate font-mono text-xs">{st.url}</dd>
                  <dt className="text-muted">API status seen</dt><dd>{st.status}</dd>
                  <dt className="text-muted">Checks / failed</dt><dd className="tabular">{st.checks} / {st.failed_checks}</dd>
                  <dt className="text-muted">Restarts (total)</dt><dd className="tabular">{st.restarts_total}</dd>
                  <dt className="text-muted">Supervisor</dt><dd>{st.supervisor || 'none (restart command only)'}</dd>
                  <dt className="text-muted">Check interval</dt><dd>{st.interval_s} s</dd>
                  <dt className="text-muted">Last OK</dt><dd>{ts(st.last_ok_at)}</dd>
                  <dt className="text-muted">Last outage</dt><dd>{ts(st.last_outage_at)}</dd>
                  <dt className="text-muted">Running since</dt><dd>{ts(st.started_at)}</dd>
                </dl>
              </>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Commands" description={`Run in the backend folder. State and events are stored in ${data.monitor_dir}.`} icon={ListTree} />
          <CardBody className="space-y-2">
            {[['status', 'Show the monitor state'], ['check', 'Check the API once'], ['start', 'Start in the background'], ['stop', 'Stop it'], ['install --with-backend', 'macOS: start at login with launchd'], ['events', 'Recent events']].map(([c, d]) => (
              <div key={c} className="flex flex-col gap-0.5 rounded-lg bg-subtle px-3 py-2 sm:flex-row sm:items-center sm:justify-between"><code className="font-mono text-[12px]">.venv/bin/python -m monitor {c}</code><span className="text-xs text-muted">{d}</span></div>
            ))}
            <p className="pt-1 text-xs text-muted">The monitor runs on this computer. It cannot help if the computer is shut down, loses power or the internet connection - use an external uptime check for that (see README → Monitoring).</p>
          </CardBody>
        </Card>
      </div>
      <Card>
        <CardHeader title="Monitor events" description="Outages, restarts and recoveries recorded by the monitor." icon={FileText} />
        <CardBody className="pt-3">
          {!data.events.length ? <p className="text-[13px] text-muted">No events recorded.</p> : (
            <ol className="space-y-2">{data.events.map((e, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2 text-[13px]"><span className="w-40 shrink-0 text-xs text-muted">{ts(e.ts)}</span><Badge tone={EVENT_TONE[e.event] || 'gray'}>{e.event.replace(/_/g, ' ')}</Badge><span className="text-xs text-muted">{e.error || e.reason || e.detail || (e.attempt ? `attempt ${e.attempt}` : '')}</span></li>
            ))}</ol>
          )}
        </CardBody>
      </Card>
    </div>
  )
}
