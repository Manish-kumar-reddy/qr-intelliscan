import { useState } from 'react'
import { KeyRound, Moon, Sun, UserCog } from 'lucide-react'
import { toast } from 'sonner'
import { api, tokenStore } from '../lib/api'
import { useAuth, useTheme } from '../lib/auth'
import { fmtDateTime, roleLabel } from '../lib/utils'
import { Avatar, Badge, Button, Card, CardBody, CardHeader, Field, Input, KeyValue, PageHeader, Tabs } from '../components/ui/primitives'

export default function Account() {
  const { user } = useAuth()
  const { theme, toggle } = useTheme()
  const [f, setF] = useState({ current_password: '', new_password: '', confirm: '' })
  const [busy, setBusy] = useState(false)
  const save = async (e) => {
    e.preventDefault()
    if (f.new_password !== f.confirm) { toast.error('New passwords do not match'); return }
    setBusy(true)
    try { const r = await api('/api/auth/change-password', { method: 'POST', body: { current_password: f.current_password, new_password: f.new_password } }); if (r.access_token) tokenStore.set(r.access_token); toast.success('Password changed', { description: 'Other devices have been signed out.' }); setF({ current_password: '', new_password: '', confirm: '' }) } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader title="Account" description="Your profile, security and appearance preferences." />
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader title="Profile" icon={UserCog} />
          <CardBody>
            <div className="mb-4 flex items-center gap-3"><Avatar name={user.full_name} src={user.employee?.photo_url} size={48} /><div><p className="font-semibold">{user.full_name}</p><Badge tone="brand">{roleLabel[user.role]}</Badge></div></div>
            <div className="divide-y divide-line">
              <KeyValue label="Username">{user.username}</KeyValue>
              <KeyValue label="Email">{user.email}</KeyValue>
              {user.employee && <KeyValue label="Employee ID">{user.employee.employee_code}</KeyValue>}
              <KeyValue label="Last sign-in">{fmtDateTime(user.last_login_at)}</KeyValue>
            </div>
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Change password" icon={KeyRound} />
          <CardBody>
            <form onSubmit={save} className="space-y-3">
              <Field label="Current password">{(id) => <Input id={id} type="password" autoComplete="current-password" value={f.current_password} onChange={(e) => setF({ ...f, current_password: e.target.value })} required />}</Field>
              <Field label="New password" hint="At least 8 characters with letters and numbers">{(id) => <Input id={id} type="password" autoComplete="new-password" minLength={8} value={f.new_password} onChange={(e) => setF({ ...f, new_password: e.target.value })} required />}</Field>
              <Field label="Confirm new password">{(id) => <Input id={id} type="password" autoComplete="new-password" value={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.value })} required />}</Field>
              <Button type="submit" loading={busy}>Update password</Button>
            </form>
          </CardBody>
        </Card>
        <Card className="md:col-span-2">
          <CardHeader title="Appearance" />
          <CardBody><Tabs value={theme} onChange={(v) => v !== theme && toggle()} items={[{ value: 'light', label: 'Light', icon: Sun }, { value: 'dark', label: 'Dark', icon: Moon }]} /></CardBody>
        </Card>
      </div>
    </div>
  )
}
