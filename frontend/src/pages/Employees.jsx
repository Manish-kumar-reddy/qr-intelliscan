import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Camera, CheckCircle2, ClipboardCopy, X, Download, Eye, FileSpreadsheet, FileText, IdCard as IdIcon, KeyRound, Mail, Pencil, Power, QrCode, RefreshCw, Share2, ShieldCheck, Trash2, Upload, UserPlus, Users, Layers } from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { fmtDMY } from '../lib/utils'
import { Avatar, Badge, Button, Callout, Card, Field, Input, PageHeader, Select, Switch } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { Dialog, useConfirm } from '../components/ui/dialog'
import { IdCard, IdCardActions } from '../components/IdCard'
import { QrActions, QrImage } from '../components/Qr'
import { ActionMenu } from '../components/ui/menu'
import { PasswordFields, suggestUsername } from '../components/accounts'
import { DateField } from '../components/DateField'
import { AccountPanel, useAccountActions } from '../components/AccountManager'
import { useBulkAccountEmail } from '../components/bulk'
import { AddToGroupDialog } from '../components/groups'

export const BLOOD_GROUPS = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-', 'Unknown', 'Prefer not to disclose']

const EMPTY = { full_name: '', designation: '', department: '', branch: '', work_email: '', work_phone: '', personal_phone: '', show_email_public: true, personal_email_public: false, show_phone_public: false, show_photo_public: true, joined_on: '', blood_group: '', employee_code: '', create_account: false, username: '', password: '' }

