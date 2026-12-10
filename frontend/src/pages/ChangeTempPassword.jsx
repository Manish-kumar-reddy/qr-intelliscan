import { useState } from 'react'
import { KeyRound, LogOut, ShieldCheck } from 'lucide-react'
import { toast } from 'sonner'
import { api, tokenStore } from '../lib/api'
import { useAuth } from '../lib/auth'
import { passwordIssues } from '../components/accounts'
import { Button, Callout, Card, CardBody, Field, Input } from '../components/ui/primitives'
import { Wordmark } from '../components/Brand'

/** Shown instead of the app until a temporary (onboarding) password has been replaced. */
export default function ChangeTempPassword() {
  const { user, refresh, logout } = useAuth()
  const [f, setF] = useState({ current: '', next: '', confirm: '' })
  const [busy, setBusy] = useState(false)
  const issues = f.next ? passwordIssues(f.next, user.username) : []
  const mismatch = f.confirm && f.confirm !== f.next
  const save = async (e) => {
    e.preventDefault()
    if (issues.length || mismatch) return
    setBusy(true)
    try {
      const r = await api('/api/auth/change-password', { method: 'POST', body: { current_password: f.current, new_password: f.next } })
      if (r.access_token) tokenStore.set(r.access_token)
      toast.success('Password changed', { description: 'Welcome to QR IntelliScan.' })
      await refresh()
    } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }
  return (
    <div className="grid min-h-dvh place-items-center bg-canvas px-4 py-10">
      <div className="w-full max-w-md">
        <div className="mb-6 flex justify-center"><Wordmark /></div>
        <Card>
          <CardBody className="space-y-4">
            <div className="flex items-start gap-3">
              <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand-50 text-brand-600 dark:bg-brand-500/15 dark:text-brand-300"><KeyRound className="size-5" /></span>
              <div>
                <h1 className="text-lg font-semibold tracking-tight">Set your own password</h1>
                <p className="text-sm text-muted">Hi {user.full_name.split(' ')[0]} — your account was created with a temporary password. Choose a new one to continue.</p>
              </div>
            </div>
            <Callout tone="brand" icon={ShieldCheck}>Signed in as <span className="font-mono">{user.username}</span>. Your administrator cannot see the password you choose.</Callout>
            <form onSubmit={save} className="space-y-3">
              <Field label="Temporary password">{(id) => <Input id={id} type="password" autoComplete="current-password" value={f.current} onChange={(e) => setF({ ...f, current: e.target.value })} required />}</Field>
              <Field label="New password" error={issues.length ? `Needs ${issues.join(', ')}` : undefined}>{(id) => <Input id={id} type="password" autoComplete="new-password" minLength={8} value={f.next} onChange={(e) => setF({ ...f, next: e.target.value })} required />}</Field>
              <Field label="Confirm new password" error={mismatch ? 'Passwords do not match' : undefined}>{(id) => <Input id={id} type="password" autoComplete="new-password" value={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.value })} required />}</Field>
              <Button type="submit" className="w-full" loading={busy} disabled={!f.current || !f.next || issues.length > 0 || !!mismatch}>Save and continue</Button>
            </form>
            <button type="button" onClick={logout} className="mx-auto flex items-center gap-1.5 text-[13px] text-muted hover:text-fg"><LogOut className="size-3.5" />Sign out</button>
          </CardBody>
        </Card>
      </div>
    </div>
  )
}
