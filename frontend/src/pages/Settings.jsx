import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { AlertTriangle, Bot, CheckCircle2, Clock, Crosshair, Globe, IdCard, KeyRound, MapPin, Pencil, Plus, Server, ShieldCheck, Trash2, UserPlus, Users } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime, roleLabel } from '../lib/utils'
import { QrImage } from '../components/Qr'
import { PasswordFields, suggestUsername } from '../components/accounts'
import { Avatar, Badge, Button, Callout, Card, CardBody, CardHeader, Field, Input, KeyValue, PageHeader, Select, Skeleton, Switch, Tabs } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { Dialog, useConfirm } from '../components/ui/dialog'

export default function SettingsPage() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') || 'general'
  const s = useApi('/api/settings')
  return (
    <>
      <PageHeader title="Settings" description="Deployment URLs, attendance policy, user accounts and AI configuration." />
      <Tabs value={tab} onChange={(v) => setParams({ tab: v })} className="mb-4" items={[{ value: 'general', label: 'General', icon: Globe }, { value: 'attendance', label: 'Attendance & geofence', icon: MapPin }, { value: 'users', label: 'Users', icon: Users }, { value: 'ai', label: 'AI provider', icon: Bot }]} />
      {!s.data ? <Skeleton className="h-80" /> : tab === 'general' ? <General s={s.data} onSaved={s.setData} /> : tab === 'attendance' ? <AttendanceSettings s={s.data} onSaved={s.setData} /> : tab === 'users' ? <UsersTab /> : <AITab s={s.data} />}
    </>
  )
}