export default function Employees() {
  const [params, setParams] = useSearchParams()
  const { data, loading, reload, setData } = useApi('/api/employees')
  const company = useApi('/api/company')
  const [dept, setDept] = useState('')
  const [status, setStatus] = useState('active')
  const [editing, setEditing] = useState(null) // null | 'new' | employee
  const [viewing, setViewing] = useState(null)
  const [accountFor, setAccountFor] = useState(null)
  const navigate = useNavigate()
  const acct = useAccountActions()
  const [picked, setPicked] = useState(() => new Set())
  const [grouping, setGrouping] = useState(false)
  const bulkMail = useBulkAccountEmail('employee')
  const base = (e) => `${e.employee_code}_${e.full_name.replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40)}`

  useEffect(() => { if (params.get('new')) { setEditing('new'); setParams({}, { replace: true }) } }, [params, setParams])

  const departments = useMemo(() => [...new Set((data || []).map((e) => e.department))].sort(), [data])
  const rows = useMemo(() => (data || []).filter((e) => (!dept || e.department === dept) && (status === 'all' || (status === 'active') === e.is_active)), [data, dept, status])

  const chosen = (data || []).filter((e) => picked.has(e.id))
  const exportSelected = (kind) => download(`/api/employee-import/exports/${kind}.zip?ids=${chosen.map((e) => e.id).join(',')}`,
    `employee-${kind === 'qr' ? 'qr-codes' : 'id-cards'}-selected-${chosen.length}.zip`).catch((err) => toast.error(err.message))
  const emailSelected = async () => { await bulkMail.run(chosen); setPicked(new Set()) }

  const upsert = (e) => {
    setData((list) => { const i = (list || []).findIndex((x) => x.id === e.id); if (i < 0) return [...(list || []), e]; const c = [...list]; c[i] = e; return c })
    if (viewing?.id === e.id) setViewing(e)
  }

  const columns = [
    { key: 'full_name', header: 'Employee', cell: (e) => (
      <div className="flex items-center gap-3">
        <Avatar name={e.full_name} src={e.photo_url} size={34} />
        <div className="min-w-0"><p className="truncate font-medium">{e.full_name}</p><p className="truncate text-xs text-muted">{e.work_email || '—'}</p></div>
      </div>) },
    { key: 'employee_code', header: 'Employee ID', cell: (e) => <span className="font-mono text-xs">{e.employee_code}</span> },
    { key: 'designation', header: 'Designation', className: 'hidden md:table-cell' },
    { key: 'department', header: 'Department', cell: (e) => <Badge>{e.department}</Badge>, className: 'hidden sm:table-cell' },
    { key: 'username', header: 'Login', cell: (e) => e.username ? <span className="font-mono text-xs">{e.username}</span> : <span className="text-xs text-faint">No account</span>, className: 'hidden lg:table-cell' },
    { key: 'is_active', header: 'Status', cell: (e) => <Badge tone={e.is_active ? 'green' : 'gray'} dot>{e.is_active ? 'Active' : 'Inactive'}</Badge> },
    { key: 'actions', header: '', sortable: false, className: 'w-10', cell: (e) => (
      <div onClick={(ev) => ev.stopPropagation()}>
        <ActionMenu label={`Actions for ${e.full_name}`} items={[
          { label: 'View ID card & details', icon: Eye, onSelect: () => setViewing(e) },
          { label: 'Edit employee', icon: Pencil, onSelect: () => setEditing(e) },
          { label: 'Create login account', icon: KeyRound, onSelect: () => setAccountFor(e), hidden: !!e.username },
          { label: 'Copy account details', icon: ClipboardCopy, hidden: !e.username, onSelect: () => acct.copyDetails({ full_name: e.full_name, kind: 'employee', code: e.employee_code, username: e.username }) },
          { label: 'Download credential slip (PDF)', icon: FileText, hidden: !e.user_id, onSelect: () => acct.slip(e.user_id, base(e)) },
          { label: 'Download ID card (PDF)', icon: IdIcon, hidden: !e.user_id, onSelect: () => acct.card(e.user_id, base(e)) },
          { label: 'E-mail ID card & account details', icon: Mail, hidden: !e.user_id || !e.is_active, onSelect: () => acct.send(e.user_id, e.full_name) },
          { label: 'Account status & e-mail history', icon: ShieldCheck, hidden: !e.user_id, onSelect: () => setViewing(e) },
          { label: 'New temporary password', icon: KeyRound, hidden: !e.user_id || !e.is_active, onSelect: () => acct.tempPassword(e.user_id, e.full_name) },
        ]} />
      </div>) },
  ]

  return (
    <>
      <PageHeader title="Employees" description="Manage employee records, permanent QR identities and digital ID cards."
        actions={<>
          <ActionMenu label="Employee exports" items={[
            { label: 'Export directory (Excel)', icon: FileSpreadsheet, onSelect: () => download('/api/employee-import/exports/directory.xlsx', 'employee-directory.xlsx') },
            { label: 'Export directory (CSV)', icon: Download, onSelect: () => download('/api/employee-import/exports/directory.csv', 'employee-directory.csv') },
            { label: 'Download all QR codes (ZIP)', icon: QrCode, onSelect: () => download('/api/employee-import/exports/qr.zip', 'employee-qr-codes.zip') },
            { label: 'Download all ID cards (ZIP + PDF)', icon: IdIcon, onSelect: () => download('/api/employee-import/exports/id-cards.zip', 'employee-id-cards.zip') },
            { label: 'Import history', icon: RefreshCw, onSelect: () => navigate('/employees/import?tab=history') },
            { label: 'Collect & share details (employees / interns)', icon: Share2, onSelect: () => navigate('/employees/import?tab=collect') },
          ]} />
          <Button variant="secondary" icon={Upload} onClick={() => navigate('/employees/import')}>Bulk import</Button>
          <Button icon={UserPlus} onClick={() => setEditing('new')}>Add employee</Button>
        </>} />
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-subtle/50 px-3 py-2 text-[12.5px]" data-testid="employee-selection-bar">
          <span className="tabular text-muted" data-testid="selected-count">{picked.size ? `${picked.size} selected` : 'Select employees for bulk actions'}</span>
          {picked.size > 0 && <Button size="sm" variant="ghost" icon={X} onClick={() => setPicked(new Set())}>Clear</Button>}
          <Button size="sm" icon={Mail} disabled={!picked.size} loading={bulkMail.busy} onClick={emailSelected} data-testid="email-selected">E-mail selected</Button>
          <Button size="sm" variant="secondary" icon={IdIcon} disabled={!picked.size} onClick={() => exportSelected('id-cards')} data-testid="cards-selected">ID cards</Button>
          <Button size="sm" variant="secondary" icon={QrCode} disabled={!picked.size} onClick={() => exportSelected('qr')} data-testid="qr-selected">QR codes</Button>
          <Button size="sm" variant="secondary" icon={Layers} disabled={!picked.size} onClick={() => setGrouping(true)} data-testid="group-selected">Add to group</Button>
          <AddToGroupDialog open={grouping} people={chosen} onClose={() => setGrouping(false)} onDone={() => setPicked(new Set())} />
        </div>
        <DataTable rows={rows} columns={columns} loading={loading} onRowClick={setViewing}
          selection={{ selected: picked, onChange: setPicked, label: (e) => e.full_name }}
          searchKeys={['full_name', 'employee_code', 'designation', 'work_email', 'department']} searchPlaceholder="Search name, ID, email…"
          filters={<>
            <Select value={dept} onChange={(e) => setDept(e.target.value)} className="w-44"><option value="">All departments</option>{departments.map((d) => <option key={d}>{d}</option>)}</Select>
            <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-32"><option value="active">Active</option><option value="inactive">Inactive</option><option value="all">All</option></Select>
          </>}
          toolbar={<span className="text-xs text-muted tabular">{(data || []).filter((e) => e.is_active).length} active</span>}
          empty={<div className="py-10 text-center text-sm text-muted"><Users className="mx-auto mb-2 size-6" />No employees match these filters.</div>} />
      </Card>
      <EmployeeForm open={!!editing} employee={editing === 'new' ? null : editing} departments={departments}
        onClose={() => setEditing(null)} onSaved={(e) => { upsert(e); setEditing(null); if (!viewing) setViewing(e) }} />
      <EmployeeDrawer employee={viewing} company={company.data} onClose={() => setViewing(null)} onEdit={(e) => setEditing(e)} onChange={upsert} onCreateAccount={setAccountFor} reload={reload} />
      <CreateLoginAccount employee={accountFor} onClose={() => setAccountFor(null)} onSaved={upsert} />
      {acct.dialog}
    </>
  )
}

