import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, CalendarDays, Clock3, Download, Info, MapPin, MapPinOff, Percent, Plus, Save, Trash2, UserCheck, UserMinus, Users, UserX } from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useApi } from '../lib/hooks'
import { fmtDateTime, fmtDMY, fmtPlainDate, fmtTime, pct, todayISO } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, ErrorState, Field, Input, PageHeader, Progress, Select, Skeleton, StatCard, Switch, Tabs } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { Dialog } from '../components/ui/dialog'
import { DayStatus, DAY_STATUS } from '../components/status'
import { MonthCalendar } from './Attendance'

const BASE = '/api/intern-attendance'
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

/** Intern attendance for administrators and authorised trainers: daily register, report, scan log and schedule. */
export default function InternAttendance() {
  const { user } = useAuth()
  const [tab, setTab] = useState('daily')
  const [day, setDay] = useState(todayISO())
  const [start, setStart] = useState(() => todayISO().slice(0, 8) + '01')
  const [end, setEnd] = useState(todayISO())
  const [dept, setDept] = useState('')
  const [statusF, setStatusF] = useState('')
  const [person, setPerson] = useState(null)
  const summary = useApi(`${BASE}/summary`, { params: { day }, interval: 30000 })
  const report = useApi(`${BASE}/report`, { params: { start, end, department: dept }, enabled: tab === 'report' })
  const records = useApi(`${BASE}/records`, { params: { start, end }, enabled: tab === 'records' })
  const schedule = useApi(`${BASE}/schedule`)
  const offices = useApi('/api/attendance/offices')
  const s = summary.data
  const departments = useMemo(() => [...new Set((s?.rows || []).map((r) => r.department).filter(Boolean))].sort(), [s])
  const isAdmin = user.role === 'admin'
  const eff = schedule.data?.effective
  const windowsText = eff ? eff.windows.map((w) => `${w.label} ${w.start}–${w.end}`).join(' · ') : ''

  const exportCsv = async () => {
    const a = tab === 'daily' ? day : start, b = tab === 'daily' ? day : end
    try { await download(`${BASE}/export.csv?start=${a}&end=${b}`, `intern_attendance_${a === b ? a : `${a}_${b}`}.csv`); toast.success('Report downloaded') } catch (e) { toast.error(e.message) }
  }
  const cp = (r, key) => {
    const c = r.checkpoints[key]
    if (!c) return <span className="text-faint">—</span>
    return <span className="inline-flex items-center gap-1.5 tabular">{fmtTime(c.scanned_at)}{c.location_status === 'flagged' ? <MapPinOff className="size-3.5 text-amber-500" title="Outside geofence" /> : <MapPin className="size-3.5 text-emerald-500" title={`${c.distance_m ?? '?'} m from office`} />}</span>
  }

  return (
    <>
      <PageHeader title="Intern Attendance" description={eff ? `QR + GPS check-ins · ${eff.mode === 'office' ? 'Office timings' : 'Internship schedule'}: ${windowsText} IST` : 'QR + GPS check-ins for interns'}
        actions={<Button variant="secondary" icon={Download} onClick={exportCsv} data-testid="intern-att-export">Download report (CSV)</Button>} />
      {offices.data && offices.data.filter((o) => o.is_active).length === 0 && (
        <Callout tone="amber" icon={AlertTriangle} title="No office location configured" className="mb-4">Interns cannot check in until an administrator sets the office geofence. {isAdmin && <Link to="/settings?tab=attendance" className="font-medium underline">Configure now</Link>}</Callout>
      )}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <StatCard label="Interns today" value={s?.total_interns} icon={Users} loading={!s} />
        <StatCard label="Present" value={s?.present} icon={UserCheck} tone="green" loading={!s} hint={s && `${s.full} full day`} />
        <StatCard label="Partial" value={s?.partial} icon={UserMinus} tone="amber" loading={!s} hint="Some checkpoints missed" />
        <StatCard label="Absent" value={s?.absent} icon={UserX} tone="red" loading={!s} hint={s && `${s.pending} not yet checked in`} />
        <StatCard label="Attendance rate" value={pct(s?.attendance_rate)} icon={Percent} tone="sky" loading={!s} hint={s && `${s.flagged} flagged scans`} />
      </div>

      <Card className="mt-4">
        <div className="flex flex-col gap-3 border-b border-line p-3 md:flex-row md:items-center md:justify-between">
          <Tabs value={tab} onChange={setTab} items={[{ value: 'daily', label: 'Daily register' }, { value: 'report', label: 'Monthly / range report' }, { value: 'records', label: 'Scan log' }, { value: 'schedule', label: 'Schedule' }]} />
          {tab !== 'schedule' && (
            <div className="flex flex-wrap items-center gap-2">
              {tab === 'daily' ? <Input type="date" value={day} max={todayISO()} onChange={(e) => setDay(e.target.value)} className="w-40" /> : (
                <><Input type="date" value={start} onChange={(e) => setStart(e.target.value)} className="w-40" /><span className="text-muted">→</span><Input type="date" value={end} max={todayISO()} onChange={(e) => setEnd(e.target.value)} className="w-40" /></>
              )}
            </div>
          )}
        </div>
        {tab === 'daily' && (summary.error ? <ErrorState error={summary.error} onRetry={summary.reload} /> : (
          <DataTable rows={(s?.rows || []).filter((r) => (!dept || r.department === dept) && (!statusF || r.status === statusF))} loading={!s} rowKey={(r) => r.intern_id}
            onRowClick={setPerson} searchKeys={['full_name', 'intern_code', 'institution']} searchPlaceholder="Search intern…"
            empty={<div className="py-10 text-center text-sm text-muted">No interns are scheduled on this day.</div>}
            filters={<>
              <Select value={dept} onChange={(e) => setDept(e.target.value)} className="w-40"><option value="">All departments</option>{departments.map((d) => <option key={d}>{d}</option>)}</Select>
              <Select value={statusF} onChange={(e) => setStatusF(e.target.value)} className="w-36"><option value="">All statuses</option>{['full', 'partial', 'in_progress', 'absent', 'pending'].map((x) => <option key={x} value={x}>{DAY_STATUS[x].label}</option>)}</Select>
            </>}
            columns={[
              { key: 'full_name', header: 'Intern', cell: (r) => <div><p className="font-medium">{r.full_name}</p><p className="text-xs text-muted">{r.intern_code}{r.department ? ` · ${r.department}` : ''}</p></div> },
              ...(s?.windows || []).map((w) => ({ key: w.key, header: w.label, sortValue: (r) => r.checkpoints[w.key]?.scanned_at || '', cell: (r) => cp(r, w.key) })),
              { key: 'count', header: 'Scans', cell: (r) => <span className="tabular">{r.count}/{s?.windows?.length}</span> },
              { key: 'missed', header: 'Missed', sortValue: (r) => r.missed.length, cell: (r) => r.missed.length ? <Badge tone="red">{r.missed.join(', ')}</Badge> : <span className="text-faint">—</span> },
              { key: 'status', header: 'Status', cell: (r) => <DayStatus status={r.status} /> },
            ]} />
        ))}
        {tab === 'report' && (
          <DataTable rows={report.data?.rows} loading={report.loading} rowKey={(r) => r.intern_id} onRowClick={setPerson} searchKeys={['full_name', 'intern_code', 'department', 'institution']}
            initialSort={{ key: 'percentage', dir: 'asc' }}
            filters={<Select value={dept} onChange={(e) => setDept(e.target.value)} className="w-40"><option value="">All departments</option>{departments.map((d) => <option key={d}>{d}</option>)}</Select>}
            columns={[
              { key: 'full_name', header: 'Intern', cell: (r) => <div><p className="font-medium">{r.full_name}</p><p className="text-xs text-muted">{r.intern_code}</p></div> },
              { key: 'department', header: 'Department', className: 'hidden md:table-cell', cell: (r) => r.department || '—' },
              { key: 'working_days', header: 'Days' },
              { key: 'full', header: 'Full' }, { key: 'partial', header: 'Partial' }, { key: 'absent', header: 'Absent' },
              { key: 'missed_checkpoints', header: 'Missed checkpoints', cell: (r) => r.missed_checkpoints ? <Badge tone="red">{r.missed_checkpoints}</Badge> : '0' },
              { key: 'flagged', header: 'Flagged', cell: (r) => (r.flagged ? <Badge tone="amber">{r.flagged}</Badge> : '0') },
              { key: 'percentage', header: 'Attendance', cell: (r) => <div className="flex w-32 items-center gap-2"><Progress value={r.percentage || 0} tone={r.percentage >= 85 ? 'green' : r.percentage >= 60 ? 'amber' : 'red'} /><span className="text-xs tabular">{pct(r.percentage)}</span></div> },
            ]} />
        )}
        {tab === 'records' && (
          <DataTable rows={records.data} loading={records.loading} dense searchKeys={['full_name', 'intern_code']} pageSize={25}
            columns={[
              { key: 'scanned_at', header: 'Server time', cell: (r) => <span className="tabular">{fmtDateTime(r.scanned_at)}</span> },
              { key: 'full_name', header: 'Intern', cell: (r) => <span>{r.full_name} <span className="text-xs text-muted">{r.intern_code}</span></span> },
              { key: 'window', header: 'Window', cell: (r) => <span className="capitalize">{r.window}</span> },
              { key: 'distance_m', header: 'Distance', cell: (r) => (r.distance_m !== null ? `${Math.round(r.distance_m)} m` : '—') },
              { key: 'accuracy_m', header: 'GPS ±', cell: (r) => (r.accuracy_m ? `${Math.round(r.accuracy_m)} m` : '—') },
              { key: 'location_status', header: 'Location', cell: (r) => <Badge tone={r.location_status === 'verified' ? 'green' : 'amber'}>{r.location_status}</Badge> },
            ]} />
        )}
        {tab === 'schedule' && <ScheduleEditor data={schedule.data} canEdit={isAdmin} onSaved={(d) => { schedule.setData(d); summary.reload(true) }} />}
      </Card>
      <Callout tone="gray" icon={Info} className="mt-4">GPS verification confirms the device location at scan time only. It cannot guarantee continuous presence and cannot prevent every form of location spoofing. Days before the date of joining and after the internship end date are never counted.</Callout>
      <InternMonth person={person} onClose={() => setPerson(null)} />
    </>
  )
}