function General({ s, onSaved }) {
  const [url, setUrl] = useState(s.public_app_url)
  const [busy, setBusy] = useState(false)
  const local = /localhost|127\.0\.0\.1/.test(s.effective_public_url)
  const save = async () => {
    setBusy(true)
    try { onSaved(await api('/api/settings', { method: 'PUT', body: { public_app_url: url } })); toast.success('Public URL saved', { description: 'All QR codes now point to this address.' }) } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader title="Public application URL" description="The address embedded in every employee, room and answer QR code" icon={Globe} />
        <CardBody className="space-y-4">
          <div className="rounded-xl bg-subtle p-3"><p className="text-xs text-muted">QR codes currently point to</p><p className="break-all font-mono text-sm font-semibold">{s.effective_public_url}</p></div>
          {local && <Callout tone="amber" icon={AlertTriangle} title="Phones cannot open localhost">Set a LAN address (e.g. http://192.168.1.20:5173) or your HTTPS domain below.</Callout>}
          {s.public_app_url_env ? (
            <Callout tone="brand" title="Set by environment">PUBLIC_APP_URL in backend/.env takes precedence: <span className="font-mono">{s.public_app_url_env}</span></Callout>
          ) : (
            <>
              <Field label="Override URL" hint="Leave blank in development: the server's LAN IP is detected automatically. In production set PUBLIC_APP_URL instead.">{(id) => <Input id={id} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://intelliscan.example.com" />}</Field>
              <Button onClick={save} loading={busy}>Save URL</Button>
            </>
          )}
          <p className="text-xs text-muted">QR images are generated on demand from a permanent token, so changing this URL updates on-screen QR codes instantly. Printed codes must be reprinted if the domain changes.</p>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Environment" icon={Server} />
        <CardBody className="divide-y divide-line">
          <KeyValue label="Environment"><Badge tone={s.environment === 'production' ? 'green' : 'amber'}>{s.environment}</Badge></KeyValue>
          <KeyValue label="Timezone">{s.timezone}</KeyValue>
          <KeyValue label="Allowed CORS origins"><span className="block max-w-[260px] break-all font-mono text-xs">{s.cors_origins.join(', ')}</span></KeyValue>
          <KeyValue label="AI provider">{s.ai.provider} · {s.ai.model || '—'}</KeyValue>
        </CardBody>
      </Card>
    </div>
  )
}

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function AttendanceSettings({ s, onSaved }) {
  const offices = useApi('/api/attendance/offices')
  const confirm = useConfirm()
  const [policy, setPolicy] = useState({ geofence_policy: s.geofence_policy, max_gps_accuracy_m: s.max_gps_accuracy_m, working_days: s.working_days, attendance_windows: s.attendance_windows })
  const [office, setOffice] = useState(null)
  const [busy, setBusy] = useState(false)

  const savePolicy = async () => {
    setBusy(true)
    try { onSaved(await api('/api/settings', { method: 'PUT', body: { ...policy, max_gps_accuracy_m: Number(policy.max_gps_accuracy_m) } })); toast.success('Attendance policy saved') } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  const delOffice = (o) => confirm({ title: `Delete ${o.name}?`, danger: true, confirmLabel: 'Delete', description: 'Employees will not be able to check in at this location.',
    action: async () => { try { await api(`/api/attendance/offices/${o.id}`, { method: 'DELETE' }); offices.reload(true); toast.success('Office deleted') } catch (e) { toast.error(e.message); throw e } } })

  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card>
        <CardHeader title="Office geofences" description="Check-ins are verified against the nearest active office" icon={MapPin} action={<Button size="sm" icon={Plus} onClick={() => setOffice({})}>Add office</Button>} />
        <CardBody className="space-y-2">
          {!offices.data ? <Skeleton className="h-20" /> : offices.data.length === 0 ? <Callout tone="amber" icon={AlertTriangle} title="No office configured">Add your office coordinates so employees can mark attendance.</Callout> : offices.data.map((o) => (
            <div key={o.id} className="flex items-center justify-between gap-3 rounded-xl border border-line p-3">
              <div className="min-w-0">
                <p className="flex items-center gap-2 text-[13.5px] font-medium">{o.name}{!o.is_active && <Badge>Inactive</Badge>}</p>
                <p className="font-mono text-xs text-muted">{o.latitude.toFixed(6)}, {o.longitude.toFixed(6)} · radius {o.radius_m} m</p>
              </div>
              <div className="flex gap-1">
                <a href={`https://www.openstreetmap.org/?mlat=${o.latitude}&mlon=${o.longitude}#map=18/${o.latitude}/${o.longitude}`} target="_blank" rel="noreferrer"><Button variant="ghost" size="sm">Map</Button></a>
                <Button variant="secondary" size="sm" onClick={() => setOffice(o)}>Edit</Button>
                <Button variant="danger-ghost" size="icon-sm" onClick={() => delOffice(o)} aria-label="Delete"><Trash2 className="size-4" /></Button>
              </div>
            </div>
          ))}
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Attendance policy" icon={Clock} action={<Button size="sm" onClick={savePolicy} loading={busy}>Save</Button>} />
        <CardBody className="space-y-5">
          <div>
            <p className="mb-2 text-[13px] font-medium">Attendance windows (IST, end time exclusive)</p>
            <div className="space-y-2">
              {policy.attendance_windows.map((w, i) => (
                <div key={w.key} className="grid grid-cols-[1fr_110px_110px] items-center gap-2">
                  <Input value={w.label} onChange={(e) => setPolicy({ ...policy, attendance_windows: policy.attendance_windows.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)) })} />
                  <Input type="time" value={w.start} onChange={(e) => setPolicy({ ...policy, attendance_windows: policy.attendance_windows.map((x, j) => (j === i ? { ...x, start: e.target.value } : x)) })} />
                  <Input type="time" value={w.end} onChange={(e) => setPolicy({ ...policy, attendance_windows: policy.attendance_windows.map((x, j) => (j === i ? { ...x, end: e.target.value } : x)) })} />
                </div>
              ))}
            </div>
          </div>
          <div>
            <p className="mb-2 text-[13px] font-medium">Working days</p>
            <div className="flex flex-wrap gap-1.5">{DAYS.map((d, i) => {
              const on = policy.working_days.includes(i)
              return <button key={d} type="button" onClick={() => setPolicy({ ...policy, working_days: on ? policy.working_days.filter((x) => x !== i) : [...policy.working_days, i].sort() })} className={`h-8 w-12 rounded-lg border text-xs font-medium transition ${on ? 'border-brand-500 bg-brand-600 text-white' : 'border-line text-muted hover:bg-subtle'}`}>{d}</button>
            })}</div>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Outside geofence">{(id) => <Select id={id} value={policy.geofence_policy} onChange={(e) => setPolicy({ ...policy, geofence_policy: e.target.value })}><option value="reject">Reject the scan</option><option value="flag">Record but flag for review</option></Select>}</Field>
            <Field label="Max GPS accuracy (m)" hint="Readings less precise than this are rejected">{(id) => <Input id={id} type="number" min={10} max={2000} value={policy.max_gps_accuracy_m} onChange={(e) => setPolicy({ ...policy, max_gps_accuracy_m: e.target.value })} />}</Field>
          </div>
          <Callout tone="gray">GPS verification checks device location at scan time only. It cannot guarantee continuous presence or prevent all spoofing.</Callout>
        </CardBody>
      </Card>
      <OfficeDialog office={office} onClose={() => setOffice(null)} onSaved={() => { setOffice(null); offices.reload(true) }} />
    </div>
  )
}

function OfficeDialog({ office, onClose, onSaved }) {
  const [f, setF] = useState({})
  const [busy, setBusy] = useState(false)
  const [locating, setLocating] = useState(false)
  useEffect(() => { if (office) setF({ name: office.name || 'Head Office', latitude: office.latitude ?? '', longitude: office.longitude ?? '', radius_m: office.radius_m ?? 150, is_active: office.is_active ?? true }) }, [office])
  const useMine = () => {
    if (!navigator.geolocation || !window.isSecureContext) { toast.error('Location needs HTTPS or localhost in a supported browser.'); return }
    setLocating(true)
    navigator.geolocation.getCurrentPosition((p) => { setF((x) => ({ ...x, latitude: p.coords.latitude.toFixed(6), longitude: p.coords.longitude.toFixed(6) })); setLocating(false); toast.success(`Location captured (±${Math.round(p.coords.accuracy)} m)`) },
      (e) => { setLocating(false); toast.error(e.code === 1 ? 'Location permission denied' : 'Could not get location') }, { enableHighAccuracy: true, timeout: 20000 })
  }
  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const body = { ...f, latitude: Number(f.latitude), longitude: Number(f.longitude), radius_m: Number(f.radius_m) }
      office.id ? await api(`/api/attendance/offices/${office.id}`, { method: 'PUT', body }) : await api('/api/attendance/offices', { method: 'POST', body })
      toast.success('Office geofence saved')
      onSaved()
    } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={!!office} onClose={onClose} title={office?.id ? 'Edit office' : 'Add office'} description="Stand inside the office and use your current location for best accuracy." icon={MapPin} size="sm"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="office-form" loading={busy}>Save</Button></>}>
      <form id="office-form" onSubmit={save} className="space-y-4">
        <Field label="Name" required>{(id) => <Input id={id} value={f.name || ''} onChange={(e) => setF({ ...f, name: e.target.value })} required />}</Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Latitude" required>{(id) => <Input id={id} type="number" step="any" min={-90} max={90} value={f.latitude} onChange={(e) => setF({ ...f, latitude: e.target.value })} required />}</Field>
          <Field label="Longitude" required>{(id) => <Input id={id} type="number" step="any" min={-180} max={180} value={f.longitude} onChange={(e) => setF({ ...f, longitude: e.target.value })} required />}</Field>
        </div>
        <Button variant="secondary" icon={Crosshair} loading={locating} onClick={useMine} className="w-full">Use my current location</Button>
        <Field label="Geofence radius (m)" hint="20 – 5000 m. 100–200 m suits most office buildings.">{(id) => <Input id={id} type="number" min={20} max={5000} value={f.radius_m} onChange={(e) => setF({ ...f, radius_m: e.target.value })} required />}</Field>
        <Switch checked={!!f.is_active} onChange={(v) => setF({ ...f, is_active: v })} label="Active" />
      </form>
    </Dialog>
  )
}

