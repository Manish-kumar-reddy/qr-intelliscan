import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, ListChecks, RefreshCw, Timer, Users } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { fromLocalInput, plural } from '../lib/utils'
import { fmtDuration } from '../lib/serverClock'
import { AudiencePicker, isEmptyAudience, toCustom } from '../components/Audience'
import { defaultSettings, ExamSettings, ModePicker, settingsProblem } from '../components/ExamSettings'
import { newSessionPath, sessionName } from '../components/sessions'
import { DurationButton } from '../components/timer'
import { useConfirm } from '../components/ui/dialog'
import { Badge, Button, Callout, Card, CardBody, CardHeader, ErrorState, Field, Input, PageHeader, Select, Skeleton, Tabs, Textarea } from '../components/ui/primitives'
import { trainerPaced } from '../lib/singleQr'

/**
 * "Customize and run again": every setting of the earlier session, filled in and free to change. The questions, options,
 * correct answers and explanations are copied by the server and cannot be changed here. Only the new session gets the
 * changes; the earlier one keeps its settings, codes, answers and results.
 */
const PACED_HINT = {
  scan_first: 'Scan first, reveal later: you open the scanning of each question and reveal it from the live session.',
  projector: 'Projector assessment: you start each question from the live session; the phones show the letters at once.',
  board_question: 'Board Question: you start each question from the live session; the phones show the answers at once, in their own order.',
  board_letters: 'Board Question and Answers: you open each question, see who is ready and reveal it from the live session.',
}

