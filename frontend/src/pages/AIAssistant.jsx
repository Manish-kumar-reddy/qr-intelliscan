import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { ArrowUp, Bot, Building2, Cpu, DoorOpen, Sparkles, User } from 'lucide-react'
import { api } from '../lib/api'
import { useApi } from '../lib/hooks'
import { cn, fmtPlainDate } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, PageHeader, Spinner, Textarea } from '../components/ui/primitives'
import { ProposalReview } from '../components/ProposalReview'
import { BookingDialog } from '../components/rooms'

const EXAMPLES = [
  { icon: Building2, text: 'Five new employees joined our company.' },
  { icon: Building2, text: 'We opened a new branch in Hyderabad.' },
  { icon: Building2, text: 'We are hiring ten Python developers.' },
  { icon: Building2, text: 'Add AI consulting to our services.' },
  { icon: DoorOpen, text: 'Find an available room for 10 people tomorrow from 2 PM to 3 PM.' },
  { icon: DoorOpen, text: 'I need a room with a projector for 6 people today at 4 PM for an hour.' },
]

/** Admin AI command centre. The model only interprets text; every change is previewed and requires approval. */
export default function AIAssistant() {
  const status = useApi('/api/ai/status')
  const rooms = useApi('/api/rooms')
  const [msgs, setMsgs] = useState([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [booking, setBooking] = useState(null)
  const endRef = useRef(null)
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [msgs, busy])

  const send = async (text = input) => {
    const t = text.trim()
    if (t.length < 3 || busy) return
    setInput('')
    setMsgs((m) => [...m, { role: 'user', text: t }])
    setBusy(true)
    try {
      const r = await api('/api/ai/assistant', { method: 'POST', body: { message: t } })
      setMsgs((m) => [...m, { role: 'ai', ...r }])
    } catch (e) {
      setMsgs((m) => [...m, { role: 'ai', intent: 'error', message: e.message }])
    } finally { setBusy(false) }
  }

  const ai = status.data
  return (
    <>
      <PageHeader title="AI Assistant" description="Update company information or find meeting rooms in plain English. The AI prepares structured actions — you approve before anything changes."
        actions={ai && <Badge tone={ai.configured ? 'green' : 'amber'} dot><Cpu className="size-3" />{ai.configured ? `${ai.provider} · ${ai.model}` : 'Not configured'}</Badge>} />
      {ai && !ai.configured && <Callout tone="amber" icon={Bot} title="AI provider not configured" className="mb-4">{ai.hint}</Callout>}

      <div className="grid gap-4 xl:grid-cols-[1fr_320px]">
        <Card className="flex min-h-[560px] flex-col">
          <div className="scrollbar-thin flex-1 space-y-5 overflow-y-auto p-5">
            {msgs.length === 0 && (
              <div className="flex flex-col items-center py-10 text-center">
                <div className="grid size-12 place-items-center rounded-2xl bg-brand-600 text-white shadow-lg shadow-brand-600/30"><Sparkles className="size-6" /></div>
                <h2 className="mt-4 text-lg font-semibold">How can I help?</h2>
                <p className="mt-1 max-w-md text-[13px] text-muted">I can prepare company profile updates (headcount, branches, services, hiring) and find rooms using live availability.</p>
                <div className="mt-6 grid w-full max-w-2xl gap-2 sm:grid-cols-2">
                  {EXAMPLES.map((e) => (
                    <button key={e.text} onClick={() => send(e.text)} className="flex items-start gap-2.5 rounded-xl border border-line p-3 text-left text-[13px] transition hover:border-brand-300 hover:bg-brand-50/40 dark:hover:bg-brand-500/5">
                      <e.icon className="mt-0.5 size-4 shrink-0 text-brand-600" />{e.text}
                    </button>
                  ))}
                </div>
              </div>
            )}
            <AnimatePresence initial={false}>
              {msgs.map((m, i) => (
                <motion.div key={i} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className={cn('flex gap-3', m.role === 'user' && 'flex-row-reverse')}>
                  <div className={cn('grid size-8 shrink-0 place-items-center rounded-full', m.role === 'user' ? 'bg-navy-900 text-white dark:bg-white dark:text-navy-950' : 'bg-brand-600 text-white')}>{m.role === 'user' ? <User className="size-4" /> : <Bot className="size-4" />}</div>
                  <div className={cn('min-w-0', m.role === 'user' ? 'max-w-[80%]' : 'flex-1')}>
                    {m.role === 'user' ? <div className="rounded-2xl rounded-tr-sm bg-navy-900 px-4 py-2.5 text-[13.5px] text-white dark:bg-subtle dark:text-fg">{m.text}</div> : <AIMessage m={m} onBook={setBooking} />}
                  </div>
                </motion.div>
              ))}
            </AnimatePresence>
            {busy && <div className="flex items-center gap-3 text-[13px] text-muted"><div className="grid size-8 place-items-center rounded-full bg-brand-600 text-white"><Bot className="size-4" /></div><Spinner className="size-4" />Interpreting your request…</div>}
            <div ref={endRef} />
          </div>
          <form onSubmit={(e) => { e.preventDefault(); send() }} className="border-t border-line p-3">
            <div className="relative">
              <Textarea value={input} onChange={(e) => setInput(e.target.value)} rows={2} placeholder="e.g. We opened a new branch in Pune and are hiring 3 data scientists"
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }} className="resize-none pr-14" />
              <Button type="submit" size="icon" className="absolute bottom-2.5 right-2.5" disabled={busy || input.trim().length < 3} aria-label="Send"><ArrowUp className="size-4" /></Button>
            </div>
            <p className="mt-1.5 text-[11px] text-faint">Enter to send · Shift+Enter for a new line · AI output is always reviewed before it is applied</p>
          </form>
        </Card>
        <div className="space-y-4">
          <Card>
            <CardHeader title="How it works" />
            <CardBody className="space-y-3 text-[13px] text-muted">
              <p><b className="text-fg">1. Interpret.</b> The configured model classifies your request and extracts structured data validated against a JSON schema.</p>
              <p><b className="text-fg">2. Preview.</b> Company changes are shown as a before/after diff. Room suggestions come from real database availability.</p>
              <p><b className="text-fg">3. Approve.</b> Nothing is saved until you click approve or confirm a booking. Every action is written to the audit log.</p>
            </CardBody>
          </Card>
          <Callout tone="gray" icon={Cpu}>Smaller local models (e.g. llama3.2 3B) are fast and free but can misread complex instructions. Review every preview; you can remove individual changes before approving.</Callout>
        </div>
      </div>
      <BookingDialog open={!!booking} initial={booking} rooms={rooms.data || []} onClose={() => setBooking(null)} onSaved={() => setBooking(null)} />
    </>
  )
}

