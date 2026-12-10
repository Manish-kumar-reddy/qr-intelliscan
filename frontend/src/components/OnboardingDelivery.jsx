import { useEffect, useState } from 'react'
import { ClipboardCopy, FileText, History, IdCard as IdIcon, KeyRound, Link2, Mail, MailCheck, QrCode, RotateCcw, Send, Settings2, ShieldCheck, X } from 'lucide-react'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { fmtDateTime } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, Field, Input, Select, Spinner, Switch } from './ui/primitives'
import { DataTable } from './ui/table'
import { Dialog, useConfirm } from './ui/dialog'
import { ActionMenu } from './ui/menu'
import { ActivationBadge, DeliveryBadge, errText, useAccountActions } from './AccountManager'

const KIND = { auto: 'Automatic', manual: 'Sent by admin', resend: 'Resent', bulk: 'Bulk send', retry: 'Retry' }
const fileBase = (p) => `${p.code}_${(p.full_name || '').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40)}`

/* ------------------------------------------------------------------ e-mail status + settings card */
export function DeliveryCard() {
  const s = useApi('/api/onboarding/settings', { interval: 60000 })
  const [open, setOpen] = useState(false)
  const [checking, setChecking] = useState(false)
  const d = s.data
  const check = async () => {
    setChecking(true)
    try {
      const r = await api('/api/onboarding/mail-check', { method: 'POST' })
      s.setData((x) => ({ ...x, mail: r.mail }))
      r.ok ? toast.success('E-mail connection OK', { description: r.message }) : toast.error('E-mail connection problem', { description: r.message, duration: 12000 })
    } catch (e) { toast.error(errText(e)) } finally { setChecking(false) }
  }
  return (
    <Card data-testid="delivery-card">
      <CardHeader title="Automatic e-mail delivery" icon={MailCheck} description="After approval each person receives one e-mail: account details, a secure activation link, and the ID card and credential slip as PDF files."
        action={<Button size="sm" variant="secondary" icon={Settings2} onClick={() => setOpen(true)} data-testid="delivery-settings">Settings</Button>} />
      <CardBody className="space-y-2 text-[13px]">
        {!d ? <Spinner /> : <>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={!d.mail.configured ? 'amber' : d.mail.auth_error ? 'red' : 'green'} dot>{!d.mail.configured ? 'E-mail not set up' : d.mail.auth_error ? `E-mail failing · ${d.mail.label}` : `E-mail ready · ${d.mail.label}`}</Badge>
            {d.mail.test_mode && <Badge tone="violet">Test mode · allow-list only</Badge>}
            <Badge tone={d.settings.auto_email ? 'brand' : 'gray'}>{d.settings.auto_email ? 'Sends on approval' : 'Manual sending'}</Badge>
          </div>
          {!d.mail.configured && <p className="text-[12.5px] text-muted">{d.mail.problem} Approvals still work; e-mails are recorded as failed and can be retried later. See docs/EMAIL_SETUP.md.</p>}
          {d.mail.auth_error && <Callout tone="red" title="Gmail authorisation problem - e-mails are failing" data-testid="mail-auth-error">{d.mail.auth_error} <span className="block text-[12px] opacity-80">Detected {fmtDateTime(d.mail.auth_error_at)}. Approvals still work; use Retry after fixing it.</span></Callout>}
          {d.mail.configured && <Button size="sm" variant="ghost" icon={ShieldCheck} loading={checking} onClick={check} data-testid="mail-check">Check connection (sends nothing)</Button>}
          <p className="text-[12.5px] text-muted">Next IDs: <span className="font-mono text-fg">{d.next_ids.employee}</span> (employees) · <span className="font-mono text-fg">{d.next_ids.intern}</span> (interns). The ID is also the username.</p>
        </>}
      </CardBody>
      {d && <DeliverySettings open={open} data={d} onClose={() => setOpen(false)} onSaved={(x) => { s.setData(x); setOpen(false) }} />}
    </Card>
  )
}

