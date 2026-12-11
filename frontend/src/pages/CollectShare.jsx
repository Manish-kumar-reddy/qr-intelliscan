import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle, Ban, CheckCircle2, ClipboardCopy, Copy, Download, ExternalLink, FileSpreadsheet, FileText, FileUp,
  GraduationCap, IdCard, KeyRound, Link2, Lock, Mail, MessageCircle, Pencil, Plus, Printer, QrCode, RefreshCw,
  RotateCcw, Settings2, Share2, Sheet, ShieldCheck, Trash2, Unlock, Users, XCircle, ImageIcon, MapPin, Camera,
} from 'lucide-react'
import { toast } from 'sonner'
import { api, download, saveBlob } from '../lib/api'
import { copyText } from '../lib/clipboard'
import { useConfig } from '../lib/auth'
import { useApi } from '../lib/hooks'
import { cn, fmtDMY, fmtDateTime, fromLocalInput, toLocalInput } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, Field, Input, Select, Spinner, StatCard, Switch, Tabs, Textarea, Avatar } from '../components/ui/primitives'
import { PhotoPicker, usePrivatePhoto } from '../components/PhotoPicker'
import { DataTable } from '../components/ui/table'
import { Dialog, useConfirm } from '../components/ui/dialog'
import { brandLogoAbsolute, useBrand } from '../components/Brand'
import { DateField } from '../components/DateField'
import { AccountPanel } from '../components/AccountManager'
import { ApprovedPeople, DeliveryCard } from '../components/OnboardingDelivery'

const AUD = {
  employee: { label: 'Employees', one: 'employee', Icon: Users, idLabel: 'Employee ID' },
  intern: { label: 'Interns', one: 'intern', Icon: GraduationCap, idLabel: 'Intern ID' },
}
const STATUS_TONE = { pending: 'amber', approved: 'green', rejected: 'red' }
const SOURCE = { form: 'Built-in form', file: 'Filled template', google_form: 'Google Form' }
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))

/* ------------------------------------------------------------------ sharing helpers */
export { copyText }
export const whatsappUrl = (text) => `https://wa.me/?text=${encodeURIComponent(text)}`
export const mailUrl = (subject, body) => `mailto:?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`
const canNativeShare = () => typeof navigator !== 'undefined' && !!navigator.share && window.isSecureContext

function ShareButtons({ url, subject, message, qrBlob, qrName, testid }) {
  const text = `${message}\n${url}`
  const copy = async () => (await copyText(url)) ? toast.success('Link copied') : toast.error('Copy failed - select the link and copy it manually.')
  const native = async () => {
    try {
      const files = qrBlob ? [new File([qrBlob], qrName, { type: 'image/png' })] : []
      if (files.length && navigator.canShare?.({ files })) await navigator.share({ title: subject, text, files })
      else await navigator.share({ title: subject, text: message, url })
    } catch (e) { if (e.name !== 'AbortError') toast.error('Sharing was cancelled or is not supported here.') }
  }
  return (
    <div className="flex flex-wrap gap-2" data-testid={testid}>
      <a href={whatsappUrl(text)} target="_blank" rel="noreferrer" data-share="whatsapp"><Button variant="secondary" size="sm" icon={MessageCircle} tabIndex={-1}>WhatsApp</Button></a>
      <a href={mailUrl(subject, `${message}\n\n${url}`)} data-share="email"><Button variant="secondary" size="sm" icon={Mail} tabIndex={-1}>Email</Button></a>
      <Button variant="secondary" size="sm" icon={Copy} onClick={copy} data-share="copy">Copy link</Button>
      {qrBlob && <Button variant="secondary" size="sm" icon={Download} onClick={() => saveBlob(qrBlob, qrName)} data-share="qr">Download QR</Button>}
      {canNativeShare() && <Button variant="secondary" size="sm" icon={Share2} onClick={native} data-share="native">Share…</Button>}
    </div>
  )
}

