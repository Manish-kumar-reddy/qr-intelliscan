import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import {
  BookOpen, Bot, CheckCircle2, ChevronDown, ClipboardList, Headset, Inbox, Lightbulb, LifeBuoy, MessageSquarePlus, Search,
  Send, Sparkles, ThumbsDown, ThumbsUp, Ticket, Wrench, Bell, CheckCheck,
} from 'lucide-react'
import { toast } from 'sonner'
import { useAuth } from '../lib/auth'
import { api } from '../lib/api'
import { useApi, useDebounced } from '../lib/hooks'
import { cn, fmtDateTime, relativeTime } from '../lib/utils'
import { Badge, Button, Card, CardBody, CardHeader, EmptyState, ErrorState, Field, Input, PageHeader, Select, Skeleton, Tabs, Textarea } from '../components/ui/primitives'
import { NewTicketForm, PriorityBadge, Stars, TEAM_LABEL, TicketStatus, useSupportMeta } from '../components/support'

const SUGGESTIONS = {
  employee: ['My attendance scan says the window is closed', 'GPS location is not accepted', 'How do I download my ID card?', 'I forgot my password'],
  student: ['The answer QR code does not scan', 'My assessment timer ended before I finished', 'Why is my answer marked wrong?', 'I forgot my password'],
  trainer: ['How do I start a live assessment?', 'Students cannot scan my QR codes', 'How do I book a meeting room?', 'How do I export results?'],
  admin: ['Google Sheets import fails', 'An employee cannot check in', 'How do I create a Technical Support account?', 'Gemini says quota exceeded'],
  tech_support: ['The server returns error 500', 'Gemini quota exceeded', 'Database is locked', 'How do I restart the monitor?'],
}

export default function Help() {
  const { user } = useAuth()
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') || 'assistant'
  const setTab = (t) => setParams((p) => { const n = new URLSearchParams(p); n.set('tab', t); ['subject', 'description', 'category'].forEach((k) => n.delete(k)); return n }, { replace: true })
  const staff = ['admin', 'trainer', 'tech_support'].includes(user.role)
  return (
    <div>
      <PageHeader eyebrow="Help & Support" title="How can we help?" description="Ask the AI Support Assistant, browse guides, or raise a ticket. Your conversation stays private to you and support staff."
        actions={staff && <Button variant="secondary" icon={Headset} onClick={() => (window.location.href = '/support')}>Support desk</Button>} />
      <div className="scrollbar-thin -mx-1 mb-5 overflow-x-auto px-1">
        <Tabs value={tab} onChange={setTab} items={[
          { value: 'assistant', label: 'AI assistant', icon: Bot },
          { value: 'new', label: 'Raise a ticket', icon: MessageSquarePlus },
          { value: 'tickets', label: 'My tickets', icon: Ticket },
          { value: 'guides', label: 'Guides & FAQ', icon: BookOpen },
          { value: 'feedback', label: 'Feedback', icon: Lightbulb },
          { value: 'notifications', label: 'Notifications', icon: Bell },
        ]} />
      </div>
      {tab === 'assistant' && <Assistant onTicket={() => setTab('new')} />}
      {tab === 'new' && <NewTicketTab params={params} />}
      {tab === 'tickets' && <MyTickets />}
      {tab === 'guides' && <Guides />}
      {tab === 'feedback' && <FeedbackTab />}
      {tab === 'notifications' && <NotificationsTab />}
    </div>
  )
}