// Free personal mailboxes: never shown on the public QR profile unless an administrator approves it (the server enforces
// the same rule).
const PERSONAL_DOMAINS = /@(gmail|googlemail|yahoo|ymail|rocketmail|outlook|hotmail|live|msn|icloud|me|mac|aol|proton|protonmail|pm|zohomail|yandex|gmx|mail|rediffmail|tutanota|fastmail)\.[a-z.]+$/i

function EmployeeForm({ open, employee, departments, onClose, onSaved }) {
  const [f, setF] = useState(EMPTY)
  const [busy, setBusy] = useState(false)
  const [photo, setPhoto] = useState(null)
  const [removePhoto, setRemovePhoto] = useState(false)
  useEffect(() => {
    if (open) { setF(employee ? { ...EMPTY, ...Object.fromEntries(Object.entries(employee).map(([k, v]) => [k, v ?? ''])) } : EMPTY); setPhoto(null); setRemovePhoto(false) }
  }, [open, employee])
  const personalEmail = PERSONAL_DOMAINS.test((f.work_email || '').trim())
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e?.target ? e.target.value : e }))

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const body = {
        full_name: f.full_name, designation: f.designation, department: f.department, branch: f.branch || null, work_email: f.work_email || null,
        work_phone: f.work_phone || null, personal_phone: f.personal_phone || null, show_email_public: f.show_email_public, personal_email_public: !!f.personal_email_public,
        show_phone_public: f.show_phone_public, show_photo_public: f.show_photo_public, joined_on: f.joined_on || null, blood_group: f.blood_group || null, employee_code: f.employee_code || null,
      }
      let saved = employee
        ? await api(`/api/employees/${employee.id}`, { method: 'PATCH', body })
        : await api('/api/employees', { method: 'POST', body: { ...body, create_account: f.create_account, username: f.username || null, password: f.password || null } })
      if (photo) {
        const fd = new FormData()
        fd.append('file', photo)
        saved = await api(`/api/employees/${saved.id}/photo`, { method: 'POST', form: fd })
      } else if (removePhoto && employee?.photo_url) {
        saved = await api(`/api/employees/${saved.id}/photo`, { method: 'DELETE' })
      }
      toast.success(employee ? 'Employee updated' : `${saved.full_name} added · QR ID ${saved.employee_code} issued`)
      onSaved(saved)
    } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }

  return (
    <Dialog open={open} onClose={onClose} side title={employee ? 'Edit employee' : 'Add employee'} description={employee ? employee.employee_code : 'A unique permanent QR identity is generated automatically.'}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="emp-form" loading={busy}>{employee ? 'Save changes' : 'Create employee'}</Button></>}>
      <form id="emp-form" onSubmit={submit} className="space-y-4">
        <div className="flex items-center gap-4">
          {photo ? <img src={URL.createObjectURL(photo)} className="size-16 rounded-full object-cover" alt="" /> : <Avatar name={f.full_name || '?'} src={removePhoto ? null : employee?.photo_url} size={64} />}
          <div>
            <div className="flex flex-wrap items-center gap-1.5">
              <label className="cursor-pointer">
                <span className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line bg-surface px-3 text-[13px] font-medium shadow-card hover:bg-subtle"><Camera className="size-4" />{(employee?.photo_url && !removePhoto) || photo ? 'Replace photo' : 'Upload photo'}</span>
                <input type="file" accept="image/png,image/jpeg,image/webp" className="hidden" data-testid="employee-photo-input" onChange={(e) => { setPhoto(e.target.files?.[0] || null); setRemovePhoto(false); e.target.value = '' }} />
              </label>
              {(photo || (employee?.photo_url && !removePhoto)) && <Button size="sm" variant="ghost" icon={Trash2} onClick={() => { setPhoto(null); setRemovePhoto(!!employee?.photo_url) }} data-testid="employee-photo-remove">Remove</Button>}
            </div>
            <p className="mt-1 text-xs text-muted">{removePhoto ? 'The photo is removed when you save; initials are shown instead.' : 'PNG, JPEG or WebP · max 5 MB'}</p>
          </div>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Full name" required className="sm:col-span-2">{(id) => <Input id={id} value={f.full_name} onChange={set('full_name')} required minLength={2} />}</Field>
          <Field label="Designation" required>{(id) => <Input id={id} value={f.designation} onChange={set('designation')} required placeholder="Software Engineer" />}</Field>
          <Field label="Department" required>{(id) => <><Input id={id} list="depts" value={f.department} onChange={set('department')} required placeholder="Engineering" /><datalist id="depts">{departments.map((d) => <option key={d} value={d} />)}</datalist></>}</Field>
          <Field label="Branch">{(id) => <Input id={id} value={f.branch} onChange={set('branch')} placeholder="Hyderabad" />}</Field>
          <Field label="Employee ID" hint={employee ? undefined : 'Leave blank to auto-generate (AISEMP1001, AISEMP1002, …)'}>{(id) => <Input id={id} value={f.employee_code} onChange={set('employee_code')} placeholder="AISEMP1001" pattern="[A-Za-z0-9-]+" />}</Field>
          <Field label="Date of Joining" hint="DD/MM/YYYY · printed on the ID card">{(id) => <DateField id={id} value={f.joined_on} onChange={set('joined_on')} />}</Field>
          <Field label="Blood group" hint="Optional · confidential, never on the public profile">{(id) => <Select id={id} value={f.blood_group} onChange={set('blood_group')}><option value="">Not recorded</option>{BLOOD_GROUPS.map((b) => <option key={b}>{b}</option>)}</Select>}</Field>
          <Field label="Work email">{(id) => <Input id={id} type="email" value={f.work_email} onChange={set('work_email')} />}</Field>
          <Field label="Work phone">{(id) => <Input id={id} value={f.work_phone} onChange={set('work_phone')} />}</Field>
          <Field label="Personal phone" hint="Confidential — never shown on the public profile" className="sm:col-span-2">{(id) => <Input id={id} value={f.personal_phone} onChange={set('personal_phone')} />}</Field>
        </div>
        <div className="space-y-3 rounded-xl border border-line p-4">
          <p className="text-[13px] font-semibold">Public profile (shown when the ID QR is scanned)</p>
          <Switch checked={f.show_email_public} onChange={set('show_email_public')} label="Show work email" description="Approved professional contact" />
          {f.show_email_public && personalEmail && (
            <div className="rounded-lg bg-amber-50 p-3 dark:bg-amber-500/10" data-testid="personal-email-note">
              <Switch checked={!!f.personal_email_public} onChange={set('personal_email_public')} label="This personal address is approved for public display"
                description="Personal mailboxes (Gmail, Outlook, …) are hidden on the public profile unless you turn this on. A company address is preferred." />
            </div>
          )}
          <Switch checked={f.show_phone_public} onChange={set('show_phone_public')} label="Show work phone" />
          <Switch checked={f.show_photo_public} onChange={set('show_photo_public')} label="Show photo" description="Off shows initials instead. The ID card always carries the photo." />
        </div>
        {!employee && (
          <div className="space-y-3 rounded-xl border border-line p-4">
            <Switch checked={f.create_account} onChange={set('create_account')} label="Create login account" description="Lets the employee sign in, view their ID card and mark attendance." />
            {f.create_account && (
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Username" required>{(id) => <Input id={id} value={f.username} onChange={set('username')} required autoComplete="off" />}</Field>
                <Field label="Initial password" required hint="Min 8 chars, letters + numbers">{(id) => <Input id={id} type="password" value={f.password} onChange={set('password')} required minLength={8} autoComplete="new-password" />}</Field>
              </div>
            )}
          </div>
        )}
      </form>
    </Dialog>
  )
}

