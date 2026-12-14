import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { CalendarCheck, ClipboardCopy, Eye, FileText, GraduationCap, IdCard as IdIcon, KeyRound, Link2, Mail, Pencil, QrCode, Share2, ShieldCheck, UserPlus, X, Layers } from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { copyText } from '../lib/clipboard'
import { useApi } from '../lib/hooks'
import { fmtDMY } from '../lib/utils'
import { Avatar, Badge, Button, Callout, Card, CardBody, CardHeader, Field, Input, KeyValue, PageHeader, Select } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { Dialog, useConfirm } from '../components/ui/dialog'
import { ActionMenu } from '../components/ui/menu'
import { IdCard, IdCardActions } from '../components/IdCard'
import { AccountPanel, DeliveryBadge, useAccountActions } from '../components/AccountManager'
import { useBulkAccountEmail } from '../components/bulk'
import { AddToGroupDialog } from '../components/groups'

const BLOOD_GROUPS = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-', 'Unknown', 'Prefer not to disclose']
const FIELDS = ['full_name', 'department', 'designation', 'institution', 'roll_number', 'phone', 'joined_on', 'end_on', 'blood_group']
const fileBase = (p) => `${p.intern_code}_${p.full_name.replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40)}`

/** Interns (created by approving intern onboarding forms): ID cards, accounts and bulk actions. */
export default function Interns() {
  const { data, loading, reload } = useApi('/api/interns', { interval: 15000 })
  const company = useApi('/api/public/company')
  const navigate = useNavigate()
  const acct = useAccountActions()
  const bulkMail = useBulkAccountEmail('intern')
  const [dept, setDept] = useState('')
  const [status, setStatus] = useState('active')
  const [picked, setPicked] = useState(() => new Set())
  const [grouping, setGrouping] = useState(false)
  const [viewing, setViewing] = useState(null)
  const [form, setForm] = useState(null)          // { mode: 'add' | 'link' | 'edit', person }
  const [created, setCreated] = useState(null)
  const [params, setParams] = useSearchParams()
  const unlinked = useApi('/api/interns/unlinked', { interval: 30000 })
  const confirm = useConfirm()
  useEffect(() => { if (params.get('new') === '1') { setForm({ mode: 'add' }); params.delete('new'); setParams(params, { replace: true }) } }, [params, setParams])
  const refresh = () => { reload(true); unlinked.reload(true) }
  const linkAll = async () => {
    const list = unlinked.data || []
    const ok = await confirm({ title: `Create intern records for ${list.length} account(s)?`,
      description: 'Each account gets the next AISINT ID and its own QR code. Only the name already on the account is used; department, designation and internship dates stay empty until you fill them in. Usernames, passwords, answers and history are not changed, and no e-mail is sent.',
      confirmLabel: 'Create records' })
    if (!ok) return
    let done = 0
    for (const u of list) { try { await api('/api/interns/link', { method: 'POST', body: { user_id: u.user_id } }); done++ } catch (e) { toast.error(`${u.username}: ${e.message}`) } }
    toast.success(`${done} intern record(s) created`)
    refresh()
  }
  const departments = useMemo(() => [...new Set((data || []).map((p) => p.department).filter(Boolean))].sort(), [data])
  const rows = useMemo(() => (data || []).filter((p) => (!dept || p.department === dept) && (status === 'all' || (status === 'active') === p.is_active)), [data, dept, status])
  const chosen = (data || []).filter((p) => picked.has(p.id))
  const exportSel = (kind) => download(`/api/interns/exports/${kind}.zip?ids=${chosen.map((p) => p.id).join(',')}`, `intern-${kind === 'qr' ? 'qr-codes' : 'id-cards'}-selected-${chosen.length}.zip`).catch((e) => toast.error(e.message))
  const emailSel = async () => { await bulkMail.run(chosen); setPicked(new Set()); reload(true) }

  return (
    <>
      <PageHeader title="Interns" description="Intern identities, emerald ID cards, accounts and welcome e-mails. New interns join through an intern onboarding form."
        actions={<>
          <ActionMenu label="Intern exports" items={[
            { label: 'Download all QR codes (ZIP)', icon: QrCode, onSelect: () => download('/api/interns/exports/qr.zip', 'intern-qr-codes.zip').catch((e) => toast.error(e.message)) },
            { label: 'Download all ID cards (ZIP + PDF)', icon: IdIcon, onSelect: () => download('/api/interns/exports/id-cards.zip', 'intern-id-cards.zip').catch((e) => toast.error(e.message)) },
            { label: 'Intern attendance', icon: CalendarCheck, onSelect: () => navigate('/intern-attendance') },
          ]} />
          <Button variant="secondary" icon={Share2} onClick={() => navigate('/employees/import?tab=collect')}>Intern onboarding forms</Button>
          <Button icon={UserPlus} onClick={() => setForm({ mode: 'add' })} data-testid="add-intern">Add intern</Button>
        </>} />
      {unlinked.data?.length > 0 && (
        <Card className="mb-4" data-testid="unlinked-interns">
          <CardHeader title={`${unlinked.data.length} intern account${unlinked.data.length === 1 ? '' : 's'} without an intern record`} icon={Link2}
            description="Accounts created before the Intern module. They can sign in and answer assessments, but have no intern ID, ID card or attendance until a record is created."
            action={unlinked.data.length > 1 && <Button size="sm" onClick={linkAll} data-testid="link-all">Create records for all</Button>} />
          <CardBody className="divide-y divide-line p-0">
            {unlinked.data.map((u) => (
              <div key={u.user_id} className="flex flex-wrap items-center gap-3 px-4 py-2.5 text-[13px]">
                <Avatar name={u.full_name} size={30} />
                <div className="min-w-0 flex-1"><p className="truncate font-medium">{u.full_name}</p><p className="truncate font-mono text-xs text-muted">{u.username}{u.email ? ` · ${u.email}` : ''} · {u.answers} answer{u.answers === 1 ? '' : 's'}</p></div>
                <Button size="sm" variant="secondary" icon={Link2} onClick={() => setForm({ mode: 'link', person: u })} data-testid="link-one">Create intern record</Button>
              </div>
            ))}
          </CardBody>
        </Card>
      )}
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-subtle/50 px-3 py-2 text-[12.5px]" data-testid="intern-selection-bar">
          <span className="tabular text-muted" data-testid="selected-count">{picked.size ? `${picked.size} selected` : 'Select interns for bulk actions'}</span>
          {picked.size > 0 && <Button size="sm" variant="ghost" icon={X} onClick={() => setPicked(new Set())}>Clear</Button>}
          <Button size="sm" icon={Mail} disabled={!picked.size} loading={bulkMail.busy} onClick={emailSel} data-testid="email-selected">E-mail selected</Button>
          <Button size="sm" variant="secondary" icon={IdIcon} disabled={!picked.size} onClick={() => exportSel('id-cards')} data-testid="cards-selected">ID cards</Button>
          <Button size="sm" variant="secondary" icon={QrCode} disabled={!picked.size} onClick={() => exportSel('qr')} data-testid="qr-selected">QR codes</Button>
          <Button size="sm" variant="secondary" icon={Layers} disabled={!picked.size} onClick={() => setGrouping(true)} data-testid="group-selected">Add to group</Button>
          <AddToGroupDialog open={grouping} people={chosen} onClose={() => setGrouping(false)} onDone={() => setPicked(new Set())} />
        </div>
        <DataTable rows={rows} loading={loading} onRowClick={setViewing}
          selection={{ selected: picked, onChange: setPicked, label: (p) => p.full_name }}
          searchKeys={['full_name', 'intern_code', 'email', 'department', 'institution', 'roll_number']} searchPlaceholder="Search name, ID, e-mail, college…"
          filters={<>
            <Select value={dept} onChange={(e) => setDept(e.target.value)} className="w-44"><option value="">All departments</option>{departments.map((d) => <option key={d}>{d}</option>)}</Select>
            <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-32"><option value="active">Active</option><option value="inactive">Inactive</option><option value="all">All</option></Select>
          </>}
          toolbar={<span className="text-xs tabular text-muted">{(data || []).filter((p) => p.is_active).length} active</span>}
          empty={<div className="py-10 text-center text-sm text-muted"><GraduationCap className="mx-auto mb-2 size-6" />No interns match these filters.</div>}
          columns={[
            { key: 'full_name', header: 'Name', cell: (p) => (
              <div className="flex items-center gap-3"><Avatar name={p.full_name} src={p.photo_url} size={34} />
                <div className="min-w-0"><p className="truncate font-medium">{p.full_name}</p><p className="truncate text-xs text-muted">{p.email || '—'}</p></div></div>) },
            { key: 'intern_code', header: 'Intern ID', cell: (p) => <span className="font-mono text-xs">{p.intern_code}<span className="block text-muted">{p.username}</span></span> },
            { key: 'department', header: 'Department', className: 'hidden md:table-cell', cell: (p) => p.department ? <Badge tone="green">{p.department}</Badge> : <span className="text-faint">—</span> },
            { key: 'institution', header: 'College', className: 'hidden lg:table-cell', cell: (p) => p.institution || <span className="text-faint">—</span> },
            { key: 'end_on', header: 'Internship', className: 'hidden sm:table-cell', cell: (p) => <span className="text-xs text-muted">{p.joined_on ? fmtDMY(p.joined_on) : '—'} → {p.end_on ? fmtDMY(p.end_on) : '—'}</span> },
            { key: 'email_delivery', header: 'Welcome e-mail', sortValue: (p) => p.email_delivery?.status || '', cell: (p) => <DeliveryBadge d={p.email_delivery} /> },
            { key: 'is_active', header: 'Status', cell: (p) => <div className="flex flex-wrap gap-1"><Badge tone={p.is_active ? 'green' : 'gray'} dot>{p.is_active ? 'Active' : 'Inactive'}</Badge>{p.missing?.length > 0 && <Badge tone="amber" title={`Missing: ${p.missing.join(', ')}`}>Details needed</Badge>}</div> },
            { key: 'actions', header: '', sortable: false, className: 'w-10', cell: (p) => (
              <div onClick={(ev) => ev.stopPropagation()}>
                <ActionMenu label={`Actions for ${p.full_name}`} items={[
                  { label: 'View ID card & details', icon: Eye, onSelect: () => setViewing(p) },
                  { label: p.missing?.length ? 'Complete details' : 'Edit details', icon: Pencil, onSelect: () => setForm({ mode: 'edit', person: p }) },
                  { label: 'Copy account details', icon: ClipboardCopy, onSelect: () => acct.copyDetails({ full_name: p.full_name, kind: 'intern', code: p.intern_code, username: p.username }) },
                  { label: 'Download credential slip (PDF)', icon: FileText, onSelect: () => acct.slip(p.user_id, fileBase(p)) },
                  { label: 'Download ID card (PDF)', icon: IdIcon, onSelect: () => acct.card(p.user_id, fileBase(p)) },
                  { label: 'E-mail ID card & account details', icon: Mail, hidden: !p.is_active, onSelect: () => acct.send(p.user_id, p.full_name).then(() => reload(true)) },
                  { label: 'Account status & e-mail history', icon: ShieldCheck, onSelect: () => setViewing(p) },
                  { label: 'New temporary password', icon: KeyRound, hidden: !p.is_active, onSelect: () => acct.tempPassword(p.user_id, p.full_name) },
                ]} />
              </div>) },
          ]} />
      </Card>
      <InternDrawer intern={viewing} company={company.data} onClose={() => setViewing(null)} onEdit={(p) => { setViewing(null); setForm({ mode: 'edit', person: p }) }} />
      <InternForm state={form} onClose={() => setForm(null)} onSaved={(r) => { setForm(null); refresh(); if (r?.temp_password || r?.credential_method) setCreated(r) }} />
      <CreatedDialog created={created} onClose={() => setCreated(null)} />
      {acct.dialog}
    </>
  )
}

