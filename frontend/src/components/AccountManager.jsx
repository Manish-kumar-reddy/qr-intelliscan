import { useCallback, useState } from 'react'
import { ClipboardCopy, Download, FileText, IdCard as IdIcon, KeyRound, Link2, Mail, RefreshCw, RotateCcw, ShieldCheck } from 'lucide-react'
import { toast } from 'sonner'
import { api, download, saveBlob } from '../lib/api'
import { useApi } from '../lib/hooks'
import { fmtDateTime } from '../lib/utils'
import { Badge, Button, Callout, Spinner } from './ui/primitives'
import { Dialog, useConfirm } from './ui/dialog'
import { copyText } from '../lib/clipboard'

/*
 * Permanent account management for an employee or student login (administrators only).
 * Passwords are stored only as hashes: nothing here can show an existing password. Viewing, copying or downloading
 * account details never changes the password; a new temporary password or activation link is created only when the
 * administrator explicitly asks for one.
 */

export const ACTIVATION = {
  active: { label: 'Active', tone: 'green' },
  temporary_password: { label: 'Temporary password', tone: 'amber' },
  link_sent: { label: 'Activation pending', tone: 'brand' },
  link_expired: { label: 'Link expired', tone: 'red' },
  no_link: { label: 'Not activated', tone: 'gray' },
  no_account: { label: 'No account', tone: 'gray' },
}
export const DELIVERY = {
  pending: { label: 'Pending', tone: 'amber' }, sending: { label: 'Sending', tone: 'amber' }, sent: { label: 'Sent', tone: 'green' },
  failed: { label: 'Failed', tone: 'red' }, cancelled: { label: 'Cancelled', tone: 'gray' },
}
const KIND = { auto: 'Automatic', manual: 'Sent by admin', resend: 'Resent', bulk: 'Bulk send', retry: 'Retry' }

export const errText = (e) => e?.message || 'Something went wrong'

export function ActivationBadge({ status }) {
  const a = ACTIVATION[status] || ACTIVATION.no_link
  return <Badge tone={a.tone} dot>{a.label}</Badge>
}

export function DeliveryBadge({ d, none = 'Not sent' }) {
  if (!d) return <Badge tone="gray">{none}</Badge>
  const s = DELIVERY[d.status] || { label: d.status, tone: 'gray' }
  return <Badge tone={s.tone} dot title={d.error || undefined}>{s.label}</Badge>
}

export const accountText = (a) => [
  `Name: ${a.full_name}`, `${a.kind === 'student' ? 'Student' : 'Employee'} ID: ${a.code}`, `Username: ${a.username}`,
  `Sign in: ${a.login_url || `${window.location.origin}/login`}`,
].join('\n')

