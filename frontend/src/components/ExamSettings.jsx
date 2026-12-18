import { Camera, EyeOff, Grid2x2, MonitorCheck, MonitorPlay, Shuffle, Layers, ListOrdered, Presentation, QrCode, ScanLine, ScanQrCode, Shield, ShieldCheck, Smartphone, Timer, Video } from 'lucide-react'
import { cn } from '../lib/utils'
import { Callout, Card, CardBody, CardHeader, Field, Input, Select, Switch } from './ui/primitives'

export const defaultSettings = () => ({
  duration_min: 30, pass_pct: 40, marks: 1, negative_marks: 0, shuffle_questions: true, shuffle_options: true, allow_revisit: true, block_copy: true,
  fullscreen: true, mobile_only: false, auto_open: true, scanner: 'privacy', qr_format: 'single', presentation: 'standard', front_camera: false, show_score: 'released', show_answers: true,
  // Both kinds start with monitoring that warns and alerts. "Review later" never tells anybody during the assessment.
  security: { level: 'advanced', mode: 'hybrid', limit: 3, count_focus_loss: false, overlay_mode: 'hybrid', overlay_limit: 3, overlay_grace_s: 1, blackout: true },
  camera: { multi_face: true, no_face: true, multi_face_s: 4, no_face_s: 10, confidence: 0.6, cooldown_s: 30, grace_s: 10, max_warnings: 5, action: 'manual' },
})

/** What has to be corrected before the settings can be saved, or null. */
export function settingsProblem(mode, s) {
  if (mode !== 'mobile') return null
  if (!(s.duration_min >= 1 && s.duration_min <= 600)) return 'The duration must be between 1 and 600 minutes.'
  if (!(s.pass_pct >= 0 && s.pass_pct <= 100) || s.pass_pct === '') return 'The pass mark must be between 0 and 100%.'
  if (!(s.marks > 0)) return 'Marks per question must be more than 0.'
  if (s.negative_marks === '' || s.negative_marks < 0 || s.negative_marks > s.marks) return 'Marks taken off cannot be more than the marks for a question.'
  return null
}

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
  { value: 'basic', icon: Shield, title: 'Basic', text: 'Records page switches and suspected overlays. People can still use the rest of the website.' },
  { value: 'advanced', icon: ShieldCheck, title: 'Advanced', text: 'Basic, and assigned people stay inside the assessment until they finish or leave it.' },
  { value: 'proctored', icon: Video, title: 'Live AI proctoring', text: 'Advanced, with the live front camera for you and an automatic face check on the phone.', mobile: true },
]
const SCANNERS = [
  { value: 'privacy', icon: EyeOff, title: 'Privacy scanner (recommended)', text: 'Black page with green marks where a code is. The camera picture is never shown.' },
  { value: 'normal', icon: ScanLine, title: 'Normal scanner', text: 'Shows the live camera picture. Circle to Search and screenshots can read the big screen from it.' },
  { value: 'qr_only', icon: ScanQrCode, title: 'QR-Only scanner', text: 'Black page on which only the recognised QR codes are drawn again. Everything else the camera sees stays hidden.' },
]
const FORMATS = [
  { value: 'single', icon: QrCode, title: 'Single QR per question (recommended)', text: 'One large code for each question. After scanning it, people choose A, B, C… on their phone. The code stays the same until the question ends.' },
  { value: 'multiple', icon: Grid2x2, title: 'Multiple QR per question', text: 'One code beside every answer. People scan the code of their answer. These codes can be printed.' },
  { value: 'projector', icon: MonitorPlay, title: 'Projector Assessment — No QR', text: 'No codes. The big screen shows the question and its answers. Every phone shows only the letters, in its own order, when you start the question.' },
  { value: 'board_question', icon: Shuffle, title: 'Board Question — Mobile Shuffled Answers', text: 'No codes. The big screen shows only the question and the time. Every phone shows the answers in its own order, with its own shuffled letters. The correct letter differs from phone to phone.' },
  { value: 'board_letters', icon: MonitorCheck, title: 'Board Question and Answers — Mobile Option Letters', text: 'No codes. People join and wait; you see who is ready and press Reveal Question. The big screen shows question and answers, the phones only the letters, and the time starts.' },
]
const NO_QR = ['projector', 'board_question', 'board_letters']
const NO_QR_NOTE = {
  projector: 'People open the assessment from their dashboard; no camera is needed to answer. Question and answer texts are never sent to the phones while it runs.',
  board_question: 'People open the assessment from their dashboard; no camera is needed to answer. The question is never sent to the phones; the answers are, in another order on every phone, and answers are scored by the answer itself, not by its letter.',
  board_letters: 'People open the assessment from their dashboard and wait; no camera is needed to answer. You start each question, see who is ready and reveal it. Question and answer texts are never sent to the phones.',
}
const PRESENTATIONS = [
  { value: 'standard', icon: Presentation, title: 'Standard', text: 'Question, answers and code are on the big screen together. People scan, choose and confirm while the time runs.' },
  { value: 'scan_first', icon: ListOrdered, title: 'Scan first, reveal later', text: 'First only the question number and the code. When people are ready you press Reveal Question: the code disappears, the question appears and the time starts.' },
]
const OVERLAY = [
  ['hybrid', 'Hybrid (recommended)', 'Warns the person each time and alerts you. At the limit you decide; nothing ends by itself.'],
  ['automatic', 'Automatic (strict)', 'Warning, final warning, then the assessment ends by itself at the limit. The content is always hidden at once.'],
  ['manual', 'Manual', 'Only you are alerted. The person is not warned until you do it.'],
  ['review', 'Review later', 'Only recorded. Nobody is warned or alerted.'],
  ['off', 'Off', 'Suspected overlays are not recorded.'],
]
const overlayPlan = (n) => (n === 1 ? 'The first suspected overlay ends the assessment.' : `${n > 2 ? `1${n > 3 ? `–${n - 2}` : ''} of ${n}: warning. ` : ''}${n - 1} of ${n}: final warning. ${n} of ${n}: the assessment ends.`)
const PRESET = ['1', '2', '3', '5']