/* ===================================================================== assistant */
function Assistant() {
  const { user } = useAuth()
  const [msgs, setMsgs] = useState([])                 // {role, content, reply?, verdict?}
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [draft, setDraft] = useState(null)
  const endRef = useRef(null)
  const inputRef = useRef(null)

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [msgs, busy, draft])

  const ask = async (text) => {
    const q = (text ?? input).trim()
    if (!q || busy) return
    const history = [...msgs, { role: 'user', content: q }]
    setMsgs(history); setInput(''); setDraft(null); setBusy(true)
    try {
      const r = await api('/api/help/assistant', { method: 'POST', body: {
        messages: history.slice(-12).map((m) => ({ role: m.role, content: m.content.slice(0, 2000) })),
        page: sessionStorage.getItem('qris-last-page'),
      } })
      const content = [r.explanation, ...(r.steps || []).map((s, i) => `${i + 1}. ${s}`), r.follow_up_question].filter(Boolean).join('\n')
      setMsgs((m) => [...m, { role: 'assistant', content, reply: r }])
    } catch (e) {
      setMsgs((m) => [...m, { role: 'assistant', content: e.message, error: true }])
    } finally { setBusy(false); setTimeout(() => inputRef.current?.focus(), 50) }
  }

  const verdict = (i, solved) => {
    setMsgs((m) => m.map((x, j) => (j === i ? { ...x, verdict: solved ? 'solved' : 'not_solved' } : x)))
    if (solved) toast.success('Great - glad that solved it!')
    else setDraft(msgs[i].reply?.ticket_draft || { subject: msgs.find((m) => m.role === 'user')?.content.slice(0, 150) || 'Help needed', description: msgs.filter((m) => m.role === 'user').map((m) => `• ${m.content}`).join('\n') })
  }

  return (
    <div className="grid gap-5 xl:grid-cols-[1fr_320px]">
      <Card className="flex min-h-[520px] flex-col">
        <div className="flex items-center gap-3 border-b border-line px-5 py-3.5">
          <div className="grid size-9 place-items-center rounded-xl bg-gradient-to-br from-brand-500 to-violet-500 text-white shadow-sm"><Sparkles className="size-4.5" /></div>
          <div className="min-w-0">
            <p className="text-sm font-semibold">AI Support Assistant</p>
            <p className="text-xs text-muted">Answers from the QR IntelliScan guides, using Gemini's free tier or the local AI when available.</p>
          </div>
        </div>
        <div className="scrollbar-thin flex-1 space-y-4 overflow-y-auto p-5" aria-live="polite">
          {!msgs.length && (
            <div className="mx-auto max-w-lg py-6 text-center">
              <Bot className="mx-auto size-10 text-brand-500" />
              <p className="mt-3 font-medium">Describe your problem in your own words</p>
              <p className="mt-1 text-[13px] text-muted">For example the message you saw, or what you were trying to do. Do not type passwords or personal details.</p>
              <div className="mt-5 flex flex-wrap justify-center gap-2">
                {(SUGGESTIONS[user.role] || SUGGESTIONS.employee).map((s) => (
                  <button key={s} type="button" onClick={() => ask(s)} className="rounded-full border border-line bg-surface px-3 py-1.5 text-[13px] shadow-card transition hover:border-brand-300 hover:text-brand-700 dark:hover:text-brand-300">{s}</button>
                ))}
              </div>
            </div>
          )}
          {msgs.map((m, i) => m.role === 'user' ? (
            <div key={i} className="flex justify-end"><p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-brand-600 px-4 py-2.5 text-[13.5px] text-white">{m.content}</p></div>
          ) : (
            <AssistantBubble key={i} m={m} onVerdict={(s) => verdict(i, s)} last={i === msgs.length - 1} />
          ))}
          {busy && <div className="flex items-center gap-2 text-[13px] text-muted"><span className="flex gap-1">{[0, 1, 2].map((d) => <span key={d} className="size-1.5 animate-bounce rounded-full bg-brand-500" style={{ animationDelay: `${d * 120}ms` }} />)}</span>Looking into it…</div>}
          {draft && (
            <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="rounded-xl border border-brand-200 bg-brand-50/40 p-4 dark:border-brand-400/20 dark:bg-brand-500/5">
              <p className="mb-1 flex items-center gap-2 text-sm font-semibold"><Ticket className="size-4" />Raise a ticket</p>
              <p className="mb-4 text-[13px] text-muted">I prepared this from our conversation. Check and edit it - nothing is sent until you press <b>Send ticket</b>.</p>
              <NewTicketForm compact source="assistant" initial={{ subject: draft.subject, description: draft.description, category: draft.category || '', module: draft.module || '', priority: '' }} onCancel={() => setDraft(null)} />
            </motion.div>
          )}
          <div ref={endRef} />
        </div>
        <form onSubmit={(e) => { e.preventDefault(); ask() }} className="flex items-end gap-2 border-t border-line p-3">
          <label htmlFor="assistant-input" className="sr-only">Your question</label>
          <Textarea id="assistant-input" ref={inputRef} value={input} onChange={(e) => setInput(e.target.value)} maxLength={2000} rows={1}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask() } }}
            placeholder="Type your question… (Enter to send, Shift+Enter for a new line)" className="min-h-[40px] resize-none" />
          <Button type="submit" icon={Send} loading={busy} disabled={!input.trim()} aria-label="Send">Send</Button>
        </form>
      </Card>
      <div className="space-y-4">
        <Card><CardBody className="space-y-3 text-[13px]">
          <p className="font-semibold">How the assistant works</p>
          <ul className="space-y-2 text-muted">
            <li className="flex gap-2"><CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-500" />Answers from this app's own guides and documentation.</li>
            <li className="flex gap-2"><CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-500" />Personal data, GPS and passwords are removed before anything is sent to Gemini.</li>
            <li className="flex gap-2"><CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-500" />If Gemini is busy or unavailable, you get the built-in guide instead.</li>
            <li className="flex gap-2"><CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-500" />It cannot change attendance, marks or accounts. A person does that through a ticket.</li>
          </ul>
        </CardBody></Card>
        <RecentTicketsCard />
      </div>
    </div>
  )
}