/* ================================================================== page */
export default function CollectShare() {
  // A value saved before the Student -> Intern rename ('student') or any unknown value must not break the page.
  const [audience, setAudience] = useState(() => {
    const saved = localStorage.getItem('qris-collect-audience')
    const v = saved === 'student' ? 'intern' : saved
    return v && AUD[v] ? v : 'employee'
  })
  useEffect(() => { localStorage.setItem('qris-collect-audience', audience) }, [audience])
  const meta = useApi('/api/collect/fields')
  const forms = useApi('/api/collect/forms', { params: { audience } })
  const [selected, setSelected] = useState(null)
  const [editing, setEditing] = useState(null)       // null | 'new' | form
  const config = useConfig()

  useEffect(() => {
    if (!forms.data) return
    if (!forms.data.some((f) => f.id === selected)) setSelected(forms.data[0]?.id ?? null)
  }, [forms.data, selected])
  const form = forms.data?.find((f) => f.id === selected)
  const replace = useCallback((f) => forms.setData((list) => (list || []).map((x) => (x.id === f.id ? f : x))), [forms])

  return (
    <div className="space-y-4" data-testid="collect-share">
      <Card>
        <CardBody className="flex flex-col gap-3 md:flex-row md:items-center">
          <div className="flex-1">
            <p className="font-semibold">Collect &amp; share details</p>
            <p className="text-[13px] text-muted">Share a template, a Google Form or the built-in form. Everything you receive waits here for your approval - accounts, IDs (AISEMP1001, …) and QR identities are created only when you approve, then each person is e-mailed their ID card and a secure activation link.</p>
          </div>
          <Tabs className="self-start" value={audience} onChange={(a) => { setAudience(a); setSelected(null) }} items={Object.entries(AUD).map(([value, a]) => ({ value, label: a.label, icon: a.Icon }))} />
        </CardBody>
      </Card>

      {config.public_url_is_local && (
        <Callout tone="amber" icon={AlertTriangle} title="Shared links point to this computer">Links use {config.public_app_url}, which other devices cannot open. Set the public address under Settings (or PUBLIC_APP_URL) before sharing outside this machine.</Callout>
      )}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="min-w-0 space-y-4">
          <Card>
            <CardHeader title={`${AUD[audience].label} details forms`} icon={Link2} description="Each form has its own link and QR code. You can close it, or revoke the link at any time."
              action={<Button size="sm" icon={Plus} onClick={() => setEditing('new')} data-testid="new-form">New form</Button>} />
            {forms.loading && !forms.data ? <div className="grid place-items-center py-10"><Spinner /></div> : !forms.data?.length ? (
              <EmptyState icon={Link2} title={`No ${AUD[audience].one} forms yet`} description="Create a form to get a shareable link and QR code." action={<Button icon={Plus} onClick={() => setEditing('new')}>New form</Button>} />
            ) : (
              <div className="flex gap-2 overflow-x-auto border-t border-line p-3 scrollbar-thin">
                {forms.data.map((f) => (
                  <button key={f.id} type="button" onClick={() => setSelected(f.id)} data-testid={`form-chip-${f.id}`}
                    className={cn('min-w-[200px] shrink-0 rounded-xl border px-3 py-2 text-left transition', f.id === selected ? 'border-brand-500 bg-brand-50/60 ring-2 ring-brand-500/20 dark:bg-brand-500/10' : 'border-line hover:bg-subtle')}>
                    <p className="truncate text-[13px] font-medium">{f.title}</p>
                    <p className="mt-0.5 flex items-center gap-1.5 text-[11.5px] text-muted">
                      <span className={cn('size-1.5 rounded-full', f.accepting ? 'bg-emerald-500' : 'bg-rose-500')} />{f.accepting ? 'Accepting' : 'Closed'} · {f.counts.received} received · {f.counts.pending} pending
                    </p>
                  </button>
                ))}
              </div>
            )}
          </Card>
          {form && <Submissions key={form.id} form={form} onForm={replace} />}
        </div>
        <div className="space-y-4">
          {form && <SharePanel form={form} onForm={replace} onEdit={() => setEditing(form)} onDeleted={() => { setSelected(null); forms.reload() }} />}
          <DeliveryCard />
          <Templates audience={audience} />
          {audience === 'employee' && <PhotoRequests />}
        </div>
      </div>

      <FormDialog open={!!editing} form={editing === 'new' ? null : editing} audience={audience} fields={meta.data?.audiences?.[audience] || []} branches={meta.data?.branches || []}
        onClose={() => setEditing(null)}
        onSaved={(f, isNew) => { setEditing(null); if (isNew) { forms.reload(); setSelected(f.id) } else replace(f) }} />
    </div>
  )
}

/* ------------------------------------------------------------------ templates */
function Templates({ audience }) {
  const config = useConfig()
  const a = AUD[audience]
  const base = (config.public_app_url || window.location.origin).replace(/\/$/, '')
  const link = `${base}/api/public/templates/${audience}.xlsx`
  const shareFile = async (fmt) => {
    try {
      const res = await api(`/api/collect/templates/${audience}.${fmt}`)
      const blob = await res.blob()
      const file = new File([blob], `${audience}-details-template.${fmt}`, { type: blob.type })
      if (navigator.canShare?.({ files: [file] })) await navigator.share({ files: [file], title: `${a.label} details template` })
      else toast.info('This browser cannot share files directly. Use WhatsApp, Email or Copy link below, or download the file.')
    } catch (e) { if (e.name !== 'AbortError') toast.error(e.message || 'Sharing failed') }
  }
  return (
    <Card data-testid="templates">
      <CardHeader title="Blank templates" icon={FileSpreadsheet} description={`Columns for ${a.label.toLowerCase()}, with an Instructions sheet. No passwords are collected.`} />
      <CardBody className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" size="sm" icon={FileSpreadsheet} onClick={() => download(`/api/collect/templates/${audience}.xlsx`, `${audience}-details-template.xlsx`)}>Excel</Button>
          <Button variant="secondary" size="sm" icon={FileText} onClick={() => download(`/api/collect/templates/${audience}.csv`, `${audience}-details-template.csv`)}>CSV</Button>
          {canNativeShare() && <Button variant="secondary" size="sm" icon={Share2} onClick={() => shareFile('xlsx')} data-testid="share-template-file">Share file…</Button>}
        </div>
        <p className="text-xs text-muted">Or send a download link (the blank template contains no data):</p>
        <ShareButtons url={link} subject={`${a.label} details template`} message={`Please fill in this ${a.one} details template and send it back:`} testid="template-share" />
        <p className="text-[11.5px] text-faint">Received filled templates? Open a form and use <em>Add filled templates</em> to queue them for approval.</p>
      </CardBody>
    </Card>
  )
}

/* ------------------------------------------------------------------ share panel */
function useQr(form, target) {
  const [blob, setBlob] = useState(null)
  const url = useMemo(() => (blob ? URL.createObjectURL(blob) : null), [blob])
  useEffect(() => () => url && URL.revokeObjectURL(url), [url])
  useEffect(() => {
    let alive = true
    setBlob(null)
    if (target === 'google' && !form.google_form_url) return undefined
    api(`/api/collect/forms/${form.id}/qr.png`, { params: { target, size: 12 } }).then((r) => r.blob()).then((b) => alive && setBlob(b)).catch(() => {})
    return () => { alive = false }
  }, [form.id, form.link, form.google_form_url, target])
  return { blob, url }
}

