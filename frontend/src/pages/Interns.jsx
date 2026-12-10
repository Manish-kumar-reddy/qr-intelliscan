import { useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CalendarCheck, ClipboardCopy, Eye, FileText, GraduationCap, IdCard as IdIcon, KeyRound, Mail, QrCode, Share2, ShieldCheck, X } from 'lucide-react'
import { toast } from 'sonner'
import { download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { fmtDMY } from '../lib/utils'
import { Avatar, Badge, Button, Card, KeyValue, PageHeader, Select } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { Dialog } from '../components/ui/dialog'
import { ActionMenu } from '../components/ui/menu'
import { IdCard, IdCardActions } from '../components/IdCard'
import { AccountPanel, DeliveryBadge, useAccountActions } from '../components/AccountManager'
import { useBulkAccountEmail } from '../components/bulk'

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
  const [viewing, setViewing] = useState(null)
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
          <Button icon={Share2} onClick={() => navigate('/employees/import?tab=collect')}>Intern onboarding forms</Button>
        </>} />
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-subtle/50 px-3 py-2 text-[12.5px]" data-testid="intern-selection-bar">
          <span className="tabular text-muted" data-testid="selected-count">{picked.size ? `${picked.size} selected` : 'Select interns for bulk actions'}</span>
          {picked.size > 0 && <Button size="sm" variant="ghost" icon={X} onClick={() => setPicked(new Set())}>Clear</Button>}
          <Button size="sm" icon={Mail} disabled={!picked.size} loading={bulkMail.busy} onClick={emailSel} data-testid="email-selected">E-mail selected</Button>
          <Button size="sm" variant="secondary" icon={IdIcon} disabled={!picked.size} onClick={() => exportSel('id-cards')} data-testid="cards-selected">ID cards</Button>
          <Button size="sm" variant="secondary" icon={QrCode} disabled={!picked.size} onClick={() => exportSel('qr')} data-testid="qr-selected">QR codes</Button>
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
            { key: 'is_active', header: 'Status', cell: (p) => <Badge tone={p.is_active ? 'green' : 'gray'} dot>{p.is_active ? 'Active' : 'Inactive'}</Badge> },
            { key: 'actions', header: '', sortable: false, className: 'w-10', cell: (p) => (
              <div onClick={(ev) => ev.stopPropagation()}>
                <ActionMenu label={`Actions for ${p.full_name}`} items={[
                  { label: 'View ID card & details', icon: Eye, onSelect: () => setViewing(p) },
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
      <InternDrawer intern={viewing} company={company.data} onClose={() => setViewing(null)} />
      {acct.dialog}
    </>
  )
}

function InternDrawer({ intern: p, company, onClose }) {
  const cardRef = useRef(null)
  const card = p && { ...p, employee_code: p.intern_code }
  return (
    <Dialog open={!!p} onClose={onClose} side title={p?.full_name} description={p ? `${p.intern_code} · ${p.designation || 'Intern'}` : ''}>
      {p && (
        <div className="space-y-5">
          <div className="flex flex-col items-center gap-3">
            <IdCard ref={cardRef} employee={card} company={company} kind="intern" />
            <IdCardActions cardRef={cardRef} employee={card} />
          </div>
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