function AssistantBubble({ m, onVerdict, last }) {
  const r = m.reply
  if (!r) return <div className="max-w-[90%] rounded-2xl rounded-bl-md border border-rose-200 bg-rose-50 px-4 py-2.5 text-[13.5px] text-rose-800 dark:border-rose-400/20 dark:bg-rose-500/10 dark:text-rose-200">{m.content}</div>
  return (
    <div className="max-w-[92%] space-y-3 rounded-2xl rounded-bl-md border border-line bg-subtle/60 px-4 py-3.5 text-[13.5px]">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone="brand">{r.module_label}</Badge>
        <Badge tone={r.source === 'guides' ? 'gray' : 'violet'}>{r.source === 'gemini' ? `Gemini · ${r.model}` : r.source === 'ollama' ? `Local AI · ${r.model}` : r.source === 'guides' ? 'Built-in guides' : `${r.source} · ${r.model}`}</Badge>
        {r.confidence && <Badge tone={r.confidence === 'high' ? 'green' : r.confidence === 'medium' ? 'sky' : 'amber'}>{r.confidence} confidence</Badge>}
      </div>
      <p className="leading-relaxed">{r.explanation}</p>
      {r.error_codes?.length > 0 && (
        <div className="space-y-1">{r.error_codes.map((c) => <p key={c.code} className="text-[13px]"><span className="rounded bg-surface px-1.5 py-0.5 font-mono text-xs ring-1 ring-line">{c.code}</span> <span className="text-muted">{c.meaning}</span></p>)}</div>
      )}
      {r.steps?.length > 0 && (
        <ol className="space-y-1.5">
          {r.steps.map((s, i) => <li key={i} className="flex gap-2.5"><span className="grid size-5 shrink-0 place-items-center rounded-full bg-brand-600 text-[11px] font-semibold text-white">{i + 1}</span><span className="leading-relaxed">{s}</span></li>)}
        </ol>
      )}
      {r.follow_up_question && <p className="italic text-muted">{r.follow_up_question}</p>}
      {r.articles?.length > 0 && <p className="text-xs text-muted">Based on: {r.articles.map((a) => a.title).join(' · ')}</p>}
      {r.notes?.length > 0 && <p className="text-xs text-faint">{r.notes.join(' ')}</p>}
      {r.needs_human && <p className="text-xs font-medium text-amber-700 dark:text-amber-300">This usually needs a support person - raise a ticket if the steps don't help.</p>}
      {last && !m.verdict && (
        <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
          <span className="text-[13px] font-medium">Did this solve your problem?</span>
          <Button size="sm" variant="secondary" icon={ThumbsUp} onClick={() => onVerdict(true)}>Yes, solved</Button>
          <Button size="sm" variant="secondary" icon={ThumbsDown} onClick={() => onVerdict(false)}>No, I still need help</Button>
        </div>
      )}
      {m.verdict === 'solved' && <p className="flex items-center gap-1.5 border-t border-line pt-3 text-[13px] text-emerald-700 dark:text-emerald-300"><CheckCircle2 className="size-4" />Marked as solved.</p>}
    </div>
  )
}

function RecentTicketsCard() {
  const { data } = useApi('/api/support/tickets', { params: { scope: 'mine' } })
  const open = (data || []).filter((t) => !['closed'].includes(t.status)).slice(0, 4)
  return (
    <Card>
      <CardHeader title="My open tickets" icon={Ticket} />
      <CardBody className="pt-3">
        {!open.length ? <p className="text-[13px] text-muted">No open tickets.</p> : (
          <ul className="space-y-2">{open.map((t) => (
            <li key={t.id}><Link to={`/help/tickets/${t.id}`} className="block rounded-lg border border-line p-2.5 transition hover:border-brand-300">
              <p className="truncate text-[13px] font-medium">{t.subject}</p>
              <div className="mt-1 flex items-center gap-2 text-xs text-muted"><span className="font-mono">{t.number}</span><TicketStatus status={t.status} /></div>
            </Link></li>
          ))}</ul>
        )}
      </CardBody>
    </Card>
  )
}

/* ===================================================================== new ticket */
function NewTicketTab({ params }) {
  const initial = useMemo(() => ({ subject: params.get('subject') || '', description: params.get('description') || '', category: params.get('category') || '' }), [params])
  return (
    <div className="grid gap-5 xl:grid-cols-[1fr_320px]">
      <Card><CardHeader title="Raise a support ticket" description="It goes to the right person automatically. You can follow it under My tickets." icon={MessageSquarePlus} />
        <CardBody><NewTicketForm initial={initial} /></CardBody></Card>
      <Card><CardBody className="space-y-3 text-[13px]">
        <p className="font-semibold">Who handles what</p>
        <dl className="space-y-2.5 text-muted">
          <div><dt className="font-medium text-fg">Administrators</dt><dd>Accounts, passwords, employee details, attendance corrections, meeting rooms.</dd></div>
          <div><dt className="font-medium text-fg">Trainers</dt><dd>Questions about an assessment they created.</dd></div>
          <div><dt className="font-medium text-fg">Technical Support</dt><dd>Bugs, crashes, server and integration errors. Administrators handle these when no Technical Support account exists.</dd></div>
          <div><dt className="font-medium text-fg">AI Support Assistant</dt><dd>General "how do I…" questions are answered first; an administrator takes over if you still need help.</dd></div>
        </dl>
      </CardBody></Card>
    </div>
  )
}

/* ===================================================================== my tickets */
function MyTickets() {
  const navigate = useNavigate()
  const [status, setStatus] = useState('')
  const { data, loading, error, reload } = useApi('/api/support/tickets', { params: { scope: 'mine', status }, interval: 30000 })
  if (error) return <ErrorState error={error} onRetry={reload} />
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-3.5">
        <p className="text-sm font-semibold">My tickets</p>
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-44" aria-label="Filter by status">
          <option value="">All statuses</option><option value="active">Not resolved yet</option><option value="waiting_user">Waiting for me</option>
          <option value="resolved">Resolved</option><option value="closed">Closed</option>
        </Select>
      </div>
      {loading && !data ? <div className="space-y-2 p-5">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-14 w-full" />)}</div>
        : !data?.length ? <EmptyState icon={Inbox} title="No tickets" description="When you raise a ticket it appears here with every reply." action={<Button icon={MessageSquarePlus} onClick={() => navigate('/help?tab=new')}>Raise a ticket</Button>} />
          : (
            <ul className="divide-y divide-line">
              {data.map((t) => (
                <li key={t.id}><Link to={`/help/tickets/${t.id}`} className="flex flex-col gap-2 px-5 py-3.5 transition hover:bg-subtle/60 sm:flex-row sm:items-center">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[13.5px] font-medium">{t.subject}</p>
                    <p className="mt-0.5 text-xs text-muted"><span className="font-mono">{t.number}</span> · {t.category_label} · {t.assignee ? t.assignee.name : TEAM_LABEL[t.team]} · updated {relativeTime(t.updated_at)}</p>
                  </div>
                  <div className="flex items-center gap-2">{t.status === 'waiting_user' && <Badge tone="amber">Your reply needed</Badge>}<PriorityBadge priority={t.priority} /><TicketStatus status={t.status} /></div>
                </Link></li>
              ))}
            </ul>
          )}
    </Card>
  )
}

