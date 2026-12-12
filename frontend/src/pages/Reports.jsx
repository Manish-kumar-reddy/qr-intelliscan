import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Activity, CalendarCheck, ClipboardList, DoorOpen, Download, FileSpreadsheet } from 'lucide-react'
import { toast } from 'sonner'
import { download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { fmtDateTime, pct, todayISO } from '../lib/utils'
import { Badge, Button, Card, CardBody, CardHeader, Input, PageHeader, Select, Tabs } from '../components/ui/primitives'
import { ReportButtons } from './Monitor'
import { DataTable } from '../components/ui/table'

function csv(rows, cols) {
  const esc = (v) => `"${String(v ?? '').replaceAll('"', '""')}"`
  return [cols.map((c) => esc(c[1])).join(','), ...rows.map((r) => cols.map((c) => esc(typeof c[0] === 'function' ? c[0](r) : r[c[0]])).join(','))].join('\n')
}
const saveCsv = (text, name) => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv' })); a.download = name; a.click() }

export default function Reports() {
  const [params] = useSearchParams()
  const [tab, setTab] = useState(params.get('tab') || 'exports')
  return (
    <>
      <PageHeader title="Reports" description="Exports and the audit log of important administrative actions." />
      <Tabs value={tab} onChange={setTab} className="mb-4" items={[{ value: 'exports', label: 'Exports', icon: FileSpreadsheet }, { value: 'activity', label: 'Audit log', icon: Activity }]} />
      {tab === 'exports' ? <Exports /> : <AuditLog />}
    </>
  )
}

function Exports() {
  const [start, setStart] = useState(todayISO().slice(0, 8) + '01')
  const [end, setEnd] = useState(todayISO())
  const assessments = useApi('/api/assessments')
  const [aid, setAid] = useState('')
  const bookings = useApi('/api/rooms/bookings', { params: { start: `${start}T00:00`, end: `${end}T23:59`, include_cancelled: true } })
  const run = (fn) => fn().then(() => toast.success('Export ready')).catch((e) => toast.error(e.message))
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card>
        <CardHeader title="Attendance report" description="Daily status and scan times per employee" icon={CalendarCheck} />
        <CardBody className="space-y-3">
          <div className="grid grid-cols-2 gap-2"><Input type="date" value={start} onChange={(e) => setStart(e.target.value)} /><Input type="date" value={end} max={todayISO()} onChange={(e) => setEnd(e.target.value)} /></div>
          <Button className="w-full" icon={Download} onClick={() => run(() => download(`/api/attendance/export.csv?start=${start}&end=${end}`, `attendance_${start}_${end}.csv`))}>Download CSV</Button>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Assessment results" description="Marks, pass/fail, page switches, decisions and the violation timeline" icon={ClipboardList} />
        <CardBody className="space-y-3">
          <Select value={aid} onChange={(e) => setAid(e.target.value)}><option value="">Select assessment…</option>{(assessments.data || []).filter((a) => a.status !== 'draft').map((a) => <option key={a.id} value={a.id}>{a.title}</option>)}</Select>
          {aid ? <ReportButtons id={aid} /> : <p className="text-[13px] text-muted">Choose an assessment for its PDF, Excel and CSV report.</p>}
          <Button className="w-full" variant="ghost" icon={Download} disabled={!aid} onClick={() => run(() => download(`/api/assessments/${aid}/results.csv`, `results_${aid}.csv`))}>Answer by question (CSV)</Button>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Room bookings" description="All bookings in the selected date range" icon={DoorOpen} />
        <CardBody className="space-y-3">
          <p className="text-[13px] text-muted">{bookings.data ? `${bookings.data.length} bookings between ${start} and ${end}` : 'Loading…'}</p>
          <Button className="w-full" icon={Download} disabled={!bookings.data?.length} onClick={() => { saveCsv(csv(bookings.data, [['room_name', 'Room'], ['purpose', 'Purpose'], ['organizer', 'Organizer'], ['booked_by', 'Booked by'], [(b) => fmtDateTime(b.start_at), 'Start (IST)'], [(b) => fmtDateTime(b.end_at), 'End (IST)'], ['status', 'Status']]), `bookings_${start}_${end}.csv`); toast.success('Export ready') }}>Download CSV</Button>
        </CardBody>
      </Card>
    </div>
  )
}

const ACTION_TONE = (a) => (a.startsWith('ai.') ? 'brand' : a.includes('deleted') || a.includes('cancel') || a.includes('deactivated') || a.includes('rejected') || a.includes('foreign') ? 'red' : a.startsWith('auth') ? 'gray' : a.includes('created') || a.includes('applied') ? 'green' : 'sky')

function AuditLog() {
  const [action, setAction] = useState('')
  const { data, loading } = useApi('/api/activity', { params: { limit: 1000, action }, interval: 30000 })
  return (
    <Card>
      <DataTable rows={data} loading={loading} dense pageSize={25} searchKeys={['summary', 'actor', 'action']} searchPlaceholder="Search activity…"
        filters={<Select value={action} onChange={(e) => setAction(e.target.value)} className="w-44">
          <option value="">All actions</option>{['auth', 'employee', 'company', 'attendance', 'assessment', 'booking', 'room', 'ai', 'user', 'settings', 'office', 'system'].map((x) => <option key={x} value={x}>{x}</option>)}
        </Select>}
        toolbar={<Button variant="secondary" size="sm" icon={Download} disabled={!data?.length} onClick={() => saveCsv(csv(data, [[(a) => fmtDateTime(a.created_at), 'Time (IST)'], ['actor', 'Actor'], ['action', 'Action'], ['summary', 'Summary'], ['ip_address', 'IP']]), 'audit_log.csv')}>Export</Button>}
        columns={[
          { key: 'created_at', header: 'Time', cell: (a) => <span className="whitespace-nowrap tabular text-xs">{fmtDateTime(a.created_at)}</span> },
          { key: 'actor', header: 'Actor', cell: (a) => <span className="font-medium">{a.actor}</span> },
          { key: 'action', header: 'Action', cell: (a) => <Badge tone={ACTION_TONE(a.action)}>{a.action}</Badge> },
          { key: 'summary', header: 'Details', cell: (a) => <span className="text-muted">{a.summary}</span> },
          { key: 'ip_address', header: 'IP', className: 'hidden lg:table-cell', cell: (a) => <span className="font-mono text-xs text-faint">{a.ip_address || '—'}</span> },
        ]} />
    </Card>
  )
}
