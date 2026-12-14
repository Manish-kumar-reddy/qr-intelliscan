import { Link, Navigate, useNavigate } from 'react-router-dom'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  Activity, ArrowRight, Bot, Briefcase, CalendarCheck, CalendarClock, CalendarPlus, CheckCircle2, ClipboardList, DoorOpen, GraduationCap,
  IdCard, Percent, PlusCircle, ScanLine, UserPlus, Users, Clock3, Trophy, Timer,
} from 'lucide-react'
import { useAuth } from '../lib/auth'
import { useApi } from '../lib/hooks'
import { cn, fmtPlainDate, fmtTime, pct, relativeTime, fmtDateTime, plural } from '../lib/utils'
import { Avatar, Badge, Button, Card, CardBody, CardHeader, EmptyState, ErrorState, PageHeader, Progress, Skeleton, StatCard } from '../components/ui/primitives'
import { Legend, axisProps, useChartTheme } from '../components/charts'
import { ActiveAssessments, JoinButton } from '../components/ActiveAssessments'
import { AssessmentState, Checkpoints, DayStatus, RoomState } from '../components/status'
import { QrImage } from '../components/Qr'

const greeting = () => { const h = new Date().getHours(); return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening' }

export default function Dashboard() {
  const { user } = useAuth()
  if (user.role === 'tech_support') return <Navigate to="/system" replace />
  const C = { admin: AdminDashboard, employee: EmployeeDashboard, trainer: TrainerDashboard, intern: InternDashboard }[user.role]
  return C ? <C /> : null
}

/* ===================================================================== Admin */
function AdminDashboard() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const { data, loading, error, reload } = useApi('/api/dashboard/admin', { interval: 30000 })
  const t = useChartTheme()
  const k = data?.kpis || {}
  if (error) return <ErrorState error={error} onRetry={reload} />

  const quick = [
    { label: 'Add employee', icon: UserPlus, to: '/employees?new=1' },
    { label: 'Add intern', icon: GraduationCap, to: '/interns?new=1' },
    { label: 'Book a room', icon: DoorOpen, to: '/rooms' },
    { label: 'New assessment', icon: PlusCircle, to: '/assessments/new' },
    { label: 'Ask AI assistant', icon: Bot, to: '/ai' },
  ]

  return (
    <>
      <PageHeader eyebrow={data?.company_name} title={`${greeting()}, ${user.full_name.split(' ')[0]}`} description="Here's what's happening across your workplace today."
        actions={<><Button variant="secondary" icon={CalendarCheck} onClick={() => navigate('/attendance')}>Attendance</Button><Button icon={Bot} onClick={() => navigate('/ai')}>AI Assistant</Button></>} />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Total employees" value={k.total_employees} icon={Users} loading={loading} hint={k.reported_headcount ? `${k.reported_headcount} reported headcount` : 'Registered records'} />
        <StatCard label="Present today" value={k.present_today !== undefined ? `${k.present_today}/${k.total_employees}` : null} icon={CalendarCheck} tone="green" loading={loading}
          hint={k.is_working_day === false ? 'Non-working day' : `${k.full_today ?? 0} full · ${k.partial_today ?? 0} partial · ${k.absent_today ?? 0} absent`} />
        <StatCard label="Attendance rate" value={pct(k.attendance_rate, 0)} icon={Percent} tone="sky" loading={loading} hint={`${k.pending_today ?? 0} yet to check in`} />
        <StatCard label="Active assessments" value={k.active_assessments} icon={ClipboardList} tone="violet" loading={loading} hint={`${k.total_interns ?? 0} interns enrolled`} />
        <StatCard label="Rooms available" value={k.rooms_total !== undefined ? `${k.rooms_available}/${k.rooms_total}` : null} icon={DoorOpen} tone="green" loading={loading} hint={`${k.rooms_occupied ?? 0} occupied · ${k.rooms_reserved ?? 0} starting soon`} />
        <StatCard label="Occupied rooms" value={k.rooms_occupied} icon={Timer} tone="red" loading={loading} hint="Based on live server time" />
        <StatCard label="Total interns" value={k.total_interns} icon={GraduationCap} tone="amber" loading={loading} hint={`${k.total_assessments ?? 0} assessments created`} />
        <StatCard label="Open positions" value={k.open_positions} icon={Briefcase} loading={loading} hint="From company hiring plan" />
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Attendance trend" description="Last 14 days · working days only" action={<Legend items={[{ label: 'Full', color: t.colors.full }, { label: 'Partial', color: t.colors.partial }, { label: 'Absent', color: t.colors.absent }]} />} />
          <CardBody className="h-[280px] pt-3">
            {loading && !data ? <Skeleton className="h-full w-full" /> : (
              <ResponsiveContainer>
                <BarChart data={data.attendance_trend} barCategoryGap="22%">
                  <CartesianGrid vertical={false} stroke={t.grid} />
                  <XAxis dataKey="date" tickFormatter={(d) => fmtPlainDate(d)} {...axisProps(t)} />
                  <YAxis allowDecimals={false} width={28} {...axisProps(t)} />
                  <Tooltip {...t.tooltip} labelFormatter={(d) => fmtPlainDate(d, { weekday: 'short', day: 'numeric', month: 'short' })} />
                  <Bar dataKey="full" name="Full" stackId="a" fill={t.colors.full} />
                  <Bar dataKey="partial" name="Partial" stackId="a" fill={t.colors.partial} />
                  <Bar dataKey="absent" name="Absent" stackId="a" fill={t.colors.absent} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Quick actions" description="Common administrative tasks" />
          <CardBody className="grid grid-cols-2 gap-2">
            {quick.map((q) => (
              <Link key={q.label} to={q.to} className="group flex flex-col gap-3 rounded-xl border border-line p-3.5 transition hover:border-brand-300 hover:bg-brand-50/40 dark:hover:bg-brand-500/5">
                <q.icon className="size-5 text-brand-600 dark:text-brand-400" />
                <span className="flex items-center justify-between text-[13px] font-medium">{q.label}<ArrowRight className="size-3.5 -translate-x-1 opacity-0 transition group-hover:translate-x-0 group-hover:opacity-100" /></span>
              </Link>
            ))}
          </CardBody>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card>
          <CardHeader title="Assessment performance" description="Accuracy of recent assessments" />
          <CardBody className="h-[260px] pt-3">
            {loading && !data ? <Skeleton className="h-full" /> : data.assessment_performance.length === 0 ? <EmptyState icon={ClipboardList} title="No published assessments" /> : (
              <ResponsiveContainer>
                <BarChart data={data.assessment_performance} layout="vertical" margin={{ left: 0, right: 12 }}>
                  <CartesianGrid horizontal={false} stroke={t.grid} />
                  <XAxis type="number" domain={[0, 100]} unit="%" {...axisProps(t)} />
                  <YAxis type="category" dataKey="title" width={110} tickFormatter={(s) => (s.length > 16 ? s.slice(0, 15) + '…' : s)} {...axisProps(t)} />
                  <Tooltip {...t.tooltip} formatter={(v, n, p) => [`${v}% · ${p.payload.participants} interns`, 'Accuracy']} />
                  <Bar dataKey="accuracy" fill={t.colors.brand} radius={[0, 4, 4, 0]} barSize={16} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Room utilisation" description="Booked share of working hours · last 7 days" />
          <CardBody className="space-y-3.5 pt-4">
            {loading && !data ? [...Array(4)].map((_, i) => <Skeleton key={i} className="h-8" />) : data.room_utilization.map((r) => (
              <div key={r.room_id}>
                <div className="mb-1.5 flex items-center justify-between text-[13px]"><span className="font-medium">{r.name}</span><span className="tabular text-muted">{r.booked_hours} h · {pct(r.utilization_pct)}</span></div>
                <Progress value={r.utilization_pct} tone={r.utilization_pct > 70 ? 'amber' : 'brand'} />
              </div>
            ))}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Recent activity" description="Audit log of important actions" action={<Button variant="ghost" size="sm" onClick={() => navigate('/reports?tab=activity')}>View all</Button>} />
          <CardBody className="pt-3">
            {loading && !data ? <Skeleton className="h-40" /> : (
              <ul className="space-y-3">
                {data.recent_activity.slice(0, 7).map((a) => (
                  <li key={a.id} className="flex gap-3">
                    <div className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-full bg-subtle text-muted"><Activity className="size-3.5" /></div>
                    <div className="min-w-0">
                      <p className="line-clamp-2 text-[13px] leading-snug">{a.summary}</p>
                      <p className="text-xs text-faint">{a.actor} · {relativeTime(a.created_at)}</p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </CardBody>
        </Card>
      </div>
    </>
  )
}

/* ===================================================================== Employee */
function EmployeeDashboard() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const today = useApi('/api/attendance/me/today', { interval: 30000 })
  const month = useApi('/api/attendance/me/month')
  const rooms = useApi('/api/rooms', { interval: 30000 })
  const me = useApi('/api/employees/me')
  const nw = today.data?.next_window

  return (
    <>
      <PageHeader title={`${greeting()}, ${user.full_name.split(' ')[0]}`} description={user.employee ? `${user.employee.designation} · ${user.employee.department}` : 'Employee workspace'}
        actions={<Button icon={ScanLine} onClick={() => navigate('/attendance')}>Mark attendance</Button>} />
      <ActiveAssessments className="mb-4" />
      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Today's attendance" description={today.data ? fmtPlainDate(today.data.date, { weekday: 'long', day: 'numeric', month: 'long' }) : ' '} icon={CalendarCheck}
            action={today.data && <DayStatus status={today.data.status} />} />
          <CardBody>
            {today.loading && !today.data ? <Skeleton className="h-28" /> : today.error ? <ErrorState error={today.error} onRetry={today.reload} /> : (
              <>
                <Checkpoints checkpoints={today.data.checkpoints} />
                {nw && (
                  <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-subtle px-4 py-3 text-[13px]">
                    <span className="flex items-center gap-2"><Clock3 className="size-4 text-brand-600" />{nw.is_open ? <><b>{nw.label}</b> window is open until {fmtTime(nw.closes_at)}</> : <>Next: <b>{nw.label}</b> opens {fmtDateTime(nw.opens_at)}</>}</span>
                    {nw.is_open && <Button size="sm" onClick={() => navigate('/attendance')}>Check in now</Button>}
                  </div>
                )}
              </>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="My ID card" description="Scan to view your verified profile" icon={IdCard} />
          <CardBody className="flex items-center gap-4">
            {me.data ? <QrImage src={me.data.qr_image} size={120} /> : <Skeleton className="size-[120px]" />}
            <div className="space-y-2">
              <p className="font-mono text-sm font-semibold">{me.data?.employee_code}</p>
              <p className="text-xs text-muted">Use this QR for attendance check-ins.</p>
              <Button size="sm" variant="secondary" onClick={() => navigate('/profile')}>Open ID card</Button>
            </div>
          </CardBody>
        </Card>
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <StatCard label="Attendance this month" value={pct(month.data?.summary.percentage, 0)} icon={Percent} tone="green" loading={month.loading} hint={month.data && `${month.data.summary.checkpoints}/${month.data.summary.expected_checkpoints} checkpoints`} />
        <StatCard label="Full days" value={month.data?.summary.full} icon={CheckCircle2} loading={month.loading} hint={month.data && `${month.data.summary.partial} partial · ${month.data.summary.absent} absent`} />
        <StatCard label="Rooms available now" value={rooms.data ? `${rooms.data.filter((r) => r.status.state === 'available').length}/${rooms.data.length}` : null} icon={DoorOpen} tone="sky" loading={rooms.loading} />
      </div>
      <Card className="mt-4">
        <CardHeader title="Meeting rooms" description="Live availability" action={<Button variant="ghost" size="sm" onClick={() => navigate('/rooms')}>All rooms</Button>} />
        <CardBody className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {(rooms.data || []).slice(0, 6).map((r) => (
            <Link key={r.id} to={`/rooms/${r.id}`} className="flex items-center justify-between rounded-xl border border-line p-3 transition hover:bg-subtle/60">
              <div><p className="text-[13px] font-medium">{r.name}</p><p className="text-xs text-muted">Floor {r.floor} · {r.capacity} seats</p></div>
              <RoomState state={r.status.state} />
            </Link>
          ))}
        </CardBody>
      </Card>
    </>
  )
}

/* ===================================================================== Trainer */
function TrainerDashboard() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const { data, loading, error, reload } = useApi('/api/dashboard/trainer', { interval: 15000 })
  const t = useChartTheme()
  const k = data?.kpis || {}
  if (error) return <ErrorState error={error} onRetry={reload} />
  return (
    <>
      <PageHeader title={`${greeting()}, ${user.full_name.split(' ')[0]}`} description="Monitor your assessments and class performance in near real time."
        actions={<><Button variant="secondary" icon={CalendarPlus} onClick={() => navigate('/rooms')}>Book a room</Button><Button icon={PlusCircle} onClick={() => navigate('/assessments/new')}>New assessment</Button></>} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Live assessments" value={k.active} icon={ClipboardList} tone="green" loading={loading} hint={`${k.total_assessments ?? 0} total · ${k.drafts ?? 0} drafts`} />
        <StatCard label="Participating interns" value={k.participants} icon={GraduationCap} loading={loading} hint={`of ${k.total_interns ?? 0} enrolled`} />
        <StatCard label="Submissions" value={k.submissions} icon={ScanLine} tone="sky" loading={loading} hint="QR answer scans" />
        <StatCard label="Class accuracy" value={pct(k.accuracy, 0)} icon={Trophy} tone="amber" loading={loading} hint="Across all assessments" />
      </div>
      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Class performance" description="Accuracy and participation per assessment" action={<Legend items={[{ label: 'Accuracy %', color: t.colors.brand }]} />} />
          <CardBody className="h-[280px]">
            {loading && !data ? <Skeleton className="h-full" /> : data.performance.length === 0 ? <EmptyState title="No assessments yet" action={<Button size="sm" onClick={() => navigate('/assessments/new')}>Create one</Button>} /> : (
              <ResponsiveContainer>
                <AreaChart data={data.performance}>
                  <defs><linearGradient id="acc" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={t.colors.brand} stopOpacity={0.25} /><stop offset="1" stopColor={t.colors.brand} stopOpacity={0} /></linearGradient></defs>
                  <CartesianGrid vertical={false} stroke={t.grid} />
                  <XAxis dataKey="title" tickFormatter={(s) => (s.length > 14 ? s.slice(0, 13) + '…' : s)} {...axisProps(t)} />
                  <YAxis domain={[0, 100]} width={32} unit="%" {...axisProps(t)} />
                  <Tooltip {...t.tooltip} formatter={(v, n, p) => [`${v}% · ${p.payload.participants} interns`, 'Accuracy']} />
                  <Area dataKey="accuracy" stroke={t.colors.brand} strokeWidth={2} fill="url(#acc)" dot={{ r: 3, fill: t.colors.brand }} />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Latest submissions" description="Auto-refreshes every 15 s" />
          <CardBody className="pt-3">
            {!data ? <Skeleton className="h-48" /> : data.recent.length === 0 ? <EmptyState title="No submissions yet" /> : (
              <ul className="space-y-2.5">
                {data.recent.map((s, i) => (
                  <li key={i} className="flex items-center gap-3">
                    <Avatar name={s.intern} size={30} />
                    <div className="min-w-0 flex-1"><p className="truncate text-[13px] font-medium">{s.intern}</p><p className="truncate text-xs text-muted">{s.assessment} · Q{s.question} · {relativeTime(s.submitted_at)}</p></div>
                    <Badge tone={s.is_correct ? 'green' : 'red'}>{s.letter}</Badge>
                  </li>
                ))}
              </ul>
            )}
          </CardBody>
        </Card>
      </div>
      <TrainerRooms rooms={data?.rooms} loading={loading && !data} />
    </>
  )
}

function TrainerRooms({ rooms, loading }) {
  const navigate = useNavigate()
  return (
    <div className="mt-4 grid gap-4 xl:grid-cols-3">
      <Card>
        <CardHeader title="Meeting rooms" description="Live availability from the booking schedule" icon={DoorOpen} action={<Button variant="ghost" size="sm" onClick={() => navigate('/rooms')}>View all</Button>} />
        <CardBody className="space-y-3 pt-3">
          {loading || !rooms ? <Skeleton className="h-28" /> : (
            <>
              <div className="grid grid-cols-3 gap-2 text-center">
                {[['Available', rooms.available, 'text-emerald-600 dark:text-emerald-400'], ['Starting soon', rooms.reserved, 'text-amber-600 dark:text-amber-400'], ['In use', rooms.occupied, 'text-rose-600 dark:text-rose-400']].map(([l, v, c]) => (
                  <div key={l} className="rounded-xl bg-subtle p-3"><p className={cn('text-xl font-semibold tabular', c)}>{v}</p><p className="text-[11px] text-muted">{l}</p></div>
                ))}
              </div>
              <Progress value={rooms.total ? (100 * rooms.available) / rooms.total : 0} />
              <p className="text-xs text-muted">{rooms.available} of {rooms.total} rooms free right now</p>
              <Button className="w-full" icon={CalendarPlus} onClick={() => navigate('/rooms')}>Book a room</Button>
            </>
          )}
        </CardBody>
      </Card>
      <Card className="xl:col-span-2">
        <CardHeader title="My bookings" description="Your upcoming room reservations" icon={CalendarClock} action={<Button variant="ghost" size="sm" onClick={() => navigate('/bookings')}>{rooms?.my_upcoming_count ? `View all ${rooms.my_upcoming_count}` : 'Booking history'}</Button>} />
        <CardBody className="pt-3">
          {loading || !rooms ? <Skeleton className="h-28" /> : rooms.my_upcoming.length === 0 ? (
            <EmptyState icon={CalendarClock} title="No upcoming bookings" description="Reserve a room for a training session, assessment or workshop." className="py-6" action={<Button size="sm" onClick={() => navigate('/rooms')}>Find a room</Button>} />
          ) : (
            <ul className="divide-y divide-line">
              {rooms.my_upcoming.map((b) => (
                <li key={b.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-[13px]">
                  <div className="min-w-0"><p className="truncate font-medium">{b.purpose}</p><p className="text-xs text-muted">{b.room_name} · Room {b.room_number}</p></div>
                  <div className="text-right"><p className="tabular">{fmtDateTime(b.start_at)} – {fmtTime(b.end_at)}</p><p className="text-xs text-muted">{relativeTime(b.start_at)}</p></div>
                </li>
              ))}
            </ul>
          )}
        </CardBody>
      </Card>
    </div>
  )
}

/* ===================================================================== Intern */
function InternDashboard() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const { data, loading, error, reload } = useApi('/api/assessments', { interval: 20000 })
  if (error) return <ErrorState error={error} onRetry={reload} />
  const live = (data || []).filter((a) => a.state === 'active')
  const upcoming = (data || []).filter((a) => a.state === 'scheduled')
  const done = (data || []).filter((a) => a.state === 'ended' || (a.answered >= a.question_count && a.question_count > 0))
  const released = (data || []).filter((a) => a.results_released)
  return (
    <>
      <PageHeader title={`${greeting()}, ${user.full_name.split(' ')[0]}`} description="Scan the QR code next to your chosen answer to submit it."
        actions={<Button size="lg" icon={ScanLine} onClick={() => navigate('/scan')}>Scan answer</Button>} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Live now" value={live.length} icon={ClipboardList} tone="green" loading={loading} />
        <StatCard label="Upcoming" value={upcoming.length} icon={Clock3} tone="sky" loading={loading} />
        <StatCard label="Completed" value={done.length} icon={CheckCircle2} loading={loading} />
        <StatCard label="Results released" value={released.length} icon={Trophy} tone="amber" loading={loading} />
      </div>
      <Card className="mt-4">
        <CardHeader title="Active assessments" description="Answer by scanning the option QR codes shown by your trainer" />
        <CardBody className="space-y-3">
          {loading && !data ? <Skeleton className="h-24" /> : live.length === 0 ? <EmptyState icon={ClipboardList} title="No live assessments" description="When your trainer starts an assessment it will appear here." /> : live.map((a) => (
            <div key={a.id} className="flex flex-col gap-3 rounded-xl border border-line p-4 sm:flex-row sm:items-center">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2"><p className="font-semibold">{a.title}</p><AssessmentState state={a.state} /></div>
                <p className="mt-0.5 text-xs text-muted">{a.created_by} · {plural(a.question_count, 'question')}{a.ends_at && ` · closes ${fmtDateTime(a.ends_at)}`}</p>
                <div className="mt-2 flex items-center gap-3"><Progress value={(100 * a.answered) / (a.question_count || 1)} className="max-w-[220px]" /><span className="text-xs tabular text-muted">{a.answered}/{a.question_count} answered</span></div>
              </div>
              <div className="flex gap-2"><Button variant="secondary" onClick={() => navigate(`/assessments/${a.id}`)}>Progress</Button>{a.attempt && a.attempt.status !== 'in_progress' ? <Badge tone={a.attempt.status === 'terminated' ? 'red' : 'green'}>{a.attempt.status === 'terminated' ? 'Ended' : 'Submitted'}</Badge> : <JoinButton a={a} joined={!!a.attempt} />}</div>
            </div>
          ))}
        </CardBody>
      </Card>
    </>
  )
}
