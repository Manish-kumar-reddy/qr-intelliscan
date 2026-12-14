// Who takes an assessment: any combination of everyone, groups, departments, classes, programmes and single people,
// minus exclusions. The server works out the unique list; the preview below shows it before publishing.
import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, Check, ChevronDown, Search, UserMinus, Users, X } from 'lucide-react'
import { api } from '../lib/api'
import { useApi } from '../lib/hooks'
import { cn, plural } from '../lib/utils'
import { Badge, Button, Callout, Input, Skeleton } from './ui/primitives'

const LISTS = ['groups', 'departments', 'batches', 'programs', 'people', 'exclude']
const EMPTY = { mode: 'custom', employees: false, interns: false, ...Object.fromEntries(LISTS.map((k) => [k, []])) }

/** Every earlier form ("all", "batches", ...) as a combination that can be edited. */
export function toCustom(a) {
  if (!a || a.mode === 'all') return { ...EMPTY, interns: true }
  const v = a.values || []
  return { custom: { ...EMPTY, ...a }, everyone: { ...EMPTY, employees: true, interns: true }, employees: { ...EMPTY, employees: true }, interns: { ...EMPTY, people: v }, people: { ...EMPTY, people: v },
    departments: { ...EMPTY, departments: v }, batches: { ...EMPTY, batches: v }, programs: { ...EMPTY, programs: v } }[a.mode] || { ...EMPTY, interns: true }
}
export const isEmptyAudience = (a) => !!a && a.mode === 'custom' && !a.employees && !a.interns && !LISTS.some((k) => k !== 'exclude' && a[k]?.length)

const Chip = ({ on, onClick, children, count, testid }) => (
  <button type="button" aria-pressed={on} onClick={onClick} data-testid={testid} className={cn('rounded-full border px-3 py-1.5 text-[13px] transition', on ? 'border-brand-500 bg-brand-50 text-brand-700 dark:bg-brand-500/15 dark:text-brand-200' : 'border-line hover:bg-subtle')}>
    {on && <Check className="-ml-0.5 mr-1 inline size-3.5" />}{children}{count != null && <span className="text-muted"> · {count}</span>}
  </button>
)

/** suggested: nothing was chosen yet. The first group, class or person then replaces "All …" instead of adding to it. */
export function AudiencePicker({ value, onChange, assessmentId, suggested = false }) {
  const opts = useApi('/api/assessment-audience')
  const v = useMemo(() => toCustom(value), [value])
  const set = (patch) => onChange({ ...v, ...patch })
  const toggle = (key, x) => set({ ...(suggested && key !== 'exclude' ? { employees: false, interns: false } : {}), [key]: v[key].includes(x) ? v[key].filter((y) => y !== x) : [...v[key], x] })
  const o = opts.data
  const people = useMemo(() => (o ? [...o.employees.map((s) => ({ ...s, kind: s.department ? `Employee, ${s.department}` : 'Employee' })), ...o.interns.map((s) => ({ ...s, code: s.intern_code, kind: s.batch ? `Intern, ${s.batch}` : 'Intern' }))] : []), [o])
  if (!o) return <Skeleton className="h-32" />
  const section = (key, title, list, id = (x) => x.name) => list.length > 0 && (
    <div><p className="mb-1.5 text-xs font-medium text-muted">{title}</p><div className="flex flex-wrap gap-2">{list.map((x) => <Chip key={id(x)} on={v[key].includes(id(x))} onClick={() => toggle(key, id(x))} count={x.count} testid={`aud-${key}-${x.name}`}>{x.name}</Chip>)}</div></div>
  )
  const keptGroups = v.groups.filter((g) => !o.groups.some((x) => x.id === g)).map((g) => ({ id: g, name: value?.group_names?.[value.groups?.indexOf(g)] || `Group ${g}`, count: null }))
  return (
    <div className="space-y-4" data-testid="audience">
      <div className="flex flex-wrap gap-2">
        <Chip on={v.employees} onClick={() => set({ employees: !v.employees })} count={o.employees.length} testid="aud-employees">All employees</Chip>
        <Chip on={v.interns} onClick={() => set({ interns: !v.interns })} count={o.interns.length} testid="aud-interns">All interns</Chip>
      </div>
      {section('groups', 'Groups and batches', [...o.groups, ...keptGroups], (x) => x.id)}
      {(suggested || !v.employees) && section('departments', 'Departments', o.departments)}
      {(suggested || !v.interns) && section('batches', 'Classes (from the intern record)', o.batches)}
      {(suggested || !v.interns) && section('programs', 'Programmes', o.programs)}
      <PeopleList title="Add people" open={v.people.length > 0} people={people} chosen={v.people} onToggle={(id) => toggle('people', id)} testid="aud-people" />
      <PeopleList title="Leave out" icon={UserMinus} open={v.exclude.length > 0} people={people} chosen={v.exclude} onToggle={(id) => toggle('exclude', id)} testid="aud-exclude" />
      <AudiencePreview value={v} assessmentId={assessmentId} />
    </div>
  )
}