export default function RunAgain() {
  const { id } = useParams()
  const navigate = useNavigate()
  const confirm = useConfirm()
  const [a, setA] = useState(null)
  const [error, setError] = useState(null)
  const [f, setF] = useState(null)
  const [busy, setBusy] = useState(false)
  const load = () => {
    setError(null)
    api(`/api/assessments/${id}`).then((x) => {
      if (x.status === 'draft') { navigate(`/assessments/${id}/edit`, { replace: true }); return }
      const mode = x.mode || 'qr'
      const base = defaultSettings(mode)
      // Sessions from before these settings existed ran without monitoring and with one code per answer: keep that.
      const before = { ...base, scanner: 'normal', qr_format: 'multiple', auto_open: false, fullscreen: false, security: { ...base.security, level: 'basic', mode: 'off', limit: null, overlay_mode: 'off', blackout: false } }
      setA(x)
      setF({ title: x.title, label: '', description: x.description || '', mode, settings: x.exam_settings ? { ...base, presentation: null, ...x.exam_settings } : before,
        delivery: x.delivery || 'self_paced', audience: toCustom(x.audience), timers: x.questions.map((q) => q.time_limit_s || 30), when: 'now', starts_at: '', ends_at: '' })
    }).catch(setError)
  }
  useEffect(load, [id]) // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <ErrorState error={error} onRetry={load} />
  if (!f) return <Skeleton className="h-96" />
  const set = (patch) => setF((x) => ({ ...x, ...patch }))
  const mobile = f.mode === 'mobile'
  const scanFirst = !mobile && f.settings.qr_format === 'single' && trainerPaced(f.settings.presentation)
  const delivery = mobile ? 'self_paced' : scanFirst ? 'live' : f.delivery
  const timed = !mobile && delivery !== 'self_paced'
  const problem = () => {
    if (f.title.trim().length < 3) return 'Give the assessment a title (at least 3 characters).'
    if (isEmptyAudience(f.audience)) return 'Choose who can take this assessment.'
    if (f.when === 'later' && !f.starts_at) return 'Choose when the new session starts.'
    if (f.ends_at && f.when === 'later' && f.ends_at <= f.starts_at) return 'End time must be after start time.'
    if (f.ends_at && f.when === 'now' && new Date(fromLocalInput(f.ends_at)) <= new Date()) return 'End time must be in the future.'
    return settingsProblem(f.mode, f.settings)
  }
  const run = async () => {
    const p = problem()
    if (p) { toast.error(p); return }
    const later = f.when === 'later'
    if (!(await confirm({ title: later ? 'Schedule the new session?' : 'Start the new session?', confirmLabel: later ? 'Schedule' : 'Start', description: `${plural(f.timers.length, 'question')}, new QR codes, attempts and counters. ${sessionName(a)} and its results stay as they are. Settings cannot be changed once the new session is created.` }))) return
    setBusy(true)
    try {
      const r = await api(`/api/assessments/${id}/run-again`, { method: 'POST', body: {
        title: f.title.trim(), label: f.label.trim() || null, description: f.description, mode: f.mode, exam_settings: f.settings, delivery,
        timers: f.timers, audience: f.audience, starts_at: later ? fromLocalInput(f.starts_at) : null, ends_at: f.ends_at ? fromLocalInput(f.ends_at) : null } })
      toast.success(`${sessionName(r)} created`, { description: 'Same questions, new QR codes. Earlier results are unchanged.' })
      navigate(newSessionPath(r, !later), { replace: true })
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  const total = f.timers.reduce((t, x) => t + x, 0)
  return (
    <>
      <PageHeader eyebrow={sessionName(a)} title="Customize and run again" description={`“${a.title}”: the settings of this session are filled in. Change what you need; only the new session is affected.`}
        actions={<><Button variant="ghost" icon={ArrowLeft} onClick={() => navigate(`/assessments/${id}`)}>Cancel</Button><Button icon={RefreshCw} loading={busy} onClick={run} data-testid="run-custom">{f.when === 'later' ? 'Schedule new session' : 'Start new session'}</Button></>} />
      <div className="mx-auto max-w-4xl space-y-4" data-testid="run-again-form">
        <Callout tone="gray" title={`${plural(f.timers.length, 'question')} are kept`}>Questions, options, correct answers and explanations are the same as before. To change them, use “Duplicate” and edit the copy.</Callout>
        <Card><CardBody><ModePicker value={f.mode} onChange={(mode) => set({ mode, settings: { ...f.settings, security: { ...f.settings.security, level: mode === 'qr' && f.settings.security.level === 'proctored' ? 'advanced' : f.settings.security.level } } })} /></CardBody></Card>
        <Card>
          <CardHeader title="Details" icon={ListChecks} />
          <CardBody className="grid gap-4 sm:grid-cols-2">
            <Field label="Title" required>{(i) => <Input id={i} value={f.title} maxLength={200} onChange={(e) => set({ title: e.target.value })} />}</Field>
            <Field label="Session name" hint="Optional, e.g. “Class B – Monday”">{(i) => <Input id={i} value={f.label} maxLength={120} onChange={(e) => set({ label: e.target.value })} placeholder="Class B" />}</Field>
            <Field label="Start">{() => (
              <div className="flex flex-wrap items-center gap-2">
                <Tabs value={f.when} onChange={(when) => set({ when })} items={[{ value: 'now', label: 'Now' }, { value: 'later', label: 'Schedule' }]} />
                {f.when === 'later' && <Input type="datetime-local" aria-label="Start time (IST)" className="w-auto" value={f.starts_at} onChange={(e) => set({ starts_at: e.target.value })} />}
              </div>)}</Field>
            <Field label="Ends (IST)" hint="Leave blank to close manually">{(i) => <Input id={i} type="datetime-local" value={f.ends_at} onChange={(e) => set({ ends_at: e.target.value })} />}</Field>
            {!mobile && <Field label="Delivery" hint={scanFirst ? PACED_HINT[f.settings.presentation] : { timed: 'Questions follow each other automatically.', live: 'You start each question from the live session.', self_paced: 'No timers: people answer any question at their own pace.' }[delivery]}>{(i) => (
              <Select id={i} value={delivery} disabled={scanFirst} onChange={(e) => set({ delivery: e.target.value })}><option value="timed">Timed · automatic</option><option value="live">Timed · trainer starts each question</option><option value="self_paced">Self-paced · no timer</option></Select>)}</Field>}
            <Field label="Description" className="sm:col-span-2">{(i) => <Textarea id={i} rows={2} maxLength={2000} value={f.description} onChange={(e) => set({ description: e.target.value })} />}</Field>
          </CardBody>
        </Card>
        {timed && (
          <Card data-testid="run-again-timers">
            <CardHeader title="Question timers" icon={Timer} description={`Total ${fmtDuration(total)}`} action={<DurationButton size="md" value={f.timers[0]} title="Timer for every question" tooltip="Set the same countdown for every question" onChange={(s) => set({ timers: f.timers.map(() => s) })} />} />
            <CardBody className="max-h-80 space-y-1.5 overflow-y-auto">
              {a.questions.map((q, i) => (
                <div key={q.id} className="flex items-center gap-3 text-[13px]"><Badge>Q{i + 1}</Badge><span className="min-w-0 flex-1 truncate">{q.text || 'Question'}</span><DurationButton value={f.timers[i]} title={`Timer for question ${i + 1}`} onChange={(s) => set({ timers: f.timers.map((x, j) => (j === i ? s : x)) })} /></div>))}
            </CardBody>
          </Card>)}
        <Card><CardHeader title="Participants" icon={Users} description="Only these people are notified and can take part" /><CardBody><AudiencePicker value={f.audience} onChange={(audience) => set({ audience })} /></CardBody></Card>
        <ExamSettings mode={f.mode} value={f.settings} onChange={(settings) => set({ settings })} />
        <div className="flex justify-end gap-2 pb-6"><Button variant="secondary" onClick={() => navigate(`/assessments/${id}`)}>Cancel</Button><Button icon={RefreshCw} loading={busy} onClick={run}>{f.when === 'later' ? 'Schedule new session' : 'Start new session'}</Button></div>
      </div>
    </>
  )
}
