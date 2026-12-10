import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { CheckCircle2, KeyRound, LogIn, ShieldAlert, ShieldCheck } from 'lucide-react'
import { api } from '../../lib/api'
import { fmtDateTime } from '../../lib/utils'
import { passwordIssues } from '../../components/accounts'
import { Button, Callout, Card, CardBody, Field, Input, Spinner } from '../../components/ui/primitives'
import { Wordmark } from '../../components/Brand'

/**
 * Account activation from the welcome e-mail: /activate#<token>.
 * The token travels in the URL fragment (never sent to a server or written to its logs); it is posted to the API
 * in the request body and removed from the address bar straight away. Links are single use and expire.
 */
export default function Activate() {
  const [token] = useState(() => decodeURIComponent((window.location.hash || '').replace(/^#/, '')).trim())
  const [info, setInfo] = useState(null)
  const [error, setError] = useState(null)
  const [f, setF] = useState({ next: '', confirm: '' })
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(null)

  useEffect(() => {
    document.title = 'Activate your account · QR IntelliScan'
    if (window.location.hash) window.history.replaceState(null, '', window.location.pathname)
    if (!token) { setError('This activation link is incomplete. Open the link from your welcome e-mail again.'); return }
    api('/api/auth/activation/check', { method: 'POST', body: { token } }).then(setInfo).catch((e) => setError(e.message))
  }, [token])

  const issues = f.next ? passwordIssues(f.next, info?.username) : []
  const mismatch = f.confirm && f.confirm !== f.next
  const save = async (e) => {
    e.preventDefault()
    if (issues.length || mismatch || !f.next) return
    setBusy(true)
    try { setDone(await api('/api/auth/activate', { method: 'POST', body: { token, password: f.next } })) } catch (err) { setError(err.message) } finally { setBusy(false) }
  }

  return (
    <div className="grid min-h-dvh place-items-center bg-canvas px-4 py-10">
      <div className="w-full max-w-md">
        <div className="mb-6 flex justify-center"><Wordmark /></div>
        <Card>
          <CardBody className="space-y-4" data-testid="activate-page">
            {done ? (
              <div className="space-y-4 text-center" data-testid="activate-done">
                <CheckCircle2 className="mx-auto size-12 text-emerald-500" />
                <div><h1 className="text-lg font-semibold tracking-tight">Your account is active</h1>
                  <p className="mt-1 text-sm text-muted">Sign in with your username <span className="font-mono font-medium text-fg">{done.username}</span> and the password you just chose.</p></div>
                <Link to="/login"><Button className="w-full" icon={LogIn}>Go to sign in</Button></Link>
              </div>
            ) : error ? (
              <div className="space-y-4">
                <Callout tone="red" icon={ShieldAlert} title="This link cannot be used">{error}</Callout>
                <p className="text-[13px] text-muted">Activation links work once and expire. Ask your administrator to send a new one. If you have already activated your account, just sign in.</p>
                <Link to="/login"><Button variant="secondary" className="w-full" icon={LogIn}>Go to sign in</Button></Link>
              </div>
            ) : !info ? (
              <div className="flex justify-center py-10"><Spinner /></div>
            ) : (
              <>
                <div className="flex items-start gap-3">
                  <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand-50 text-brand-600 dark:bg-brand-500/15 dark:text-brand-300"><KeyRound className="size-5" /></span>
                  <div>
                    <h1 className="text-lg font-semibold tracking-tight">Activate your account</h1>
                    <p className="text-sm text-muted">Welcome, {info.full_name.split(' ')[0]}! Choose your own password to finish setting up your account.</p>
                  </div>
                </div>
                <div className="divide-y divide-line rounded-xl border border-line text-[13px]">
                  {[['ID', info.code], ['Username', info.username], ['Link valid until', fmtDateTime(info.expires_at)]].filter(([, v]) => v).map(([k, v]) => (
                    <div key={k} className="flex justify-between gap-3 px-3 py-2"><span className="text-muted">{k}</span><span className="font-mono font-medium">{v}</span></div>
                  ))}
                </div>
                <form onSubmit={save} className="space-y-3">
                  <input type="text" name="username" autoComplete="username" value={info.username} readOnly hidden />
                  <Field label="New password" error={issues.length ? `Needs ${issues.join(', ')}` : undefined}>{(id) => <Input id={id} type="password" autoComplete="new-password" minLength={8} maxLength={128} value={f.next} onChange={(e) => setF({ ...f, next: e.target.value })} required />}</Field>
                  <Field label="Confirm new password" error={mismatch ? 'Passwords do not match' : undefined}>{(id) => <Input id={id} type="password" autoComplete="new-password" value={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.value })} required />}</Field>
                  <Button type="submit" className="w-full" loading={busy} disabled={!f.next || issues.length > 0 || !!mismatch || !f.confirm}>Activate account</Button>
                </form>
                <Callout tone="brand" icon={ShieldCheck}>This link works only once. Nobody - including your administrator - can see the password you choose.</Callout>
              </>
            )}
          </CardBody>
        </Card>
      </div>
    </div>
  )
}