function PeopleList({ title, icon: Icon = Users, open: initially, people, chosen, onToggle, testid }) {
  const [open, setOpen] = useState(initially)
  const [q, setQ] = useState('')
  const hits = useMemo(() => { const w = q.toLowerCase().split(/\s+/).filter(Boolean); return people.filter((s) => { const t = `${s.full_name} ${s.username} ${s.code || ''} ${s.kind}`.toLowerCase(); return w.every((x) => t.includes(x)) }) }, [people, q])
  return (
    <div className="rounded-xl border border-line">
      <button type="button" className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13px] font-medium" aria-expanded={open} onClick={() => setOpen((x) => !x)} data-testid={testid}><Icon className="size-4 text-muted" />{title}{chosen.length > 0 && <Badge tone="brand">{chosen.length}</Badge>}<ChevronDown className={cn('ml-auto size-4 text-muted transition', open && 'rotate-180')} /></button>
      {open && (
        <div className="space-y-2 border-t border-line p-3">
          {chosen.length > 0 && <div className="flex flex-wrap gap-1.5">{chosen.slice(0, 30).map((id) => { const s = people.find((x) => x.id === id); return <button key={id} type="button" onClick={() => onToggle(id)} className="inline-flex items-center gap-1 rounded-full bg-subtle px-2.5 py-1 text-xs">{s?.full_name || `User ${id}`}<X className="size-3" /></button> })}{chosen.length > 30 && <span className="text-xs text-muted">+{chosen.length - 30} more</span>}</div>}
          <Input icon={Search} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, ID, class or department" />
          <div className="max-h-56 divide-y divide-line overflow-y-auto rounded-xl border border-line">
            {hits.length === 0 ? <p className="p-3 text-[13px] text-muted">Nobody matches.</p> : hits.slice(0, 200).map((s) => (
              <label key={s.id} className="flex cursor-pointer items-center gap-3 px-3 py-2 text-[13px] hover:bg-subtle">
                <input type="checkbox" className="size-4 accent-brand-600" checked={chosen.includes(s.id)} onChange={() => onToggle(s.id)} />
                <span className="min-w-0 flex-1 truncate"><b className="font-medium">{s.full_name}</b> <span className="text-muted">{s.code || s.username} · {s.kind}</span></span>
              </label>
            ))}
            {hits.length > 200 && <p className="p-3 text-xs text-muted">Showing 200 of {hits.length}. Search to narrow the list.</p>}
          </div>
        </div>)}
    </div>
  )
}

/** The unique final number, where people come from, and who is busy with another assessment. */
function AudiencePreview({ value, assessmentId }) {
  const [r, setR] = useState(null)
  const [error, setError] = useState(null)
  const [all, setAll] = useState(false)
  const key = JSON.stringify(value)
  const empty = isEmptyAudience(value)
  useEffect(() => {
    if (empty) { setR(null); setError(null); return undefined }
    const ctrl = new AbortController()
    const t = setTimeout(() => api('/api/assessment-audience/preview', { method: 'POST', signal: ctrl.signal, body: { ...JSON.parse(key), assessment_id: assessmentId || null } })
      .then((x) => { setR(x); setError(null) }).catch((e) => !ctrl.signal.aborted && setError(e)), 250)
    return () => { clearTimeout(t); ctrl.abort() }
  }, [key, empty, assessmentId])
  if (empty) return <Callout tone="amber" icon={AlertTriangle}>Choose at least one group, department, class or person.</Callout>
  if (error) return <Callout tone="red" icon={AlertTriangle}>{error.message}</Callout>
  if (!r) return <Skeleton className="h-14" />
  return (
    <div className="space-y-2 rounded-xl bg-subtle/60 p-3 text-[13px]" data-testid="audience-preview" data-count={r.count}>
      <p><b className="text-[15px]">{plural(r.count, 'person', 'people')}</b> <span className="text-muted">will take part: {plural(r.employees, 'employee')}, {plural(r.interns, 'intern')}{r.duplicates ? `. ${plural(r.duplicates, 'duplicate')} removed` : ''}{r.excluded ? `. ${r.excluded} left out` : ''}.</span></p>
      {r.sources.length > 1 && <p className="text-xs text-muted">{r.sources.map((s) => `${s.name}: ${s.count}`).join(' · ')}</p>}
      {r.conflicts.length > 0 && <Callout tone="amber" icon={AlertTriangle}>{plural(r.conflicts.length, 'person is', 'people are')} assigned to another assessment that is open now ({r.conflicts.slice(0, 3).map((c) => `${c.full_name}: ${c.assessment}`).join('; ')}{r.conflicts.length > 3 ? '; …' : ''}). They finish one before the other.</Callout>}
      {r.count > 0 && <Button size="sm" variant="ghost" onClick={() => setAll((x) => !x)}>{all ? 'Hide names' : 'Show names'}</Button>}
      {all && <ul className="max-h-48 columns-1 overflow-y-auto text-xs sm:columns-2">{r.people.map((p) => <li key={p.id} className="truncate py-0.5">{p.full_name} <span className="text-muted">{p.code}</span></li>)}</ul>}
    </div>
  )
}