const ROLE_TONE = { admin: 'brand', trainer: 'violet', employee: 'sky', student: 'amber', tech_support: 'red' }
const ROLE_HELP = {
  admin: 'Full access, including user management and settings.',
  employee: 'Attendance, ID card and room availability. An employee ID and QR code are generated automatically.',
  trainer: 'Creates and runs assessments, books meeting rooms.',
  student: 'Answers assessments by scanning QR codes.',
  tech_support: 'Technical tickets, system health, sanitized logs and incidents only. No access to employee records, attendance, assessment answers or company settings.',
}

function UsersTab() {
  const { user: me } = useAuth()
  const confirm = useConfirm()
  const { data, loading, reload, setData } = useApi('/api/users')
  const [role, setRole] = useState('')
  const [status, setStatus] = useState('')
  const [create, setCreate] = useState(false)
  const [edit, setEdit] = useState(null)
  const [reset, setReset] = useState(null)
  const patch = async (u, body, msg) => {
    try { const x = await api(`/api/users/${u.id}`, { method: 'PATCH', body }); setData((l) => l.map((y) => (y.id === x.id ? x : y))); toast.success(msg) } catch (e) { toast.error(e.message); throw e }
  }
  const rows = (data || []).filter((u) => (!role || u.role === role) && (!status || (status === 'active') === u.is_active))
  const counts = (data || []).reduce((acc, u) => ({ ...acc, [u.role]: (acc[u.role] || 0) + 1 }), {})
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {Object.entries(roleLabel).map(([k, v]) => (
          <button key={k} type="button" onClick={() => setRole(role === k ? '' : k)} className={cn('rounded-xl border bg-surface p-3 text-left shadow-card transition hover:border-brand-300', role === k ? 'border-brand-400 ring-2 ring-brand-500/20' : 'border-line')}>
            <p className="text-xs text-muted">{k === 'tech_support' ? v : `${v}s`}</p><p className="mt-1 text-xl font-semibold tabular">{counts[k] || 0}</p>
          </button>
        ))}
      </div>
      <Card>
        <DataTable rows={rows} loading={loading} searchKeys={['full_name', 'username', 'email']} searchPlaceholder="Search name, username or e-mail…"
          filters={<>
            <Select value={role} onChange={(e) => setRole(e.target.value)} className="w-36"><option value="">All roles</option>{Object.entries(roleLabel).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
            <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-32"><option value="">Any status</option><option value="active">Active</option><option value="disabled">Disabled</option></Select>
          </>}
          toolbar={<Button size="sm" icon={UserPlus} onClick={() => setCreate(true)}>Add user</Button>}
          columns={[
            { key: 'full_name', header: 'User', cell: (u) => <div className="flex items-center gap-2.5"><Avatar name={u.full_name} src={u.employee?.photo_url} size={30} /><div className="min-w-0"><p className="truncate font-medium">{u.full_name}{u.id === me.id && <span className="text-xs text-muted"> (you)</span>}</p><p className="truncate text-xs text-muted">{u.username}{u.email ? ` · ${u.email}` : ''}</p></div></div> },
            { key: 'role', header: 'Role', cell: (u) => <Badge tone={ROLE_TONE[u.role]}>{roleLabel[u.role]}</Badge> },
            { key: 'employee', header: 'Employee ID', className: 'hidden lg:table-cell', sortable: false, cell: (u) => u.employee ? <span className="font-mono text-xs">{u.employee.employee_code}</span> : <span className="text-xs text-faint">—</span> },
            { key: 'last_login_at', header: 'Last sign-in', className: 'hidden md:table-cell', cell: (u) => <span className="text-xs text-muted">{u.last_login_at ? fmtDateTime(u.last_login_at) : 'Never'}</span> },
            { key: 'is_active', header: 'Status', cell: (u) => <Badge tone={u.is_active ? 'green' : 'gray'} dot>{u.is_active ? 'Active' : 'Disabled'}</Badge> },
            { key: 'actions', header: '', sortable: false, cell: (u) => (
              <div className="flex justify-end gap-1">
                <Button variant="ghost" size="sm" icon={Pencil} onClick={() => setEdit(u)}>Edit</Button>
                <Button variant="ghost" size="sm" icon={KeyRound} onClick={() => setReset(u)}>Password</Button>
                {u.id !== me.id && <Button variant={u.is_active ? 'danger-ghost' : 'ghost'} size="sm" onClick={() => confirm({ title: `${u.is_active ? 'Deactivate' : 'Reactivate'} ${u.username}?`, danger: u.is_active, confirmLabel: u.is_active ? 'Deactivate' : 'Reactivate',
                  description: u.is_active ? 'They are signed out immediately and cannot sign in. Their records (attendance, submissions, bookings) are kept.' : 'They will be able to sign in again with their existing password.', action: () => patch(u, { is_active: !u.is_active }, u.is_active ? 'Account deactivated' : 'Account reactivated') })}>{u.is_active ? 'Deactivate' : 'Reactivate'}</Button>}
              </div>) },
          ]} />
      </Card>
      <Callout tone="gray" icon={ShieldCheck} title="Accounts are created by administrators only">There is no public sign-up. Create each account here, share the username and initial password securely, and ask the user to change it under Account after signing in.</Callout>
      <CreateUser open={create} onClose={() => setCreate(false)} onSaved={() => reload(true)} />
      <EditUser user={edit} me={me} onClose={() => setEdit(null)} onSaved={(x) => { setData((l) => l.map((y) => (y.id === x.id ? x : y))); setEdit(null) }} />
      <ResetPassword user={reset} onClose={() => setReset(null)} />
    </div>
  )
}

