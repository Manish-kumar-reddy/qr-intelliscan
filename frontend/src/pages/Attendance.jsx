import { useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { Bar, BarChart, CartesianGrid, Line, ComposedChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  AlertTriangle, CalendarCheck, CalendarDays, CheckCircle2, ChevronLeft, ChevronRight, Clock3, Download, Info, Loader2,
  MapPin, MapPinOff, Percent, ScanLine, Settings2, UserCheck, UserMinus, Users, UserX, XCircle,
} from 'lucide-react'
import { api, download } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime, fmtPlainDate, fmtTime, pct, todayISO } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, ErrorState, Input, PageHeader, Progress, Select, Skeleton, StatCard, Tabs } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { QrScanner } from '../components/QrScanner'
import { Checkpoints, DayStatus, DAY_STATUS, windowRange } from '../components/status'
import { Legend, axisProps, useChartTheme } from '../components/charts'
import { toast } from 'sonner'

export default function Attendance() {
  const { user } = useAuth()
  if (user.role === 'admin') return <AdminAttendance />
  if (user.role === 'intern') return <SelfAttendance base="/api/intern-attendance" who="intern" />
  return <SelfAttendance />
}

/* ===================================================================== Employee */
function getPosition() {
  return new Promise((resolve) => {
    if (!('geolocation' in navigator) || !window.isSecureContext) return resolve({ error: 'unsupported' })
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ latitude: p.coords.latitude, longitude: p.coords.longitude, accuracy: p.coords.accuracy }),
      (e) => resolve({ error: e.code === 1 ? 'permission_denied' : e.code === 3 ? 'timeout' : 'unavailable' }),
      { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 },
    )
  })
}