function EmployeeDrawer({ employee, company, onClose, onEdit, onChange, onCreateAccount }) {
  const confirm = useConfirm()
  const cardRef = useRef(null)
  if (!employee) return <Dialog open={false} onClose={onClose} />
  const e = employee

  const toggleActive = () => confirm({
    title: e.is_active ? `Deactivate ${e.full_name}?` : `Reactivate ${e.full_name}?`,
    description: e.is_active ? 'Their ID QR will show as inactive, their login will be disabled and they will be excluded from attendance.' : 'Their ID QR and login will work again.',
    danger: e.is_active, confirmLabel: e.is_active ? 'Deactivate' : 'Reactivate',
    action: async () => {
      try { onChange(await api(`/api/employees/${e.id}/status`, { method: 'POST', params: { active: !e.is_active } })); toast.success('Status updated') } catch (err) { toast.error(err.message); throw err }
    },
  })
  const regenerate = () => confirm({
    title: 'Re-issue QR code?', danger: true, confirmLabel: 'Re-issue QR',
    description: 'The current QR becomes invalid immediately. Any printed ID card must be replaced. Use this only if a card is lost or compromised.',
    action: async () => {
      try { onChange(await api(`/api/employees/${e.id}/regenerate-qr`, { method: 'POST' })); toast.success('New QR issued') } catch (err) { toast.error(err.message); throw err }
    },
  })

  return (
    <Dialog open onClose={onClose} side title={e.full_name} description={`${e.designation} · ${e.department}`} icon={IdIcon}
      footer={<><Button variant="danger-ghost" icon={Power} onClick={toggleActive}>{e.is_active ? 'Deactivate' : 'Reactivate'}</Button><Button variant="secondary" icon={Pencil} onClick={() => onEdit(e)}>Edit</Button></>}>
      <div className="space-y-5">
        {!e.is_active && <Callout tone="amber" title="Inactive employee">The public profile shows this ID as no longer active.</Callout>}
        <div className="flex justify-center rounded-2xl bg-subtle/60 py-6"><IdCard ref={cardRef} employee={e} company={company} /></div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <IdCardActions cardRef={cardRef} employee={e} />
        </div>
        <div className="rounded-xl border border-line p-4">
          <p className="mb-2 text-[13px] font-semibold">Permanent QR link</p>
          <p className="mb-3 break-all font-mono text-xs text-muted">{e.qr_url}</p>
          <div className="flex flex-wrap gap-2">
            <QrActions image={e.qr_image} url={e.qr_url} filename={`QR-${e.employee_code}.png`} />
            <Button variant="ghost" size="sm" icon={RefreshCw} onClick={regenerate}>Re-issue</Button>
          </div>
        </div>
        {!e.username && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-line p-4">
            <div className="min-w-0"><p className="text-[13px] font-semibold">No login account</p><p className="text-xs text-muted">Create one so {e.full_name.split(' ')[0]} can sign in, view this ID card and mark attendance.</p></div>
            <Button size="sm" icon={KeyRound} onClick={() => onCreateAccount(e)}>Create login account</Button>
          </div>
        )}
        {e.user_id && <AccountPanel userId={e.user_id} fileBase={`${e.employee_code}_${e.full_name.replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40)}`} />}
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3 rounded-xl border border-line p-4 text-[13px]">
          {[['Employee ID', e.employee_code], ['Login', e.username || 'No account'], ['Work email', e.work_email], ['Work phone', e.work_phone], ['Personal phone', e.personal_phone ? `${e.personal_phone} (confidential)` : null], ['Date of Joining', e.joined_on ? fmtDMY(e.joined_on) : <button key="doj" type="button" className="text-brand-600 hover:underline" onClick={() => onEdit(e)}>Add</button>], ['Blood group', e.blood_group ? `${e.blood_group} (confidential)` : null]].map(([k, v]) => (
            <div key={k}><dt className="text-xs text-muted">{k}</dt><dd className="font-medium break-words">{v || '—'}</dd></div>
          ))}
        </dl>
      </div>
    </Dialog>
  )
}

