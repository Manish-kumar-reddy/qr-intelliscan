import { useEffect, useState } from 'react'
import { CheckCircle2, ChevronDown, LifeBuoy, Send, ShieldCheck } from 'lucide-react'
import { api } from '../lib/api'
import { cn } from '../lib/utils'
import { Dialog } from './ui/dialog'
import { Button, Callout, Field, Input, Select, Tabs, Textarea } from './ui/primitives'

const ISSUES = { forgot_password: 'I forgot my password', temp_password_expired: 'My temporary password expired', locked_out: 'Locked out after too many attempts', account_deactivated: 'My account was deactivated', other: 'Something else' }

/** Sign-in page help: public FAQ (no account needed) and a request to the administrators. */
export function SignInHelp({ open, onClose }) {
  const [tab, setTab] = useState('faq')
  const [articles, setArticles] = useState(null)
  const [openId, setOpenId] = useState(null)
  const [f, setF] = useState({ name: '', username_or_email: '', contact: '', issue: 'forgot_password', message: '', website: '' })
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (open && !articles) api('/api/help/public').then((r) => setArticles(r.articles)).catch(() => setArticles([]))
  }, [open, articles])

  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    setBusy(true); setError('')
    try { const r = await api('/api/help/access-request', { method: 'POST', body: { ...f, contact: f.contact || null } }); setDone(r.message) } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  const close = () => { onClose(); setTimeout(() => { setDone(null); setTab('faq') }, 300) }

  return (
    <Dialog open={open} onClose={close} title="Need help signing in?" description="Answers to common sign-in problems, or ask an administrator." icon={LifeBuoy} size="lg">
      <Tabs value={tab} onChange={setTab} items={[{ value: 'faq', label: 'Common problems' }, { value: 'request', label: 'Contact an administrator' }]} className="mb-4" />
      {tab === 'faq' && (
        <div className="space-y-2">
          {articles === null ? <p className="text-[13px] text-muted">Loading…</p> : articles.map((a) => (
            <div key={a.id} className="rounded-lg border border-line">
              <button type="button" onClick={() => setOpenId(openId === a.id ? null : a.id)} aria-expanded={openId === a.id} className="flex w-full items-center gap-2 px-3 py-2.5 text-left text-[13.5px] font-medium hover:bg-subtle/60">
                {a.title}<ChevronDown className={cn('ml-auto size-4 shrink-0 text-faint transition', openId === a.id && 'rotate-180')} />
              </button>
              {openId === a.id && <div className="space-y-2 border-t border-line px-3 py-2.5 text-[13px]"><p className="text-muted">{a.summary}</p>{a.steps.length > 0 && <ol className="list-decimal space-y-1 pl-5">{a.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>}</div>}
            </div>
          ))}
          <p className="pt-2 text-[13px] text-muted">Still stuck? <button type="button" onClick={() => setTab('request')} className="font-medium text-brand-600 hover:underline dark:text-brand-400">Contact an administrator</button>.</p>
        </div>
      )}
      {tab === 'request' && (done ? (
        <div className="py-6 text-center">
          <CheckCircle2 className="mx-auto size-10 text-emerald-500" />
          <p className="mt-3 font-medium">Request sent</p>
          <p className="mx-auto mt-1 max-w-sm text-[13px] text-muted">{done}</p>
          <Button className="mt-5" variant="secondary" onClick={close}>Close</Button>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-3.5">
          <Callout tone="brand" icon={ShieldCheck}>Never type your password here. Administrators never need it, and nobody will ask you for it.</Callout>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Your name" required>{(id) => <Input id={id} value={f.name} onChange={set('name')} minLength={2} maxLength={120} required autoComplete="name" />}</Field>
            <Field label="Username or work e-mail" required>{(id) => <Input id={id} value={f.username_or_email} onChange={set('username_or_email')} minLength={2} maxLength={160} required autoComplete="username" />}</Field>
          </div>
          <Field label="What is the problem?" required>{(id) => <Select id={id} value={f.issue} onChange={set('issue')}>{Object.entries(ISSUES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
          <Field label="How can we reach you? (optional)" hint="e.g. your desk, team or work phone">{(id) => <Input id={id} value={f.contact} onChange={set('contact')} maxLength={160} />}</Field>
          <Field label="Anything else? (optional)">{(id) => <Textarea id={id} value={f.message} onChange={set('message')} maxLength={1500} rows={3} />}</Field>
          {/* Honeypot: hidden from people and screen readers; bots fill it in */}
          <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden"><label>Website<input tabIndex={-1} autoComplete="off" value={f.website} onChange={set('website')} /></label></div>
          {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-[13px] text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</p>}
          <div className="flex justify-end"><Button type="submit" icon={Send} loading={busy}>Send request</Button></div>
        </form>
      ))}
    </Dialog>
  )
}