/** Actions shared by the Employees menu, the employee drawer and the approved-submissions list. */
export function useAccountActions() {
  const confirm = useConfirm()
  const [issued, setIssued] = useState(null)

  const copyDetails = useCallback(async (a) => {
    (await copyText(accountText(a))) ? toast.success('Account details copied', { description: 'No password is included.' }) : toast.error('Copy failed')
  }, [])
  const slip = useCallback(async (uid, base = 'account') => {
    try { await download(`/api/onboarding/accounts/${uid}/credential-slip.pdf`, `${base}_credentials.pdf`) } catch (e) { toast.error(errText(e)) }
  }, [])
  const card = useCallback(async (uid, base = 'account') => {
    try { await download(`/api/onboarding/accounts/${uid}/id-card.pdf`, `${base}_ID-card.pdf`) } catch (e) { toast.error(errText(e)) }
  }, [])
  /** Send the welcome e-mail; asks before sending again when it was already sent. Resolves true when queued. */
  const send = useCallback(async (uid, name, { resend = false } = {}) => {
    try {
      const r = await api(`/api/onboarding/accounts/${uid}/send`, { method: 'POST', body: { resend } })
      if (!r.mail?.configured) toast.warning('E-mail queued, but e-mail delivery is not set up yet', { description: r.mail?.problem || 'It will be recorded as failed. Set up e-mail, then use Retry.' })
      else toast.success(`Sending the ID card and account details to ${name}`, { description: r.recipient })
      return true
    } catch (e) {
      if (e.data?.reason === 'already_sent') {
        const ok = await confirm({ title: `Send again to ${name}?`, description: `${e.message} A new activation link is included if the account is not active yet; older links stop working once it is sent.`, confirmLabel: 'Resend' })
        return ok ? send(uid, name, { resend: true }) : false
      }
      toast.error(errText(e))
      return false
    }
  }, [confirm])
  const copyLink = useCallback(async (uid) => {
    try {
      const r = await api(`/api/onboarding/accounts/${uid}/activation-link`, { method: 'POST' })
      ;(await copyText(r.link)) ? toast.success('Activation link copied', { description: `Single use · valid until ${fmtDateTime(r.expires_at)}. Share it only with this person.` }) : toast.error('Copy failed')
      return true
    } catch (e) { toast.error(errText(e)); return false }
  }, [])
  const tempPassword = useCallback((uid, name) => confirm({
    title: `Generate a new temporary password for ${name}?`, danger: true, confirmLabel: 'Generate password',
    description: 'Their current password and any unused activation links stop working and they are signed out everywhere. They must choose a new password at next sign-in. Use this only when they cannot sign in.',
    action: async () => { try { setIssued(await api(`/api/onboarding/accounts/${uid}/temporary-password`, { method: 'POST' })) } catch (e) { toast.error(errText(e)); throw e } },
  }), [confirm])
  const retry = useCallback(async (did) => {
    try { await api(`/api/onboarding/deliveries/${did}/retry`, { method: 'POST' }); toast.success('Retrying the e-mail'); return true } catch (e) { toast.error(errText(e)); return false }
  }, [])

  const dialog = <TempPasswordDialog issued={issued} onClose={() => setIssued(null)} />
  return { copyDetails, slip, card, send, copyLink, tempPassword, retry, dialog, issued }
}

/** One-time display of a newly generated temporary password, with its credential slip PDF. */
export function TempPasswordDialog({ issued, onClose }) {
  if (!issued) return null
  const text = `Username: ${issued.username}\nTemporary password: ${issued.temp_password}\nSign in: ${window.location.origin}/login`
  const pdf = () => {
    const bytes = Uint8Array.from(atob(issued.slip_pdf), (c) => c.charCodeAt(0))
    saveBlob(new Blob([bytes], { type: 'application/pdf' }), issued.slip_filename || 'credentials.pdf')
  }
  return (
    <Dialog open onClose={onClose} title="Temporary password generated" description={`${issued.full_name} · ${issued.code}`} icon={KeyRound}
      footer={<><Button variant="secondary" icon={ClipboardCopy} onClick={async () => (await copyText(text)) && toast.success('Copied')}>Copy</Button>
        <Button variant="secondary" icon={Download} onClick={pdf}>Credential slip (PDF)</Button><Button onClick={onClose}>Done</Button></>}>
      <div className="space-y-3">
        <div className="rounded-xl border border-line p-4 font-mono text-sm">
          <p><span className="text-muted">Username </span>{issued.username}</p>
          <p data-testid="issued-password"><span className="text-muted">Password </span>{issued.temp_password}</p>
        </div>
        <Callout tone="amber" icon={ShieldCheck}>Shown only now - it is stored only as a secure hash and cannot be displayed again. Deliver it privately. It expires {fmtDateTime(issued.expires_at)} and must be changed at first sign-in.</Callout>
      </div>
    </Dialog>
  )
}