const EMPTY_USER = { username: '', full_name: '', email: '', role: 'employee', password: '', confirm: '', designation: '', department: '', employee_code: '', work_phone: '', link: 'new', employee_id: '' }

function CreateUser({ open, onClose, onSaved }) {
  const [f, setF] = useState(EMPTY_USER)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [created, setCreated] = useState(null)
  const depts = useApi('/api/employees/departments', { enabled: open })
  const emps = useApi('/api/employees', { enabled: open })
  const unlinked = (emps.data || []).filter((x) => !x.username).sort((a, b) => a.full_name.localeCompare(b.full_name))
  const linkEmp = unlinked.find((x) => String(x.id) === String(f.employee_id))
  const pickEmployee = (id) => { const x = unlinked.find((y) => String(y.id) === id); setF((s) => ({ ...s, employee_id: id, full_name: x?.full_name || '', email: x?.work_email || '', username: s.username || suggestUsername(x?.full_name) })) }
  useEffect(() => { if (open) { setF(EMPTY_USER); setCreated(null); setError(null) } }, [open])
  const set = (k) => (e) => setF({ ...f, [k]: e.target?.value ?? e })
  const isEmp = f.role === 'employee'
  const linking = isEmp && f.link === 'existing'
  const save = async (e) => {
    e.preventDefault()
    setError(null)
    if (f.password !== f.confirm) { setError({ field: 'confirm', message: 'Passwords do not match.' }); return }
    setBusy(true)
    try {
      if (linking && !f.employee_id) { setError({ field: 'employee_id', message: 'Choose the employee to link.' }); setBusy(false); return }
      const body = { username: f.username, full_name: f.full_name, email: f.email || null, role: f.role, password: f.password,
        ...(linking ? { employee_id: Number(f.employee_id) }
          : isEmp ? { designation: f.designation || null, department: f.department || null, employee_code: f.employee_code || null, work_phone: f.work_phone || null } : {}) }
      const u = await api('/api/users', { method: 'POST', body })
      toast.success(linking ? `Login linked to ${u.full_name}` : `${roleLabel[u.role]} account created`, { description: u.employee ? `Employee ID ${u.employee.employee_code}${linking ? ' (unchanged)' : ''}` : u.username })
      u.linked = linking
      setCreated(u)
      onSaved?.(u)
    } catch (err) { setError({ field: err.data?.field, message: err.message }) } finally { setBusy(false) }
  }
  const fieldError = (k) => (error?.field === k ? error.message : undefined)

  if (created) return (
    <Dialog open={open} onClose={onClose} title="Account created" icon={CheckCircle2} size="sm"
      footer={<><Button variant="secondary" onClick={() => { setF(EMPTY_USER); setCreated(null) }}>Add another</Button><Button onClick={onClose}>Done</Button></>}>
      <div className="space-y-4">
        <div className="divide-y divide-line rounded-xl border border-line">
          <KeyValue label="Name">{created.full_name}</KeyValue>
          <KeyValue label="Username"><span className="font-mono">{created.username}</span></KeyValue>
          <KeyValue label="Role"><Badge tone={ROLE_TONE[created.role]}>{roleLabel[created.role]}</Badge></KeyValue>
          {created.employee && <KeyValue label="Employee ID"><span className="font-mono font-semibold">{created.employee.employee_code}</span>{created.linked && <span className="ml-1 text-xs text-muted">· existing, unchanged</span>}</KeyValue>}
        </div>
        {created.employee && (
          <div className="flex items-center gap-4 rounded-xl bg-subtle p-4">
            <QrImage src={created.employee.qr_image} size={112} />
            <div className="min-w-0 text-[13px]"><p className="font-semibold">{created.linked ? 'Existing employee QR kept' : 'Unique employee QR generated'}</p><p className="mt-1 text-muted">{created.linked ? 'Linked to the existing employee record. Their ID card, QR code and attendance history are unchanged.' : 'Used for the digital ID card, public verification profile and attendance check-in. Download or print it from Employees.'}</p></div>
          </div>
        )}
        <Callout tone="amber" icon={KeyRound}>Share the initial password through a secure channel. It is not shown again.</Callout>
      </div>
    </Dialog>
  )

  return (
    <Dialog open={open} onClose={onClose} title="Add user" description="Create an account and assign its role. Only administrators can create accounts." icon={UserPlus}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="user-form" loading={busy}>Create account</Button></>}>
      <form id="user-form" onSubmit={save} className="space-y-4">
        <Field label="Role" required hint={linking ? 'Links a login to an existing employee record. Their employee ID and QR code are kept.' : ROLE_HELP[f.role]}>{(id) => <Select id={id} value={f.role} onChange={set('role')}>{Object.entries(roleLabel).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
        {isEmp && (
          <div className="grid grid-cols-2 gap-1 rounded-lg border border-line bg-subtle p-1 text-[13px]" role="radiogroup" aria-label="Employee record">
            {[['new', 'New employee'], ['existing', `Existing employee${unlinked.length ? ` · ${unlinked.length}` : ''}`]].map(([v, l]) => (
              <button key={v} type="button" role="radio" aria-checked={f.link === v} onClick={() => setF({ ...f, link: v, ...(v === 'new' ? { employee_id: '', full_name: '', email: '' } : {}) })}
                title={v === 'existing' ? 'Employees who do not have a login yet' : undefined} className={cn('whitespace-nowrap rounded-md px-2 py-1.5 font-medium transition', f.link === v ? 'bg-surface text-fg shadow-card ring-1 ring-line' : 'text-muted hover:text-fg')}>{l}</button>
            ))}
          </div>
        )}
        {linking && (
          <Field label="Employee without a login" required error={fieldError('employee_id')} hint="Only employees that do not have a login yet are listed. Their ID, QR code and attendance stay unchanged.">{(id) => (
            <Select id={id} value={f.employee_id} onChange={(e) => pickEmployee(e.target.value)} required>
              <option value="">{emps.data ? (unlinked.length ? 'Select an employee…' : 'Every employee already has a login') : 'Loading…'}</option>
              {unlinked.map((x) => <option key={x.id} value={x.id}>{x.full_name} · {x.employee_code} · {x.department}{x.is_active ? '' : ' (inactive)'}</option>)}
            </Select>)}</Field>
        )}
        <Field label="Full name" required error={fieldError('full_name')} hint={linking ? 'Taken from the employee record' : undefined}>{(id) => <Input id={id} value={f.full_name} onChange={set('full_name')} required minLength={2} maxLength={120} disabled={linking} />}</Field>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Username" required error={fieldError('username')} hint="Lowercase letters, numbers, . _ -">{(id) => <Input id={id} value={f.username} onChange={(e) => setF({ ...f, username: e.target.value.toLowerCase().replace(/\s/g, '') })} required pattern="[a-z0-9][a-z0-9._\-]{2,63}" autoComplete="off" autoCapitalize="none" />}</Field>
          <Field label="E-mail" error={fieldError('email')}>{(id) => <Input id={id} type="email" value={f.email} onChange={set('email')} autoComplete="off" />}</Field>
        </div>
        {isEmp && !linking && (
          <div className="space-y-3 rounded-xl border border-line bg-subtle/60 p-3">
            <p className="flex items-center gap-1.5 text-xs font-medium text-muted"><IdCard className="size-3.5" />Employee record · ID and QR code are generated automatically</p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="Designation">{(id) => <Input id={id} value={f.designation} onChange={set('designation')} placeholder="Software Engineer" maxLength={120} />}</Field>
              <Field label="Department">{(id) => <><Input id={id} list="dept-list" value={f.department} onChange={set('department')} placeholder="Engineering" maxLength={80} /><datalist id="dept-list">{(depts.data || []).map((d) => <option key={d} value={d} />)}</datalist></>}</Field>
              <Field label="Employee ID" hint="Leave blank to auto-generate" error={fieldError('employee_code')}>{(id) => <Input id={id} value={f.employee_code} onChange={(e) => setF({ ...f, employee_code: e.target.value.toUpperCase() })} placeholder="Auto (EMP-####)" pattern="[A-Za-z0-9\-]+" maxLength={32} className="font-mono" />}</Field>
              <Field label="Work phone">{(id) => <Input id={id} value={f.work_phone} onChange={set('work_phone')} maxLength={40} />}</Field>
            </div>
          </div>
        )}
        <PasswordFields value={f.password} confirm={f.confirm} username={f.username} onChange={(v) => setF((x) => ({ ...x, password: v }))} onConfirm={(v) => setF((x) => ({ ...x, confirm: v }))} />
        {linking && linkEmp && <Callout tone="gray" icon={IdCard}>Linking to <b>{linkEmp.full_name}</b> ({linkEmp.employee_code}). No new employee record is created.</Callout>}
        {error && !['username', 'email', 'employee_code', 'full_name', 'employee_id'].includes(error.field) && <Callout tone="red" icon={AlertTriangle}>{error.message}</Callout>}
      </form>
    </Dialog>
  )
}

function EditUser({ user, me, onClose, onSaved }) {
  const [f, setF] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  useEffect(() => { if (user) { setF({ full_name: user.full_name, username: user.username, email: user.email || '', role: user.role }); setError(null) } }, [user])
  const self = user?.id === me.id
  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const body = { full_name: f.full_name, username: f.username, email: f.email || null, ...(self ? {} : { role: f.role }) }
      const x = await api(`/api/users/${user.id}`, { method: 'PATCH', body })
      toast.success('Account updated', { description: x.employee && !user.employee ? `Employee ID ${x.employee.employee_code} generated` : undefined })
      onSaved(x)
    } catch (err) { setError({ field: err.data?.field, message: err.message }) } finally { setBusy(false) }
  }
  return (
    <Dialog open={!!user} onClose={onClose} title={`Edit ${user?.username || ''}`} icon={Pencil} size="sm"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="edit-user-form" loading={busy}>Save changes</Button></>}>
      <form id="edit-user-form" onSubmit={save} className="space-y-4">
        <Field label="Full name" required>{(id) => <Input id={id} value={f.full_name || ''} onChange={(e) => setF({ ...f, full_name: e.target.value })} required minLength={2} maxLength={120} />}</Field>
        <Field label="Username" required error={error?.field === 'username' ? error.message : undefined}>{(id) => <Input id={id} value={f.username || ''} onChange={(e) => setF({ ...f, username: e.target.value.toLowerCase().replace(/\s/g, '') })} required pattern="[a-z0-9][a-z0-9._\-]{2,63}" autoCapitalize="none" />}</Field>
        <Field label="E-mail" error={error?.field === 'email' ? error.message : undefined}>{(id) => <Input id={id} type="email" value={f.email || ''} onChange={(e) => setF({ ...f, email: e.target.value })} />}</Field>
        <Field label="Role" hint={self ? 'You cannot change your own role.' : f.role === 'employee' && !user?.employee ? 'An employee ID and QR code will be generated.' : ROLE_HELP[f.role]}>{(id) => (
          <Select id={id} value={f.role || ''} onChange={(e) => setF({ ...f, role: e.target.value })} disabled={self}>{Object.entries(roleLabel).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>)}</Field>
        {error && !['username', 'email'].includes(error.field) && <Callout tone="red" icon={AlertTriangle}>{error.message}</Callout>}
      </form>
    </Dialog>
  )
}