function InternForm({ state, onClose, onSaved }) {
  const mode = state?.mode
  const person = state?.person
  const [f, setF] = useState({})
  const [errs, setErrs] = useState({})
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!state) return
    const base = Object.fromEntries(FIELDS.map((k) => [k, (mode === 'edit' && person?.[k]) || '']))
    if (mode === 'link') base.full_name = person.full_name
    setF({ ...base, email: '', credential_method: 'activation' }); setErrs({})
  }, [state, mode, person])
  if (!state) return null
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  const required = mode === 'add'
  const save = async () => {
    setBusy(true); setErrs({})
    const body = Object.fromEntries(FIELDS.map((k) => [k, f[k] || null]))
    try {
      let r
      if (mode === 'add') r = await api('/api/interns', { method: 'POST', body: { ...body, email: f.email || null, credential_method: f.credential_method } })
      else if (mode === 'link') r = await api('/api/interns/link', { method: 'POST', body: { ...Object.fromEntries(Object.entries(body).filter(([, v]) => v)), user_id: person.user_id } })
      else r = await api(`/api/interns/${person.id}`, { method: 'PATCH', body })
      toast.success(mode === 'add' ? `Intern ${r.intern_code} added` : mode === 'link' ? `Intern record ${r.intern_code} created` : 'Details saved')
      onSaved(mode === 'add' ? r : null)
    } catch (e) {
      if (e.data?.field) setErrs({ [e.data.field]: e.message })
      toast.error(e.message)
    } finally { setBusy(false) }
  }
  const title = mode === 'add' ? 'Add intern' : mode === 'link' ? `Create intern record · ${person.username}` : `Edit ${person.full_name}`
  const desc = mode === 'add' ? 'Creates the login account, the next AISINT ID and a QR identity. Nothing is e-mailed; send the welcome e-mail from the list when ready.'
    : mode === 'link' ? 'The account keeps its username, password, answers and history. Enter only details you have verified - anything left empty can be completed later.'
      : 'The intern ID, QR code and login are not changed.'
  return (
    <Dialog open onClose={() => !busy && onClose()} title={title} description={desc} icon={mode === 'add' ? UserPlus : mode === 'link' ? Link2 : Pencil} size="lg"
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button><Button onClick={save} loading={busy} data-testid="intern-form-save">{mode === 'add' ? 'Add intern' : mode === 'link' ? 'Create record' : 'Save'}</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2" data-testid="intern-form">
        <Field label="Full name" required error={errs.full_name} className="sm:col-span-2">{(id) => <Input id={id} value={f.full_name || ''} onChange={set('full_name')} />}</Field>
        {mode === 'add' && <Field label="E-mail" hint="Used for the welcome e-mail and activation link" error={errs.email}>{(id) => <Input id={id} type="email" value={f.email || ''} onChange={set('email')} />}</Field>}
        {mode === 'add' && <Field label="Sign-in setup" hint={f.credential_method === 'activation' ? 'The intern sets their own password from a single-use link. No password is shown or e-mailed.' : 'A temporary password is shown to you once and must be changed at first sign-in.'}>{(id) => <Select id={id} value={f.credential_method} onChange={set('credential_method')} data-testid="credential-method"><option value="activation">Activation link (recommended)</option><option value="temporary_password">Temporary password</option></Select>}</Field>}
        <Field label="Department" required={required} error={errs.department}>{(id) => <Input id={id} value={f.department || ''} onChange={set('department')} />}</Field>
        <Field label="Designation" required={required} error={errs.designation}>{(id) => <Input id={id} value={f.designation || ''} onChange={set('designation')} placeholder="e.g. Software Engineering Intern" />}</Field>
        <Field label="Date of joining" required={required} error={errs.joined_on}>{(id) => <Input id={id} type="date" value={f.joined_on || ''} onChange={set('joined_on')} />}</Field>
        <Field label="Internship end date" required={required} error={errs.end_on}>{(id) => <Input id={id} type="date" value={f.end_on || ''} onChange={set('end_on')} />}</Field>
        <Field label="College / institution" error={errs.institution}>{(id) => <Input id={id} value={f.institution || ''} onChange={set('institution')} />}</Field>
        <Field label="Roll number" error={errs.roll_number}>{(id) => <Input id={id} value={f.roll_number || ''} onChange={set('roll_number')} />}</Field>
        <Field label="Phone (confidential)" error={errs.phone}>{(id) => <Input id={id} value={f.phone || ''} onChange={set('phone')} />}</Field>
        <Field label="Blood group (confidential)" error={errs.blood_group}>{(id) => <Select id={id} value={f.blood_group || ''} onChange={set('blood_group')}><option value="">—</option>{BLOOD_GROUPS.map((b) => <option key={b}>{b}</option>)}</Select>}</Field>
      </div>
      {mode !== 'add' && <Callout className="mt-4" tone="brand" icon={IdIcon}>The ID card is issued once department, designation and both internship dates are filled in.</Callout>}
    </Dialog>
  )
}