function AIMessage({ m, onBook }) {
  const [done, setDone] = useState(null)
  if (m.intent === 'error') return <Callout tone="red" title="AI request failed">{m.message}</Callout>
  if (m.intent === 'other') return <div className="rounded-2xl rounded-tl-sm border border-line bg-surface px-4 py-2.5 text-[13.5px]">{m.message}</div>
  if (m.intent === 'company_update') {
    return (
      <div className="space-y-2">
        <p className="text-[13.5px]">I prepared these company profile changes. Review and approve to apply them — every employee QR profile updates instantly.</p>
        {done ? <Callout tone={done === 'applied' ? 'green' : 'gray'}>{done === 'applied' ? 'Changes applied to the company profile.' : 'Proposal discarded.'}</Callout> : <ProposalReview proposal={m.proposal} onDone={setDone} />}
      </div>
    )
  }
  const r = m.rooms
  const it = r.interpretation
  return (
    <div className="space-y-2">
      <p className="text-[13.5px]">Looking for <b>{it.attendees} {it.attendees === 1 ? 'person' : 'people'}</b> on <b>{fmtPlainDate(it.date, { weekday: 'long', day: 'numeric', month: 'short' })}</b>, <b>{it.start_time}–{it.end_time}</b>{it.facilities.length ? <> with {it.facilities.join(', ')}</> : null}.</p>
      {r.in_past && <Callout tone="amber">That time has already passed.</Callout>}
      {r.suggestions.length === 0 ? <Callout tone="gray">No suitable room is free at that time.{r.without_facilities.length ? ` ${r.without_facilities.length} room(s) are free if you drop the facility requirement.` : ''}</Callout> : (
        <div className="grid gap-2 sm:grid-cols-2">
          {r.suggestions.map((room) => (
            <div key={room.id} className="flex items-center justify-between gap-2 rounded-xl border border-line bg-surface p-3">
              <div><p className="text-[13px] font-semibold">{room.name}</p><p className="text-xs text-muted">{room.capacity} seats · Floor {room.floor} · {room.facilities.slice(0, 2).join(', ')}</p></div>
              <Button size="sm" disabled={r.in_past} onClick={() => onBook({ room_id: room.id, start_at: it.start_at, end_at: it.end_at, attendees: it.attendees, purpose: it.purpose || '' })}>Book</Button>
            </div>
          ))}
        </div>
      )}
      <p className="text-[11px] text-faint">{r.provider} · {r.model} · {(r.latency_ms / 1000).toFixed(1)} s · availability checked against the database</p>
    </div>
  )
}
