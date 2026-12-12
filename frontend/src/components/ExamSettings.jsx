import { QrCode, ShieldCheck, Smartphone, Timer } from 'lucide-react'
import { cn } from '../lib/utils'
import { Callout, Card, CardBody, CardHeader, Field, Input, Select, Switch } from './ui/primitives'

export const defaultSettings = (mode) => ({
  duration_min: 30, pass_pct: 40, marks: 1, negative_marks: 0, shuffle_questions: true, shuffle_options: true, allow_revisit: true, block_copy: true,
  fullscreen: false, mobile_only: false, auto_open: true, show_score: 'released', show_answers: true,
  security: mode === 'mobile' ? { mode: 'hybrid', limit: 3, count_focus_loss: false } : { mode: 'review', limit: null, count_focus_loss: false },
})

const MODES = [
  { value: 'qr', icon: QrCode, title: 'QR live assessment', text: 'Questions on the big screen. People scan the QR code beside their answer.' },
  { value: 'mobile', icon: Smartphone, title: 'Secure mobile assessment', text: 'Employees and interns take the whole exam on their phones.' },
]
export function ModePicker({ value, onChange }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2" role="radiogroup" aria-label="Assessment mode">
      {MODES.map((m) => (
        <button key={m.value} type="button" role="radio" aria-checked={value === m.value} onClick={() => onChange(m.value)} data-testid={`mode-${m.value}`}
          className={cn('flex gap-3 rounded-xl border-2 p-4 text-left transition', value === m.value ? 'border-brand-600 bg-brand-50/60 dark:bg-brand-500/10' : 'border-line hover:border-brand-300')}>
          <m.icon className="mt-0.5 size-5 shrink-0 text-brand-600 dark:text-brand-300" /><span><span className="block text-sm font-semibold">{m.title}</span><span className="mt-0.5 block text-[12.5px] text-muted">{m.text}</span></span>
        </button>))}
    </div>
  )
}

const SECURITY = [
  ['hybrid', 'Hybrid (recommended)', 'Warns the person, ends the exam at the limit, and alerts you so you can step in at any time.'],
  ['automatic', 'Automatic', 'Warns the person and ends the exam at the limit, without waiting for you.'],
  ['manual', 'Manual', 'Alerts you each time. Nothing happens to the person until you warn them or end their exam.'],
  ['review', 'Review later', 'Only records. Nobody is warned or alerted; you decide after the exam.'],
  ['off', 'No monitoring', 'Page switches are not recorded.'],
]
const PRESET = ['1', '2', '3', '5']