/** Own attendance (check in, today, calendar, history) for employees (default) or interns (separate API and schedule). */
export function SelfAttendance({ base = '/api/attendance', who = 'employee' }) {
  const today = useApi(`${base}/me/today`, { interval: 30000 })
  const [month, setMonth] = useState(() => todayISO().slice(0, 7))
  const cal = useApi(`${base}/me/month`, { params: { month } })
  const history = useApi(`${base}/me/history`)
  const [phase, setPhase] = useState('scan') // scan | locating | submitting | result
  const [result, setResult] = useState(null)

  const onScan = async (payload) => {
    setPhase('locating')
    const loc = await getPosition()
    setPhase('submitting')
    try {
      const r = await api(`${base}/scan`, { method: 'POST', body: { qr_payload: payload, ...(loc.error ? { location_error: loc.error } : loc) } })
      setResult({ ok: true, ...r })
      today.setData(r.today)
      cal.reload(true); history.reload(true)
    } catch (e) {
      setResult({ ok: false, message: e.message, reason: e.data?.reason, next: e.data?.next_window, distance: e.data?.distance_m })
    }
    setPhase('result')
  }

  // Camera on the Attendance page: the user's own ID card is processed automatically (no tap, no pop-up). The
  // scanner shows the outcome itself; the server still checks identity, geofence, time, window and duplicates.
  const pending = useRef(null)
  const scannerClosed = () => { if (pending.current) { setResult(pending.current); setPhase('result'); pending.current = null } }
  const autoProcess = async (payload) => {
    const loc = await getPosition()
    try {
      const r = await api(`${base}/scan`, { method: 'POST', body: { qr_payload: payload, ...(loc.error ? { location_error: loc.error } : loc) } })
      today.setData(r.today); cal.reload(true); history.reload(true)
      pending.current = { ok: true, ...r }        // shown on the page once the scanner closes itself
      return { ok: true, title: `${r.window?.label || 'Attendance'} check-in recorded`, message: `${fmtTime(r.record.scanned_at)}${r.record.distance_m != null ? ` · ${r.record.distance_m} m from office` : ''}${r.location_status === 'flagged' ? ' · flagged for review (outside the geofence)' : ''}` }
    } catch (e) {
      return { ok: false, title: 'Attendance not recorded', message: e.message }
    }
  }

  const t = today.data
  const shiftMonth = (d) => { const [y, m] = month.split('-').map(Number); const n = new Date(Date.UTC(y, m - 1 + d, 1)); setMonth(n.toISOString().slice(0, 7)) }

  if (today.error?.data?.reason === 'not_linked') {
    return (
      <>
        <PageHeader title="Attendance" />
        <EmptyState icon={UserX} title={`No ${who} record linked yet`} description={today.error.message} />
      </>
    )
  }

  return (
    <>
      <PageHeader title="Attendance" description={`Scan your own ${who} ID QR during each window. Location is verified against the office geofence using server time.`} />
      <div className="grid gap-4 xl:grid-cols-5">
        <Card className="xl:col-span-2">
          <CardHeader title="Check in" description={t?.current_window ? `${t.current_window.label} window is open` : t ? `Attendance windows: ${t.checkpoints.map((c) => c.start).join(', ')} IST` : ' '} icon={ScanLine} />
          <CardBody>
            <AnimatePresence mode="wait">
              {phase === 'scan' && (
                <motion.div key="scan" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                  {t && !t.current_window && <Callout tone="gray" icon={Clock3} className="mb-3">No window is open right now. {t.next_window && <>Next: <b>{t.next_window.label}</b> at {fmtDateTime(t.next_window.opens_at)}.</>} You can still scan — the server will confirm.</Callout>}
                  <QrScanner onResult={onScan} onProcess={autoProcess} onCancel={scannerClosed} intent="attendance" title={`Scan your own ${who} ID`} hint={`Open the camera and show your own ${who} ID card. It is recorded automatically once location and time are verified.`} />
                  <p className="mt-3 flex items-start gap-2 text-xs text-muted"><MapPin className="mt-0.5 size-3.5 shrink-0" />Your browser will ask for location permission after scanning.</p>
                </motion.div>
              )}
              {(phase === 'locating' || phase === 'submitting') && (
                <motion.div key="busy" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="flex flex-col items-center gap-3 py-16 text-center">
                  <div className="relative"><span className="absolute inset-0 animate-ping rounded-full bg-brand-400/30" /><div className="relative grid size-14 place-items-center rounded-full bg-brand-600 text-white">{phase === 'locating' ? <MapPin className="size-6" /> : <Loader2 className="size-6 animate-spin" />}</div></div>
                  <p className="font-medium">{phase === 'locating' ? 'Getting your location…' : 'Verifying with the server…'}</p>
                  <p className="text-xs text-muted">{phase === 'locating' ? 'Allow location access if prompted' : 'Checking identity, time window and geofence'}</p>
                </motion.div>
              )}
              {phase === 'result' && result && (
                <motion.div key="res" initial={{ opacity: 0, scale: 0.97 }} animate={{ opacity: 1, scale: 1 }} className="py-4 text-center">
                  <motion.div initial={{ scale: 0.5 }} animate={{ scale: 1 }} transition={{ type: 'spring', bounce: 0.5 }}
                    className={cn('mx-auto grid size-16 place-items-center rounded-full', result.ok ? (result.location_status === 'flagged' ? 'bg-amber-100 text-amber-600 dark:bg-amber-500/15' : 'bg-emerald-100 text-emerald-600 dark:bg-emerald-500/15') : 'bg-rose-100 text-rose-600 dark:bg-rose-500/15')}>
                    {result.ok ? (result.location_status === 'flagged' ? <MapPinOff className="size-8" /> : <CheckCircle2 className="size-8" />) : <XCircle className="size-8" />}
                  </motion.div>
                  {result.ok ? (
                    <>
                      <h3 className="mt-4 text-lg font-semibold">{result.window.label} check-in recorded</h3>
                      <p className="mt-1 text-[13px] text-muted">Server time {fmtTime(result.record.scanned_at)} · {result.office} · {result.record.distance_m} m from office</p>
                      {result.location_status === 'flagged' && <Callout tone="amber" className="mt-4 text-left" icon={AlertTriangle}>You were outside the geofence. This check-in is flagged for administrator review.</Callout>}
                    </>
                  ) : (
                    <>
                      <h3 className="mt-4 text-lg font-semibold">Check-in rejected</h3>
                      <p className="mx-auto mt-1 max-w-sm text-[13px] text-muted">{result.message}</p>
                      {result.next && <p className="mt-2 text-xs text-muted">Next window: {result.next.label}, {fmtDateTime(result.next.opens_at)}</p>}
                    </>
                  )}
                  <Button className="mt-5" variant="secondary" onClick={() => { setPhase('scan'); setResult(null) }}>{result.ok ? 'Done' : 'Try again'}</Button>
                </motion.div>
              )}
            </AnimatePresence>
          </CardBody>
        </Card>

        <div className="space-y-4 xl:col-span-3">
          <Card>
            <CardHeader title="Today" description={t ? fmtPlainDate(t.date, { weekday: 'long', day: 'numeric', month: 'long' }) : ' '} icon={CalendarCheck} action={t && <DayStatus status={t.status} />} />
            <CardBody>
              {today.error ? <ErrorState error={today.error} onRetry={today.reload} /> : !t ? <Skeleton className="h-28" /> : (
                <>
                  <Checkpoints checkpoints={t.checkpoints} />
                  <div className="mt-4 flex items-center gap-3"><Progress value={(100 * t.completed) / t.required} tone={t.completed === t.required ? 'green' : 'brand'} /><span className="shrink-0 text-xs tabular text-muted">{t.completed}/{t.required} checkpoints</span></div>
                </>
              )}
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Monthly calendar" icon={CalendarDays}
              description={cal.data?.summary.percentage !== undefined ? `${pct(cal.data.summary.percentage)} attendance · ${cal.data.summary.full} full · ${cal.data.summary.partial} partial · ${cal.data.summary.absent} absent${cal.data.summary.missed_checkpoints !== undefined ? ` · ${cal.data.summary.missed_checkpoints} missed checkpoints` : ''}` : ' '}
              action={<div className="flex items-center gap-1"><Button variant="ghost" size="icon-sm" onClick={() => shiftMonth(-1)} aria-label="Previous month"><ChevronLeft className="size-4" /></Button><span className="w-24 text-center text-[13px] font-medium">{fmtPlainDate(month + '-01', { month: 'short', year: 'numeric' })}</span><Button variant="ghost" size="icon-sm" onClick={() => shiftMonth(1)} disabled={month >= todayISO().slice(0, 7)} aria-label="Next month"><ChevronRight className="size-4" /></Button></div>} />
            <CardBody>{cal.data ? <MonthCalendar days={cal.data.days} required={t?.required || 3} /> : <Skeleton className="h-56" />}</CardBody>
          </Card>
        </div>
      </div>

      <Card className="mt-4">
        <CardHeader title="My attendance history" description="Every check-in uses the server's clock, not your device time" />
        <div className="mt-3">
          <DataTable rows={history.data} loading={history.loading} dense pageSize={10} initialSort={{ key: 'scanned_at', dir: 'desc' }} columns={[
            { key: 'work_date', header: 'Date', cell: (r) => fmtPlainDate(r.work_date, { weekday: 'short', day: 'numeric', month: 'short' }) },
            { key: 'window', header: 'Window', cell: (r) => <span className="capitalize">{r.window}</span> },
            { key: 'scanned_at', header: 'Time', cell: (r) => <span className="tabular">{fmtTime(r.scanned_at)}</span> },
            { key: 'distance_m', header: 'Distance', cell: (r) => (r.distance_m !== null ? `${Math.round(r.distance_m)} m` : '—') },
            { key: 'location_status', header: 'Location', cell: (r) => <Badge tone={r.location_status === 'verified' ? 'green' : 'amber'}>{r.location_status}</Badge> },
          ]} />
        </div>
      </Card>
      <Callout tone="gray" icon={Info} className="mt-4">{today.data?.disclaimer || 'GPS verification confirms device location at scan time only.'}</Callout>
    </>
  )
}