function DeliverySettings({ open, data, onClose, onSaved }) {
  const [v, setV] = useState(null)
  const [busy, setBusy] = useState(false)
  const [to, setTo] = useState('')
  const [testing, setTesting] = useState(false)
  useEffect(() => { if (open) setV(structuredClone(data.settings)) }, [open, data])
  if (!open || !v) return <Dialog open={false} onClose={onClose} />
  const fmt = (aud, k) => (e) => setV((x) => ({ ...x, id_formats: { ...x.id_formats, [aud]: { ...x.id_formats[aud], [k]: k === 'prefix' ? e.target.value.toUpperCase() : Number(e.target.value) } } }))
  const example = (aud) => { const f = v.id_formats[aud]; return `${f.prefix}${String(f.start || 1).padStart(f.digits || 4, '0')}` }
  const save = async () => {
    setBusy(true)
    try { onSaved(await api('/api/onboarding/settings', { method: 'PUT', body: v })); toast.success('Delivery settings saved') } catch (e) { toast.error(errText(e)) } finally { setBusy(false) }
  }
  const test = async () => {
    setTesting(true)
    try { const r = await api('/api/onboarding/test-email', { method: 'POST', body: { to } }); toast.success(`Test e-mail sent via ${r.provider}`) } catch (e) { toast.error(errText(e)) } finally { setTesting(false) }
  }
  return (
    <Dialog open onClose={onClose} size="lg" title="Onboarding delivery settings" icon={Settings2}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button onClick={save} loading={busy}>Save settings</Button></>}>
      <div className="space-y-5">
        <div className="space-y-3">
          <p className="text-[13px] font-semibold">ID formats</p>
          {['employee', 'intern'].map((aud) => (
            <div key={aud} className="grid grid-cols-3 gap-3">
              <Field label={`${aud === 'employee' ? 'Employee' : 'Intern'} prefix`}><Input value={v.id_formats[aud].prefix} onChange={fmt(aud, 'prefix')} maxLength={16} className="font-mono" /></Field>
              <Field label="Start at"><Input type="number" min={1} value={v.id_formats[aud].start} onChange={fmt(aud, 'start')} /></Field>
              <Field label="Digits" hint={`e.g. ${example(aud)}`}><Input type="number" min={3} max={8} value={v.id_formats[aud].digits} onChange={fmt(aud, 'digits')} /></Field>
            </div>
          ))}
          <p className="text-[12px] text-muted">Changes apply to new IDs only; existing IDs, usernames and QR codes never change. Numbers already in use are skipped automatically. Next now: {data.next_ids.employee} / {data.next_ids.intern}.</p>
          <Switch checked={v.username_from_id} onChange={(x) => setV({ ...v, username_from_id: x })} label="Use the ID as the username" description="e.g. username aisemp1001 (sign-in is not case-sensitive)." />
        </div>
        <div className="space-y-3 border-t border-line pt-4">
          <p className="text-[13px] font-semibold">Credentials</p>
          <Field label="How people get their password">
            <Select value={v.credential_method} onChange={(e) => setV({ ...v, credential_method: e.target.value })}>
              <option value="activation">Secure activation link by e-mail (recommended)</option>
              <option value="temporary_password">Temporary password shown to the admin once</option>
            </Select>
          </Field>
          <Field label="Activation link valid for (hours)" hint="1-336 hours. Each link works once."><Input type="number" min={1} max={336} value={v.activation_hours} onChange={(e) => setV({ ...v, activation_hours: Number(e.target.value) })} /></Field>
          <Switch checked={v.auto_email} onChange={(x) => setV({ ...v, auto_email: x })} label="E-mail automatically after approval" description="Approval never waits for or depends on the e-mail; failures can be retried." />
        </div>
        <div className="space-y-2 border-t border-line pt-4">
          <p className="text-[13px] font-semibold">E-mail service</p>
          <div className="flex flex-wrap gap-2"><Badge tone={data.mail.configured ? 'green' : 'amber'} dot>{data.mail.configured ? data.mail.label : 'Not set up'}</Badge>{data.mail.sender && <Badge>From {data.mail.sender}</Badge>}{data.mail.test_mode && <Badge tone="violet">Test mode</Badge>}</div>
          {data.mail.problem && <p className="text-[12.5px] text-muted">{data.mail.problem}</p>}
          {data.mail.test_mode && <Callout tone="violet" icon={ShieldCheck}>Test mode: e-mails go only to the authorised addresses in MAIL_ALLOWED_RECIPIENTS ({data.mail.allowed_recipients?.join(', ')}). Other people are recorded as failed and can be retried after you remove the allow-list.</Callout>}
          <div className="flex gap-2"><Input type="email" placeholder="Authorised test address" value={to} onChange={(e) => setTo(e.target.value)} /><Button variant="secondary" icon={Send} loading={testing} disabled={!to} onClick={test}>Send test</Button></div>
          <p className="text-[12px] text-faint">The sender, Gmail authorisation and the allow-list are server settings (environment variables) - see docs/EMAIL_SETUP.md. Secrets are never shown here.</p>
        </div>
      </div>
    </Dialog>
  )
}