function ResetPassword({ user, onClose }) {
  const [pw, setPw] = useState('')
  const [confirmPw, setConfirmPw] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { setPw(''); setConfirmPw('') }, [user])
  const save = async (e) => {
    e.preventDefault()
    if (pw !== confirmPw) { toast.error('Passwords do not match'); return }
    setBusy(true)
    try { await api(`/api/users/${user.id}/reset-password`, { method: 'POST', body: { new_password: pw } }); toast.success(`Password reset for ${user.username}`, { description: 'Their existing sessions were signed out.' }); onClose() } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={!!user} onClose={onClose} title={`Reset password · ${user?.username}`} icon={KeyRound} size="sm"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="reset-form" loading={busy}>Reset password</Button></>}>
      <form id="reset-form" onSubmit={save} className="space-y-4"><PasswordFields label="New password" value={pw} confirm={confirmPw} username={user?.username} onChange={setPw} onConfirm={setConfirmPw} /></form>
    </Dialog>
  )
}

function AITab({ s }) {
  const [test, setTest] = useState(null)
  const [busy, setBusy] = useState(false)
  const run = async () => {
    setBusy(true)
    setTest(null)
    try { setTest({ ok: true, ...(await api('/api/ai/test', { method: 'POST' })) }) } catch (e) { setTest({ ok: false, message: e.message }) } finally { setBusy(false) }
  }
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader title="AI provider" description="Configured through backend environment variables — API keys never reach the browser" icon={Bot} />
        <CardBody className="space-y-4">
          <div className="divide-y divide-line">
            <KeyValue label="Provider">{s.ai.provider}</KeyValue>
            <KeyValue label="Model">{s.ai.model || '—'}</KeyValue>
            {s.ai.base_url && <KeyValue label="Endpoint"><span className="font-mono text-xs">{s.ai.base_url}</span></KeyValue>}
            <KeyValue label="Status"><Badge tone={s.ai.primary_ready ? 'green' : s.ai.configured ? 'amber' : 'red'} dot>{s.ai.primary_ready ? 'Ready' : s.ai.configured ? 'Using fallback' : 'Not configured'}</Badge></KeyValue>
            <KeyValue label="Fallback">{s.ai.fallback ? `${s.ai.fallback.provider} · ${s.ai.fallback.model} (local)` : 'None'}</KeyValue>
            <KeyValue label="Company data">{s.ai.private_provider ? `Local only (${s.ai.private_provider})` : 'AI disabled — never sent to the cloud'}</KeyValue>
            {s.ai.limits && <KeyValue label="Free-tier budget"><span className="tabular">{s.ai.limits.used_last_minute}/{s.ai.limits.rpm} per min · {s.ai.limits.used_today} requests today (limit {s.ai.limits.rpd} per model)</span></KeyValue>}
          </div>
          {s.ai.free_tier_only && <p className="text-[12px] text-muted">Free-tier Flash models only. Rate-limit errors fall back to the local model — never to a paid plan. Emails, phone numbers, employee IDs and credentials are removed before any text reaches Gemini.</p>}
          {s.ai.hint && <Callout tone="amber">{s.ai.hint}</Callout>}
          <Button icon={Bot} onClick={run} loading={busy} disabled={!s.ai.configured}>Test connection</Button>
          {test && (test.ok ? <Callout tone="green" icon={CheckCircle2} title={`Connected · ${test.provider} · ${test.model} · ${(test.latency_ms / 1000).toFixed(1)} s`}>Model replied: “{test.message}”{test.fallback && ' (answered by the local fallback)'}</Callout> : <Callout tone="red" title="Connection failed">{test.message}</Callout>)}
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Switching providers" description="Edit backend/.env and restart the API" />
        <CardBody className="space-y-3 text-[13px]">
          {[
            ['Google Gemini (primary, free tier)', 'AI_PROVIDER=gemini\nGEMINI_API_KEY=<key from aistudio.google.com/apikey>\nGEMINI_MODEL=gemini-3.8-flash\nAI_FALLBACK_PROVIDER=ollama'],
            ['Ollama (optional local fallback, private)', 'OLLAMA_MODEL=llama3.2\nOLLAMA_BASE_URL=http://localhost:11434\nAI_PRIVATE_PROVIDER=ollama'],
          ].map(([t, c]) => <div key={t}><p className="mb-1 font-medium">{t}</p><pre className="overflow-x-auto rounded-lg bg-navy-950 p-3 font-mono text-xs leading-relaxed text-navy-100">{c}</pre></div>)}
        </CardBody>
      </Card>
    </div>
  )
}
