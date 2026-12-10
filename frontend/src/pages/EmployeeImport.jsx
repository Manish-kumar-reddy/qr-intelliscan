import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import {
  AlertTriangle, ArrowLeft, ArrowRight, CheckCircle2, ClipboardCopy, Columns3, Download, FileSpreadsheet, FileText,
  FileUp, History, IdCard, KeyRound, Link2, ListChecks, Loader2, Printer, QrCode, RefreshCw, Search, Sheet,
  ShieldCheck, Upload, UserPlus, Users, XCircle,
} from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, Field, Input, PageHeader, Progress, Select, StatCard, Switch, Tabs } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { useConfirm } from '../components/ui/dialog'
import CollectShare from './CollectShare'
import { brandLogoAbsolute, useBrand } from '../components/Brand'

const STEPS = ['Source', 'Upload', 'Map columns', 'Preview & validate', 'Approve', 'Summary']
const FIELD_INPUT = { full_name: 'w-44', email: 'w-56', phone: 'w-36', designation: 'w-40', department: 'w-36', branch: 'w-28', joining_date: 'w-28', employee_id: 'w-28', username: 'w-32' }
const EDITABLE = ['full_name', 'email', 'phone', 'designation', 'department', 'branch', 'joining_date', 'employee_id', 'username']
const STATUS = {
  new: { label: 'Ready', tone: 'green' },
  existing: { label: 'Existing', tone: 'sky' },
  duplicate: { label: 'Duplicate', tone: 'amber' },
  invalid: { label: 'Invalid', tone: 'red' },
}
const ACTION_LABEL = { skip: 'Skip (leave unchanged)', update: 'Update details', link: 'Create & link login', update_link: 'Update + link login' }
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))

export default function EmployeeImport() {
  const [params] = useSearchParams()
  const [tab, setTab] = useState(['history', 'collect'].includes(params.get('tab')) ? params.get('tab') : 'new')
  const meta = useApi('/api/employee-import/fields')
  const [wizardKey, setWizardKey] = useState(0)
  return (
    <>
      <PageHeader eyebrow={<Link to="/employees" className="inline-flex items-center gap-1 hover:text-fg"><ArrowLeft className="size-3.5" />Employees</Link>}
        title="Bulk import & onboarding" description="Import employees from CSV, Excel or Google Sheets (including Google Form responses), review every row, then approve. Nothing is saved until you approve."
        actions={<Tabs className="scrollbar-thin max-w-full overflow-x-auto" value={tab} onChange={setTab} items={[{ value: 'new', label: 'New import', icon: Upload }, { value: 'collect', label: 'Collect & share', icon: Link2 }, { value: 'history', label: 'Import history', icon: History }]} />} />
      {tab === 'new'
        ? <Wizard key={wizardKey} meta={meta.data} onRestart={() => setWizardKey((k) => k + 1)} onHistory={() => setTab('history')} />
        : tab === 'collect' ? <CollectShare /> : <ImportHistory />}
    </>
  )
}

/* ================================================================== wizard */
function Wizard({ meta, onRestart, onHistory }) {
  const [step, setStep] = useState(0)
  const [source, setSource] = useState(null)
  const [parsed, setParsed] = useState(null)
  const [file, setFile] = useState(null)
  const [mapping, setMapping] = useState({})
  const [dateOrder, setDateOrder] = useState('DMY')
  const [records, setRecords] = useState([])
  const [result, setResult] = useState(null)

  const onParsed = (p, f) => { setParsed(p); setFile(f || null); setMapping(p.mapping); setStep(2) }
  const buildRecords = () => {
    const idx = Object.fromEntries(parsed.columns.map((c, i) => [c, i]))
    setRecords(parsed.rows.map((r, n) => {
      const rec = { row: n + 2 }
      for (const f of meta.fields) rec[f.key] = mapping[f.key] != null && idx[mapping[f.key]] != null ? r[idx[mapping[f.key]]] ?? '' : ''
      return rec
    }))
  }

  if (!meta) return <Card><CardBody className="flex items-center gap-2 text-sm text-muted"><Loader2 className="size-4 animate-spin" />Loading import settings…</CardBody></Card>
  return (
    <div className="space-y-4">
      <Stepper step={step} />
      {step === 0 && <SourceStep meta={meta} onPick={(s) => { setSource(s); setStep(1) }} />}
      {step === 1 && <UploadStep meta={meta} source={source} onBack={() => setStep(0)} onParsed={onParsed} />}
      {step === 2 && parsed && <MappingStep meta={meta} parsed={parsed} file={file} mapping={mapping} setMapping={setMapping}
        dateOrder={dateOrder} setDateOrder={setDateOrder} onReparsed={(p) => { setParsed(p); setMapping(p.mapping) }}
        onBack={() => setStep(1)} onNext={() => { buildRecords(); setStep(3) }} />}
      {step >= 3 && step <= 4 && (
        <ReviewSteps step={step} setStep={setStep} records={records} setRecords={setRecords} dateOrder={dateOrder}
          parsed={parsed} onDone={(r) => { setResult(r); setStep(5) }} />
      )}
      {step === 5 && result && <DoneStep result={result} onRestart={onRestart} onHistory={onHistory} />}
    </div>
  )
}

function Stepper({ step }) {
  return (
    <Card className="px-4 py-3">
      <ol className="flex items-center gap-2 overflow-x-auto text-[13px]" aria-label="Import steps">
        {STEPS.map((s, i) => (
          <li key={s} className="flex shrink-0 items-center gap-2" aria-current={i === step ? 'step' : undefined}>
            <span className={cn('grid size-6 place-items-center rounded-full text-[12px] font-semibold',
              i < step ? 'bg-emerald-500 text-white' : i === step ? 'bg-brand-600 text-white' : 'bg-subtle text-muted ring-1 ring-line')}>
              {i < step ? <CheckCircle2 className="size-3.5" /> : i + 1}
            </span>
            <span className={cn(i === step ? 'font-medium text-fg' : 'text-muted')}>{s}</span>
            {i < STEPS.length - 1 && <span className="mx-1 h-px w-6 bg-line sm:w-10" />}
          </li>
        ))}
      </ol>
    </Card>
  )
}