/** Account card for a profile: details, status, actions and e-mail delivery history. */
export function AccountPanel({ userId, fileBase }) {
  const acc = useApi(userId ? `/api/onboarding/accounts/${userId}` : null, { enabled: !!userId, interval: 6000 })
  const act = useAccountActions()
  const [busy, setBusy] = useState(null)
  const a = acc.data
  if (!userId) return null
  if (!a) return <div className="flex justify-center rounded-xl border border-line p-6">{acc.error ? <p className="text-[13px] text-muted">{errText(acc.error)}</p> : <Spinner />}</div>
  const base = fileBase || `${a.code}_account`
  const run = async (key, fn) => { setBusy(key); try { await fn() } finally { setBusy(null); acc.reload(true) } }
  const pending = ['link_sent', 'link_expired', 'no_link'].includes(a.activation.status)
  const lastSent = a.deliveries.find((d) => d.status === 'sent')
  const open = a.deliveries.find((d) => d.status === 'pending' || d.status === 'sending')
  return (
    <div className="space-y-3 rounded-xl border border-line p-4" data-testid="account-panel">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[13px] font-semibold">Login account &amp; credentials</p>
        <ActivationBadge status={a.activation.status} />
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-[13px]">
        {[[a.kind === 'student' ? 'Student ID' : 'Employee ID', <span key="c" className="font-mono">{a.code}</span>], ['Username', <span key="u" className="font-mono" data-testid="account-username">{a.username}</span>],
          ['E-mail', a.email || '—'], ['Last sign-in', a.last_login_at ? fmtDateTime(a.last_login_at) : 'Never'],
          ...(a.activation.expires_at && a.activation.status !== 'active' ? [[a.activation.status === 'temporary_password' ? 'Password expires' : 'Link valid until', fmtDateTime(a.activation.expires_at)]] : [])].map(([k, v]) => (
          <div key={k} className="min-w-0"><dt className="text-xs text-muted">{k}</dt><dd className="break-words font-medium">{v}</dd></div>
        ))}
      </dl>
      {!a.is_active && <Callout tone="amber">This login is deactivated. Reactivate the person to send e-mails or reset the password.</Callout>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" icon={ClipboardCopy} onClick={() => act.copyDetails(a)}>Copy details</Button>
        <Button size="sm" variant="secondary" icon={FileText} loading={busy === 'slip'} onClick={() => run('slip', () => act.slip(a.user_id, base))}>Credential slip (PDF)</Button>
        <Button size="sm" variant="secondary" icon={IdIcon} loading={busy === 'card'} onClick={() => run('card', () => act.card(a.user_id, base))}>ID card (PDF)</Button>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" icon={Mail} disabled={!a.is_active || !a.email || !!open} loading={busy === 'send'} data-testid="account-send"
          onClick={() => run('send', () => act.send(a.user_id, a.full_name, { resend: false }))}>{lastSent ? 'Resend ID card & details' : 'E-mail ID card & details'}</Button>
        {pending && <Button size="sm" variant="secondary" icon={Link2} disabled={!a.is_active} loading={busy === 'link'} onClick={() => run('link', () => act.copyLink(a.user_id))}>Copy activation link</Button>}
        <Button size="sm" variant="ghost" icon={KeyRound} disabled={!a.is_active} onClick={() => act.tempPassword(a.user_id, a.full_name).then(() => acc.reload(true))}>New temporary password</Button>
      </div>
      {!a.mail?.configured && <p className="text-[12px] text-amber-700 dark:text-amber-300">E-mail delivery is not set up: {a.mail?.problem || 'see docs/EMAIL_SETUP.md'}.</p>}
      {pending && <p className="text-[12px] text-muted">Resending e-mails a fresh single-use activation link; the older link stops working once the new e-mail is sent.</p>}
      <div>
        <p className="mb-1.5 text-[12px] font-medium text-muted">E-mail delivery history</p>
        {!a.deliveries.length ? <p className="text-[12.5px] text-faint">Nothing sent yet.</p> : (
          <ul className="divide-y divide-line rounded-lg border border-line text-[12.5px]" data-testid="delivery-history">
            {a.deliveries.slice(0, 8).map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-2 px-3 py-2">
                <DeliveryBadge d={d} />
                <span className="text-muted">{KIND[d.kind] || d.kind} · {fmtDateTime(d.sent_at || d.created_at)}{d.requested_by && d.requested_by !== 'Automatic' ? ` · ${d.requested_by}` : ''}</span>
                {d.status === 'failed' && <Button size="sm" variant="ghost" icon={RotateCcw} className="ml-auto" disabled={!!open} onClick={() => run('retry', () => act.retry(d.id))}>Retry</Button>}
                {d.error && <p className="w-full text-[12px] text-rose-600 dark:text-rose-400">{d.error}</p>}
              </li>
            ))}
          </ul>
        )}
      </div>
      <button type="button" onClick={() => acc.reload()} className="flex items-center gap-1 text-[12px] text-muted hover:text-fg"><RefreshCw className="size-3" />Refresh</button>
      {act.dialog}
    </div>
  )
}
