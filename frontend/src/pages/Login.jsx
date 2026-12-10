import { useState } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { motion } from 'framer-motion'
import { ArrowRight, Bot, CalendarCheck, ClipboardList, DoorOpen, Eye, EyeOff, LifeBuoy, Lock, Moon, ShieldCheck, Sun, User } from 'lucide-react'
import { useAuth, useConfig, useTheme } from '../lib/auth'
import { Button, Callout, Field, Input } from '../components/ui/primitives'
import { Wordmark } from '../components/Brand'
import { roleLabel } from '../lib/utils'
import { SignInHelp } from '../components/SignInHelp'

const FEATURES = [
  { icon: ShieldCheck, title: 'Verified digital identity', text: 'Permanent employee QR IDs that always show live company information.' },
  { icon: CalendarCheck, title: 'Geofenced QR attendance', text: 'Three daily checkpoints validated with server time and office GPS.' },
  { icon: ClipboardList, title: 'AI-generated assessments', text: 'Generate, review and run QR-answered quizzes with live analytics.' },
  { icon: DoorOpen, title: 'Smart meeting rooms', text: 'Scan the door QR to see availability and book without conflicts.' },
]

const DEMO = ['admin', 'employee', 'trainer', 'student']

export default function Login() {
  const { user, login } = useAuth()
  const config = useConfig()
  const { theme, toggle } = useTheme()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [help, setHelp] = useState(false)
  const next = params.get('next') && params.get('next').startsWith('/') ? params.get('next') : '/'

  if (user) return <Navigate to={next} replace />

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await login(username.trim(), password)
      navigate(next, { replace: true })
    } catch (err) {
      setError(err.message)
    } finally { setBusy(false) }
  }

  const isDev = config.environment && config.environment !== 'production'
  const deepLink = next !== '/'

  return (
    <div className="grid min-h-dvh lg:grid-cols-[1.05fr_1fr]">
      {/* Brand panel */}
      <div className="relative hidden overflow-hidden bg-navy-950 text-white lg:flex lg:flex-col">
        <div className="pointer-events-none absolute inset-0 opacity-60" style={{ backgroundImage: 'radial-gradient(ellipse 60% 50% at 80% 0%, rgb(79 70 229 / .35), transparent), radial-gradient(ellipse 50% 40% at 0% 100%, rgb(99 102 241 / .18), transparent)' }} />
        <div className="pointer-events-none absolute inset-0 opacity-[0.07]" style={{ backgroundImage: 'linear-gradient(#fff 1px, transparent 1px), linear-gradient(90deg, #fff 1px, transparent 1px)', backgroundSize: '44px 44px', maskImage: 'radial-gradient(ellipse at center, black 30%, transparent 75%)' }} />
        <div className="relative flex items-center gap-2.5 p-10">
          <Wordmark variant="dark" logoClass="h-11" />
        </div>
        <div className="relative my-auto max-w-xl px-10 xl:px-14">
          <motion.h1 initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="text-[34px] font-semibold leading-[1.15] tracking-tight">
            One QR platform for identity, attendance, learning and workspaces.
          </motion.h1>
          <p className="mt-4 text-[15px] text-navy-300">AI-powered QR encoding and decoding for the modern enterprise — secure by design and built for real-world use.</p>
          <div className="mt-10 grid gap-3 sm:grid-cols-2">
            {FEATURES.map((f, i) => (
              <motion.div key={f.title} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.1 + i * 0.07 }}
                className="rounded-xl border border-white/10 bg-white/[0.04] p-4 backdrop-blur-sm">
                <f.icon className="size-5 text-brand-300" />
                <p className="mt-3 text-sm font-semibold">{f.title}</p>
                <p className="mt-1 text-[13px] leading-relaxed text-navy-300">{f.text}</p>
              </motion.div>
            ))}
          </div>
        </div>
        <div className="relative flex items-center gap-2 p-10 text-xs text-navy-400">
          <Bot className="size-4" /> AI runs on your configured provider — Ollama, Gemini or OpenAI.
        </div>
      </div>

      {/* Form */}
      <div className="relative flex flex-col bg-canvas">
        <div className="flex items-center justify-between p-6 lg:justify-end">
          <Wordmark className="lg:hidden" sub={false} />
          <Button variant="ghost" size="icon-sm" onClick={toggle} aria-label="Toggle theme">{theme === 'dark' ? <Sun className="size-4" /> : <Moon className="size-4" />}</Button>
        </div>
        <div className="flex flex-1 items-center justify-center px-6 pb-16">
          <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-[380px]">
            <h2 className="text-2xl font-semibold tracking-tight">Welcome back</h2>
            <p className="mt-1.5 text-[13.5px] text-muted">Sign in to your workspace to continue.</p>

            {deepLink && (
              <Callout tone="brand" className="mt-5" title="Sign in to continue">You scanned a QR code. You'll be taken straight to it after signing in.</Callout>
            )}

            <form onSubmit={submit} className="mt-6 space-y-4">
              <Field label="Username">
                {(id) => <Input id={id} icon={User} autoComplete="username" autoCapitalize="none" value={username} onChange={(e) => setUsername(e.target.value)} required placeholder="e.g. admin" className="h-10" />}
              </Field>
              <Field label="Password">
                {(id) => (
                  <div className="relative">
                    <Input id={id} icon={Lock} type={show ? 'text' : 'password'} autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required placeholder="••••••••" className="h-10 pr-10" />
                    <button type="button" onClick={() => setShow((s) => !s)} className="absolute right-3 top-1/2 -translate-y-1/2 text-faint hover:text-fg" aria-label="Show password">{show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}</button>
                  </div>
                )}
              </Field>
              {error && <motion.p initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="rounded-lg bg-rose-50 px-3 py-2 text-[13px] text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{error}</motion.p>}
              <Button type="submit" size="lg" className="w-full" loading={busy}>Sign in <ArrowRight className="size-4" /></Button>
            </form>
            <button type="button" onClick={() => setHelp(true)} className="mx-auto mt-4 flex items-center gap-1.5 text-[13px] text-muted transition hover:text-brand-600 dark:hover:text-brand-400"><LifeBuoy className="size-4" />Need help signing in?</button>
            <SignInHelp open={help} onClose={() => setHelp(false)} />
            <nav className="mt-8 flex items-center justify-center gap-4 text-[12px] text-faint" aria-label="Legal" data-testid="legal-links">
              <Link to="/privacy" className="hover:text-fg hover:underline">Privacy Policy</Link>
              <span aria-hidden="true">·</span>
              <Link to="/terms" className="hover:text-fg hover:underline">Terms of Service</Link>
            </nav>

            {isDev && (
              <div className="mt-8">
                <div className="flex items-center gap-3 text-[11px] font-medium uppercase tracking-wider text-faint"><span className="h-px flex-1 bg-line" />Demo accounts · development only<span className="h-px flex-1 bg-line" /></div>
                <div className="mt-3 grid grid-cols-2 gap-2">
                  {DEMO.map((u) => (
                    <button key={u} type="button" onClick={() => { setUsername(u); setPassword('Demo12345') }}
                      className="rounded-lg border border-line bg-surface px-3 py-2 text-left shadow-card transition hover:border-brand-300 hover:bg-brand-50/40 dark:hover:bg-brand-500/5">
                      <p className="text-[13px] font-medium">{roleLabel[u]}</p>
                      <p className="font-mono text-[11px] text-muted">{u} / Demo12345</p>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </motion.div>
        </div>
      </div>
    </div>
  )
}