/* ===================================================================== guides & FAQ */
const KIND = { faq: { label: 'FAQ', icon: LifeBuoy, tone: 'sky' }, guide: { label: 'Guide', icon: BookOpen, tone: 'brand' }, troubleshooting: { label: 'Troubleshooting', icon: Wrench, tone: 'amber' } }

function Guides() {
  const [q, setQ] = useState('')
  const [module, setModule] = useState('')
  const dq = useDebounced(q, 300)
  const { data, loading, error, reload } = useApi('/api/help/articles', { params: { q: dq || undefined } })
  const { data: codes } = useApi('/api/help/error-codes')
  const [open, setOpen] = useState(null)
  const modules = useMemo(() => [...new Map((data || []).map((a) => [a.module, a.module_label])).entries()], [data])
  const rows = (data || []).filter((a) => !module || a.module === module)
  if (error) return <ErrorState error={error} onRetry={reload} />
  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row">
        <Input icon={Search} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search guides, e.g. “GPS”, “timer”, “Google Sheets”" aria-label="Search help articles" className="h-10" />
        <Select value={module} onChange={(e) => setModule(e.target.value)} className="h-10 sm:w-56" aria-label="Filter by topic">
          <option value="">All topics</option>{modules.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </Select>
      </div>
      {loading && !data ? <div className="space-y-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14 w-full" />)}</div>
        : !rows.length ? <Card><EmptyState icon={Search} title="Nothing matched" description="Try other words, or ask the AI assistant." /></Card>
          : (
            <Card className="divide-y divide-line">
              {rows.map((a) => {
                const K = KIND[a.kind] || KIND.faq
                const isOpen = open === a.id
                return (
                  <div key={a.id}>
                    <button type="button" onClick={() => setOpen(isOpen ? null : a.id)} aria-expanded={isOpen} className="flex w-full items-start gap-3 px-5 py-3.5 text-left transition hover:bg-subtle/60">
                      <K.icon className="mt-0.5 size-4 shrink-0 text-muted" />
                      <span className="min-w-0 flex-1">
                        <span className="block text-[13.5px] font-medium">{a.title}</span>
                        <span className="mt-0.5 flex flex-wrap gap-1.5"><Badge tone={K.tone}>{K.label}</Badge><Badge>{a.module_label}</Badge></span>
                      </span>
                      <ChevronDown className={cn('mt-0.5 size-4 shrink-0 text-faint transition', isOpen && 'rotate-180')} />
                    </button>
                    <AnimatePresence initial={false}>
                      {isOpen && (
                        <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
                          <div className="space-y-3 px-5 pb-4 pl-12 text-[13.5px]">
                            <p className="leading-relaxed text-muted">{a.summary}</p>
                            {a.steps.length > 0 && <ol className="list-decimal space-y-1 pl-5">{a.steps.map((s, i) => <li key={i} className="leading-relaxed">{s}</li>)}</ol>}
                          </div>
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>
                )
              })}
            </Card>
          )}
      {codes && Object.keys(codes).length > 0 && !dq && (
        <Card>
          <CardHeader title="Error messages explained" description="Codes you may see in the app, in plain language." icon={ClipboardList} />
          <CardBody className="grid gap-2 sm:grid-cols-2">
            {Object.entries(codes).map(([c, v]) => (
              <div key={c} className="rounded-lg border border-line p-3 text-[13px]"><p className="font-mono text-xs font-semibold">{c}</p><p className="mt-1 text-muted">{v.meaning}</p></div>
            ))}
          </CardBody>
        </Card>
      )}
    </div>
  )
}