/** Create a login for an existing employee. Only links an account: the employee ID, QR code and attendance history stay as they are. */
function CreateLoginAccount({ employee: e, onClose, onSaved }) {
  const [f, setF] = useState({ username: '', email: '', password: '', confirm: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [done, setDone] = useState(null)
  useEffect(() => { if (e) { setF({ username: suggestUsername(e.full_name), email: e.work_email || '', password: '', confirm: '' }); setError(null); setDone(null) } }, [e])
  const submit = async (ev) => {
    ev.preventDefault()
    setError(null)
    if (f.password !== f.confirm) { setError({ field: 'confirm', message: 'Passwords do not match.' }); return }
    setBusy(true)
    try {
      const saved = await api(`/api/employees/${e.id}/account`, { method: 'POST', body: { username: f.username, password: f.password, email: f.email || null } })
      onSaved(saved)
      setDone(saved)
      toast.success(`Login created for ${saved.full_name}`, { description: `Username ${saved.username} · ${saved.employee_code} unchanged` })
    } catch (err) { setError({ field: err.data?.field, message: err.message }) } finally { setBusy(false) }
  }
  if (!e) return <Dialog open={false} onClose={onClose} />
  if (done) return (
    <Dialog open onClose={onClose} title="Login account created" icon={CheckCircle2} size="sm" footer={<Button onClick={onClose}>Done</Button>}>
      <div className="space-y-4">
        <div className="divide-y divide-line rounded-xl border border-line">
          {[['Employee', done.full_name], ['Username', <span key="u" className="font-mono">{done.username}</span>], ['Employee ID', <span key="c" className="font-mono">{done.employee_code} · unchanged</span>]].map(([k, v]) => (
            <div key={k} className="flex items-center justify-between gap-3 px-3 py-2.5 text-[13px]"><span className="text-muted">{k}</span><span className="font-medium">{v}</span></div>
          ))}
        </div>
        <div className="flex items-center gap-3 rounded-xl bg-subtle p-3 text-[13px]"><QrImage src={done.qr_image} size={72} /><p className="text-muted">The existing ID card QR code and attendance history are kept. {done.is_active ? 'They can sign in now.' : 'The login stays disabled until the employee is reactivated.'}</p></div>
        <Callout tone="amber" icon={KeyRound}>Share the initial password securely. They can change it under Account after signing in.</Callout>
      </div>
    </Dialog>
  )
  return (
    <Dialog open onClose={onClose} title="Create login account" description={`For ${e.full_name} · ${e.employee_code}`} icon={KeyRound} size="sm"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="link-account-form" loading={busy}>Create account</Button></>}>
      <form id="link-account-form" onSubmit={submit} className="space-y-4">
        <Callout tone="gray" icon={ShieldCheck}>This links a login to the existing employee record. Their employee ID, QR code, ID card and attendance history stay exactly as they are.</Callout>
        <Field label="Username" required error={error?.field === 'username' ? error.message : undefined} hint="Lowercase letters, numbers, . _ -">{(id) => <Input id={id} value={f.username} onChange={(x) => setF({ ...f, username: x.target.value.toLowerCase().replace(/\s/g, '') })} required pattern="[a-z0-9][a-z0-9._\-]{2,63}" autoComplete="off" autoCapitalize="none" />}</Field>
        <Field label="E-mail" error={error?.field === 'email' ? error.message : undefined} hint="Defaults to the work e-mail">{(id) => <Input id={id} type="email" value={f.email} onChange={(x) => setF({ ...f, email: x.target.value })} autoComplete="off" />}</Field>
        <PasswordFields value={f.password} confirm={f.confirm} username={f.username} onChange={(v) => setF((x) => ({ ...x, password: v }))} onConfirm={(v) => setF((x) => ({ ...x, confirm: v }))} />
        {error && !['username', 'email'].includes(error.field) && <Callout tone="red">{error.message}</Callout>}
        {!e.is_active && <Callout tone="amber">This employee is inactive, so the login will stay disabled until they are reactivated.</Callout>}
      </form>
    </Dialog>
  )
}
