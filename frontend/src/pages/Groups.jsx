import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Archive, ArchiveRestore, FileUp, Layers, Pencil, Plus, Search, Trash2, UserPlus, Users } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useApi } from '../lib/hooks'
import { cn, fmtDMY, plural, roleLabel } from '../lib/utils'
import { Avatar, Badge, Button, Callout, Card, EmptyState, ErrorState, Field, Input, PageHeader, Select, Skeleton, Switch, Tabs, Textarea } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { Dialog, useConfirm } from '../components/ui/dialog'

const STATUS = { active: ['green', 'Active'], inactive: ['gray', 'Inactive'], archived: ['amber', 'Archived'] }
const StatusBadge = ({ s }) => <Badge tone={STATUS[s][0]}>{STATUS[s][1]}</Badge>

/** Classes, batches and teams that can be assigned to an assessment together. Trainers see the groups they own. */
export default function Groups() {
  const { user } = useAuth()
  const { data, error, reload } = useApi('/api/groups')
  const [params, setParams] = useSearchParams()
  const [tab, setTab] = useState('current')
  const [form, setForm] = useState(null)
  const openId = Number(params.get('id')) || null
  const show = (id) => setParams(id ? { id } : {}, { replace: true })
  useEffect(() => { if (params.get('new') === '1') { setForm({}); setParams({}, { replace: true }) } }, [params, setParams])
  const rows = useMemo(() => (data || []).filter((g) => (tab === 'archived') === (g.status === 'archived')), [data, tab])
  if (error && !data) return <ErrorState error={error} onRetry={reload} />
  return (
    <>
      <PageHeader title="Groups & Batches" description="Put employees and interns into classes, batches or teams, then assign an assessment to the whole group."
        actions={<Button icon={Plus} onClick={() => setForm({})} data-testid="new-group">New group</Button>} />
      <Card>
        <DataTable rows={rows} loading={!data} rowKey={(g) => g.id} onRowClick={(g) => show(g.id)} searchKeys={['name', 'description', 'trainer']} searchPlaceholder="Search group or trainer…" initialSort={{ key: 'name', dir: 'asc' }}
          filters={<Tabs value={tab} onChange={setTab} items={[{ value: 'current', label: 'Current' }, { value: 'archived', label: 'Archived', count: (data || []).filter((g) => g.status === 'archived').length }]} />}
          empty={<EmptyState icon={Layers} title={tab === 'archived' ? 'Nothing archived' : 'No groups yet'} description={tab === 'archived' ? undefined : 'Create a group and add its members, or import a list.'} />}
          columns={[
            { key: 'name', header: 'Group', cell: (g) => <div><p className="font-medium">{g.name}</p>{g.description && <p className="max-w-xs truncate text-xs text-muted">{g.description}</p>}</div> },
            { key: 'members', header: 'Members', cell: (g) => <span className="tabular">{g.members}<span className="ml-1.5 text-xs text-muted">{[g.employees && plural(g.employees, 'employee'), g.interns && plural(g.interns, 'intern')].filter(Boolean).join(', ')}</span></span> },
            ...(user.role === 'admin' ? [{ key: 'trainer', header: 'Trainer', cell: (g) => g.trainer || <span className="text-faint">Administrators</span> }] : []),
            { key: 'created_at', header: 'Created', className: 'hidden md:table-cell', cell: (g) => <span className="text-xs">{fmtDMY(g.created_at?.slice(0, 10))}</span> },
            { key: 'status', header: 'Status', cell: (g) => <StatusBadge s={g.status} /> },
          ]} />
      </Card>
      <GroupForm open={!!form} group={form} onClose={() => setForm(null)} onSaved={(g) => { setForm(null); reload(true); show(g.id) }} />
      <GroupDrawer id={openId} onClose={() => show(null)} onChanged={() => reload(true)} onEdit={setForm} editing={!!form} />
    </>
  )
}

function GroupForm({ open, group, onClose, onSaved }) {
  const { user } = useAuth()
  const trainers = useApi('/api/groups/trainers', { enabled: open && user.role === 'admin' })
  const [f, setF] = useState({ name: '', description: '', trainer_id: '', is_active: true })
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) setF({ name: group.name || '', description: group.description || '', trainer_id: group.trainer_id || '', is_active: group.status ? group.status === 'active' : true }) }, [open, group])
  const save = async () => {
    setBusy(true)
    const body = { ...f, trainer_id: f.trainer_id ? Number(f.trainer_id) : null, description: f.description.trim() || null }
    try { const g = await api(group.id ? `/api/groups/${group.id}` : '/api/groups', { method: group.id ? 'PUT' : 'POST', body }); toast.success(group.id ? 'Group saved' : 'Group created'); onSaved(g) } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} title={group?.id ? 'Edit group' : 'New group'} icon={Layers} top footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={f.name.trim().length < 2} onClick={save} data-testid="save-group">Save</Button></>}>
      <div className="space-y-4">
        <Field label="Name" required>{(i) => <Input id={i} value={f.name} maxLength={120} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Python Batch A" />}</Field>
        <Field label="Description">{(i) => <Textarea id={i} rows={2} maxLength={500} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}</Field>
        {user.role === 'admin' && <Field label="Trainer" hint="This trainer can manage the group and assign assessments to it">{(i) => <Select id={i} value={f.trainer_id} onChange={(e) => setF({ ...f, trainer_id: e.target.value })}><option value="">Administrators only</option>{(trainers.data || []).map((t) => <option key={t.id} value={t.id}>{t.full_name}</option>)}</Select>}</Field>}
        <Switch label="Active" description="Inactive groups cannot be chosen for new assessments" checked={f.is_active} onChange={(v) => setF({ ...f, is_active: v })} />
      </div>
    </Dialog>
  )
}