/* ------------------------------------------------------------------ step 1 */
function SourceStep({ meta, onPick }) {
  const [g, setG] = useState(meta.google)
  const [checking, setChecking] = useState(false)
  const recheck = async () => {
    setChecking(true)
    try {
      const st = await api('/api/employee-import/google/status')
      Object.assign(meta.google, st)            // later steps read the same object
      setG({ ...st })
      if (st.configured) toast.success('Google service account found', { description: st.service_account_email })
      else toast.warning('Still not connected', { description: st.hint })
    } catch (e) { toast.error(e.message) } finally { setChecking(false) }
  }
  const sources = [
    { key: 'csv', icon: FileText, title: 'CSV file', body: 'Upload a .csv exported from any spreadsheet or HR system.' },
    { key: 'xlsx', icon: FileSpreadsheet, title: 'Excel workbook', body: 'Upload a .xlsx file; choose the worksheet after upload.' },
    { key: 'google', icon: Sheet, title: 'Google Sheets', body: g.configured ? `Read a sheet shared with ${g.service_account_email}.` : 'Not connected yet - see setup below.', disabled: !g.configured },
    { key: 'form', icon: ListChecks, title: 'Google Form responses', body: 'Employees fill in a company Google Form; you import its response sheet.' },
  ]
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_380px]">
      <Card>
        <CardHeader title="Choose an import source" description="Every source goes through the same mapping, validation and approval." />
        <CardBody className="grid gap-3 sm:grid-cols-2">
          {sources.map((s) => (
            <button key={s.key} type="button" disabled={s.disabled} onClick={() => onPick(s.key)}
              className={cn('group flex items-start gap-3 rounded-xl border border-line bg-surface p-4 text-left transition', s.disabled ? 'cursor-not-allowed opacity-60' : 'hover:border-brand-300 hover:shadow-card')}>
              <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-300"><s.icon className="size-5" /></span>
              <span className="min-w-0"><span className="block font-medium">{s.title}</span><span className="mt-0.5 block text-[13px] text-muted">{s.body}</span></span>
            </button>
          ))}
          {!g.configured && (
            <Callout tone="amber" icon={Sheet} title="Google Sheets is not connected yet" className="sm:col-span-2">
              <ol className="mt-1 list-decimal space-y-1 pl-4">
                <li>In <a className="underline" href="https://console.cloud.google.com/projectcreate" target="_blank" rel="noreferrer">Google Cloud Console</a>, create a project (no billing needed).</li>
                <li>Enable the <a className="underline" href="https://console.cloud.google.com/apis/library/sheets.googleapis.com" target="_blank" rel="noreferrer">Google Sheets API</a> (and the <a className="underline" href="https://console.cloud.google.com/apis/library/drive.googleapis.com" target="_blank" rel="noreferrer">Drive API</a> for form photos).</li>
                <li><a className="underline" href="https://console.cloud.google.com/iam-admin/serviceaccounts/create" target="_blank" rel="noreferrer">Create a service account</a> (no roles), then <em>Keys → Add key → JSON</em>.</li>
                <li>Save the downloaded file as <span className="font-mono">~/.config/qr-intelliscan/service-account.json</span> (outside the project), then press <em>Check again</em>.</li>
                <li>Share each employee sheet with the service account's e-mail as <strong>Viewer</strong> - never public.</li>
              </ol>
              <p className="mt-1.5">{g.hint} Until then you can download the sheet as CSV or Excel (File → Download) and upload it here.</p>
              <Button size="sm" variant="secondary" className="mt-2" icon={RefreshCw} loading={checking} onClick={recheck}>Check again</Button>
            </Callout>
          )}
          {g.configured && g.warnings?.length > 0 && <Callout tone="amber" icon={ShieldCheck} title="Protect the key file" className="sm:col-span-2">{g.warnings.map((w) => <span key={w} className="block">{w}</span>)}</Callout>}
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Templates & rules" icon={FileSpreadsheet} />
        <CardBody className="space-y-3">
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" icon={Download} onClick={() => download('/api/employee-import/template.csv', 'employee-import-template.csv')}>CSV template</Button>
            <Button variant="secondary" size="sm" icon={Download} onClick={() => download('/api/employee-import/template.xlsx', 'employee-import-template.xlsx')}>Excel template</Button>
          </div>
          <ul className="divide-y divide-line text-[13px]">
            {meta.fields.map((f) => (
              <li key={f.key} className="flex items-start justify-between gap-3 py-1.5">
                <span><span className="font-medium">{f.label}</span><span className="block text-[12px] text-muted">{f.help}</span></span>
                <Badge tone={f.required ? 'brand' : 'gray'}>{f.required ? 'Required' : 'Optional'}</Badge>
              </li>
            ))}
          </ul>
          <p className="text-[12px] text-muted">Up to {meta.limits.max_rows} rows and {meta.limits.max_bytes / 1048576} MB per file. Passwords are never collected - every new login gets a temporary password valid for {meta.limits.temp_password_days} days.</p>
        </CardBody>
      </Card>
    </div>
  )
}