function SharePanel({ form, onForm, onEdit, onDeleted }) {
  const [target, setTarget] = useState('builtin')
  const confirm = useConfirm()
  const t = target === 'google' && form.google_form_url ? 'google' : 'builtin'
  const { blob, url } = useQr(form, t)
  const link = t === 'google' ? form.google_form_url : form.link
  const who = AUD[form.audience].one
  const act = async (action, opts) => {
    if (opts && !(await confirm(opts))) return
    try { onForm(await api(`/api/collect/forms/${form.id}/${action}`, { method: 'POST' })); toast.success({ close: 'Form closed', reopen: 'Form reopened', revoke: 'Old link revoked - share the new one' }[action]) } catch (e) { toast.error(e.message) }
  }
  const remove = async () => {
    if (!(await confirm({ title: 'Delete this form and all its submissions?', description: 'Accounts that were already approved stay. Submitted details of this form are permanently deleted.', confirmLabel: 'Delete', danger: true }))) return
    try { await api(`/api/collect/forms/${form.id}`, { method: 'DELETE' }); toast.success('Form deleted'); onDeleted() } catch (e) { toast.error(e.message) }
  }
  return (
    <Card data-testid="share-panel">
      <CardHeader title="Share" icon={Share2} description={form.title}
        action={<Badge tone={form.accepting ? 'green' : 'red'} dot>{form.accepting ? 'Accepting' : 'Not accepting'}</Badge>} />
      <CardBody className="space-y-4">
        {!form.accepting && <Callout tone="amber" icon={Lock}>{form.closed_reason}</Callout>}
        {form.google_form_url && <Tabs value={t} onChange={setTarget} items={[{ value: 'builtin', label: 'Built-in form' }, { value: 'google', label: 'Google Form' }]} />}
        <div className="flex flex-col items-center gap-3 sm:flex-row xl:flex-col">
          <div className="grid size-48 shrink-0 place-items-center rounded-xl bg-white p-2 ring-1 ring-line" data-testid="form-qr">
            {url ? <img src={url} alt={`QR code for the ${t === 'google' ? 'Google Form' : 'details form'}`} className="size-full" /> : <Spinner />}
          </div>
          <div className="w-full min-w-0 space-y-2">
            <div className="flex items-center gap-2 rounded-lg border border-line bg-subtle px-3 py-2">
              <Link2 className="size-3.5 shrink-0 text-muted" />
              <a href={link} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate font-mono text-[12px] text-fg hover:underline" data-testid="form-link">{link}</a>
              <ExternalLink className="size-3.5 shrink-0 text-muted" />
            </div>
            <ShareButtons url={link} subject={form.title} message={`Please share your ${who} details for onboarding:`} qrBlob={blob} qrName={`${who}-details-form-${form.id}-qr.png`} testid="form-share" />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2 text-[12px] text-muted">
          <p>Deadline<br /><span className="text-fg">{form.deadline ? fmtDateTime(form.deadline) : 'None'}</span></p>
          <p>Response limit<br /><span className="text-fg">{form.max_responses ? `${form.counts.received} / ${form.max_responses}` : 'None'}</span></p>
        </div>
        <div className="flex flex-wrap gap-2 border-t border-line pt-3">
          <Button variant="secondary" size="sm" icon={Settings2} onClick={onEdit}>Settings</Button>
          {form.status === 'open'
            ? <Button variant="secondary" size="sm" icon={Ban} onClick={() => act('close')} data-testid="close-form">Close</Button>
            : <Button variant="secondary" size="sm" icon={Unlock} onClick={() => act('reopen')} data-testid="reopen-form">Reopen</Button>}
          <Button variant="secondary" size="sm" icon={RotateCcw} data-testid="revoke-form" onClick={() => act('revoke', { title: 'Revoke this link?', description: 'The current link and QR code stop working immediately (also any printed copies). A new link is issued for you to share. Received submissions are kept.', confirmLabel: 'Revoke link', danger: true })}>Revoke link</Button>
          <Button variant="ghost" size="sm" icon={Trash2} onClick={remove} className="text-rose-600">Delete</Button>
        </div>
        {form.google_form_url && <p className="text-[11.5px] text-faint">Google Form answers arrive in Google, not here. Use <em>Read Google responses</em> below to queue them for approval (needs the Google connection).</p>}
      </CardBody>
    </Card>
  )
}