/* ------------------------------------------------------------------ approved people with delivery status */
export function ApprovedPeople({ form, onOpen }) {
  const people = useApi(`/api/onboarding/forms/${form.id}/people`, { interval: 5000 })
  const [picked, setPicked] = useState(() => new Set())
  const [busy, setBusy] = useState(false)
  const [history, setHistory] = useState(false)
  const act = useAccountActions()
  const confirm = useConfirm()
  const rows = people.data || []
  const who = form.audience === 'intern' ? 'intern' : 'employee'
  const notSent = rows.filter((p) => p.user_id && p.email && (!p.email_delivery || p.email_delivery.status === 'failed'))
  const reload = () => people.reload(true)
  const chosen = rows.filter((p) => picked.has(p.submission_id))
  const inFlight = (p) => ['pending', 'sending'].includes(p.email_delivery?.status)

  const send = async (ids, { resend = false, label } = {}) => {
    if (!ids.length) return 0
    const r = await api('/api/onboarding/send', { method: 'POST', body: { submission_ids: ids, resend } })
    const skipped = r.results.filter((x) => x.status === 'skipped')
    if (r.queued) toast.success(`${r.queued} e-mail${r.queued === 1 ? '' : 's'} ${resend ? 'resent' : 'queued'}${label ? ` (${label})` : ''}`, { description: r.mail?.configured ? 'Status updates below.' : 'E-mail is not set up yet, so they will be recorded as failed.' })
    if (skipped.length) toast.warning(`${skipped.length} skipped`, { description: skipped.slice(0, 3).map((x) => x.message).join(' · ') })
    return r.queued
  }
  const bulk = async (ids, label) => {
    setBusy(true)
    try { await send(ids, { label }); setPicked(new Set()); reload() } catch (e) { toast.error(errText(e)) } finally { setBusy(false) }
  }
  // E-mail the selection: never-sent / failed people go first; anyone whose e-mail is being sent right now is left
  // out; people who already received it are resent only after an explicit confirmation.
  const emailSelected = async () => {
    const usable = chosen.filter((p) => p.user_id && p.email)
    const sending = usable.filter(inFlight)
    const sent = usable.filter((p) => p.email_delivery?.status === 'sent')
    const fresh = usable.filter((p) => !inFlight(p) && p.email_delivery?.status !== 'sent')
    const noMail = chosen.length - usable.length
    if (sending.length) toast.info(`${sending.length} left out: their e-mail is being sent right now.`)
    if (noMail) toast.info(`${noMail} left out: no e-mail address or account.`)
    setBusy(true)
    try {
      await send(fresh.map((p) => p.submission_id))
      if (sent.length && await confirm({
        title: `Resend to ${sent.length} ${sent.length === 1 ? 'person' : 'people'} who already received it?`,
        description: `${sent.slice(0, 5).map((p) => p.full_name).join(', ')}${sent.length > 5 ? ` and ${sent.length - 5} more` : ''} already received the welcome e-mail. Resending includes a new activation link for accounts that are not active yet; older links stop working.`,
        confirmLabel: `Resend ${sent.length}`,
      })) await send(sent.map((p) => p.submission_id), { resend: true })
      if (!fresh.length && !sent.length && !sending.length && !noMail) toast.info('Nothing to send.')
      setPicked(new Set()); reload()
    } catch (e) { toast.error(errText(e)) } finally { setBusy(false) }
  }
  const exportSelected = (kind) => {
    const ids = chosen.map((p) => p.submission_id).join(',')
    const name = `${who}-${kind === 'qr' ? 'qr-codes' : 'id-cards'}-selected-${chosen.length}.zip`
    return download(`/api/collect/forms/${form.id}/exports/${kind}.zip?ids=${ids}`, name).catch((e) => toast.error(errText(e)))
  }
  const after = (p) => p.then(reload)

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-subtle/50 px-3 py-2 text-[12.5px]" data-testid="delivery-bar">
        <span className="tabular text-muted" data-testid="selected-count">{picked.size ? `${picked.size} of ${rows.filter((p) => p.user_id).length} selected` : 'None selected'}</span>
        {picked.size > 0 && <Button size="sm" variant="ghost" icon={X} onClick={() => setPicked(new Set())} data-testid="clear-selection">Clear</Button>}
        <Button size="sm" icon={Mail} disabled={!picked.size} loading={busy} onClick={emailSelected} data-testid="email-selected">E-mail selected</Button>
        <Button size="sm" variant="secondary" icon={IdIcon} disabled={!picked.size} onClick={() => exportSelected('id-cards')} data-testid="cards-selected">ID cards</Button>
        <Button size="sm" variant="secondary" icon={QrCode} disabled={!picked.size} onClick={() => exportSelected('qr')} data-testid="qr-selected">QR codes</Button>
        <span className="mx-1 hidden h-5 w-px bg-line sm:block" />
        <Button size="sm" variant="secondary" icon={Send} disabled={!notSent.length} loading={busy} onClick={() => bulk(notSent.filter((p) => !inFlight(p)).map((p) => p.submission_id), 'not sent or failed')} data-testid="email-unsent">E-mail all not sent / failed ({notSent.length})</Button>
        <Button size="sm" variant="ghost" icon={History} onClick={() => setHistory(true)} data-testid="delivery-history-btn">Delivery history</Button>
      </div>
      <DataTable rows={rows} loading={people.loading} pageSize={10} rowKey={(p) => p.submission_id} onRowClick={(p) => onOpen(p.submission_id)}
        searchKeys={['full_name', 'email', 'code', 'username']} searchPlaceholder="Search name, e-mail or ID…"
        selection={{ selected: picked, onChange: setPicked, selectable: (p) => !!p.user_id, label: (p) => p.full_name }}
        empty={<div className="py-10 text-center text-sm text-muted">No approved people yet.</div>}
        columns={[
          { key: 'full_name', header: 'Name', cell: (p) => <span><span className="font-medium">{p.full_name}</span><span className="block text-[12px] text-muted">{p.email || 'No e-mail'}</span></span> },
          { key: 'code', header: 'ID / username', cell: (p) => <span className="font-mono text-[12px]">{p.code}<span className="block text-muted">{p.username}</span></span> },
          { key: 'activation', header: 'Account', sortValue: (p) => p.activation.status, cell: (p) => <ActivationBadge status={p.activation.status} /> },
          { key: 'email', header: 'E-mail', sortValue: (p) => p.email_delivery?.status || '', cell: (p) => (
            <span className="space-y-0.5"><DeliveryBadge d={p.email_delivery} />
              {p.email_delivery?.status === 'sent' && <span className="block text-[11px] text-muted">{fmtDateTime(p.email_delivery.sent_at)}</span>}
              {p.email_delivery?.status === 'failed' && <span className="block max-w-[220px] truncate text-[11px] text-rose-600 dark:text-rose-400" title={p.email_delivery.error}>{p.email_delivery.error}</span>}
            </span>) },
          { key: 'actions', header: '', sortable: false, className: 'w-44', cell: (p) => !p.user_id ? null : (
            <div className="flex items-center justify-end gap-1" onClick={(e) => e.stopPropagation()}>
              {p.email_delivery?.status === 'failed'
                ? <Button size="sm" variant="secondary" icon={RotateCcw} onClick={() => after(act.retry(p.email_delivery.id))}>Retry</Button>
                : <Button size="sm" variant="secondary" icon={Mail} disabled={!p.email || ['pending', 'sending'].includes(p.email_delivery?.status)} onClick={() => after(act.send(p.user_id, p.full_name))} data-testid={`send-${p.submission_id}`}>{p.email_delivery?.status === 'sent' ? 'Resend' : 'Send'}</Button>}
              <ActionMenu label={`Account actions for ${p.full_name}`} items={[
                { label: 'Copy account details', icon: ClipboardCopy, onSelect: () => act.copyDetails({ full_name: p.full_name, kind: form.audience, code: p.code, username: p.username }) },
                { label: 'Credential slip (PDF)', icon: FileText, onSelect: () => act.slip(p.user_id, fileBase(p)) },
                { label: 'ID card (PDF)', icon: IdIcon, onSelect: () => act.card(p.user_id, fileBase(p)) },
                { label: 'Copy activation link', icon: Link2, hidden: !['link_sent', 'link_expired', 'no_link'].includes(p.activation.status), onSelect: () => after(act.copyLink(p.user_id)) },
                { label: 'New temporary password', icon: KeyRound, onSelect: () => act.tempPassword(p.user_id, p.full_name).then(reload) },
              ]} />
            </div>) },
        ]} />
      <DeliveryHistory open={history} formId={form.id} onClose={() => setHistory(false)} />
      {act.dialog}
    </>
  )
}