/* ===================================================================== feedback */
const FB_STATUS = { new: { label: 'Received', tone: 'gray' }, reviewed: { label: 'Reviewed', tone: 'sky' }, planned: { label: 'Planned', tone: 'violet' }, done: { label: 'Done', tone: 'green' }, declined: { label: 'Declined', tone: 'red' } }

function FeedbackTab() {
  const meta = useSupportMeta()
  const { data, reload } = useApi('/api/support/feedback/mine')
  const [f, setF] = useState({ kind: 'feedback', module: 'general', rating: 0, message: '' })
  const [busy, setBusy] = useState(false)
  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      await api('/api/support/feedback', { method: 'POST', body: { ...f, rating: f.kind === 'feedback' && f.rating ? f.rating : null } })
      toast.success(f.kind === 'feature' ? 'Feature request sent - thank you!' : 'Feedback sent - thank you!')
      setF({ kind: f.kind, module: 'general', rating: 0, message: '' }); reload(true)
    } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <Card><CardHeader title="Share feedback or request a feature" description="Administrators review every message." icon={Lightbulb} />
        <CardBody>
          <form onSubmit={submit} className="space-y-4">
            <Tabs value={f.kind} onChange={(k) => setF({ ...f, kind: k })} items={[{ value: 'feedback', label: 'Feedback' }, { value: 'feature', label: 'Feature request' }]} />
            <Field label="About">{(id) => <Select id={id} value={f.module} onChange={(e) => setF({ ...f, module: e.target.value })}>{meta && Object.entries(meta.modules).filter(([k]) => !['backend', 'database', 'storage', 'monitoring', 'frontend'].includes(k)).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
            {f.kind === 'feedback' && <Field label="How happy are you with it? (optional)"><Stars value={f.rating} onChange={(r) => setF({ ...f, rating: r })} label="Your rating" /></Field>}
            <Field label={f.kind === 'feature' ? 'What would you like the app to do?' : 'Your feedback'} required>{(id) => <Textarea id={id} value={f.message} onChange={(e) => setF({ ...f, message: e.target.value })} minLength={5} maxLength={3000} required rows={5} />}</Field>
            <div className="flex justify-end"><Button type="submit" icon={Send} loading={busy}>Send</Button></div>
          </form>
        </CardBody>
      </Card>
      <Card><CardHeader title="What I sent" icon={MessageSquarePlus} />
        <CardBody className="pt-3">
          {!data?.length ? <p className="text-[13px] text-muted">Nothing yet.</p> : (
            <ul className="space-y-2.5">{data.map((x) => (
              <li key={x.id} className="rounded-lg border border-line p-3 text-[13px]">
                <div className="flex flex-wrap items-center gap-1.5"><Badge tone={x.kind === 'feature' ? 'violet' : 'brand'}>{x.kind === 'feature' ? 'Feature request' : 'Feedback'}</Badge><Badge>{x.module_label}</Badge><Badge tone={FB_STATUS[x.status]?.tone}>{FB_STATUS[x.status]?.label || x.status}</Badge>{x.rating && <Stars value={x.rating} size="sm" />}<span className="ml-auto text-xs text-faint">{fmtDateTime(x.created_at)}</span></div>
                <p className="mt-2 whitespace-pre-wrap">{x.message}</p>
                {x.admin_note && <p className="mt-2 rounded-md bg-subtle px-2.5 py-1.5 text-xs"><span className="font-medium">Administrator: </span>{x.admin_note}</p>}
              </li>
            ))}</ul>
          )}
        </CardBody>
      </Card>
    </div>
  )
}