/* ------------------------------------------------------------------ form settings */
function FormDialog({ open, form, audience, fields, branches = [], onClose, onSaved }) {
  const aud = form?.audience || audience
  const [v, setV] = useState({})
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!open) return
    setV(form ? { title: form.title, description: form.description || '', field_config: form.field_config, deadline: form.deadline ? toLocalInput(form.deadline) : '', max_responses: form.max_responses || '', google_form_url: form.google_form_url || '', google_sheet_url: form.google_sheet_url || '' }
      : { title: `${AUD[aud].label} onboarding details`, description: '', field_config: Object.fromEntries(fields.map((f) => [f.key, f.default])), deadline: '', max_responses: '', google_form_url: '', google_sheet_url: '' })
  }, [open, form, aud, fields])
  const set = (k) => (e) => setV((x) => ({ ...x, [k]: e.target.value }))
  const save = async () => {
    setBusy(true)
    try {
      const body = { title: v.title, description: v.description || null, field_config: v.field_config, deadline: v.deadline ? fromLocalInput(v.deadline).toISOString() : null, max_responses: v.max_responses ? Number(v.max_responses) : null, google_form_url: v.google_form_url || null, google_sheet_url: v.google_sheet_url || null }
      const f = form ? await api(`/api/collect/forms/${form.id}`, { method: 'PUT', body }) : await api('/api/collect/forms', { method: 'POST', body: { ...body, audience: aud } })
      toast.success(form ? 'Form updated' : 'Form created - share its link or QR code')
      onSaved(f, !form)
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={onClose} size="lg" icon={Settings2} title={form ? 'Form settings' : `New ${AUD[aud].one} details form`}
      description={`Accounts created from this form are always ${AUD[aud].label.toLowerCase()} - respondents cannot choose a role.`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button onClick={save} loading={busy} disabled={!v.title?.trim()} data-testid="save-form">{form ? 'Save' : 'Create form'}</Button></>}>
      <div className="space-y-4">
        <Field label="Title" required><Input value={v.title || ''} onChange={set('title')} maxLength={160} name="title" /></Field>
        <Field label="Message for respondents" hint="Shown at the top of the form."><Textarea rows={2} value={v.description || ''} onChange={set('description')} maxLength={2000} /></Field>
        <div>
          <p className="mb-2 text-[13px] font-medium">Fields</p>
          <div className="divide-y divide-line rounded-xl border border-line">
            {fields.map((f) => (
              <div key={f.key} className="flex items-center justify-between gap-3 px-3 py-2">
                <div className="min-w-0"><p className="text-[13px] font-medium">{f.label}</p><p className="truncate text-[11.5px] text-muted">{f.help}</p>
                  {f.key === 'branch' && (v.field_config?.branch || f.default) !== 'hidden' && (
                    <p className="mt-0.5 flex items-start gap-1 text-[11.5px] text-muted" data-testid="branch-hint"><MapPin className="mt-px size-3 shrink-0" />
                      {branches.length ? `Respondents choose from: ${branches.join(', ')}.` : 'No office locations yet - add branches on the Company page or offices under Attendance.'}
                      {branches.length === 1 && ' Add more on the Company page or under Attendance.'}</p>)}
                </div>
                {f.locked ? <Badge tone="brand"><Lock className="size-3" />Required</Badge> : (
                  <Select className="w-32" value={v.field_config?.[f.key] || f.default} data-field={f.key}
                    onChange={(e) => setV((x) => ({ ...x, field_config: { ...x.field_config, [f.key]: e.target.value } }))}>
                    <option value="required">Required</option><option value="optional">Optional</option><option value="hidden">Hidden</option>
                  </Select>)}
              </div>
            ))}
          </div>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Submission deadline" hint="Office time. Leave empty for none."><Input type="datetime-local" value={v.deadline || ''} onChange={set('deadline')} name="deadline" /></Field>
          <Field label="Maximum responses" hint="Leave empty for no limit."><Input type="number" min={1} max={5000} value={v.max_responses} onChange={set('max_responses')} name="max_responses" /></Field>
        </div>
        <Field label="Google Form responder link (optional)" hint="In Google Forms: Send → link icon. Never paste the /edit link - it would expose every response.">
          <Input value={v.google_form_url || ''} onChange={set('google_form_url')} placeholder="https://forms.gle/…" name="google_form_url" />
        </Field>
        <Field label="Google Sheet with the form's responses (optional)" hint="Share the sheet with the service account (Viewer) to read responses here. See docs/GOOGLE_SETUP.md.">
          <Input value={v.google_sheet_url || ''} onChange={set('google_sheet_url')} placeholder="https://docs.google.com/spreadsheets/d/…" name="google_sheet_url" />
        </Field>
      </div>
    </Dialog>
  )
}

