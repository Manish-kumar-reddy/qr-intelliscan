import { useEffect, useRef, useState } from 'react'
import { Briefcase, Building2, Eye, EyeOff, Globe, History, ImageUp, Link2, Mail, MapPin, Package, Pencil, Phone, Plus, RotateCcw, Sparkles, Trash2, Users, Wand2 } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useApi } from '../lib/hooks'
import { fmtDateTime, relativeTime } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, Field, Input, PageHeader, Skeleton, Switch, Tabs, Textarea } from '../components/ui/primitives'
import { Dialog, useConfirm } from '../components/ui/dialog'
import { ProposalReview } from '../components/ProposalReview'
import { BrandLogo, refreshBrand } from '../components/Brand'
import { CompanySections } from '../components/PublicCompany'

export const AI_EXAMPLES = ['Five new employees joined our company.', 'We opened a new office in Hyderabad.', 'We are hiring two data scientists.', 'Add AI consulting to our services.']

const host = (u) => (u || '').replace(/^https?:\/\//i, '').replace(/\/$/, '')

export default function Company() {
  const { data: c, loading, setData } = useApi('/api/company')
  const ai = useApi('/api/ai/status')
  const proposals = useApi('/api/company/ai/proposals')
  const history = useApi('/api/company/history')
  const [editOpen, setEditOpen] = useState(false)
  const [previewOpen, setPreviewOpen] = useState(false)
  const [instruction, setInstruction] = useState('')
  const [proposal, setProposal] = useState(null)
  const [busy, setBusy] = useState(false)

  const changed = (company) => { if (company) setData(company); history.reload(); refreshBrand(true) }

  const propose = async (text = instruction) => {
    if (!text.trim()) return
    setBusy(true)
    setProposal(null)
    try {
      setProposal(await api('/api/company/ai/propose', { method: 'POST', body: { instruction: text } }))
    } catch (e) { toast.error('AI could not prepare changes', { description: e.message }) } finally { setBusy(false) }
  }

  const hidden = c ? Object.entries(c.public_sections || {}).filter(([, v]) => !v).map(([k]) => c.section_labels?.[k] || k) : []

  return (
    <>
      <PageHeader title="Company" description="One company profile for the whole application. Every employee and student QR page reads it live, so changes appear on existing QR codes at once, without regenerating them."
        actions={<>
          <Button variant="secondary" icon={Eye} onClick={() => setPreviewOpen(true)} disabled={!c} data-testid="public-preview">Public preview</Button>
          <Button icon={Pencil} onClick={() => setEditOpen(true)} disabled={!c} data-testid="edit-company">Edit profile</Button>
        </>} />

      <div className="grid gap-4 xl:grid-cols-3">
        <div className="space-y-4 xl:col-span-2">
          <Card>
            {loading || !c ? <CardBody><Skeleton className="h-40" /></CardBody> : (
              <CardBody>
                <div className="min-w-0">
                  <BrandLogo brand={c} className="h-12" />
                  <h2 className="mt-3 text-xl font-semibold tracking-tight" data-testid="company-name">{c.name}</h2>
                  {c.legal_name && <p className="text-[13px] text-muted">{c.legal_name}</p>}
                  {c.tagline && <p className="mt-0.5 text-[13.5px] font-medium text-brand-700 dark:text-brand-300">{c.tagline}</p>}
                </div>
                {c.description && <p className="mt-4 text-[13.5px] leading-relaxed text-muted">{c.description}</p>}
                {(c.mission || c.vision) && (
                  <div className="mt-4 grid gap-3 sm:grid-cols-2">
                    {c.mission && <div className="rounded-xl border border-line p-3"><p className="text-xs font-medium text-muted">Mission</p><p className="mt-1 text-[13px] leading-relaxed">{c.mission}</p></div>}
                    {c.vision && <div className="rounded-xl border border-line p-3"><p className="text-xs font-medium text-muted">Vision</p><p className="mt-1 text-[13px] leading-relaxed">{c.vision}</p></div>}
                  </div>
                )}
                <div className="mt-5 grid gap-3 sm:grid-cols-3">
                  <div className="rounded-xl border border-line p-3"><p className="text-xs text-muted">Registered employees</p><p className="mt-1 text-2xl font-semibold tabular">{c.registered_headcount}</p><p className="text-xs text-faint">Active employee records</p></div>
                  <div className="rounded-xl border border-line p-3"><p className="text-xs text-muted">Reported headcount</p><p className="mt-1 text-2xl font-semibold tabular">{c.reported_headcount ?? '—'}</p><p className="text-xs text-faint">{c.show_headcount_public ? 'Shown on public profiles' : 'Private (not shown publicly)'}</p></div>
                  <div className="rounded-xl border border-line p-3"><p className="text-xs text-muted">Open roles</p><p className="mt-1 text-2xl font-semibold tabular">{c.hiring.length}</p><p className="text-xs text-faint">{c.open_positions ? `${c.open_positions} positions listed` : 'Listed in the careers section'}</p></div>
                </div>
                <div className="mt-5 grid gap-2 text-[13px] sm:grid-cols-2">
                  {[[Globe, host(c.website), 'Website'], [Briefcase, host(c.careers_url), 'Careers page'], [Mail, c.contact_email, 'Contact e-mail'], [Phone, c.contact_phone, 'Contact phone'], [MapPin, c.headquarters, 'Headquarters']].map(([I, v, label]) => (
                    <p key={label} className="flex items-start gap-2 text-muted" title={label}><I className="mt-0.5 size-4 shrink-0" /><span className={v ? 'text-fg' : 'text-faint'}>{v || `${label}: not set`}</span></p>
                  ))}
                </div>
                <div className="mt-4 flex flex-wrap items-center gap-2 text-xs text-faint">
                  <span>Last updated {fmtDateTime(c.updated_at)}</span>
                  {hidden.length > 0 && <Badge tone="amber"><EyeOff className="size-3" />Hidden publicly: {hidden.join(', ')}</Badge>}
                </div>
              </CardBody>
            )}
          </Card>

          <BrandingCard company={c} onChanged={changed} />

          <div className="grid gap-4 md:grid-cols-2">
            <ListCard title="Locations" icon={MapPin} items={c?.branches.map((b, i) => ({ k: i, main: [b.label, b.city].filter(Boolean).join(' · '), sub: b.address }))} />
            <ListCard title="Services" icon={Sparkles} items={c?.services.map((s) => ({ k: s, main: s }))} />
            <ListCard title="Products" icon={Package} items={c?.products.map((p) => ({ k: p.name, main: p.name, sub: p.description }))} />
            <ListCard title="Careers & openings" icon={Users} items={c?.hiring.map((h) => ({ k: h.role, main: h.role, sub: h.notes, badge: h.openings ? `${h.openings} open` : null }))} />
            <ListCard title="Social links" icon={Link2} items={c?.social_links.map((s) => ({ k: s.url, main: s.platform, sub: host(s.url) }))} />
          </div>
        </div>

        <Card className="h-fit">
          <CardHeader title="AI company updates" description="Describe a change in plain English. AI prepares a structured preview; nothing is saved until you approve." icon={Sparkles} />
          <CardBody className="space-y-3">
            {ai.data && !ai.data.configured && <Callout tone="amber" title="AI is not configured">{ai.data.hint} Manual editing still works.</Callout>}
            <Textarea value={instruction} onChange={(e) => setInstruction(e.target.value)} placeholder="e.g. We are hiring 3 data scientists in Bengaluru" rows={3}
              onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) propose() }} />
            <div className="flex flex-wrap gap-1.5">
              {AI_EXAMPLES.map((x) => <button key={x} onClick={() => setInstruction(x)} className="rounded-full border border-line px-2.5 py-1 text-xs text-muted transition hover:border-brand-300 hover:text-fg" disabled={busy}>{x}</button>)}
            </div>
            <Button className="w-full" icon={Wand2} loading={busy} onClick={() => propose()} disabled={!instruction.trim()}>{busy ? 'AI is analysing…' : 'Prepare changes'}</Button>
            {ai.data && <p className="text-center text-xs text-faint">{ai.data.private_provider ? `Company data is processed only by the local AI (${ai.data.private_provider}) — never sent to Gemini or any cloud API.` : 'Company data is never sent to a cloud AI. Start Ollama to use AI here, or edit the profile manually.'}</p>}
          </CardBody>
        </Card>
      </div>

      {proposal && <div className="mt-4"><ProposalReview key={proposal.id} proposal={proposal} onDone={(status, company) => { changed(company); setProposal(null); setInstruction(''); proposals.reload() }} /></div>}

      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader title="Change history" description="Every change to the company profile and logo, with who made it" icon={History} />
          <CardBody className="pt-3" data-testid="company-history">
            {!history.data ? <Skeleton className="h-20" /> : history.data.length === 0 ? <EmptyState icon={History} title="No changes recorded yet" /> : (
              <ul className="divide-y divide-line">
                {history.data.slice(0, 15).map((h) => <HistoryRow key={h.id} h={h} />)}
              </ul>
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="AI proposals" description="Every AI proposal and its approval decision" icon={Sparkles} />
          <CardBody className="pt-3">
            {!proposals.data ? <Skeleton className="h-20" /> : proposals.data.length === 0 ? <EmptyState icon={Sparkles} title="No AI proposals yet" /> : (
              <ul className="divide-y divide-line">
                {proposals.data.slice(0, 10).map((p) => (
                  <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-[13px]">
                    <div className="min-w-0"><p className="truncate font-medium">“{p.instruction}”</p><p className="text-xs text-muted">{p.summary} · {relativeTime(p.created_at)}</p></div>
                    <div className="flex items-center gap-2">
                      {p.status === 'pending' && <Button size="sm" variant="secondary" onClick={() => setProposal(p)}>Review</Button>}
                      <Badge tone={p.status === 'applied' ? 'green' : p.status === 'pending' ? 'amber' : 'gray'}>{p.status}</Badge>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </CardBody>
        </Card>
      </div>

      <CompanyEditor open={editOpen} company={c} onClose={() => setEditOpen(false)} onSaved={(x) => { changed(x); setEditOpen(false) }} />
      <PublicPreview open={previewOpen} onClose={() => setPreviewOpen(false)} />
    </>
  )
}

function HistoryRow({ h }) {
  const [open, setOpen] = useState(false)
  const fields = h.changes && !Array.isArray(h.changes) ? Object.keys(h.changes) : []
  return (
    <li className="py-2.5 text-[13px]">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0"><p className="font-medium">{h.summary}</p><p className="text-xs text-muted">{h.actor || 'System (command line)'} · {fmtDateTime(h.created_at)}</p></div>
        {(fields.length > 0 || Array.isArray(h.changes)) && <Button size="sm" variant="ghost" onClick={() => setOpen((o) => !o)}>{open ? 'Hide' : 'Details'}</Button>}
      </div>
      {open && (
        <div className="mt-2 space-y-1.5 rounded-lg bg-subtle p-3 text-xs">
          {Array.isArray(h.changes) ? h.changes.map((x, i) => <p key={i}>{x}</p>) : fields.map((f) => (
            <div key={f}><p className="font-medium">{f.replaceAll('_', ' ')}</p><p className="break-words text-muted"><span className="text-rose-600 dark:text-rose-400">− </span>{show(h.changes[f].before)}</p><p className="break-words text-muted"><span className="text-emerald-600 dark:text-emerald-400">+ </span>{show(h.changes[f].after)}</p></div>
          ))}
        </div>
      )}
    </li>
  )
}

const show = (v) => (v === null || v === undefined || v === '' ? '(empty)' : typeof v === 'object' ? JSON.stringify(v).slice(0, 400) : String(v))

function ListCard({ title, icon: Icon, items }) {
  return (
    <Card>
      <CardHeader title={title} icon={Icon} />
      <CardBody className="pt-3">
        {!items ? <Skeleton className="h-16" /> : items.length === 0 ? <p className="text-[13px] text-muted">None listed</p> : (
          <ul className="space-y-2">{items.map((i) => (
            <li key={i.k} className="flex items-start justify-between gap-2 text-[13px]"><div className="min-w-0"><p className="font-medium">{i.main}</p>{i.sub && <p className="text-xs text-muted">{i.sub}</p>}</div>{i.badge && <Badge tone="brand">{i.badge}</Badge>}</li>
          ))}</ul>
        )}
      </CardBody>
    </Card>
  )
}

/* ------------------------------------------------------------------ logos */
const SLOTS = [
  { slot: 'logo', key: 'logo_url', title: 'Logo', hint: 'Light backgrounds: navigation, public pages, print-outs', bg: 'bg-white' },
  { slot: 'logo-dark', key: 'logo_dark_url', title: 'Logo on dark', hint: 'Dark mode, sign-in panel and the ID card header', bg: 'bg-navy-900' },
  { slot: 'icon', key: 'icon_url', title: 'Icon', hint: 'Browser tab and collapsed navigation', bg: 'bg-white' },
]

function BrandingCard({ company: c, onChanged }) {
  const confirm = useConfirm()
  const [busy, setBusy] = useState(null)
  const inputs = useRef({})
  const run = async (slot, fn, ok) => {
    setBusy(slot)
    try { onChanged(await fn()); toast.success(ok) } catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }
  const upload = (slot, file) => {
    if (!file) return
    const fd = new FormData()
    fd.append('file', file)
    run(slot, () => api(`/api/company/branding/${slot}`, { method: 'POST', form: fd }), 'Logo updated everywhere')
  }
  const remove = async (s) => {
    if (await confirm({ title: `Remove the ${s.title.toLowerCase()}?`, description: 'The company name is shown in its place. You can upload a logo again at any time.', confirmLabel: 'Remove', danger: true }))
      run(s.slot, () => api(`/api/company/branding/${s.slot}`, { method: 'DELETE' }), 'Logo removed')
  }
  return (
    <Card>
      <CardHeader title="Branding" description="The company logo used on every screen, ID card, public QR page and print-out. PNG keeps transparency; logos are never stretched or cropped." icon={ImageUp} />
      <CardBody className="grid gap-3 pt-3 md:grid-cols-3">
        {SLOTS.map((s) => (
          <div key={s.slot} className="flex flex-col rounded-xl border border-line p-3" data-testid={`brand-slot-${s.slot}`}>
            <div className={`grid h-24 place-items-center rounded-lg ring-1 ring-line ${s.bg}`}>
              {c?.[s.key] ? <img src={c[s.key]} alt={s.title} className={s.slot === 'icon' ? 'size-14 object-contain' : 'max-h-16 max-w-[90%] object-contain'} /> : <span className={`text-xs ${s.slot === 'logo-dark' ? 'text-navy-300' : 'text-navy-400'}`}>No image</span>}
            </div>
            <p className="mt-2 text-[13px] font-medium">{s.title}</p>
            <p className="text-xs text-muted">{s.hint}</p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              <input type="file" accept="image/png,image/jpeg,image/webp" className="hidden" ref={(el) => { inputs.current[s.slot] = el }} onChange={(e) => { upload(s.slot, e.target.files?.[0]); e.target.value = '' }} data-testid={`brand-upload-${s.slot}`} />
              <Button size="sm" variant="secondary" icon={ImageUp} loading={busy === s.slot} onClick={() => inputs.current[s.slot]?.click()}>{c?.[s.key] ? 'Replace' : 'Upload'}</Button>
              {c?.[s.key] && <Button size="sm" variant="ghost" icon={Trash2} onClick={() => remove(s)}>Remove</Button>}
              <Button size="sm" variant="ghost" icon={RotateCcw} title="Use the official logo bundled with the application" onClick={() => run(s.slot, () => api(`/api/company/branding/${s.slot}/builtin`, { method: 'POST' }), 'Official logo restored')}>Official</Button>
            </div>
          </div>
        ))}
      </CardBody>
    </Card>
  )
}

/* ------------------------------------------------------------------ preview */
function PublicPreview({ open, onClose }) {
  const [data, setData] = useState(null)
  useEffect(() => { if (open) { setData(null); api('/api/company/public-view').then(setData).catch((e) => toast.error(e.message)) } }, [open])
  return (
    <Dialog open={open} onClose={onClose} size="md" title="Public QR profile" description="Exactly what anyone scanning an employee or student QR code sees about the company now.">
      <div className="rounded-2xl bg-canvas p-3" data-testid="preview-body">{data ? <CompanySections company={data} /> : <Skeleton className="h-60" />}</div>
    </Dialog>
  )
}

/* ------------------------------------------------------------------ editor */
const num = (v) => (v === '' || v === null || v === undefined ? null : Number(v))
const toBody = (f) => ({
  name: f.name, legal_name: f.legal_name || null, tagline: f.tagline || null, description: f.description || null, mission: f.mission || null, vision: f.vision || null,
  website: f.website || null, careers_url: f.careers_url || null, contact_email: f.contact_email || null, contact_phone: f.contact_phone || null, headquarters: f.headquarters || null,
  reported_headcount: num(f.reported_headcount), show_headcount_public: !!f.show_headcount_public, public_sections: f.public_sections || {},
  branches: f.branches.filter((b) => b.city?.trim()).map((b) => ({ city: b.city, label: b.label || '', address: b.address || '', maps_url: b.maps_url || '' })),
  services: f.services.filter((s) => s.trim()),
  hiring: f.hiring.filter((h) => h.role?.trim()).map((h) => ({ role: h.role, notes: h.notes || '', openings: num(h.openings) })),
  products: f.products.filter((p) => p.name?.trim()).map((p) => ({ name: p.name, description: p.description || '', url: p.url || null })),
  social_links: f.social_links.filter((s) => s.platform?.trim() && s.url?.trim()),
})

function CompanyEditor({ open, company, onClose, onSaved }) {
  const [f, setF] = useState(null)
  const [tab, setTab] = useState('edit')
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open && company) { setF(structuredClone(company)); setTab('edit'); setPreview(null) } }, [open, company])
  if (!f) return null
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const showPreview = async () => {
    setTab('preview')
    setPreview(null)
    try { setPreview(await api('/api/company/preview', { method: 'POST', body: toBody(f) })) } catch (err) { toast.error('Check the values', { description: err.message }); setTab('edit') }
  }
  const save = async (e) => {
    e?.preventDefault()
    setBusy(true)
    try {
      onSaved(await api('/api/company', { method: 'PUT', body: toBody(f) }))
      toast.success('Company profile published', { description: 'Every QR profile shows the new details now.' })
    } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }
  const listEdit = (key, blank, render) => (
    <div className="space-y-2">
      {f[key].map((item, i) => (
        <div key={i} className="flex items-start gap-2 rounded-xl border border-line p-2">
          <div className="grid min-w-0 flex-1 gap-2">{render(item, (v) => setF({ ...f, [key]: f[key].map((x, j) => (j === i ? v : x)) }))}</div>
          <Button variant="ghost" size="icon" onClick={() => setF({ ...f, [key]: f[key].filter((_, j) => j !== i) })} aria-label="Remove"><Trash2 className="size-4" /></Button>
        </div>
      ))}
      <Button variant="secondary" size="sm" icon={Plus} onClick={() => setF({ ...f, [key]: [...f[key], blank] })}>Add</Button>
    </div>
  )
  const sections = f.public_sections || {}
  return (
    <Dialog open={open} onClose={onClose} side title="Edit company profile" description="Preview the public QR profile, then publish. Every existing QR code shows the new details at once."
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button>{tab === 'edit' ? <Button variant="secondary" icon={Eye} onClick={showPreview} data-testid="editor-preview">Preview</Button> : <Button variant="secondary" icon={Pencil} onClick={() => setTab('edit')}>Back to editing</Button>}<Button loading={busy} onClick={save} data-testid="editor-publish">Publish</Button></>}>
      <Tabs value={tab} onChange={(v) => (v === 'preview' ? showPreview() : setTab('edit'))} className="mb-4" items={[{ value: 'edit', label: 'Details', icon: Pencil }, { value: 'preview', label: 'Public preview', icon: Eye }]} />
      {tab === 'preview' ? (
        <div className="rounded-2xl bg-canvas p-3" data-testid="editor-preview-body">{preview ? <CompanySections company={preview} /> : <Skeleton className="h-60" />}</div>
      ) : (
        <form id="co-form" onSubmit={save} className="space-y-6">
          <Group title="Identity" icon={Building2}>
            <Field label="Company name" required>{(id) => <Input id={id} value={f.name} onChange={set('name')} required />}</Field>
            <Field label="Legal name">{(id) => <Input id={id} value={f.legal_name || ''} onChange={set('legal_name')} />}</Field>
            <Field label="Tagline">{(id) => <Input id={id} value={f.tagline || ''} onChange={set('tagline')} />}</Field>
            <Field label="Overview">{(id) => <Textarea id={id} value={f.description || ''} onChange={set('description')} rows={4} />}</Field>
            <Field label="Mission">{(id) => <Textarea id={id} value={f.mission || ''} onChange={set('mission')} rows={2} />}</Field>
            <Field label="Vision">{(id) => <Textarea id={id} value={f.vision || ''} onChange={set('vision')} rows={2} />}</Field>
          </Group>
          <Group title="Official contact" icon={Globe}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Website">{(id) => <Input id={id} value={f.website || ''} onChange={set('website')} placeholder="https://" />}</Field>
              <Field label="Careers page">{(id) => <Input id={id} value={f.careers_url || ''} onChange={set('careers_url')} placeholder="https://" />}</Field>
              <Field label="Contact e-mail">{(id) => <Input id={id} type="email" value={f.contact_email || ''} onChange={set('contact_email')} />}</Field>
              <Field label="Contact phone">{(id) => <Input id={id} value={f.contact_phone || ''} onChange={set('contact_phone')} />}</Field>
            </div>
            <Field label="Headquarters address">{(id) => <Textarea id={id} value={f.headquarters || ''} onChange={set('headquarters')} rows={2} />}</Field>
          </Group>
          <Group title="Locations" icon={MapPin} hint="Each address gets a Google Maps directions link (a plain link: no API key, no embedded map). Paste the official directions link if you have one.">
            {listEdit('branches', { city: '', label: '', address: '', maps_url: '' }, (b, up) => <>
              <div className="grid gap-2 sm:grid-cols-2"><Input value={b.city} placeholder="City" onChange={(e) => up({ ...b, city: e.target.value })} /><Input value={b.label || ''} placeholder="Label, e.g. Head office" onChange={(e) => up({ ...b, label: e.target.value })} /></div>
              <Input value={b.address || ''} placeholder="Full address" onChange={(e) => up({ ...b, address: e.target.value })} />
              <Input value={b.maps_url || ''} placeholder="Google Maps link (optional)" onChange={(e) => up({ ...b, maps_url: e.target.value })} />
            </>)}
          </Group>
          <Group title="Services" icon={Sparkles}>{listEdit('services', '', (s, up) => <Input value={s} onChange={(e) => up(e.target.value)} />)}</Group>
          <Group title="Products" icon={Package}>
            {listEdit('products', { name: '', description: '', url: '' }, (p, up) => <>
              <div className="grid gap-2 sm:grid-cols-2"><Input value={p.name} placeholder="Product name" onChange={(e) => up({ ...p, name: e.target.value })} /><Input value={p.url || ''} placeholder="Link (optional)" onChange={(e) => up({ ...p, url: e.target.value })} /></div>
              <Textarea value={p.description || ''} placeholder="Short description" rows={2} onChange={(e) => up({ ...p, description: e.target.value })} />
            </>)}
          </Group>
          <Group title="Current openings" icon={Briefcase} hint="Leave the number empty when it is not published.">
            {listEdit('hiring', { role: '', openings: '', notes: '' }, (h, up) => <>
              <div className="flex gap-2"><Input value={h.role} placeholder="Role" onChange={(e) => up({ ...h, role: e.target.value })} /><Input type="number" min={0} className="w-24" placeholder="No." value={h.openings ?? ''} onChange={(e) => up({ ...h, openings: e.target.value })} /></div>
              <Input value={h.notes || ''} placeholder="Location · type · experience" onChange={(e) => up({ ...h, notes: e.target.value })} />
            </>)}
          </Group>
          <Group title="Social links" icon={Link2} hint="Official company accounts only.">
            {listEdit('social_links', { platform: '', url: '' }, (s, up) => <div className="grid gap-2 sm:grid-cols-[140px_1fr]"><Input value={s.platform} placeholder="LinkedIn" onChange={(e) => up({ ...s, platform: e.target.value })} /><Input value={s.url} placeholder="https://" onChange={(e) => up({ ...s, url: e.target.value })} /></div>)}
          </Group>
          <Group title="Public QR profile" icon={Eye} hint="Sections without content are always hidden.">
            <div className="space-y-3" data-testid="section-switches">
              {Object.entries(f.section_labels || {}).map(([k, label]) => (
                <Switch key={k} checked={sections[k] !== false} onChange={(v) => setF({ ...f, public_sections: { ...sections, [k]: v } })} label={label} />
              ))}
              <div className="space-y-3 border-t border-line pt-3">
                <Field label="Reported headcount" hint={`Registered: ${f.registered_headcount}. Leave blank to use the registered count.`}>{(id) => <Input id={id} type="number" min={0} value={f.reported_headcount ?? ''} onChange={set('reported_headcount')} />}</Field>
                <Switch checked={!!f.show_headcount_public} onChange={(v) => setF({ ...f, show_headcount_public: v })} label="Show employee count publicly" description="Off by default. Turn on only when the number is approved for public display." />
              </div>
            </div>
          </Group>
        </form>
      )}
    </Dialog>
  )
}

function Group({ title, icon: Icon, hint, children }) {
  return (
    <fieldset className="space-y-3">
      <legend className="mb-1 flex items-center gap-1.5 text-[12px] font-semibold uppercase tracking-wider text-muted"><Icon className="size-3.5" />{title}</legend>
      {hint && <p className="-mt-1 text-xs text-faint">{hint}</p>}
      {children}
    </fieldset>
  )
}
