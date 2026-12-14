import { Camera, EyeOff, Grid2x2, QrCode, ScanLine, Shield, ShieldCheck, Smartphone, Timer, Video } from 'lucide-react'
import { cn } from '../lib/utils'
import { Callout, Card, CardBody, CardHeader, Field, Input, Select, Switch } from './ui/primitives'

export const defaultSettings = () => ({
  duration_min: 30, pass_pct: 40, marks: 1, negative_marks: 0, shuffle_questions: true, shuffle_options: true, allow_revisit: true, block_copy: true,
  fullscreen: true, mobile_only: false, auto_open: true, scanner: 'privacy', qr_format: 'single', show_score: 'released', show_answers: true,
  // Both kinds start with monitoring that warns and alerts. "Review later" never tells anybody during the assessment.
  security: { level: 'advanced', mode: 'hybrid', limit: 3, count_focus_loss: false, blackout: true },
  camera: { multi_face: true, no_face: true, multi_face_s: 4, no_face_s: 10, confidence: 0.6, cooldown_s: 30, grace_s: 10, max_warnings: 5, action: 'manual' },
})

const MODES = [
  { value: 'qr', icon: QrCode, title: 'QR live assessment', text: 'Questions on the big screen. People scan it with their phone and choose their answer.' },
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
const LEVELS = [
  { value: 'basic', icon: Shield, title: 'Basic', text: 'Records page switches and possible overlays. People can still use the rest of the website.' },
  { value: 'advanced', icon: ShieldCheck, title: 'Advanced', text: 'Basic, and assigned people stay inside the assessment until they finish or leave it.' },
  { value: 'proctored', icon: Video, title: 'Live AI proctoring', text: 'Advanced, with the live front camera for you and an automatic face check on the phone.', mobile: true },
]
const SCANNERS = [
  { value: 'privacy', icon: EyeOff, title: 'Privacy scanner (recommended)', text: 'The camera picture is never shown: black page, green marks and only the letters A, B, C… Question and answer texts stay on the big screen.' },
  { value: 'normal', icon: ScanLine, title: 'Normal scanner', text: 'Shows the live camera picture. Circle to Search and screenshots can read the big screen from it.' },
]
const FORMATS = [
  { value: 'single', icon: QrCode, title: 'Single QR per question (recommended)', text: 'One large code for each question. After scanning it, people choose A, B, C… on their phone. The code stays the same until the question ends.' },
  { value: 'multiple', icon: Grid2x2, title: 'Multiple QR per question', text: 'One code beside every answer. People scan the code of their answer. These codes can be printed.' },
]
const PRESET = ['1', '2', '3', '5']

export function ExamSettings({ mode, value: s, onChange }) {
  const set = (patch) => onChange({ ...s, ...patch })
  const sec = s.security
  const setSec = (patch) => set({ security: { ...sec, ...patch } })
  const level = sec.level || 'basic'
  const cam = s.camera || defaultSettings(mode).camera
  const setCam = (patch) => set({ camera: { ...cam, ...patch } })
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
              <Switch label="Phones and tablets only" description="A simple check; a determined person can get around it" checked={s.mobile_only} onChange={(v) => set({ mobile_only: v })} />
              <Switch label="Show the score right after submitting" description="Correct answers still wait for your release" checked={s.show_score === 'immediate'} onChange={(v) => set({ show_score: v ? 'immediate' : 'released' })} />
              <Switch label="Include correct answers when releasing" description="Off: people only see their score" checked={s.show_answers} onChange={(v) => set({ show_answers: v })} />
            </div>
            <p className="text-xs text-muted">One attempt per person. For a retake, use “Run again” to create a new session.</p>
          </CardBody>
        </Card>
      )}
      <Card>
        <CardHeader title="Monitoring and start" icon={ShieldCheck} description="What is watched, and what happens when something is noticed" />
        <CardBody className="space-y-5">
          <div className={cn('grid gap-3', mode === 'mobile' ? 'sm:grid-cols-3' : 'sm:grid-cols-2')} role="radiogroup" aria-label="Security level">
            {LEVELS.filter((l) => !l.mobile || mode === 'mobile').map((l) => (
              <button key={l.value} type="button" role="radio" aria-checked={level === l.value} onClick={() => setSec({ level: l.value })} data-testid={`level-${l.value}`}
                className={cn('rounded-xl border-2 p-3 text-left transition', level === l.value ? 'border-brand-600 bg-brand-50/60 dark:bg-brand-500/10' : 'border-line hover:border-brand-300')}>
                <span className="flex items-center gap-2 text-sm font-semibold"><l.icon className="size-4 text-brand-600 dark:text-brand-300" />{l.title}</span><span className="mt-1 block text-[12px] text-muted">{l.text}</span>
              </button>))}
          </div>
          {mode !== 'mobile' && (
            <div role="radiogroup" aria-label="QR codes">
              <p className="mb-2 text-[13px] font-medium">QR codes on the big screen</p>
              <div className="grid gap-3 sm:grid-cols-2">
                {FORMATS.map((x) => (
                  <button key={x.value} type="button" role="radio" aria-checked={(s.qr_format || 'multiple') === x.value} onClick={() => set({ qr_format: x.value })} data-testid={`format-${x.value}`}
                    className={cn('rounded-xl border-2 p-3 text-left transition', (s.qr_format || 'multiple') === x.value ? 'border-brand-600 bg-brand-50/60 dark:bg-brand-500/10' : 'border-line hover:border-brand-300')}>
                    <span className="flex items-center gap-2 text-sm font-semibold"><x.icon className="size-4 text-brand-600 dark:text-brand-300" />{x.title}</span><span className="mt-1 block text-[12px] text-muted">{x.text}</span>
                  </button>))}
              </div>
            </div>
          )}
          {mode !== 'mobile' && s.qr_format === 'single' && <p className="text-[13px] text-muted" data-testid="scanner-fixed"><b className="font-medium text-fg">The privacy scanner is always used</b> with this format: no camera picture, no question and no answer texts on the phone, only the letters.</p>}
          {mode !== 'mobile' && s.qr_format !== 'single' && (
            <div role="radiogroup" aria-label="Participant scanner">
              <p className="mb-2 text-[13px] font-medium">Scanner on the participant’s phone</p>
              <div className="grid gap-3 sm:grid-cols-2">
                {SCANNERS.map((x) => (
                  <button key={x.value} type="button" role="radio" aria-checked={(s.scanner || 'normal') === x.value} onClick={() => set({ scanner: x.value })} data-testid={`scanner-${x.value}`}
                    className={cn('rounded-xl border-2 p-3 text-left transition', (s.scanner || 'normal') === x.value ? 'border-brand-600 bg-brand-50/60 dark:bg-brand-500/10' : 'border-line hover:border-brand-300')}>
                    <span className="flex items-center gap-2 text-sm font-semibold"><x.icon className="size-4 text-brand-600 dark:text-brand-300" />{x.title}</span><span className="mt-1 block text-[12px] text-muted">{x.text}</span>
                  </button>))}
              </div>
            </div>
          )}
          {level === 'basic'
            ? <Switch label="Full screen" description="Leaving it hides the content and is recorded. Browsers without full screen (most iPhones) are let in, and you can see it" checked={s.fullscreen} onChange={(v) => set({ fullscreen: v })} />
            : <p className="text-[13px] text-muted" data-testid="fullscreen-required"><b className="font-medium text-fg">Full screen is required</b> at this level. Leaving it hides the content at once and counts like a page switch. Browsers without full screen (most iPhones) are let in, and you can see it in the person’s history.</p>}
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
          {sec.mode !== 'off' && <Switch label="Also count loss of focus" description="Off: a lost focus or a much smaller page is a suspected overlay with its own count and a warning. On: it also counts as a page switch" checked={sec.count_focus_loss} onChange={(v) => setSec({ count_focus_loss: v })} />}
          <Switch label="Black screen" description="Questions, answers and QR codes turn black at once when the page is hidden, loses focus, becomes much smaller or leaves full screen, and come back on return" checked={!!sec.blackout} onChange={(v) => setSec({ blackout: v })} />
          {sec.mode !== 'off' && <Callout tone="gray" title="What a browser can and cannot notice">The browser reports that the page was hidden or left. It cannot tell a tab switch from another app or a locked screen, and never knows what was opened. A phone call can also cause it. Floating windows and Circle to Search are noticed only on phones that take the focus away from the page. Screenshots are never reported to a website, so they cannot be detected or blocked.</Callout>}
        </CardBody>
      </Card>
      {mode === 'mobile' && level === 'proctored' && <CameraSettings c={cam} set={setCam} />}
    </>
  )
}