function CreatedDialog({ created: c, onClose }) {
  const acct = useAccountActions()
  if (!c) return null
  const text = c.temp_password ? `Username: ${c.username}\nTemporary password: ${c.temp_password}\nSign in: ${window.location.origin}/login` : `Username: ${c.username}`
  return (
    <Dialog open onClose={onClose} title="Intern added" description={`${c.full_name} · ${c.intern_code}`} icon={UserPlus}
      footer={<>{c.temp_password
        ? <Button variant="secondary" icon={ClipboardCopy} onClick={async () => (await copyText(text)) && toast.success('Copied')}>Copy</Button>
        : <Button variant="secondary" icon={Link2} onClick={() => acct.copyLink(c.user_id)} data-testid="created-copy-link">Copy activation link</Button>}
        <Button onClick={onClose}>Done</Button></>}>
      <div className="space-y-3" data-testid="intern-created">
        <div className="rounded-xl border border-line p-4 font-mono text-sm">
          <p><span className="text-muted">Username </span>{c.username}</p>
          {c.temp_password && <p><span className="text-muted">Password </span>{c.temp_password}</p>}
        </div>
        <Callout tone="amber" icon={ShieldCheck}>{c.temp_password
          ? 'This temporary password is shown only now and must be changed at first sign-in. Deliver it privately, or use "E-mail ID card & account details" from the intern list.'
          : 'The intern sets their own password with a single-use activation link. Copy it here, or send the welcome e-mail (ID card PDF, credential slip PDF and activation link, no password) with "E-mail ID card & account details" from the intern list.'} No e-mail has been sent.</Callout>
      </div>
    </Dialog>
  )
}