/* ===================================================================== notifications */
function NotificationsTab() {
  const navigate = useNavigate()
  const { data, loading, reload } = useApi('/api/support/notifications', { params: { limit: 100 } })
  const markAll = async () => { await api('/api/support/notifications/read', { method: 'POST', body: { all: true } }); reload(true) }
  const open = async (n) => { if (!n.read) await api('/api/support/notifications/read', { method: 'POST', body: { ids: [n.id] } }).catch(() => {}); if (n.link) navigate(n.link); else reload(true) }
  return (
    <Card>
      <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
        <div><p className="text-sm font-semibold">Notifications</p><p className="text-xs text-muted">Shown inside the app only - no e-mail or SMS is sent.</p></div>
        {data?.some((n) => !n.read) && <Button variant="secondary" size="sm" icon={CheckCheck} onClick={markAll}>Mark all read</Button>}
      </div>
      {loading && !data ? <div className="space-y-2 p-5">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-12 w-full" />)}</div>
        : !data?.length ? <EmptyState icon={Bell} title="No notifications" description="Ticket replies, status changes and alerts appear here." />
          : <ul className="divide-y divide-line">{data.map((n) => (
            <li key={n.id}><button type="button" onClick={() => open(n)} className={cn('flex w-full gap-3 px-5 py-3 text-left hover:bg-subtle/60', !n.read && 'bg-brand-50/40 dark:bg-brand-500/5')}>
              <span className={cn('mt-1.5 size-2 shrink-0 rounded-full', n.read ? 'bg-line' : 'bg-brand-500')} />
              <span className="min-w-0 flex-1"><span className="block text-[13.5px] font-medium">{n.title}</span>{n.body && <span className="block text-[13px] text-muted">{n.body}</span>}</span>
              <span className="shrink-0 text-xs text-faint">{relativeTime(n.created_at)}</span>
            </button></li>
          ))}</ul>}
    </Card>
  )
}