/** A group of cards of which exactly one is chosen. */
function Choices({ label, heading, items, value, onChange, testid, columns = 'sm:grid-cols-2', columnsWide }) {
  return (
    <div role="radiogroup" aria-label={label}>
      {heading && <p className="mb-2 text-[13px] font-medium">{label}</p>}
      <div className={cn('grid gap-3', columnsWide ? 'sm:grid-cols-2 xl:grid-cols-3' : columns)}>
        {items.map((x) => (
          <button key={x.value} type="button" role="radio" aria-checked={value === x.value} onClick={() => onChange(x.value)} data-testid={`${testid}-${x.value}`}
            className={cn('rounded-xl border-2 p-3 text-left transition', value === x.value ? 'border-brand-600 bg-brand-50/60 dark:bg-brand-500/10' : 'border-line hover:border-brand-300')}>
            <span className="flex items-center gap-2 text-sm font-semibold"><x.icon className="size-4 shrink-0 text-brand-600 dark:text-brand-300" />{x.title}</span><span className="mt-1 block text-[12px] text-muted">{x.text}</span>
          </button>))}
      </div>
    </div>
  )
}

export function ExamSettings({ mode, value: s, onChange }) {
  const set = (patch) => onChange({ ...s, ...patch })
  const sec = s.security
  const setSec = (patch) => set({ security: { ...sec, ...patch } })
  const level = sec.level || 'basic'
  const cam = s.camera || defaultSettings(mode).camera
  const setCam = (patch) => set({ camera: { ...cam, ...patch } })
  const num = (key, props) => (id) => <Input id={id} type="number" inputMode="decimal" value={s[key]} onChange={(e) => set({ [key]: e.target.value === '' ? '' : Number(e.target.value) })} {...props} />
  const noQr = s.qr_format === 'single' && NO_QR.includes(s.presentation)
  const single = s.qr_format === 'single' && !noQr, scanFirst = single && s.presentation === 'scan_first'
  // Leaving the modes without a code returns to the presentation that existed before them.
  const pickFormat = (v) => set(NO_QR.includes(v) ? { qr_format: 'single', presentation: v } : { qr_format: v, ...(noQr ? { presentation: 'standard', question_timer: true, front_camera: false } : {}) })
  const overlayMode = sec.overlay_mode || 'before', strict = overlayMode === 'automatic'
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
          <Choices label="Security level" columns={mode === 'mobile' ? 'sm:grid-cols-3' : 'sm:grid-cols-2'} items={LEVELS.filter((l) => !l.mobile || mode === 'mobile')} value={level} onChange={(v) => setSec({ level: v })} testid="level" />
          {mode !== 'mobile' && <>
            <Choices label="QR codes on the big screen" heading columns="sm:grid-cols-3" columnsWide items={FORMATS} value={noQr ? s.presentation : single ? 'single' : 'multiple'} onChange={pickFormat} testid="format" />
            {single && <Choices label="How a question is presented" heading items={PRESENTATIONS} value={scanFirst ? 'scan_first' : 'standard'} onChange={(v) => set({ presentation: v })} testid="presentation" />}
            {noQr ? (
              <div className="space-y-3 rounded-xl border border-line p-3" data-testid="projector-settings">
                <p className="text-[12.5px] text-muted" data-testid="no-qr-note">{NO_QR_NOTE[s.presentation]}</p>
                <Switch label="Countdown for each question" description="Off: no timer is shown and a question stays open until you close it (at most 99:59)" checked={s.question_timer !== false} onChange={(v) => set({ question_timer: v })} />
                <Switch label="Front camera" description="The front camera runs while people wait and answer, with their consent, a live picture for you and the automatic face check" checked={!!s.front_camera} onChange={(v) => set({ front_camera: v })} />
                {s.front_camera && <p className="text-xs text-muted">A browser can use one camera of the phone for this page. It cannot prevent somebody from using another phone, another camera app or another device.</p>}
              </div>) : <>
            <Choices label="Scanner on the participant’s phone" heading columns="sm:grid-cols-3" items={SCANNERS} value={s.scanner || 'normal'} onChange={(v) => set({ scanner: v, ...(single && !s.presentation ? { presentation: 'standard' } : {}) })} testid="scanner" />
            <p className="text-xs text-muted" data-testid="scanner-note">{single ? 'With one code per question the phone never shows question or answer texts, whichever scanner you choose: only the letters.' : 'The privacy and QR-Only scanners keep question and answer texts off the phone.'} Pictures from the rear camera are read on the phone and never uploaded or stored.</p></>}
            {scanFirst && (
              <div className="space-y-3 rounded-xl border border-line p-3">
                <Switch label="Front camera after scanning" description="The rear camera is used only to scan. After that the front camera runs while people wait and answer, with their consent, a live picture for you and the automatic face check" checked={!!s.front_camera} onChange={(v) => set({ front_camera: v })} />
                {s.front_camera && <p className="text-xs text-muted">A browser can use one camera of the phone for this page. It cannot prevent somebody from using another phone, another camera app or another device.</p>}
              </div>)}
          </>}
          {level === 'basic'
            ? <Switch label="Full screen" description="Leaving it hides the content and is recorded. Browsers without full screen (most iPhones) are let in, and you can see it" checked={s.fullscreen} onChange={(v) => set({ fullscreen: v })} />
            : <p className="text-[13px] text-muted" data-testid="fullscreen-required"><b className="font-medium text-fg">Full screen is required</b> at this level. Leaving it hides the content at once and counts like a page switch. Browsers without full screen (most iPhones) are let in, and you can see it in the person’s history.</p>}
          {mode !== 'mobile' && <Switch label="Include correct answers when releasing" description="Off: after you release the results people see their score and their own letters, but not the correct answers or explanations" checked={s.show_answers !== false} onChange={(v) => set({ show_answers: v })} />}
          <Switch label="Open automatically when it starts" description={mode === 'mobile' ? 'Assigned people who are signed in are taken to the exam page' : noQr ? 'Assigned people who are signed in are taken to the answer page' : 'Assigned people who are signed in are taken to the scanner and the camera opens'} checked={s.auto_open} onChange={(v) => set({ auto_open: v })} />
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
          {sec.mode !== 'off' && <Switch label="Also count loss of focus" description="Off: a lost focus or a much smaller page is a suspected overlay with its own rules below. On: it also counts as a page switch" checked={sec.count_focus_loss} onChange={(v) => setSec({ count_focus_loss: v })} />}
          {sec.mode !== 'off' && (
            <div className="space-y-4 rounded-xl border border-line p-4" data-testid="overlay-settings">
              <div><p className="flex items-center gap-2 text-sm font-semibold"><Layers className="size-4 text-brand-600 dark:text-brand-300" />Suspected Circle to Search / External Overlay</p>
                <p className="mt-1 text-[12.5px] text-muted">A lost focus or a much smaller page while it is still visible. It can also be a call, a notification, a permission question or the keyboard, so it is a suspicion and never proof.</p></div>
              <div className="grid gap-4 sm:grid-cols-3">
                <Field label="When one is suspected" hint={overlayMode === 'before' ? 'This assessment is from before version 2.4.2: warnings only, without a limit.' : OVERLAY.find((x) => x[0] === overlayMode)[2]}>{(id) => (
                  <Select id={id} value={overlayMode} data-testid="overlay-mode" onChange={(e) => setSec({ overlay_mode: e.target.value, overlay_limit: ['off', 'review'].includes(e.target.value) ? sec.overlay_limit : sec.overlay_limit ?? 3, ...(e.target.value === 'automatic' ? { blackout: true } : {}) })}>
                    {overlayMode === 'before' && <option value="before">As before</option>}{OVERLAY.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </Select>)}</Field>
                {!['before', 'off', 'review'].includes(overlayMode) && <>
                  <Field label="Overlay limit" hint={sec.overlay_limit ? (strict ? overlayPlan(sec.overlay_limit) : `You are shown clearly when someone reaches ${sec.overlay_limit}.`) : 'Counted without a limit.'}>{(id) => (
                    <Select id={id} value={sec.overlay_limit ?? 'none'} data-testid="overlay-limit" onChange={(e) => setSec({ overlay_limit: e.target.value === 'none' ? null : Number(e.target.value) })}>
                      {[...new Set([1, 2, 3, 4, 5, 10, ...(sec.overlay_limit ? [sec.overlay_limit] : [])])].sort((x, y) => x - y).map((v) => <option key={v} value={v}>{v}</option>)}{!strict && <option value="none">No limit</option>}
                    </Select>)}</Field>
                  <Field label="Ignore shorter than" hint="The content is hidden at once in any case. A short interruption is recorded but not counted.">{(id) => (
                    <Select id={id} value={sec.overlay_grace_s || 0} data-testid="overlay-grace" onChange={(e) => setSec({ overlay_grace_s: Number(e.target.value) })}>
                      {[...new Set([0, 1, 2, 3, 5, 10, sec.overlay_grace_s || 0])].sort((x, y) => x - y).map((v) => <option key={v} value={v}>{v ? `${v} second${v === 1 ? '' : 's'}` : 'Count everything'}</option>)}
                    </Select>)}</Field>
                </>}
              </div>
            </div>)}
          <Switch label="Black screen" description={strict ? 'Always on with strict overlay rules: content turns black at once when the page is hidden, loses focus, becomes much smaller or leaves full screen' : 'Questions, answers and QR codes turn black at once when the page is hidden, loses focus, becomes much smaller or leaves full screen, and come back on return'} disabled={strict} checked={strict || !!sec.blackout} onChange={(v) => setSec({ blackout: v })} />
          {sec.mode !== 'off' && <Callout tone="gray" title="What a browser can and cannot notice">The browser reports that the page was hidden or left. It cannot tell a tab switch from another app or a locked screen, and never knows what was opened. A phone call can also cause it. Floating windows and Circle to Search are noticed only on phones that take the focus away from the page, and may already have read the screen by then. Screenshots are never reported to a website, so they cannot be detected or blocked.</Callout>}
        </CardBody>
      </Card>
      {(mode === 'mobile' ? level === 'proctored' : (scanFirst || noQr) && s.front_camera) && <CameraSettings c={cam} set={setCam} />}
    </>
  )
}


function CameraSettings({ c, set }) {
  const num = (key, label, hint, props) => <Field label={label} hint={hint}>{(id) => <Input id={id} type="number" inputMode="numeric" value={c[key] ?? ''} onChange={(e) => set({ [key]: e.target.value === '' ? '' : Number(e.target.value) })} onBlur={(e) => set({ [key]: Math.min(props.max, Math.max(props.min, Number(e.target.value) || props.min)) })} {...props} />}</Field>
  return (
    <Card data-testid="camera-settings">
      <CardHeader title="Live camera" icon={Camera} description="Front camera only, after the person agrees. No microphone, no recording, no stored pictures" />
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