function GroupDrawer({ id, onClose, onChanged, onEdit, editing }) {
  const confirm = useConfirm()
  const { data, error, reload, setData } = useApi(`/api/groups/${id}`, { enabled: !!id })
  const [picked, setPicked] = useState(new Set())
  const [q, setQ] = useState('')
  const [adding, setAdding] = useState(null)               // 'people' | 'import'
  useEffect(() => { setPicked(new Set()); setQ('') }, [id])
  useEffect(() => { if (!editing && id) reload(true) }, [editing]) // eslint-disable-line react-hooks/exhaustive-deps
  const g = data?.id === id ? data : null
  const changed = (x) => { setData(x); setPicked(new Set()); onChanged() }
  const remove = () => confirm({ title: `Remove ${plural(picked.size, 'person', 'people')}?`, description: 'They leave this group only. Their accounts, results and assessments that are already published are not changed.', confirmLabel: 'Remove', danger: true,
    action: async () => { try { changed(await api(`/api/groups/${id}/members/remove`, { method: 'POST', body: { user_ids: [...picked] } })) } catch (e) { toast.error(e.message); throw e } } })
  const archive = async (on) => { try { changed(await api(`/api/groups/${id}/archive?archived=${on}`, { method: 'POST' })); toast.success(on ? 'Group archived' : 'Group restored') } catch (e) { toast.error(e.message) } }
  const people = (g?.people || []).filter((p) => !q || `${p.full_name} ${p.code} ${p.unit || ''}`.toLowerCase().includes(q.toLowerCase()))
  const locked = g?.status === 'archived'
  return (
    <>
      <Dialog open={!!id} onClose={onClose} side title={g?.name || 'Group'} description={g ? `${plural(g.members, 'member')}${g.trainer ? ` · ${g.trainer}` : ''}` : ''} icon={Layers}
        footer={g && (locked ? <Button icon={ArchiveRestore} onClick={() => archive(false)}>Restore</Button> : <>
          <Button variant="ghost" icon={Archive} onClick={() => archive(true)}>Archive</Button><Button variant="secondary" icon={Pencil} onClick={() => onEdit(g)}>Edit</Button></>)}>
        {error ? <ErrorState error={error} onRetry={reload} /> : !g ? <Skeleton className="h-60" /> : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2"><StatusBadge s={g.status} /><span className="text-xs text-muted">Created {fmtDMY(g.created_at?.slice(0, 10))}</span></div>
            {g.description && <p className="text-[13.5px] text-muted">{g.description}</p>}
            {!locked && <div className="flex flex-wrap gap-2"><Button size="sm" icon={UserPlus} onClick={() => setAdding('people')} data-testid="add-members">Add people</Button><Button size="sm" variant="secondary" icon={FileUp} onClick={() => setAdding('import')} data-testid="import-members">Import list</Button>{picked.size > 0 && <Button size="sm" variant="danger" icon={Trash2} onClick={remove} data-testid="remove-members">Remove {picked.size}</Button>}</div>}
            {g.members === 0 ? <EmptyState icon={Users} title="No members yet" /> : <>
              <div className="flex items-center gap-2"><Input icon={Search} className="flex-1" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search members" />{!locked && <Button size="sm" variant="ghost" onClick={() => setPicked(picked.size === people.length ? new Set() : new Set(people.map((p) => p.id)))}>{picked.size === people.length ? 'Clear' : 'Select all'}</Button>}</div>
              <PeopleRows people={people} picked={picked} setPicked={locked ? null : setPicked} />
            </>}
          </div>)}
      </Dialog>
      <AddPeople open={adding === 'people'} group={g} onClose={() => setAdding(null)} onAdded={changed} />
      <ImportPeople open={adding === 'import'} group={g} onClose={() => setAdding(null)} onAdded={changed} />
    </>
  )
}