function CameraSettings({ c, set }) {
  const num = (key, label, hint, props) => <Field label={label} hint={hint}>{(id) => <Input id={id} type="number" inputMode="numeric" value={c[key] ?? ''} onChange={(e) => set({ [key]: e.target.value === '' ? '' : Number(e.target.value) })} onBlur={(e) => set({ [key]: Math.min(props.max, Math.max(props.min, Number(e.target.value) || props.min)) })} {...props} />}</Field>
  return (
    <Card data-testid="camera-settings">
      <CardHeader title="Live camera" icon={Camera} description="Front camera only. No microphone, no recording, no stored pictures" />
      <CardBody className="space-y-5">
        <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2">
          <Switch label="More than one face" description="Warns the person and alerts you" checked={c.multi_face} onChange={(v) => set({ multi_face: v })} />
          <Switch label="No face or covered camera" description="Warns the person and alerts you" checked={c.no_face} onChange={(v) => set({ no_face: v })} />
        </div>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
          {num('multi_face_s', 'Several faces for (seconds)', 'Shorter moments are ignored', { min: 2, max: 60 })}
          {num('no_face_s', 'No face for (seconds)', 'Looking down briefly is normal', { min: 3, max: 300 })}
          {num('grace_s', 'Camera off for (seconds)', 'Before it counts as an interruption', { min: 3, max: 120 })}
          {num('cooldown_s', 'Pause between warnings (seconds)', 'The same thing again in this time is one event', { min: 0, max: 600 })}
          <Field label="Sensitivity" hint="High finds more faces, but also false ones">{(id) => <Select id={id} value={String(c.confidence)} onChange={(e) => set({ confidence: Number(e.target.value) })}>{[...new Set([0.45, 0.6, 0.75, c.confidence])].sort().map((v) => <option key={v} value={v}>{{ 0.45: 'High', 0.6: 'Normal', 0.75: 'Low' }[v] || v}</option>)}</Select>}</Field>
          <Field label="Camera events before review" hint="You are shown clearly when someone reaches it">{(id) => <Select id={id} value={c.max_warnings ?? 'none'} onChange={(e) => set({ max_warnings: e.target.value === 'none' ? null : Number(e.target.value) })}>{[...new Set([2, 3, 5, 10, ...(c.max_warnings ? [c.max_warnings] : [])])].sort((a, b) => a - b).map((v) => <option key={v} value={v}>{v}</option>)}<option value="none">No limit</option></Select>}</Field>
        </div>
        <Switch label="End the exam automatically when the camera keeps stopping" description="Only for a camera that really stopped that many times, and only with Automatic or Hybrid. Face checks never end an exam or disqualify anybody" checked={c.action === 'automatic'} onChange={(v) => set({ action: v ? 'automatic' : 'manual' })} />
        <Callout tone="gray">The face check runs on each phone and can be wrong (poor light, portraits on a wall, a covered face). Look at the live picture before you decide. Live video goes directly from each phone to you, so it suits small groups: watch up to about 9 cameras at a time.</Callout>
      </CardBody>
    </Card>
  )
}