function DeliveryHistory({ open, formId, onClose }) {
  const [status, setStatus] = useState('')
  const h = useApi(open ? '/api/onboarding/deliveries' : null, { enabled: open, params: { form_id: formId, status: status || undefined }, interval: open ? 5000 : undefined })
  const act = useAccountActions()
  if (!open) return <Dialog open={false} onClose={onClose} />
  return (
    <Dialog open onClose={onClose} size="lg" title="E-mail delivery history" icon={History} description="Every welcome e-mail for this form. Links and passwords are never stored here.">
      <div className="space-y-3">
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-44"><option value="">All statuses</option><option value="sent">Sent</option><option value="failed">Failed</option><option value="pending">Pending</option><option value="sending">Sending</option></Select>
        {!h.data ? <div className="flex justify-center py-6"><Spinner /></div> : !h.data.length ? <p className="py-6 text-center text-[13px] text-muted">No e-mails yet.</p> : (
          <ul className="max-h-[60vh] divide-y divide-line overflow-auto rounded-xl border border-line text-[12.5px]" data-testid="history-list">
            {h.data.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-2 px-3 py-2">
                <DeliveryBadge d={d} />
                <span className="font-medium">{d.full_name}</span>
                <span className="text-muted">{d.recipient} · {KIND[d.kind] || d.kind} · {fmtDateTime(d.sent_at || d.created_at)} · {d.requested_by}{d.attempts > 1 ? ` · ${d.attempts} attempts` : ''}</span>
                {d.status === 'failed' && <Button size="sm" variant="ghost" icon={RotateCcw} className="ml-auto" onClick={() => act.retry(d.id).then(() => h.reload(true))}>Retry</Button>}
                {d.error && <p className="w-full text-rose-600 dark:text-rose-400">{d.error}</p>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Dialog>
  )
}