/* ------------------------------------------------------------------ submissions */
function Submissions({ form, onForm }) {
  const [status, setStatus] = useState('pending')
  const list = useApi(`/api/collect/forms/${form.id}/submissions`, { params: { status: status === 'all' ? undefined : status }, interval: 15000 })
  const refreshForm = useCallback(async () => { try { onForm(await api(`/api/collect/forms/${form.id}`)) } catch { /* ignore */ } }, [form.id, onForm])
  const [picked, setPicked] = useState(() => new Set())
  const [open, setOpen] = useState(null)
  const [creds, setCreds] = useState(null)
  const [busy, setBusy] = useState(false)
  const fileRef = useRef(null)
  const a = AUD[form.audience]
  const c = form.counts
  const rows = list.data || []
  const clean = rows.filter((s) => s.status === 'pending' && !s.errors.length && !s.duplicates.length)

  const reload = () => { list.reload(true); refreshForm() }
  const approve = async (ids) => {
    setBusy(true)
    try {
      const r = await api(`/api/collect/forms/${form.id}/approve`, { method: 'POST', body: { ids } })
      onForm(r.form)
      const ok = r.results.filter((x) => x.status === 'approved')
      const blocked = r.results.filter((x) => x.status === 'blocked')
      const withPw = ok.filter((x) => x.temp_password)
      if (withPw.length) setCreds((prev) => [...(prev || []), ...withPw])
      if (ok.length) {
        const dv = r.delivery || {}
        const desc = !dv.auto ? 'Automatic e-mail is off - use Send on the Approved tab.'
          : dv.mail?.auth_error ? `E-mail is failing: ${dv.mail.auth_error} The accounts are created; use Retry after fixing it.`
          : !dv.mail?.configured ? `E-mail is not set up (${dv.mail?.problem || 'see docs/EMAIL_SETUP.md'}). The accounts are created; send the e-mails later from the Approved tab.`
            : `${dv.queued} welcome e-mail${dv.queued === 1 ? '' : 's'} with ID card and activation link queued${dv.skipped?.length ? ` · ${dv.skipped.length} skipped (${dv.skipped[0].message})` : ''}.`
        toast.success(`${ok.length} ${ok.length === 1 ? 'account' : 'accounts'} created · ${ok.map((x) => x.code).slice(0, 3).join(', ')}${ok.length > 3 ? '…' : ''}`, { description: desc, duration: 8000 })
      }
      if (blocked.length) toast.error(`${blocked.length} not approved: ${blocked[0].message}`)
      setPicked(new Set()); setOpen(null); list.reload(true)
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  const upload = async (file) => {
    if (!file) return
    const fd = new FormData(); fd.append('file', file)
    try { const r = await api(`/api/collect/forms/${form.id}/upload`, { method: 'POST', form: fd }); onForm(r.form); setStatus('pending'); list.reload(true); toast.success(`${r.added} added for review${r.already_imported ? ` · ${r.already_imported} already added before` : ''}`) } catch (e) { toast.error(e.message) }
    fileRef.current.value = ''
  }
  const sync = async () => {
    setBusy(true)
    try { const r = await api(`/api/collect/forms/${form.id}/google-sync`, { method: 'POST', body: {} }); onForm(r.form); setStatus('pending'); list.reload(true); toast.success(`${r.added} new Google Form responses added from ${r.sheet}`) } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  const toggle = (id) => setPicked((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n })
  const keyField = form.audience === 'intern' ? 'program' : 'department'

  return (
    <>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5" data-testid="submission-counts">
        <StatCard label="Received" value={c.received} icon={FileUp} />
        <StatCard label="Pending" value={c.pending} icon={RefreshCw} tone="amber" />
        <StatCard label="Approved" value={c.approved} icon={CheckCircle2} tone="green" />
        <StatCard label="Rejected" value={c.rejected} icon={XCircle} tone="red" />
        <StatCard label="Possible duplicates" value={c.flagged} icon={AlertTriangle} tone="violet" hint="pending" />
      </div>
      {creds?.length > 0 && <Credentials creds={creds} audience={form.audience} onDone={() => setCreds(null)} />}
      <Card>
        <div className="flex flex-col gap-2 border-b border-line p-3 lg:flex-row lg:items-center">
          <Tabs className="scrollbar-thin max-w-full self-start overflow-x-auto" value={status} onChange={(s) => { setStatus(s); setPicked(new Set()) }} items={[{ value: 'pending', label: 'Pending', count: c.pending }, { value: 'approved', label: 'Approved', count: c.approved }, { value: 'rejected', label: 'Rejected', count: c.rejected }, { value: 'all', label: 'All', count: c.received }]} />
          <div className="flex flex-wrap gap-2 lg:ml-auto">
            <input ref={fileRef} type="file" accept=".csv,.xlsx" className="hidden" onChange={(e) => upload(e.target.files?.[0])} data-testid="upload-input" />
            <Button variant="secondary" size="sm" icon={FileUp} onClick={() => fileRef.current?.click()}>Add filled templates</Button>
            {form.google_sheet_url && <Button variant="secondary" size="sm" icon={Sheet} onClick={sync} loading={busy}>Read Google responses</Button>}
            <Button variant="secondary" size="sm" icon={FileSpreadsheet} onClick={() => download(`/api/collect/forms/${form.id}/submissions.xlsx${status === 'all' ? '' : `?status=${status}`}`, `details-form-${form.id}-${status}.xlsx`)}>Excel</Button>
            <Button variant="secondary" size="sm" icon={FileText} onClick={() => download(`/api/collect/forms/${form.id}/submissions.csv${status === 'all' ? '' : `?status=${status}`}`, `details-form-${form.id}-${status}.csv`)}>CSV</Button>
          </div>
        </div>
        {status === 'pending' && rows.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 border-b border-line bg-subtle/50 px-3 py-2 text-[12.5px]">
            <span className="text-muted">{picked.size} selected</span>
            <Button size="sm" variant="ghost" onClick={() => setPicked(new Set(clean.map((s) => s.id)))}>Select all without issues ({clean.length})</Button>
            <Button size="sm" icon={ShieldCheck} disabled={!picked.size} loading={busy} onClick={() => approve([...picked])} data-testid="approve-selected">Approve selected</Button>
          </div>
        )}
        {status === 'approved' && c.approved > 0 && (
          <div className="flex flex-wrap items-center gap-2 border-b border-line bg-subtle/50 px-3 py-2">
            <Button size="sm" variant="secondary" icon={QrCode} onClick={() => download(`/api/collect/forms/${form.id}/exports/qr.zip`, `${form.audience}-qr-codes-form-${form.id}.zip`)}>QR codes (ZIP)</Button>
            <Button size="sm" variant="secondary" icon={IdCard} onClick={() => download(`/api/collect/forms/${form.id}/exports/id-cards.zip`, `${form.audience}-id-cards-form-${form.id}.zip`)} data-testid="download-id-cards">ID cards (PNG + print PDF)</Button>
          </div>
        )}
        {status === 'approved' ? <ApprovedPeople form={form} onOpen={(sid) => { const s = rows.find((x) => x.id === sid); if (s) setOpen(s) }} /> : <DataTable rows={rows} loading={list.loading} pageSize={10} onRowClick={setOpen} searchKeys={[(s) => s.values.full_name, (s) => s.values.email, 'reference']} searchPlaceholder="Search name, e-mail or reference…"
          empty={<div className="py-10 text-center text-sm text-muted">No {status === 'all' ? '' : status} submissions yet.</div>}
          columns={[
            ...(status === 'pending' ? [{ key: 'pick', header: '', sortable: false, className: 'w-8', cell: (s) => <input type="checkbox" aria-label={`Select ${s.reference}`} className="size-4 accent-brand-600" checked={picked.has(s.id)} onClick={(e) => e.stopPropagation()} onChange={() => toggle(s.id)} /> }] : []),
            { key: 'name', header: 'Name', sortValue: (s) => s.values.full_name, cell: (s) => <span><span className="font-medium">{s.values.full_name || '—'}</span><span className="block text-[12px] text-muted">{s.values.email}</span></span> },
            { key: 'photo', header: 'Photo', sortable: false, className: 'w-14', cell: (s) => s.has_photo ? <Badge tone="brand"><ImageIcon className="size-3" />Yes</Badge> : <span className="text-[12px] text-faint">{s.status === 'approved' ? '' : '—'}</span> },
            { key: keyField, header: form.audience === 'intern' ? 'Program' : 'Department', sortValue: (s) => s.values[keyField], cell: (s) => <span className="text-[12.5px]">{s.values[keyField] || '—'}</span> },
            { key: 'submitted_at', header: 'Received', cell: (s) => <span className="text-[12.5px]">{fmtDateTime(s.submitted_at)}<span className="block text-[11px] text-muted">{SOURCE[s.source]}</span></span> },
            { key: 'status', header: 'Status', cell: (s) => (
              <span className="flex flex-wrap gap-1">
                <Badge tone={STATUS_TONE[s.status]} dot>{s.status}</Badge>
                {s.status === 'pending' && s.duplicates.length > 0 && <Badge tone="violet">Possible duplicate</Badge>}
                {s.status === 'pending' && s.errors.length > 0 && <Badge tone="red">Needs fixing</Badge>}
              </span>) },
            { key: 'ref', header: 'Reference', cell: (s) => <span className="font-mono text-[12px]">{s.reference}</span> },
          ]} />}
      </Card>
      <SubmissionDialog sub={open} form={form} busy={busy} onClose={() => setOpen(null)} onApprove={(s) => approve([s.id])}
        onChanged={(s) => { setOpen(s); reload() }} label={a} />
    </>
  )
}

function SubmissionDialog({ sub, form, busy, onClose, onApprove, onChanged, label }) {
  const [edit, setEdit] = useState(null)
  const [note, setNote] = useState('')
  const [working, setWorking] = useState(false)
  const confirm = useConfirm()
  const { data: meta } = useApi('/api/collect/fields')
  useEffect(() => { setEdit(null); setNote('') }, [sub?.id])
  if (!sub) return <Dialog open={false} onClose={onClose} />
  const specs = (meta?.audiences?.[form.audience] || []).filter((f) => f.type !== 'photo')   // the photo has its own section
  const call = async (fn, msg) => { setWorking(true); try { const r = await fn(); if (msg) toast.success(msg); return r } catch (e) { toast.error(e.message) } finally { setWorking(false) } }
  const save = async () => { const s = await call(() => api(`/api/collect/submissions/${sub.id}`, { method: 'PATCH', body: { values: edit } }), 'Saved'); if (s) { setEdit(null); onChanged(s) } }
  const reject = async () => { const s = await call(() => api(`/api/collect/submissions/${sub.id}/reject`, { method: 'POST', body: { note: note || null } }), 'Rejected - nothing was created'); if (s) onChanged(s) }
  const restore = async () => { const s = await call(() => api(`/api/collect/submissions/${sub.id}/restore`, { method: 'POST' }), 'Moved back to pending'); if (s) onChanged(s) }
  const pending = sub.status === 'pending'
  return (
    <Dialog open onClose={onClose} size="lg" title={sub.values.full_name || sub.reference} description={`${sub.reference} · ${SOURCE[sub.source]} · received ${fmtDateTime(sub.submitted_at)}`}
      footer={pending ? (
        <>
          {edit ? <><Button variant="ghost" onClick={() => setEdit(null)}>Cancel</Button><Button onClick={save} loading={working}>Save changes</Button></> : <>
            <Button variant="ghost" icon={Pencil} onClick={() => setEdit({ ...Object.fromEntries(specs.map((f) => [f.key, sub.values[f.key] || ''])) })}>Edit</Button>
            <Button variant="secondary" icon={XCircle} onClick={reject} loading={working} data-testid="reject">Reject</Button>
            <Button icon={ShieldCheck} onClick={() => onApprove(sub)} loading={busy} data-testid="approve-one">Approve &amp; create {label.one} account</Button>
          </>}
        </>
      ) : sub.status === 'rejected' ? <Button variant="secondary" icon={RotateCcw} onClick={restore} loading={working}>Move back to pending</Button>
        : null}>
      <div className="space-y-3">
        <div className="flex flex-wrap gap-1.5"><Badge tone={STATUS_TONE[sub.status]} dot>{sub.status}</Badge>{sub.reviewed_by && <Badge>{sub.status} by {sub.reviewed_by} · {fmtDateTime(sub.reviewed_at)}</Badge>}</div>
        {sub.errors.length > 0 && <Callout tone="red" icon={AlertTriangle} title="Must be fixed before approval"><ul className="list-disc pl-4">{sub.errors.map((e, i) => <li key={i}>{e.message}</li>)}</ul></Callout>}
        {sub.duplicates.length > 0 && <Callout tone="amber" icon={AlertTriangle} title="Possible duplicate"><ul className="list-disc pl-4">{sub.duplicates.map((d, i) => <li key={i}>{d.message}</li>)}</ul><p className="mt-1 text-[12px]">Existing records are never overwritten. Reject the extra copy, or approve this one if it is a different person.</p></Callout>}
        {sub.review_note && <Callout tone="gray">Note: {sub.review_note}</Callout>}
        <dl className="divide-y divide-line rounded-xl border border-line">
          {specs.map((f) => (
            <div key={f.key} className="grid grid-cols-[150px_1fr] items-center gap-3 px-3 py-2 text-[13px]">
              <dt className="text-muted">{f.label}</dt>
              <dd className="min-w-0 break-words">{edit ? <EditValue f={f} value={edit[f.key] || ''} onChange={(v) => setEdit((x) => ({ ...x, [f.key]: v }))} />
                : f.type === 'date' && sub.values[f.key] ? fmtDMY(sub.values[f.key]) : (sub.values[f.key] || <span className="text-faint">{f.key === 'joining_date' && pending ? 'Missing - required before approval' : '—'}</span>)}</dd>
            </div>
          ))}
        </dl>
        {sub.status === 'approved' && sub.user_id && <AccountPanel userId={sub.user_id} />}
        {form.field_config?.photo !== 'hidden' || sub.has_photo ? <SubmissionPhoto sub={sub} pending={pending} onChanged={onChanged} /> : null}
        {pending && !edit && <Field label="Rejection note (optional, internal)"><Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} /></Field>}
      </div>
    </Dialog>
  )
}

/** One editable value in the review dialog: calendar for dates, a list for Blood Group, text otherwise. */
function EditValue({ f, value, onChange }) {
  if (f.type === 'date') return <DateField value={value} onChange={onChange} name={`edit-${f.key}`} />
  if (f.options?.length) return <Select value={value} onChange={(e) => onChange(e.target.value)} name={`edit-${f.key}`}><option value="">Not given</option>{f.options.map((o) => <option key={o}>{o}</option>)}</Select>
  return <Input value={value} onChange={(e) => onChange(e.target.value)} name={`edit-${f.key}`} />
}

function SubmissionPhoto({ sub, pending, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [version, setVersion] = useState(0)
  const url = usePrivatePhoto(sub.has_photo ? `/api/collect/submissions/${sub.id}/photo` : null, `${sub.id}-${version}`)
  const run = async (fn, msg) => {
    setBusy(true)
    try { const s = await fn(); toast.success(msg); setVersion((x) => x + 1); onChanged(s) } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  const replace = (blob) => {
    if (!blob) return run(() => api(`/api/collect/submissions/${sub.id}/photo`, { method: 'DELETE' }), 'Photo removed')
    const fd = new FormData(); fd.append('file', blob, 'photo.jpg')
    return run(() => api(`/api/collect/submissions/${sub.id}/photo`, { method: 'POST', form: fd }), 'Photo replaced')
  }
  const replaceProfile = (blob) => {
    if (!blob) return run(() => api(`/api/collect/submissions/${sub.id}/profile-photo`, { method: 'DELETE' }), 'Photo removed from the profile')
    const fd = new FormData(); fd.append('file', blob, 'photo.jpg')
    return run(() => api(`/api/collect/submissions/${sub.id}/profile-photo`, { method: 'POST', form: fd }), 'Profile photo replaced')
  }
  const visibility = (on) => run(() => api(`/api/collect/submissions/${sub.id}/photo-visibility`, { method: 'POST', body: { public: on } }),
    on ? 'Photo will show when the ID QR is scanned' : 'Photo hidden from the public QR page')
  return (
    <div className="space-y-3 rounded-xl border border-line p-3" data-testid="submission-photo">
      <p className="text-[13px] font-medium">Profile photo</p>
      {pending ? (
        <>
          <p className="text-[12.5px] text-muted">{sub.has_photo ? 'Private until you approve. Replace it if it is not a clear, recent photo of the person.' : 'No photo was sent. You can add one before approving.'}</p>
          <PhotoPicker value={null} onChange={replace} name={sub.values.full_name} disabled={busy} testid="admin-photo" previewUrl={url} />
          {sub.has_photo && <Button type="button" variant="ghost" size="sm" icon={Trash2} className="text-rose-600" disabled={busy} onClick={() => replace(null)} data-testid="remove-submission-photo">Remove photo</Button>}
        </>
      ) : sub.status === 'approved' ? (
        <>
          <p className="text-[12.5px] text-muted">This photo is on the {sub.intern_id ? 'intern' : 'employee'} profile and ID card. Replacing or removing it keeps the QR code and ID unchanged.</p>
          <PhotoPicker value={null} onChange={replaceProfile} name={sub.values.full_name} disabled={busy} testid="profile-photo" previewUrl={sub.profile_photo_url ? `${sub.profile_photo_url}?v=${version}` : null} />
          {sub.profile_photo_url && <Button type="button" variant="ghost" size="sm" icon={Trash2} className="text-rose-600" disabled={busy} onClick={() => replaceProfile(null)} data-testid="remove-profile-photo">Remove photo</Button>}
        </>
      ) : <p className="text-[12.5px] text-muted">Photos of rejected submissions are deleted when the form is deleted.</p>}
      <Switch checked={sub.photo_public} disabled={busy || sub.status === 'rejected'} onChange={visibility}
        label="Show photo on the public QR page" description="Anyone who scans the ID QR code sees the photo. The respondent chose this on the form; you can change it." />
    </div>
  )
}

/* ------------------------------------------------------------------ employee photo update requests */
function PhotoRequests() {
  const list = useApi('/api/collect/photo-requests', { interval: 30000 })
  const [busy, setBusy] = useState(null)
  const rows = list.data || []
  const decide = async (r, action) => {
    setBusy(r.id)
    try {
      await api(`/api/collect/photo-requests/${r.id}/${action}`, { method: 'POST', body: action === 'reject' ? { note: null } : undefined })
      toast.success(action === 'approve' ? `New photo in use for ${r.full_name} - QR code and ID unchanged` : 'Request rejected - the current photo stays')
      list.reload(true)
    } catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }
  return (
    <Card data-testid="photo-requests">
      <CardHeader title="Photo update requests" icon={Camera} description="Employees ask for a new profile photo from their profile. Approving keeps their QR code and employee ID." />
      {!rows.length ? <p className="border-t border-line px-5 py-4 text-[13px] text-muted">{list.loading ? 'Loading…' : 'No pending requests.'}</p> : (
        <ul className="divide-y divide-line border-t border-line">
          {rows.map((r) => <PhotoRequestRow key={r.id} r={r} busy={busy === r.id} onDecide={decide} />)}
        </ul>
      )}
    </Card>
  )
}

function PhotoRequestRow({ r, busy, onDecide }) {
  const url = usePrivatePhoto(r.has_photo ? `/api/collect/photo-requests/${r.id}/photo` : null)
  return (
    <li className="space-y-2 px-4 py-3" data-testid={`photo-request-${r.id}`}>
      <div className="flex items-center gap-3">
        <Avatar name={r.full_name} src={r.current_photo_url || undefined} size={44} />
        <span className="text-faint">→</span>
        {url ? <img src={url} alt="Requested photo" className="size-11 rounded-full object-cover ring-2 ring-brand-500/40" /> : <Avatar name={r.full_name} size={44} />}
        <div className="min-w-0"><p className="truncate text-[13px] font-medium">{r.full_name}</p><p className="text-[11.5px] text-muted">{r.employee_code} · {fmtDateTime(r.created_at)}</p></div>
      </div>
      <div className="flex gap-2">
        <Button size="sm" icon={CheckCircle2} loading={busy} onClick={() => onDecide(r, 'approve')} data-testid="approve-photo-request">Use new photo</Button>
        <Button size="sm" variant="secondary" icon={XCircle} disabled={busy} onClick={() => onDecide(r, 'reject')}>Reject</Button>
      </div>
    </li>
  )
}

/* ------------------------------------------------------------------ credentials (shown once) */
function Credentials({ creds, audience, onDone }) {
  const confirm = useConfirm()
  const a = AUD[audience]
  useEffect(() => {
    const warn = (e) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [])
  const brand = useBrand()
  const printSlips = () => {
    const logo = brandLogoAbsolute(brand)
    const w = window.open('', '_blank')
    if (!w) { toast.error('Allow pop-ups to print credential slips.'); return }
    const origin = window.location.origin
    w.document.write(`<!doctype html><title>Credential slips</title><style>body{font:14px system-ui,sans-serif;margin:0}
      .slip{page-break-after:always;padding:48px;max-width:520px}.box{border:1px solid #ccd;border-radius:12px;padding:20px;margin-top:16px}
      .k{color:#667;font-size:12px}.v{font:600 16px ui-monospace,monospace;margin:2px 0 12px}h1{font-size:20px;margin:0}</style>
      ${creds.map((c) => `<div class="slip">${logo ? `<img src="${esc(logo)}" alt="" style="height:40px;margin-bottom:18px">` : ''}<h1>QR IntelliScan sign-in</h1><p>Confidential - for ${esc(c.full_name)} only.</p><div class="box">
      <div class="k">Sign-in address</div><div class="v">${esc(origin)}/login</div><div class="k">${a.idLabel}</div><div class="v">${esc(c.code)}</div>
      <div class="k">Username</div><div class="v">${esc(c.username)}</div><div class="k">Temporary password</div><div class="v">${esc(c.temp_password)}</div></div>
      <p>You must choose your own password when you first sign in. This temporary password expires in 7 days.</p></div>`).join('')}
      <script>onload=()=>print()</script>`)
    w.document.close()
  }
  const copy = async (c) => (await copyText(`Username: ${c.username}\nTemporary password: ${c.temp_password}\nSign in: ${window.location.origin}/login`)) && toast.success(`Copied credentials for ${c.full_name}`)
  const done = async () => {
    if (await confirm({ title: 'Clear temporary passwords?', description: 'They are not stored anywhere and cannot be shown again. You can issue a new one per person later.', confirmLabel: 'Clear' })) onDone()
  }
  return (
    <Card data-testid="credentials">
      <CardHeader title="Deliver sign-in credentials" icon={KeyRound} description="Shown only now. Temporary passwords are not stored in plain text and cannot be displayed again."
        action={<Button size="sm" variant="ghost" onClick={done}>Done</Button>} />
      <CardBody className="space-y-3">
        <Callout tone="amber" icon={ShieldCheck}>Give each person only their own slip. They must set a new password at first sign-in; temporary passwords expire in 7 days.</Callout>
        <div className="flex flex-wrap gap-2"><Button icon={Printer} onClick={printSlips}>Print credential slips ({creds.length})</Button></div>
        <div className="max-h-72 overflow-auto rounded-xl border border-line">
          <table className="w-full text-[13px]"><tbody className="divide-y divide-line">
            {creds.map((c) => (
              <tr key={`${c.id}-${c.temp_password}`}><td className="px-3 py-2">{c.full_name}<span className="block text-[12px] text-muted">{c.code}</span></td>
                <td className="px-3 py-2 font-mono">{c.username}</td><td className="px-3 py-2 font-mono" data-testid="temp-password">{c.temp_password}</td>
                <td className="px-3 py-2 text-right"><Button size="sm" variant="ghost" icon={ClipboardCopy} onClick={() => copy(c)}>Copy</Button></td></tr>))}
          </tbody></table>
        </div>
      </CardBody>
    </Card>
  )
}