function InternMonth({ person, onClose }) {
  const [month, setMonth] = useState(() => todayISO().slice(0, 7))
  const cal = useApi(person ? `${BASE}/interns/${person.intern_id}/month` : null, { params: { month }, enabled: !!person })
  const sm = cal.data?.summary
  return (
    <Dialog open={!!person} onClose={onClose} title={person ? `${person.full_name} · ${person.intern_code}` : ''} description={person ? [person.department, person.joined_on && `Joined ${fmtDMY(person.joined_on)}`, person.end_on && `ends ${fmtDMY(person.end_on)}`].filter(Boolean).join(' · ') : ''} size="lg">
      <div className="mb-3 flex items-center justify-between gap-2">
        <Input type="month" value={month} max={todayISO().slice(0, 7)} onChange={(e) => setMonth(e.target.value)} className="w-44" />
        {sm && <span className="text-[13px] text-muted">{pct(sm.percentage)} · {sm.full} full · {sm.partial} partial · {sm.absent} absent · {sm.missed_checkpoints} missed checkpoints</span>}
      </div>
      {cal.data ? <MonthCalendar days={cal.data.days} /> : <Skeleton className="h-56" />}
    </Dialog>
  )
}

function ScheduleEditor({ data, canEdit, onSaved }) {
  const [v, setV] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (data) setV(structuredClone(data.settings)) }, [data])
  if (!data || !v) return <CardBody><Skeleton className="h-40" /></CardBody>
  const office = data.office
  const setWin = (i, k, val) => setV((x) => ({ ...x, windows: x.windows.map((w, j) => (j === i ? { ...w, [k]: val } : w)) }))
  const save = async () => {
    setBusy(true)
    try {
      const body = { mode: v.mode, trainers_can_manage: !!v.trainers_can_manage }
      if (v.mode === 'custom') Object.assign(body, { windows: v.windows, working_days: v.working_days, day_end: v.day_end })
      onSaved(await api(`${BASE}/schedule`, { method: 'PUT', body }))
      toast.success('Intern schedule saved')
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <CardBody className="space-y-4">
      {!canEdit && <Callout tone="gray" icon={Info}>Only administrators can change the intern schedule.</Callout>}
      <Field label="Interns are measured against">
        <Select value={v.mode} disabled={!canEdit} onChange={(e) => setV({ ...v, mode: e.target.value })} className="max-w-sm" data-testid="intern-sched-mode">
          <option value="office">Office timings (same as employees)</option>
          <option value="custom">A separate internship schedule</option>
        </Select>
      </Field>
      {v.mode === 'office' ? (
        <Callout tone="gray" icon={Clock3}>Office timings: {office.windows.map((w) => `${w.label} ${w.start}–${w.end}`).join(' · ')} IST on {office.working_days.map((d) => DAYS[d]).join(', ')}. Change them in <Link to="/settings?tab=attendance" className="underline">Settings → Attendance</Link>.</Callout>
      ) : (
        <div className="space-y-3">
          <p className="text-[13px] font-medium">Check-in windows (IST)</p>
          {v.windows.map((w, i) => (
            <div key={i} className="flex flex-wrap items-end gap-2">
              <Field label="Label"><Input value={w.label} disabled={!canEdit} onChange={(e) => setWin(i, 'label', e.target.value)} className="w-36" /></Field>
              <Field label="Key"><Input value={w.key} disabled={!canEdit} onChange={(e) => setWin(i, 'key', e.target.value.toLowerCase().replace(/[^a-z_]/g, ''))} className="w-32" /></Field>
              <Field label="Opens"><Input type="time" value={w.start} disabled={!canEdit} onChange={(e) => setWin(i, 'start', e.target.value)} className="w-32" /></Field>
              <Field label="Closes"><Input type="time" value={w.end} disabled={!canEdit} onChange={(e) => setWin(i, 'end', e.target.value)} className="w-32" /></Field>
              {canEdit && v.windows.length > 1 && <Button variant="ghost" size="icon-sm" aria-label={`Remove ${w.label}`} onClick={() => setV({ ...v, windows: v.windows.filter((_, j) => j !== i) })}><Trash2 className="size-4" /></Button>}
            </div>
          ))}
          {canEdit && v.windows.length < 6 && <Button size="sm" variant="secondary" icon={Plus} onClick={() => setV({ ...v, windows: [...v.windows, { key: `window_${v.windows.length + 1}`.replace(/\d/g, (d) => 'abcdefghij'[d]), label: 'Check-in', start: '12:00', end: '12:30' }] })}>Add window</Button>}
          <Field label="Working days">
            <div className="flex flex-wrap gap-1.5">
              {DAYS.map((d, i) => {
                const on = v.working_days.includes(i)
                return <Button key={d} size="sm" variant={on ? 'primary' : 'secondary'} disabled={!canEdit} onClick={() => setV({ ...v, working_days: on ? v.working_days.filter((x) => x !== i) : [...v.working_days, i].sort() })}>{d}</Button>
              })}
            </div>
          </Field>
          <Field label="Internship day ends at" hint="Checkpoints not scanned by then count as missed."><Input type="time" value={v.day_end} disabled={!canEdit} onChange={(e) => setV({ ...v, day_end: e.target.value })} className="w-32" /></Field>
        </div>
      )}
      <Switch checked={!!v.trainers_can_manage} disabled={!canEdit} onChange={(c) => setV({ ...v, trainers_can_manage: c })} label="Trainers can view intern attendance" description="Authorised trainers see the daily register, reports and scan log (they cannot change the schedule)." />
      {canEdit && <Button icon={Save} loading={busy} onClick={save} data-testid="intern-sched-save">Save schedule</Button>}
    </CardBody>
  )
}