const CAL_CLS = {
  full: 'bg-emerald-500 text-white', partial: 'bg-amber-400 text-amber-950', absent: 'bg-rose-500/90 text-white', in_progress: 'bg-brand-500 text-white',
  pending: 'bg-subtle text-muted ring-1 ring-brand-300', non_working: 'text-faint', upcoming: 'text-faint', not_joined: 'text-faint', ended: 'text-faint',
}
export function MonthCalendar({ days, required = 3 }) {
  const first = new Date(days[0].date + 'T00:00:00Z').getUTCDay()
  const pad = (first + 6) % 7 // Monday first
  return (
    <div>
      <div className="grid grid-cols-7 gap-1.5 text-center text-[11px] font-medium text-faint">{['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((d) => <span key={d}>{d}</span>)}</div>
      <div className="mt-1.5 grid grid-cols-7 gap-1.5">
        {[...Array(pad)].map((_, i) => <span key={'p' + i} />)}
        {days.map((d) => (
          <div key={d.date} title={`${d.date}: ${DAY_STATUS[d.status]?.label || d.status} (${d.checkpoints}/${required})`}
            className={cn('flex aspect-square flex-col items-center justify-center rounded-lg text-[13px] font-medium tabular transition', CAL_CLS[d.status] || 'text-faint')}>
            {Number(d.date.slice(8))}
            {['full', 'partial', 'in_progress'].includes(d.status) && <span className="text-[9px] opacity-80">{d.checkpoints}/{required}</span>}
          </div>
        ))}
      </div>
      <div className="mt-4"><Legend items={[{ label: 'Full', color: '#10b981' }, { label: 'Partial', color: '#fbbf24' }, { label: 'Absent', color: '#f43f5e' }, { label: 'In progress', color: '#6366f1' }]} /></div>
    </div>
  )
}

/* ===================================================================== Admin */
function AdminAttendance() {
  const [tab, setTab] = useState('daily')
  const [day, setDay] = useState(todayISO())
  const [start, setStart] = useState(() => todayISO().slice(0, 8) + '01')
  const [end, setEnd] = useState(todayISO())
  const [dept, setDept] = useState('')
  const [statusF, setStatusF] = useState('')
  const summary = useApi('/api/attendance/summary', { params: { day }, interval: 30000 })
  const trend = useApi('/api/attendance/trend', { params: { days: 30 } })
  const report = useApi('/api/attendance/report', { params: { start, end, department: dept }, enabled: tab === 'report' })
  const records = useApi('/api/attendance/records', { params: { start, end }, enabled: tab === 'records' })
  const offices = useApi('/api/attendance/offices')
  const t = useChartTheme()
  const s = summary.data
  const departments = useMemo(() => [...new Set((s?.rows || []).map((r) => r.department))].sort(), [s])

  const exportCsv = async () => {
    try { await download(`/api/attendance/export.csv?start=${tab === 'daily' ? day : start}&end=${tab === 'daily' ? day : end}`, `attendance_${tab === 'daily' ? day : `${start}_${end}`}.csv`); toast.success('CSV exported') } catch (e) { toast.error(e.message) }
  }

  const cp = (r, key) => {
    const c = r.checkpoints[key]
    if (!c) return <span className="text-faint">—</span>
    return <span className="inline-flex items-center gap-1.5 tabular">{fmtTime(c.scanned_at)}{c.location_status === 'flagged' ? <MapPinOff className="size-3.5 text-amber-500" title="Outside geofence" /> : <MapPin className="size-3.5 text-emerald-500" title={`${c.distance_m ?? '?'} m from office`} />}</span>
  }

  return (
    <>
      <PageHeader title="Attendance" description="QR + GPS geofenced check-ins · Morning 10:00–10:30 · Afternoon 14:00–14:30 · Evening 17:30–18:00 IST"
        actions={<><Button variant="secondary" icon={Download} onClick={exportCsv}>Export CSV</Button><Link to="/settings?tab=attendance"><Button variant="secondary" icon={Settings2}>Geofence</Button></Link></>} />
      {offices.data && offices.data.filter((o) => o.is_active).length === 0 && (
        <Callout tone="amber" icon={AlertTriangle} title="No office location configured" className="mb-4">Employees cannot check in until you set the office coordinates and geofence radius. <Link to="/settings?tab=attendance" className="font-medium underline">Configure now</Link></Callout>
      )}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <StatCard label="Total employees" value={s?.total_employees} icon={Users} loading={!s} />
        <StatCard label="Present" value={s?.present} icon={UserCheck} tone="green" loading={!s} hint={s && `${s.full} full day`} />
        <StatCard label="Partial" value={s?.partial} icon={UserMinus} tone="amber" loading={!s} hint="1–2 checkpoints" />
        <StatCard label="Absent" value={s?.absent} icon={UserX} tone="red" loading={!s} hint={s && `${s.pending} not yet checked in`} />
        <StatCard label="Attendance rate" value={pct(s?.attendance_rate)} icon={Percent} tone="sky" loading={!s} hint={s && `${s.flagged} flagged scans`} />
      </div>

      <Card className="mt-4">
        <CardHeader title="Daily & monthly trend" description="Last 30 days (working days)" action={<Legend items={[{ label: 'Full', color: t.colors.full }, { label: 'Partial', color: t.colors.partial }, { label: 'Absent', color: t.colors.absent }, { label: 'Rate %', color: t.colors.sky }]} />} />
        <CardBody className="h-[260px]">
          {!trend.data ? <Skeleton className="h-full" /> : (
            <ResponsiveContainer>
              <ComposedChart data={trend.data}>
                <CartesianGrid vertical={false} stroke={t.grid} />
                <XAxis dataKey="date" tickFormatter={(d) => fmtPlainDate(d)} {...axisProps(t)} minTickGap={16} />
                <YAxis yAxisId="c" allowDecimals={false} width={28} {...axisProps(t)} />
                <YAxis yAxisId="r" orientation="right" domain={[0, 100]} unit="%" width={38} {...axisProps(t)} />
                <Tooltip {...t.tooltip} labelFormatter={(d) => fmtPlainDate(d, { weekday: 'short', day: 'numeric', month: 'short' })} />
                <Bar yAxisId="c" dataKey="full" name="Full" stackId="a" fill={t.colors.full} />
                <Bar yAxisId="c" dataKey="partial" name="Partial" stackId="a" fill={t.colors.partial} />
                <Bar yAxisId="c" dataKey="absent" name="Absent" stackId="a" fill={t.colors.absent} radius={[3, 3, 0, 0]} />
                <Line yAxisId="r" dataKey="rate" name="Rate %" stroke={t.colors.sky} strokeWidth={2} dot={false} />
              </ComposedChart>
            </ResponsiveContainer>
          )}
        </CardBody>
      </Card>

      <Card className="mt-4">
        <div className="flex flex-col gap-3 border-b border-line p-3 md:flex-row md:items-center md:justify-between">
          <Tabs value={tab} onChange={setTab} items={[{ value: 'daily', label: 'Daily register' }, { value: 'report', label: 'Employee report' }, { value: 'records', label: 'Scan log' }]} />
          <div className="flex flex-wrap items-center gap-2">
            {tab === 'daily' ? <Input type="date" value={day} max={todayISO()} onChange={(e) => setDay(e.target.value)} className="w-40" /> : (
              <><Input type="date" value={start} onChange={(e) => setStart(e.target.value)} className="w-40" /><span className="text-muted">→</span><Input type="date" value={end} max={todayISO()} onChange={(e) => setEnd(e.target.value)} className="w-40" /></>
            )}
          </div>
        </div>
        {tab === 'daily' && (
          summary.error ? <ErrorState error={summary.error} onRetry={summary.reload} /> : (
            <DataTable rows={(s?.rows || []).filter((r) => (!dept || r.department === dept) && (!statusF || r.status === statusF))} loading={!s} rowKey={(r) => r.employee_id}
              searchKeys={['full_name', 'employee_code']} searchPlaceholder="Search employee…"
              filters={<>
                <Select value={dept} onChange={(e) => setDept(e.target.value)} className="w-40"><option value="">All departments</option>{departments.map((d) => <option key={d}>{d}</option>)}</Select>
                <Select value={statusF} onChange={(e) => setStatusF(e.target.value)} className="w-36"><option value="">All statuses</option>{['full', 'partial', 'in_progress', 'absent', 'pending'].map((x) => <option key={x} value={x}>{DAY_STATUS[x].label}</option>)}</Select>
              </>}
              columns={[
                { key: 'full_name', header: 'Employee', cell: (r) => <div><p className="font-medium">{r.full_name}</p><p className="text-xs text-muted">{r.employee_code} · {r.department}</p></div> },
                ...(s?.windows || []).map((w) => ({ key: w.key, header: `${w.label}`, sortValue: (r) => r.checkpoints[w.key]?.scanned_at || '', cell: (r) => cp(r, w.key) })),
                { key: 'count', header: 'Scans', cell: (r) => <span className="tabular">{r.count}/{s?.windows?.length || 3}</span> },
                { key: 'status', header: 'Status', cell: (r) => <DayStatus status={r.status} /> },
              ]} />
          )
        )}
        {tab === 'report' && (
          <DataTable rows={report.data?.rows} loading={report.loading} rowKey={(r) => r.employee_id} searchKeys={['full_name', 'employee_code', 'department']}
            initialSort={{ key: 'percentage', dir: 'asc' }}
            filters={<Select value={dept} onChange={(e) => setDept(e.target.value)} className="w-40"><option value="">All departments</option>{departments.map((d) => <option key={d}>{d}</option>)}</Select>}
            columns={[
              { key: 'full_name', header: 'Employee', cell: (r) => <div><p className="font-medium">{r.full_name}</p><p className="text-xs text-muted">{r.employee_code}</p></div> },
              { key: 'department', header: 'Department', className: 'hidden md:table-cell' },
              { key: 'working_days', header: 'Days' },
              { key: 'full', header: 'Full' }, { key: 'partial', header: 'Partial' }, { key: 'absent', header: 'Absent' },
              { key: 'flagged', header: 'Flagged', cell: (r) => (r.flagged ? <Badge tone="amber">{r.flagged}</Badge> : '0') },
              { key: 'percentage', header: 'Attendance', cell: (r) => <div className="flex w-32 items-center gap-2"><Progress value={r.percentage || 0} tone={r.percentage >= 85 ? 'green' : r.percentage >= 60 ? 'amber' : 'red'} /><span className="text-xs tabular">{pct(r.percentage)}</span></div> },
            ]} />
        )}
        {tab === 'records' && (
          <DataTable rows={records.data} loading={records.loading} dense searchKeys={['full_name', 'employee_code']} pageSize={25}
            columns={[
              { key: 'scanned_at', header: 'Server time', cell: (r) => <span className="tabular">{fmtDateTime(r.scanned_at)}</span> },
              { key: 'full_name', header: 'Employee' },
              { key: 'window', header: 'Window', cell: (r) => <span className="capitalize">{r.window}</span> },
              { key: 'distance_m', header: 'Distance', cell: (r) => (r.distance_m !== null ? `${Math.round(r.distance_m)} m` : '—') },
              { key: 'accuracy_m', header: 'GPS ±', cell: (r) => (r.accuracy_m ? `${Math.round(r.accuracy_m)} m` : '—') },
              { key: 'location_status', header: 'Location', cell: (r) => <Badge tone={r.location_status === 'verified' ? 'green' : 'amber'}>{r.location_status}</Badge> },
            ]} />
        )}
      </Card>
      <Callout tone="gray" icon={Info} className="mt-4">GPS verification confirms the device location at scan time only. It cannot guarantee continuous presence and cannot prevent every form of location spoofing. Use flagged scans as signals for review, not proof.</Callout>
    </>
  )
}