export function ExamSettings({ mode, value: s, onChange }) {
  const set = (patch) => onChange({ ...s, ...patch })
  const sec = s.security
  const setSec = (patch) => set({ security: { ...sec, ...patch } })
  const num = (key, props) => (id) => <Input id={id} type="number" inputMode="decimal" value={s[key]} onChange={(e) => set({ [key]: e.target.value === '' ? '' : Number(e.target.value) })} {...props} />
  const limit = sec.limit == null ? 'none' : PRESET.includes(String(sec.limit)) ? String(sec.limit) : 'custom'
  const n = sec.limit
  return (
    <>
      {mode === 'mobile' && (
        <Card>
          <CardHeader title="Exam settings" icon={Timer} />
          <CardBody className="space-y-5">
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Field label="Duration (minutes)">{num('duration_min', { min: 1, max: 600 })}</Field>
              <Field label="Pass mark (%)">{num('pass_pct', { min: 0, max: 100 })}</Field>
              <Field label="Marks per question">{num('marks', { min: 0.25, max: 100, step: 0.25 })}</Field>
              <Field label="Minus for wrong">{num('negative_marks', { min: 0, max: s.marks || 1, step: 0.25 })}</Field>
            </div>
            <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2">
              <Switch label="Shuffle questions" description="Each person gets a different order" checked={s.shuffle_questions} onChange={(v) => set({ shuffle_questions: v })} />
              <Switch label="Shuffle options" description="Options appear in a different order" checked={s.shuffle_options} onChange={(v) => set({ shuffle_options: v })} />
              <Switch label="Allow going back" description="Off: an answer is final after Next" checked={s.allow_revisit} onChange={(v) => set({ allow_revisit: v })} />
              <Switch label="Block copying" description="Turns off text selection and the context menu" checked={s.block_copy} onChange={(v) => set({ block_copy: v })} />
              <Switch label="Full screen" description="Not available in iPhone browsers; they are not blocked" checked={s.fullscreen} onChange={(v) => set({ fullscreen: v })} />
              <Switch label="Phones and tablets only" description="A simple check; a determined person can get around it" checked={s.mobile_only} onChange={(v) => set({ mobile_only: v })} />
              <Switch label="Show the score right after submitting" description="Correct answers still wait for your release" checked={s.show_score === 'immediate'} onChange={(v) => set({ show_score: v ? 'immediate' : 'released' })} />
              <Switch label="Include correct answers when releasing" description="Off: people only see their score" checked={s.show_answers} onChange={(v) => set({ show_answers: v })} />
            </div>
            <p className="text-xs text-muted">One attempt per person. For a retake, use “Run again” to create a new session.</p>
          </CardBody>
        </Card>
      )}
      <Card>
        <CardHeader title="Monitoring and start" icon={ShieldCheck} description={mode === 'qr' ? 'Applies while a participant’s scanner page is open' : undefined} />
        <CardBody className="space-y-5">
          <Switch label="Open automatically when it starts" description={mode === 'mobile' ? 'Assigned people who are signed in are taken to the exam page' : 'Assigned people who are signed in are taken to the scanner and the camera opens'} checked={s.auto_open} onChange={(v) => set({ auto_open: v })} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="When someone leaves the page" hint={SECURITY.find((x) => x[0] === sec.mode)?.[2]}>{(id) => <Select id={id} value={sec.mode} onChange={(e) => setSec({ mode: e.target.value, ...(e.target.value === 'off' ? { limit: null } : ['hybrid', 'automatic'].includes(e.target.value) && sec.limit == null ? { limit: 3 } : {}) })}>{SECURITY.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>}</Field>
            {sec.mode !== 'off' && (
              <Field label="Page-switch limit" hint={n == null ? 'Switches are recorded; nobody is ended automatically.' : ['hybrid', 'automatic'].includes(sec.mode) ? (n === 1 ? 'The first switch submits and locks the exam.' : `${n > 2 ? `Switch 1${n > 3 ? `–${n - 2}` : ''}: warning. ` : ''}Switch ${n - 1}: final warning. Switch ${n}: submitted and locked.`) : `You are shown clearly when someone reaches ${n}.`}>{(id) => (
                <div className="flex gap-2">
                  <Select id={id} value={limit} onChange={(e) => setSec({ limit: e.target.value === 'none' ? null : e.target.value === 'custom' ? 4 : Number(e.target.value) })}>
                    {PRESET.map((v) => <option key={v} value={v}>{v}</option>)}<option value="custom">Custom…</option><option value="none">Monitoring only</option>
                  </Select>
                  {limit === 'custom' && <Input type="number" aria-label="Custom limit" min={1} max={50} className="w-24" value={sec.limit} onChange={(e) => setSec({ limit: Math.min(50, Math.max(1, Number(e.target.value) || 1)) })} />}
                </div>)}</Field>)}
          </div>
          {sec.mode !== 'off' && <Switch label="Also count loss of focus" description="Weaker sign (split screen, a system pop-up). Recorded either way, but marked as suspected" checked={sec.count_focus_loss} onChange={(v) => setSec({ count_focus_loss: v })} />}
          {sec.mode !== 'off' && <Callout tone="gray">The browser reports that the page was hidden or left. It cannot tell a tab switch from another app or a locked screen, and never knows what was opened. A phone call can also cause it.</Callout>}
        </CardBody>
      </Card>
    </>
  )
}