/* ------------------------------------------------------------------ step 2 */
function UploadStep({ meta, source, onBack, onParsed }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [drag, setDrag] = useState(false)
  const input = useRef(null)
  const g = meta.google
  const [url, setUrl] = useState('')
  const [sheets, setSheets] = useState(null)
  const [sheet, setSheet] = useState('')
  const accept = source === 'csv' ? '.csv' : source === 'xlsx' ? '.xlsx' : '.csv,.xlsx'

  const send = async (f) => {
    if (!f) return
    setError(null)
    if (f.size > meta.limits.max_bytes) { setError('The file is larger than 5 MB.'); return }
    setBusy(true)
    try {
      const form = new FormData()
      form.append('file', f)
      onParsed(await api('/api/employee-import/parse', { method: 'POST', form }), f)
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  const listSheets = async () => {
    setError(null); setBusy(true)
    try { const r = await api('/api/employee-import/google/worksheets', { method: 'POST', body: { url } }); setSheets(r); setSheet(r.sheets[0]?.title || '') } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  const fetchSheet = async () => {
    setError(null); setBusy(true)
    try { onParsed(await api('/api/employee-import/google/fetch', { method: 'POST', body: { url, sheet } })) } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  const google = source === 'google' || (source === 'form' && g.configured)

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_380px]">
      <Card>
        <CardHeader title={google ? 'Connect a Google Sheet' : 'Upload a file'} description={google ? 'The sheet stays private: share it with the service account as Viewer.' : 'Drag and drop, or browse. The file is read on the server; nothing is saved yet.'} />
        <CardBody className="space-y-4">
          {google ? (
            <>
              <Field label="Google Sheet link" hint={`Share the sheet with ${g.service_account_email || 'the service account'} (Viewer).`}>{(id) => (
                <div className="flex gap-2"><Input id={id} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://docs.google.com/spreadsheets/d/…" /><Button icon={Link2} loading={busy && !sheets} disabled={url.trim().length < 20} onClick={listSheets}>Connect</Button></div>)}</Field>
              {sheets && (
                <div className="flex flex-wrap items-end gap-2">
                  <Field label={`Worksheet in “${sheets.title}”`} className="min-w-64 flex-1">{(id) => <Select id={id} value={sheet} onChange={(e) => setSheet(e.target.value)}>{sheets.sheets.map((s) => <option key={s.title}>{s.title}</option>)}</Select>}</Field>
                  <Button icon={Download} loading={busy} onClick={fetchSheet}>Load rows</Button>
                </div>
              )}
            </>
          ) : (
            <div onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)}
              onDrop={(e) => { e.preventDefault(); setDrag(false); send(e.dataTransfer.files?.[0]) }}
              className={cn('grid place-items-center rounded-2xl border-2 border-dashed px-6 py-12 text-center transition', drag ? 'border-brand-400 bg-brand-50/60 dark:bg-brand-500/10' : 'border-line')}>
              {busy ? (
                <div className="w-full max-w-xs space-y-2"><Loader2 className="mx-auto size-7 animate-spin text-brand-500" /><p className="text-sm font-medium">Reading and checking the file…</p><Progress value={70} className="animate-pulse" /></div>
              ) : (
                <>
                  <FileUp className="mb-3 size-9 text-brand-500" />
                  <p className="font-medium">Drop your {source === 'xlsx' ? 'Excel (.xlsx)' : source === 'csv' ? 'CSV' : 'CSV or Excel'} file here</p>
                  <p className="mt-1 text-[13px] text-muted">or</p>
                  <Button className="mt-2" variant="secondary" icon={Upload} onClick={() => input.current?.click()}>Browse files</Button>
                  <input ref={input} type="file" accept={accept} className="hidden" onChange={(e) => { send(e.target.files?.[0]); e.target.value = '' }} data-testid="import-file" />
                  <p className="mt-3 text-[12px] text-faint">{accept.replaceAll(',', ' or ')} · up to {meta.limits.max_rows} rows · 5 MB</p>
                </>
              )}
            </div>
          )}
          {error && <Callout tone="red" icon={XCircle} title="Could not read this source">{error}</Callout>}
          <Button variant="ghost" icon={ArrowLeft} onClick={onBack}>Back</Button>
        </CardBody>
      </Card>
      {source === 'form' ? <FormGuide meta={meta} /> : google ? <GoogleSetup g={g} url={url} /> : (
        <Card><CardHeader title="Tips" /><CardBody className="space-y-2 text-[13px] text-muted">
          <p>Column names do not have to match the template - you map them in the next step (e.g. <em>Name → Full Name</em>, <em>Mobile → Phone Number</em>, <em>Job Role → Designation</em>).</p>
          <p>Existing employees (same Employee ID or e-mail) are detected and never overwritten without your choice.</p>
          <p>Excel dates and phone numbers stored as numbers are read correctly.</p>
        </CardBody></Card>
      )}
    </div>
  )
}

function FormGuide({ meta }) {
  return (
    <Card>
      <CardHeader title="Google Form workflow" icon={ListChecks} />
      <CardBody className="space-y-3 text-[13px]">
        <ol className="list-decimal space-y-1.5 pl-4 text-muted">
          <li>Create a Google Form with these questions (titles can be worded freely):
            <ul className="mt-1 list-disc pl-4">{meta.fields.filter((f) => f.key !== 'username').map((f) => <li key={f.key}><span className="text-fg">{f.label}</span>{f.required ? ' (required)' : ' (optional)'}</li>)}</ul></li>
          <li>Never ask for a password in the form.</li>
          <li>Responses → <em>Link to Sheets</em> collects answers in a private Google Sheet.</li>
          <li>{meta.google.configured ? <>Share that sheet with <span className="font-mono text-fg">{meta.google.service_account_email}</span> (Viewer) and paste its link here.</> : <>Download it as CSV or Excel (File → Download) and upload it here.</>}</li>
          <li>Review every response in the preview. Submitting the form never creates an account - only your approval does.</li>
        </ol>
        <p className="text-[12px] text-faint">A ready-made Apps Script that builds this form is in <span className="font-mono">docs/google-form-setup.gs</span>.</p>
      </CardBody>
    </Card>
  )
}

function GoogleSetup({ g, url }) {
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState(null)
  const test = async () => {
    setBusy(true); setRes(null)
    try { setRes(await api('/api/employee-import/google/test', { method: 'POST', body: { url: url?.trim() || null } })) } catch (e) { setRes({ ok: false, error: e.message }) } finally { setBusy(false) }
  }
  const copy = () => navigator.clipboard?.writeText(g.service_account_email).then(() => toast.success('E-mail copied'))
  return (
    <Card>
      <CardHeader title="Connection" icon={ShieldCheck} />
      <CardBody className="space-y-2 text-[13px] text-muted">
        <p>Connected as <button type="button" onClick={copy} title="Copy" className="font-mono text-fg underline decoration-dotted">{g.service_account_email}</button> with read-only access.</p>
        <p>In Google Sheets: <em>Share</em> → add that address as <strong>Viewer</strong>. The sheet does not need to be public, and QR IntelliScan never writes to it.</p>
        <Button size="sm" variant="secondary" icon={RefreshCw} loading={busy} onClick={test}>{url?.trim() ? 'Test connection to this sheet' : 'Test connection'}</Button>
        {res && (res.ok
          ? <Callout tone="green" icon={CheckCircle2} title="Google accepted the credentials">{res.sheet ? <>Read “{res.sheet.title}”: {res.sheet.worksheets.length} worksheet(s), {res.sheet.data_rows} data row(s) in “{res.sheet.first_worksheet}”.</> : 'Paste a sheet link above to test reading it.'}</Callout>
          : <Callout tone="red" icon={XCircle} title="Connection test failed">{res.error}</Callout>)}
      </CardBody>
    </Card>
  )
}

/* ------------------------------------------------------------------ step 3 */
function MappingStep({ meta, parsed, file, mapping, setMapping, dateOrder, setDateOrder, onReparsed, onBack, onNext }) {
  const [busy, setBusy] = useState(false)
  const idx = Object.fromEntries(parsed.columns.map((c, i) => [c, i]))
  const samples = (col) => (col == null ? [] : parsed.rows.map((r) => r[idx[col]]).filter(Boolean).slice(0, 3))
  const missing = meta.fields.filter((f) => f.required && !mapping[f.key])
  const used = new Set(Object.values(mapping).filter(Boolean))
  const ignored = parsed.columns.filter((c) => !used.has(c))
  const changeSheet = async (s) => {
    if (!file) return
    setBusy(true)
    try { const form = new FormData(); form.append('file', file); form.append('sheet', s); onReparsed(await api('/api/employee-import/parse', { method: 'POST', form })) } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Card>
      <CardHeader title="Map spreadsheet columns" icon={Columns3}
        description={`${parsed.rows.length} row${parsed.rows.length === 1 ? '' : 's'} and ${parsed.columns.length} columns in ${parsed.filename}. Columns were matched automatically - check and adjust.`} />
      <CardBody className="space-y-4">
        <div className="flex flex-wrap gap-3">
          {parsed.sheets?.length > 1 && file && <Field label="Worksheet" className="w-56">{(id) => <Select id={id} value={parsed.sheet} disabled={busy} onChange={(e) => changeSheet(e.target.value)}>{parsed.sheets.map((s) => <option key={s}>{s}</option>)}</Select>}</Field>}
          <Field label="Date format in the file" className="w-56" hint="Used only when a date like 05/01/2026 is ambiguous">{(id) => <Select id={id} value={dateOrder} onChange={(e) => setDateOrder(e.target.value)}><option value="DMY">Day / Month / Year</option><option value="MDY">Month / Day / Year</option></Select>}</Field>
        </div>
        <div className="overflow-hidden rounded-xl border border-line">
          <table className="w-full text-[13px]">
            <thead><tr className="bg-subtle/60 text-left text-muted"><th className="px-3 py-2 font-medium">QR IntelliScan field</th><th className="px-3 py-2 font-medium">Spreadsheet column</th><th className="hidden px-3 py-2 font-medium md:table-cell">Sample values</th></tr></thead>
            <tbody className="divide-y divide-line">
              {meta.fields.map((f) => (
                <tr key={f.key} className={cn(f.required && !mapping[f.key] && 'bg-rose-50/60 dark:bg-rose-500/5')}>
                  <td className="px-3 py-2"><span className="font-medium">{f.label}</span>{f.required && <span className="text-rose-500"> *</span>}</td>
                  <td className="px-3 py-2">
                    <Select aria-label={`Column for ${f.label}`} value={mapping[f.key] || ''} onChange={(e) => setMapping({ ...mapping, [f.key]: e.target.value || null })} className="w-64">
                      <option value="">— Not in this file —</option>
                      {parsed.columns.map((c) => <option key={c} value={c} disabled={used.has(c) && mapping[f.key] !== c}>{c}</option>)}
                    </Select>
                  </td>
                  <td className="hidden max-w-80 truncate px-3 py-2 text-muted md:table-cell">{samples(mapping[f.key]).join(' · ') || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {ignored.length > 0 && <p className="text-[12px] text-muted">Ignored columns: {ignored.join(', ')}</p>}
        {missing.length > 0 && <Callout tone="amber" icon={AlertTriangle}>Map the required field{missing.length > 1 ? 's' : ''} {missing.map((f) => f.label).join(', ')} to continue.</Callout>}
        <div className="flex justify-between">
          <Button variant="ghost" icon={ArrowLeft} onClick={onBack}>Back</Button>
          <Button icon={ArrowRight} disabled={missing.length > 0} onClick={onNext}>Preview & validate</Button>
        </div>
      </CardBody>
    </Card>
  )
}

/* ------------------------------------------------------------------ steps 4 + 5 */
function ReviewSteps({ step, setStep, records, setRecords, dateOrder, parsed, onDone }) {
  const [validation, setValidation] = useState(null)
  const [validating, setValidating] = useState(false)
  const [actions, setActions] = useState({})
  const seq = useRef(0)

  const validate = useCallback(async (recs) => {
    const my = ++seq.current
    setValidating(true)
    try {
      const v = await api('/api/employee-import/validate', { method: 'POST', body: { records: recs, date_order: dateOrder } })
      if (my === seq.current) setValidation(v)
    } catch (e) { toast.error(e.message) } finally { if (my === seq.current) setValidating(false) }
  }, [dateOrder])

  useEffect(() => { validate(records) }, [])
  const timer = useRef(null)
  const edit = (row, key, value) => {
    const next = records.map((r) => (r.row === row ? { ...r, [key]: value } : r))
    setRecords(next)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => validate(next), 650)
  }

  if (!validation) return <Card><CardBody className="flex items-center gap-2 text-sm text-muted"><Loader2 className="size-4 animate-spin" />Validating {records.length} rows…</CardBody></Card>
  const plan = planOf(validation.rows, actions)
  return step === 3
    ? <PreviewStep validation={validation} validating={validating} records={records} edit={edit} actions={actions} setActions={setActions} plan={plan}
        onBack={() => setStep(2)} onNext={() => setStep(4)} onRevalidate={() => validate(records)} />
    : <ApproveStep plan={plan} validation={validation} records={records} actions={actions} dateOrder={dateOrder} parsed={parsed} onBack={() => setStep(3)} onDone={onDone} />
}

function planOf(rows, actions) {
  const p = { create: 0, update: 0, link: 0, skip: 0, reject: 0, logins: 0 }
  for (const r of rows) {
    if (r.status === 'new') { p.create++; p.logins++ }
    else if (r.status === 'invalid') p.reject++
    else if (r.status === 'duplicate') p.skip++
    else {
      const a = actions[r.row] || 'skip'
      if (a === 'skip') p.skip++
      if (a === 'update' || a === 'update_link') p.update++
      if (a === 'link' || a === 'update_link') { p.link++; p.logins++ }
    }
  }
  p.ready = p.create + p.update + p.link
  return p
}

function PreviewStep({ validation, validating, records, edit, actions, setActions, plan, onBack, onNext, onRevalidate }) {
  const [filter, setFilter] = useState('all')
  const [q, setQ] = useState('')
  const [page, setPage] = useState(0)
  const s = validation.summary
  const recByRow = useMemo(() => Object.fromEntries(records.map((r) => [r.row, r])), [records])
  const rows = useMemo(() => validation.rows.filter((r) => (filter === 'all' || (filter === 'ready' ? r.status === 'new' : r.status === filter))
    && (!q || Object.values(recByRow[r.row] || {}).join(' ').toLowerCase().includes(q.toLowerCase()))), [validation, filter, q, recByRow])
  const PAGE = 25
  const pages = Math.max(1, Math.ceil(rows.length / PAGE))
  const view = rows.slice(Math.min(page, pages - 1) * PAGE, Math.min(page, pages - 1) * PAGE + PAGE)
  const existingRows = validation.rows.filter((r) => r.status === 'existing')
  const setAll = (a) => setActions(Object.fromEntries(existingRows.map((r) => [r.row, r.actions.includes(a) ? a : 'skip'])))

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <StatCard label="Total records" value={s.total} icon={Users} />
        <StatCard label="Valid" value={s.valid} icon={CheckCircle2} tone="green" />
        <StatCard label="Duplicates / existing" value={s.duplicate} icon={RefreshCw} tone="sky" hint={`${s.in_file_duplicates} in file · ${s.existing} already exist`} />
        <StatCard label="Invalid" value={s.invalid} icon={XCircle} tone="red" />
        <StatCard label="Ready to import" value={plan.ready} icon={UserPlus} tone="violet" />
      </div>
      <Card>
        <div className="flex flex-col gap-2 border-b border-line p-3 lg:flex-row lg:items-center">
          <div className="lg:w-72"><Input icon={Search} value={q} onChange={(e) => { setQ(e.target.value); setPage(0) }} placeholder="Search rows…" aria-label="Search rows" /></div>
          <Tabs value={filter} onChange={(v) => { setFilter(v); setPage(0) }} items={[
            { value: 'all', label: `All ${s.total}` }, { value: 'ready', label: `Ready ${s.new}` }, { value: 'existing', label: `Existing ${s.existing}` },
            { value: 'duplicate', label: `Duplicates ${s.in_file_duplicates}` }, { value: 'invalid', label: `Invalid ${s.invalid}` }]} />
          <div className="flex items-center gap-2 lg:ml-auto">
            {validating && <span className="flex items-center gap-1 text-xs text-muted"><Loader2 className="size-3.5 animate-spin" />Re-validating…</span>}
            {existingRows.length > 0 && <Select aria-label="Action for all existing employees" className="w-52" value="" onChange={(e) => e.target.value && setAll(e.target.value)}><option value="">Existing employees: set all…</option><option value="skip">Skip all</option><option value="update">Update all</option><option value="link">Link logins where missing</option><option value="update_link">Update + link where missing</option></Select>}
            <Button variant="secondary" size="sm" icon={RefreshCw} onClick={onRevalidate}>Re-validate</Button>
          </div>
        </div>
        <div className="scrollbar-thin overflow-x-auto">
          <table className="w-full text-[13px]" data-testid="preview-table">
            <thead><tr className="border-b border-line bg-subtle/60 text-left text-muted">
              <th className="px-3 py-2 font-medium">Row</th><th className="px-3 py-2 font-medium">Status</th>
              {EDITABLE.map((k) => <th key={k} className="px-2 py-2 font-medium whitespace-nowrap">{LABELS[k]}</th>)}
              <th className="px-3 py-2 font-medium">Action</th>
            </tr></thead>
            <tbody>
              {view.map((r) => {
                const rec = recByRow[r.row] || {}
                const bad = new Set(r.errors.map((e) => e.field))
                return [
                  <tr key={r.row} data-row={r.row} data-status={r.status} className={cn('border-b border-line/60 align-top', r.status === 'invalid' && 'bg-rose-50/50 dark:bg-rose-500/5', r.status === 'duplicate' && 'bg-amber-50/50 dark:bg-amber-500/5')}>
                    <td className="px-3 py-2 tabular text-muted">{r.row}</td>
                    <td className="px-3 py-2"><Badge tone={STATUS[r.status].tone} dot>{STATUS[r.status].label}</Badge></td>
                    {EDITABLE.map((k) => (
                      <td key={k} className="px-1.5 py-1.5">
                        <input aria-label={`${LABELS[k]} row ${r.row}`} value={rec[k] ?? ''} onChange={(e) => edit(r.row, k, e.target.value)}
                          className={cn('h-8 rounded-md border bg-surface px-2 text-[13px] outline-none focus:ring-2 focus:ring-brand-400/40', FIELD_INPUT[k],
                            bad.has(k) ? 'border-rose-400 bg-rose-50 dark:bg-rose-500/10' : 'border-line')} />
                      </td>
                    ))}
                    <td className="px-3 py-1.5">
                      {r.status === 'existing' ? (
                        <Select aria-label={`Action for row ${r.row}`} className="w-48" value={actions[r.row] || 'skip'} onChange={(e) => setActions({ ...actions, [r.row]: e.target.value })}>
                          {r.actions.map((a) => <option key={a} value={a}>{ACTION_LABEL[a]}</option>)}
                        </Select>
                      ) : <span className="text-xs text-muted">{r.status === 'new' ? 'Create' : 'Not imported'}</span>}
                    </td>
                  </tr>,
                  (r.errors.length > 0 || r.warnings.length > 0 || r.match) && (
                    <tr key={`${r.row}-m`} className="border-b border-line/60">
                      <td />
                      <td colSpan={EDITABLE.length + 2} className="px-3 pb-2 text-[12px]">
                        {r.match && <p className="text-sky-700 dark:text-sky-300">Matches {r.match.employee_code} · {r.match.full_name} · {r.match.has_account ? `login ${r.match.username}` : 'no login yet'}. Existing ID, QR code, attendance and password are always kept.</p>}
                        {r.errors.map((e, i) => <p key={i} className="text-rose-600 dark:text-rose-300"><XCircle className="mr-1 inline size-3" />{e.message}</p>)}
                        {r.warnings.map((w, i) => <p key={i} className="text-amber-700 dark:text-amber-300"><AlertTriangle className="mr-1 inline size-3" />{w}</p>)}
                      </td>
                    </tr>
                  ),
                ]
              })}
              {!view.length && <tr><td colSpan={EDITABLE.length + 3} className="py-10 text-center text-muted">No rows match.</td></tr>}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-between border-t border-line px-3 py-2 text-[13px] text-muted">
          <span>{rows.length} row{rows.length === 1 ? '' : 's'}</span>
          <span className="flex items-center gap-2">
            <Button size="sm" variant="ghost" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button>
            <span className="tabular">Page {Math.min(page, pages - 1) + 1} / {pages}</span>
            <Button size="sm" variant="ghost" disabled={page >= pages - 1} onClick={() => setPage(page + 1)}>Next</Button>
          </span>
        </div>
      </Card>
      {s.invalid + s.in_file_duplicates > 0 && <Callout tone="amber" icon={AlertTriangle}>{s.invalid} invalid and {s.in_file_duplicates} duplicate row{s.invalid + s.in_file_duplicates === 1 ? '' : 's'} will not be imported. Correct them in the table above, or continue to import only the valid rows - rejected rows can be downloaded afterwards.</Callout>}
      <div className="flex justify-between">
        <Button variant="ghost" icon={ArrowLeft} onClick={onBack}>Back to mapping</Button>
        <Button icon={ArrowRight} disabled={plan.ready === 0 || validating} onClick={onNext}>Continue to approval</Button>
      </div>
    </div>
  )
}
const LABELS = { full_name: 'Full name', email: 'E-mail', phone: 'Phone', designation: 'Designation', department: 'Department', branch: 'Branch', joining_date: 'Joining date', employee_id: 'Employee ID', username: 'Username' }

function ApproveStep({ plan, validation, records, actions, dateOrder, parsed, onBack, onDone }) {
  const [createAccounts, setCreateAccounts] = useState(true)
  const [photos, setPhotos] = useState(true)
  const [ok, setOk] = useState(false)
  const [busy, setBusy] = useState(false)
  const hasPhotos = parsed.source === 'google_sheets' && validation.rows.some((r) => r.values?.photo_url)
  const approve = async () => {
    setBusy(true)
    try {
      const r = await api('/api/employee-import/commit', { method: 'POST', body: {
        records, actions, date_order: dateOrder, source: parsed.source, filename: parsed.filename,
        create_accounts: createAccounts, import_photos: hasPhotos && photos } })
      toast.success('Import complete', { description: `${r.batch.created} created · ${r.batch.updated} updated · ${r.batch.linked} linked` })
      onDone(r)
    } catch (e) { toast.error('Import failed', { description: e.message }) } finally { setBusy(false) }
  }
  const lines = [
    [UserPlus, `${plan.create} new employee profile${plan.create === 1 ? '' : 's'} with permanent QR identities and ID cards`, plan.create],
    [KeyRound, `${createAccounts ? plan.logins : plan.link} employee login${(createAccounts ? plan.logins : plan.link) === 1 ? '' : 's'} with temporary passwords (changed at first sign-in)`, createAccounts ? plan.logins : plan.link],
    [RefreshCw, `${plan.update} existing employee${plan.update === 1 ? '' : 's'} updated (ID, QR, attendance and credentials kept)`, plan.update],
    [ArrowRight, `${plan.skip} skipped (existing or duplicate)`, plan.skip],
    [XCircle, `${plan.reject} rejected - not imported, downloadable with reasons`, plan.reject],
  ]
  return (
    <Card>
      <CardHeader title="Administrator approval" icon={ShieldCheck} description={`Source: ${parsed.filename}. Everything below happens in one transaction - if anything fails, nothing is saved.`} />
      <CardBody className="space-y-4">
        <ul className="space-y-2">{lines.map(([I, t, n]) => <li key={t} className={cn('flex items-center gap-2 text-sm', !n && 'text-faint')}><I className="size-4 shrink-0 text-brand-500" />{t}</li>)}</ul>
        <div className="space-y-3 rounded-xl border border-line p-3">
          <Switch checked={createAccounts} onChange={setCreateAccounts} label="Create login accounts for new employees" description="Unique username, secure temporary password, employee role. Turn off to create profiles only." />
          {hasPhotos && <Switch checked={photos} onChange={setPhotos} label="Import profile photos from Google Drive" description="Photos uploaded through the Google Form, read with the service account." />}
        </div>
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-0.5 size-4 accent-brand-600" checked={ok} onChange={(e) => setOk(e.target.checked)} />I have reviewed the preview and approve this import.</label>
        <div className="flex justify-between">
          <Button variant="ghost" icon={ArrowLeft} onClick={onBack} disabled={busy}>Back to preview</Button>
          <Button icon={CheckCircle2} loading={busy} disabled={!ok || plan.ready === 0} onClick={approve}>{busy ? `Importing ${plan.ready} records…` : `Approve & import ${plan.ready}`}</Button>
        </div>
        {busy && <Progress value={80} className="animate-pulse" />}
      </CardBody>
    </Card>
  )
}

/* ------------------------------------------------------------------ step 6 */
function DoneStep({ result, onRestart, onHistory }) {
  const b = result.batch
  const navigate = useNavigate()
  const confirm = useConfirm()
  const creds = result.results.filter((r) => r.temp_password)
  const [cleared, setCleared] = useState(false)
  useEffect(() => {
    if (!creds.length || cleared) return undefined
    const warn = (e) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [creds.length, cleared])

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
      <div class="k">Sign-in address</div><div class="v">${esc(origin)}/login</div><div class="k">Employee ID</div><div class="v">${esc(c.employee_code)}</div>
      <div class="k">Username</div><div class="v">${esc(c.username)}</div><div class="k">Temporary password</div><div class="v">${esc(c.temp_password)}</div></div>
      <p>You must choose your own password when you first sign in. This temporary password expires in 7 days.</p></div>`).join('')}
      <script>onload=()=>print()</script>`)
    w.document.close()
  }
  const copy = (c) => navigator.clipboard?.writeText(`Username: ${c.username}\nTemporary password: ${c.temp_password}\nSign in: ${window.location.origin}/login`).then(() => toast.success(`Copied credentials for ${c.full_name}`))
  const finish = async () => {
    if (creds.length && !cleared) {
      const yes = await confirm({ title: 'Clear temporary passwords?', description: 'They are not stored anywhere and cannot be shown again. Make sure every employee has received theirs (you can issue a new one per employee later).', confirmLabel: 'Clear and finish' })
      if (!yes) return
    }
    setCleared(true)
    navigate('/employees')
  }

  return (
    <div className="space-y-4">
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-4 bg-emerald-50/70 p-5 dark:bg-emerald-500/5 md:flex-row md:items-center">
          <CheckCircle2 className="size-10 shrink-0 text-emerald-500" />
          <div className="flex-1"><h2 className="text-lg font-semibold tracking-tight">Import #{b.id} complete</h2><p className="text-sm text-muted">{b.filename} · {fmtDateTime(b.created_at)} · company headcount now {result.headcount}</p></div>
          <div className="grid grid-cols-5 gap-2 text-center text-[12px]">
            {[['Created', b.created, 'text-emerald-600'], ['Updated', b.updated, 'text-sky-600'], ['Linked', b.linked, 'text-violet-600'], ['Skipped', b.skipped, 'text-muted'], ['Rejected', b.rejected, 'text-rose-600']].map(([l, v, c]) => (
              <div key={l} className="rounded-lg bg-surface px-3 py-2 ring-1 ring-line"><p className={cn('text-xl font-semibold tabular', c)}>{v}</p><p className="text-muted">{l}</p></div>))}
          </div>
        </div>
      </Card>
      {creds.length > 0 && !cleared && (
        <Card>
          <CardHeader title="Deliver sign-in credentials" icon={KeyRound} description="Temporary passwords are shown only now. They are not stored in plain text and cannot be displayed again." />
          <CardBody className="space-y-3">
            <Callout tone="amber" icon={ShieldCheck}>Give each employee only their own slip (print, or copy into a direct message). Every employee must set a new password at first sign-in; temporary passwords expire in 7 days. Lost one? Use <em>Issue temporary password</em> on the employee.</Callout>
            <div className="flex flex-wrap gap-2"><Button icon={Printer} onClick={printSlips}>Print individual credential slips ({creds.length})</Button></div>
            <div className="max-h-80 overflow-y-auto rounded-xl border border-line">
              <table className="w-full text-[13px]"><tbody className="divide-y divide-line">
                {creds.map((c) => (
                  <tr key={c.row}><td className="px-3 py-2">{c.full_name}<span className="block text-[12px] text-muted">{c.employee_code}</span></td>
                    <td className="px-3 py-2 font-mono">{c.username}</td><td className="px-3 py-2 font-mono" data-testid="temp-password">{c.temp_password}</td>
                    <td className="px-3 py-2 text-right"><Button size="sm" variant="ghost" icon={ClipboardCopy} onClick={() => copy(c)}>Copy</Button></td></tr>))}
              </tbody></table>
            </div>
          </CardBody>
        </Card>
      )}
      <Card>
        <CardHeader title="Downloads" icon={Download} />
        <CardBody className="flex flex-wrap gap-2">
          <Button variant="secondary" icon={QrCode} onClick={() => download(`/api/employee-import/exports/qr.zip?batch_id=${b.id}`, `employee-qr-codes-import-${b.id}.zip`)}>QR codes (ZIP)</Button>
          <Button variant="secondary" icon={IdCard} onClick={() => download(`/api/employee-import/exports/id-cards.zip?batch_id=${b.id}`, `employee-id-cards-import-${b.id}.zip`)}>ID cards (PNG + print PDF)</Button>
          <Button variant="secondary" icon={FileSpreadsheet} onClick={() => download(`/api/employee-import/batches/${b.id}/summary.xlsx`, `import-${b.id}-summary.xlsx`)}>Import summary</Button>
          {b.rejected + b.skipped > 0 && <Button variant="secondary" icon={XCircle} onClick={() => download(`/api/employee-import/batches/${b.id}/rejected.xlsx`, `import-${b.id}-rejected-rows.xlsx`)}>Rejected rows with errors</Button>}
          <Button variant="secondary" icon={Users} onClick={() => download('/api/employee-import/exports/directory.xlsx', 'employee-directory.xlsx')}>Employee directory</Button>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Row results" />
        <DataTable rows={result.results} rowKey={(r) => r.row} pageSize={10} searchKeys={['full_name', 'email', 'employee_code', 'username', 'message']} columns={[
          { key: 'row', header: 'Row' },
          { key: 'status', header: 'Result', cell: (r) => <Badge tone={{ created: 'green', updated: 'sky', linked: 'violet', skipped: 'gray', rejected: 'red' }[r.status]} dot>{r.status}</Badge> },
          { key: 'full_name', header: 'Name' }, { key: 'employee_code', header: 'Employee ID', cell: (r) => <span className="font-mono text-xs">{r.employee_code || '—'}</span> },
          { key: 'username', header: 'Username', cell: (r) => <span className="font-mono text-xs">{r.username || '—'}</span> },
          { key: 'message', header: 'Details', cell: (r) => <span className="text-xs text-muted">{r.message}</span> },
        ]} />
      </Card>
      <div className="flex flex-wrap justify-between gap-2">
        <Button variant="ghost" icon={History} onClick={async () => { if (!creds.length || cleared || await confirm({ title: 'Leave without the passwords?', description: 'Temporary passwords cannot be shown again.', confirmLabel: 'Leave' })) { setCleared(true); onHistory() } }}>Import history</Button>
        <div className="flex gap-2">
          <Button variant="secondary" icon={Upload} onClick={async () => { if (!creds.length || cleared || await confirm({ title: 'Start a new import?', description: 'Temporary passwords from this import cannot be shown again.', confirmLabel: 'Start new import' })) { setCleared(true); onRestart() } }}>Import another file</Button>
          <Button icon={CheckCircle2} onClick={finish}>Finish</Button>
        </div>
      </div>
    </div>
  )
}

/* ================================================================== history */
function ImportHistory() {
  const { data, loading } = useApi('/api/employee-import/batches')
  const src = { csv: 'CSV', xlsx: 'Excel', google_sheets: 'Google Sheets' }
  return (
    <Card>
      <DataTable rows={data || []} loading={loading} searchKeys={['filename', 'by', 'source']} searchPlaceholder="Search imports…"
        empty={<div className="py-10 text-center text-sm text-muted"><History className="mx-auto mb-2 size-6" />No imports yet.</div>}
        columns={[
          { key: 'id', header: '#', cell: (b) => <span className="tabular">#{b.id}</span> },
          { key: 'created_at', header: 'When', cell: (b) => fmtDateTime(b.created_at) },
          { key: 'by', header: 'By' },
          { key: 'source', header: 'Source', cell: (b) => <span><Badge>{src[b.source] || b.source}</Badge><span className="ml-2 text-xs text-muted">{b.filename}</span></span> },
          { key: 'counts', header: 'Result', sortable: false, cell: (b) => (
            <span className="flex flex-wrap gap-1 text-[11px]">
              <Badge tone="green">{b.created} created</Badge>{b.updated > 0 && <Badge tone="sky">{b.updated} updated</Badge>}{b.linked > 0 && <Badge tone="violet">{b.linked} linked</Badge>}
              {b.skipped > 0 && <Badge>{b.skipped} skipped</Badge>}{b.rejected > 0 && <Badge tone="red">{b.rejected} rejected</Badge>}
            </span>) },
          { key: 'dl', header: '', sortable: false, cell: (b) => (
            <span className="flex justify-end gap-1">
              <Button size="sm" variant="ghost" icon={FileSpreadsheet} onClick={() => download(`/api/employee-import/batches/${b.id}/summary.xlsx`, `import-${b.id}-summary.xlsx`)}>Summary</Button>
              {b.rejected + b.skipped > 0 && <Button size="sm" variant="ghost" icon={XCircle} onClick={() => download(`/api/employee-import/batches/${b.id}/rejected.csv`, `import-${b.id}-rejected-rows.csv`)}>Rejected</Button>}
              {b.created + b.linked + b.updated > 0 && <Button size="sm" variant="ghost" icon={QrCode} onClick={() => download(`/api/employee-import/exports/qr.zip?batch_id=${b.id}`, `employee-qr-codes-import-${b.id}.zip`)}>QR</Button>}
              {b.created + b.linked + b.updated > 0 && <Button size="sm" variant="ghost" icon={IdCard} onClick={() => download(`/api/employee-import/exports/id-cards.zip?batch_id=${b.id}`, `employee-id-cards-import-${b.id}.zip`)}>ID cards</Button>}
            </span>) },
        ]} />
    </Card>
  )
}