function PeopleRows({ people, picked, setPicked }) {
  const toggle = (id) => setPicked((s) => { const n = new Set(s); if (!n.delete(id)) n.add(id); return n })
  if (!people.length) return <p className="rounded-xl border border-line p-3 text-[13px] text-muted">Nobody matches.</p>
  return (
    <div className="max-h-[50dvh] divide-y divide-line overflow-y-auto rounded-xl border border-line">
      {people.map((p) => (
        <label key={p.id} className={cn('flex items-center gap-3 px-3 py-2 text-[13px]', setPicked && 'cursor-pointer hover:bg-subtle')}>
          {setPicked && <input type="checkbox" className="size-4 accent-brand-600" checked={picked.has(p.id)} onChange={() => toggle(p.id)} aria-label={p.full_name} />}
          <Avatar name={p.full_name} size={28} />
          <span className="min-w-0 flex-1"><span className="block truncate font-medium">{p.full_name}</span><span className="block truncate text-xs text-muted">{p.code} · {roleLabel[p.role]}{p.unit ? `, ${p.unit}` : ''}</span></span>
          {!p.is_active && <Badge tone="gray">Inactive</Badge>}
        </label>))}
    </div>
  )
}

function AddPeople({ open, group, onClose, onAdded }) {
  const [q, setQ] = useState('')
  const [role, setRole] = useState('')
  const [found, setFound] = useState(null)
  const [picked, setPicked] = useState(new Set())
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) { setQ(''); setRole(''); setPicked(new Set()) } }, [open])
  useEffect(() => {
    if (!open) return undefined
    const ctrl = new AbortController()
    const t = setTimeout(() => api('/api/groups/people', { params: { q, role, group_id: group.id, limit: 200 }, signal: ctrl.signal }).then(setFound).catch((e) => !ctrl.signal.aborted && toast.error(e.message)), 200)
    return () => { clearTimeout(t); ctrl.abort() }
  }, [open, q, role, group?.id])
  const add = async () => {
    setBusy(true)
    try { const r = await api(`/api/groups/${group.id}/members`, { method: 'POST', body: { user_ids: [...picked] } }); toast.success(`${plural(r.added, 'person', 'people')} added`); onAdded(r); onClose() } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} title="Add people" description={group?.name} icon={UserPlus} top footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!picked.size} onClick={add} data-testid="confirm-add">Add {picked.size || ''}</Button></>}>
      <div className="space-y-3">
        <div className="flex gap-2"><Input icon={Search} className="flex-1" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name, ID, department or class" /><Select aria-label="Show" className="w-36" value={role} onChange={(e) => setRole(e.target.value)}><option value="">Everyone</option><option value="employee">Employees</option><option value="intern">Interns</option></Select></div>
        {!found ? <Skeleton className="h-40" /> : <>
          {found.length > 0 && <Button size="sm" variant="ghost" onClick={() => setPicked(new Set([...picked, ...found.map((p) => p.id)]))}>Select all {found.length} shown</Button>}
          <PeopleRows people={found} picked={picked} setPicked={setPicked} /></>}
      </div>
    </Dialog>
  )
}

function ImportPeople({ open, group, onClose, onAdded }) {
  const input = useRef(null)
  const [file, setFile] = useState(null)
  const [r, setR] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) { setFile(null); setR(null) } }, [open])
  const send = async (f, dry) => {
    setBusy(true)
    const form = new FormData()
    form.append('file', f)
    form.append('dry_run', String(dry))
    try {
      const x = await api(`/api/groups/${group.id}/import`, { method: 'POST', form })
      if (dry) { setFile(f); setR(x) } else { toast.success(`${plural(x.added, 'person', 'people')} added`); onAdded(await api(`/api/groups/${group.id}`)); onClose() }
    } catch (e) { toast.error(e.message); if (dry) setR(null) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} title="Import a list" description={group?.name} icon={FileUp} top footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!r?.new.length} onClick={() => send(file, false)} data-testid="confirm-import">Add {r?.new.length || ''}</Button></>}>
      <div className="space-y-4 text-[13.5px]">
        <p className="text-muted">CSV or Excel (.xlsx) with a column called <b className="text-fg">Employee ID</b>, <b className="text-fg">Intern ID</b>, <b className="text-fg">Username</b> or <b className="text-fg">Email</b>. Only people who already have an account are added; nobody is created and no e-mail is sent.</p>
        <input ref={input} type="file" accept=".csv,.xlsx" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) send(f, true) }} data-testid="import-file" />
        <Button variant="secondary" icon={FileUp} loading={busy && !r} onClick={() => input.current.click()}>{file ? 'Choose another file' : 'Choose file'}</Button>
        {r && <div className="space-y-2" data-testid="import-preview">
          <p><b>{file.name}</b>: {plural(r.new.length, 'new member')}, {r.already} already in the group, {r.unknown_count} not found.</p>
          {r.unknown_count > 0 && <Callout tone="amber" title="Not found">{r.unknown.slice(0, 10).map((u) => `Row ${u.row}: ${u.value}`).join(' · ')}{r.unknown_count > 10 ? ' · …' : ''}</Callout>}
          {r.new.length > 0 && <PeopleRows people={r.new} />}</div>}
      </div>
    </Dialog>
  )
}