function InternDrawer({ intern: p, company, onClose, onEdit }) {
  const cardRef = useRef(null)
  const card = p && { ...p, employee_code: p.intern_code }
  return (
    <Dialog open={!!p} onClose={onClose} side title={p?.full_name} description={p ? `${p.intern_code} · ${p.designation || 'Intern'}` : ''}>
      {p && (
        <div className="space-y-5">
          {p.missing?.length > 0 ? (
            <Callout tone="amber" icon={IdIcon} title="ID card not issued yet">Missing: {p.missing.join(', ')}. <button type="button" className="font-medium underline" onClick={() => onEdit(p)}>Complete details</button></Callout>
          ) : (
          <div className="flex flex-col items-center gap-3">
            <IdCard ref={cardRef} employee={card} company={company} kind="intern" />
            <IdCardActions cardRef={cardRef} employee={card} />
          </div>
          )}
          <div className="divide-y divide-line rounded-xl ring-1 ring-line">
            <KeyValue label="Department">{p.department || '—'}</KeyValue>
            <KeyValue label="Designation">{p.designation || '—'}</KeyValue>
            <KeyValue label="College">{p.institution || '—'}</KeyValue>
            <KeyValue label="Roll number">{p.roll_number || '—'}</KeyValue>
            <KeyValue label="E-mail">{p.email || '—'}</KeyValue>
            <KeyValue label="Phone">{p.phone || '—'}</KeyValue>
            <KeyValue label="Date of joining">{p.joined_on ? fmtDMY(p.joined_on) : '—'}</KeyValue>
            <KeyValue label="Internship ends">{p.end_on ? fmtDMY(p.end_on) : '—'}</KeyValue>
            <KeyValue label="Blood group">{p.blood_group || '—'}</KeyValue>
          </div>
          {p.user_id && <AccountPanel userId={p.user_id} fileBase={fileBase(p)} />}
        </div>
      )}
    </Dialog>
  )
}
