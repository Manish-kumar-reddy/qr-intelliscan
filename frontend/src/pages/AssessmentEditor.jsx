import { useEffect, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { AlertTriangle, ArrowDown, ArrowLeft, ArrowUp, Bot, CheckCircle2, Circle, FilePlus2, ListChecks, Plus, ShieldCheck, Users, Rocket, Save, Sparkles, Trash2, Wand2 } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useApi } from '../lib/hooks'
import { answerKey, cn, toLocalInput, plural } from '../lib/utils'
import { fmtDuration } from '../lib/serverClock'
import { DurationButton } from '../components/timer'
import { Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, Field, Input, PageHeader, Progress, Select, Skeleton, Tabs, Textarea } from '../components/ui/primitives'
import { defaultSettings, ExamSettings, ModePicker, settingsProblem } from '../components/ExamSettings'
import { PdfPanel } from '../components/PdfPanel'
import { AudiencePicker, isEmptyAudience, toCustom } from '../components/Audience'
import { useConfirm } from '../components/ui/dialog'
import { trainerPaced } from '../lib/singleQr'

const L = (i) => String.fromCharCode(65 + i)
const DEFAULT_SECONDS = 30
const blankQ = (n = 4, seconds = DEFAULT_SECONDS) => ({ text: '', explanation: '', source: 'manual', time_limit_s: seconds, options: Array.from({ length: n }, (_, i) => ({ text: '', is_correct: i === 0 })) })
const withTimer = (q, seconds = DEFAULT_SECONDS) => ({ ...q, time_limit_s: q.time_limit_s || seconds })
/** Options that collide once normalised ("5" vs "5.0", "Paris" vs " paris "). */
const duplicateIndexes = (opts) => { const seen = new Map(); const d = new Set(); opts.forEach((o, i) => { const k = answerKey(o.text); if (!k) return; if (seen.has(k)) { d.add(i); d.add(seen.get(k)) } else seen.set(k, i) }); return d }
const SRC = { manual: { label: 'Manual', tone: 'gray' }, ai_assisted: { label: 'AI distractors', tone: 'violet' }, ai_generated: { label: 'AI generated', tone: 'brand' }, pdf_generated: { label: 'From PDF (AI)', tone: 'brand' }, pdf_import: { label: 'Imported', tone: 'sky' } }
const unverified = (q) => ['ai_unverified', 'missing'].includes(q.answer_check)

const PACED_HINT = {
  scan_first: 'Scan first, reveal later: you open the scanning of each question and reveal it from the live session.',
  projector: 'Projector assessment: you start each question from the live session; the phones show the letters at once.',
  board_question: 'Board Question: you start each question from the live session; the phones show the answers at once, in their own order.',
  board_letters: 'Board Question and Answers: you open each question, see who is ready and reveal it from the live session.',
}

export default function AssessmentEditor() {
  const { id } = useParams()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const confirm = useConfirm()
  const aiStatus = useApi('/api/ai/status')
  const [meta, setMeta] = useState({ title: '', topic: '', difficulty: 'medium', description: '', starts_at: '', ends_at: '', delivery: 'timed' })
  const [questions, setQuestions] = useState([])
  const [kind, setKind] = useState(params.get('type') === 'mobile' ? 'mobile' : 'qr')       // qr | mobile
  const [settings, setSettings] = useState(() => defaultSettings(params.get('type') === 'mobile' ? 'mobile' : 'qr'))
  const [audience, setAudience] = useState(() => toCustom({ mode: params.get('type') === 'mobile' ? 'everyone' : 'all' }))
  const scanFirst = kind === 'qr' && settings.qr_format === 'single' && trainerPaced(settings.presentation)     // the trainer starts (and reveals) each question
  const delivery = kind === 'mobile' ? 'self_paced' : scanFirst ? 'live' : meta.delivery
  const [chosen, setChosen] = useState(!!id)               // false while the suggested participants are untouched
  const [onlyOpen, setOnlyOpen] = useState(false)
  const changeKind = (k) => { if (k === kind) return; setKind(k); setSettings((s) => ({ ...s, security: defaultSettings(k).security })); if (!chosen) setAudience(toCustom({ mode: k === 'mobile' ? 'everyone' : 'all' })) }
  const [mode, setMode] = useState({ ai: 'generate', pdf: 'pdf' }[params.get('mode')] || 'assist')
  const [loading, setLoading] = useState(!!id)
  const [saving, setSaving] = useState(null)

  useEffect(() => {
    if (!id) return
    api(`/api/assessments/${id}`).then((a) => {
      if (a.status !== 'draft') { navigate(`/assessments/${id}`, { replace: true }); return }
      setMeta({ title: a.title, topic: a.topic || '', difficulty: a.difficulty || 'medium', description: a.description || '', starts_at: a.starts_at ? toLocalInput(a.starts_at) : '', ends_at: a.ends_at ? toLocalInput(a.ends_at) : '', delivery: a.delivery || 'self_paced' })
      setKind(a.mode || 'qr')
      setSettings({ ...defaultSettings(a.mode || 'qr'), ...a.exam_settings })          // a saved draft keeps its own choices
      setAudience(toCustom(a.audience))
      setQuestions(a.questions.map((q) => ({ answer_check: q.answer_check || null, text: q.text, explanation: q.explanation || '', source: q.source, time_limit_s: q.time_limit_s || DEFAULT_SECONDS, options: q.options.map((o) => ({ text: o.text, is_correct: o.is_correct })) })))
    }).catch((e) => toast.error(e.message)).finally(() => setLoading(false))
  }, [id, navigate])

  const updateQ = (i, q) => setQuestions((qs) => qs.map((x, j) => (j === i ? q : x)))
  const applyAll = (seconds) => { setQuestions((qs) => qs.map((q) => ({ ...q, time_limit_s: seconds }))); toast.success(`Every question now runs for ${fmtDuration(seconds)}`) }
  const lastSeconds = questions.at(-1)?.time_limit_s || DEFAULT_SECONDS
  const move = (i, d) => setQuestions((qs) => { const c = [...qs]; [c[i], c[i + d]] = [c[i + d], c[i]]; return c })

  const problems = (publish) => {
    if (isEmptyAudience(audience)) return 'Choose who can take this assessment.'
    const wrong = settingsProblem(kind, settings)
    if (wrong) return wrong
    if (publish) { const i = questions.findIndex(unverified); if (i >= 0) return `Question ${i + 1}: ${questions[i].answer_check === 'missing' ? 'mark the correct answer' : 'verify the answer suggested by AI'} first.` }
    if (meta.title.trim().length < 3) return 'Give the assessment a title (at least 3 characters).'
    if (!questions.length) return 'Add at least one question.'
    for (const [i, q] of questions.entries()) {
      if (!q.text.trim()) return `Question ${i + 1} needs text.`
      if (q.options.some((o) => !o.text.trim())) return `Question ${i + 1} has an empty option.`
      if (duplicateIndexes(q.options).size) return `Question ${i + 1} has duplicate options.`
      if (!(q.time_limit_s >= 1 && q.time_limit_s <= 5999)) return `Question ${i + 1} needs a timer between 0:01 and 99:59.`
      if (q.options.filter((o) => o.is_correct).length !== 1 && q.answer_check !== 'missing') return `Question ${i + 1} must have exactly one correct answer.`
    }
    if (meta.starts_at && meta.ends_at && meta.ends_at <= meta.starts_at) return 'End time must be after start time.'
    return null
  }

  const save = async (publish) => {
    const p = problems(publish)
    if (p) { toast.error(p); return }
    let who = ''
    if (publish) {
      setSaving('publish')
      try { const r = await api('/api/assessment-audience/preview', { method: 'POST', body: { ...audience, assessment_id: Number(id) || null } }); if (!r.count) { toast.error('Nobody is selected', { description: 'The chosen groups have no active members.' }); return } who = `${plural(r.count, 'person is', 'people are')} assigned (${plural(r.employees, 'employee')}, ${plural(r.interns, 'intern')}). ` } catch (e) { toast.error(e.message); return } finally { setSaving(null) }
    }
    if (publish && !(await confirm({ title: 'Publish assessment?', description: who + (kind === 'mobile' ? `${meta.starts_at ? 'At the start time' : 'Immediately'}, the exam opens for the people you chose${settings.auto_open ? ' (those signed in are taken to it)' : ''}. Each person has ${settings.duration_min} minutes. Questions cannot be edited after publishing.` : delivery === 'timed' ? `${meta.starts_at ? 'At the start time' : 'Immediately'}, question 1 opens with its countdown and the rest follow automatically (${fmtDuration(questions.reduce((t, q) => t + (q.time_limit_s || 0), 0))} in total). Questions cannot be edited after publishing.` : 'Participants will be able to scan answers once it starts. Questions cannot be edited after publishing.'), confirmLabel: 'Publish' }))) return
    setSaving(publish ? 'publish' : 'save')
    const creation_mode = questions.some((q) => q.source?.startsWith('pdf_')) ? 'pdf' : questions.some((q) => q.source === 'ai_generated') ? 'ai_generated' : questions.some((q) => q.source === 'ai_assisted') ? 'ai_assisted' : 'manual'
    const body = { ...meta, mode: kind, exam_settings: settings, audience, delivery, topic: meta.topic || null, description: meta.description || null, starts_at: meta.starts_at || null, ends_at: meta.ends_at || null, creation_mode,
      questions: questions.map(({ meta: _m, evidence: _e, difficulty: _d, kind: _k, ...q }) => ({ ...q, time_limit_s: q.time_limit_s || DEFAULT_SECONDS, text: q.text.trim(), explanation: q.explanation?.trim() || null, options: q.options.map((o) => ({ text: o.text.trim(), is_correct: o.is_correct })) })) }
    try {
      const a = id ? await api(`/api/assessments/${id}`, { method: 'PUT', body }) : await api('/api/assessments', { method: 'POST', body })
      if (publish) await api(`/api/assessments/${a.id}/publish`, { method: 'POST' })
      toast.success(publish ? 'Assessment published' : 'Draft saved')
      navigate(publish ? `/assessments/${a.id}${kind === 'mobile' && !meta.starts_at ? '/monitor' : ''}` : `/assessments/${a.id}/edit`, { replace: true })
    } catch (e) { toast.error(e.message) } finally { setSaving(null) }
  }

  if (loading) return <Skeleton className="h-96" />

  return (
    <>
      <PageHeader title={id ? 'Edit assessment' : 'New assessment'} description="Review every question before publishing — AI output can contain mistakes."
        actions={<><Button variant="ghost" icon={ArrowLeft} onClick={() => navigate('/assessments')}>Back</Button><Button variant="secondary" icon={Save} onClick={() => save(false)} loading={saving === 'save'}>Save draft</Button><Button icon={Rocket} onClick={() => save(true)} loading={saving === 'publish'}>Publish</Button></>} />

      <div className="grid gap-4 xl:grid-cols-[1fr_400px]">
        <div className="space-y-4">
          <Card><CardBody><ModePicker value={kind} onChange={changeKind} /></CardBody></Card>
          <Card>
            <CardHeader title="Details" icon={ListChecks} />
            <CardBody className="grid gap-4 sm:grid-cols-2">
              <Field label="Title" required className="sm:col-span-2">{(i) => <Input id={i} value={meta.title} onChange={(e) => setMeta({ ...meta, title: e.target.value })} placeholder="Python Fundamentals Quiz" />}</Field>
              <Field label="Topic">{(i) => <Input id={i} value={meta.topic} onChange={(e) => setMeta({ ...meta, topic: e.target.value })} placeholder="Python Programming" />}</Field>
              <Field label="Difficulty">{(i) => <Select id={i} value={meta.difficulty} onChange={(e) => setMeta({ ...meta, difficulty: e.target.value })}><option value="easy">Easy</option><option value="medium">Medium</option><option value="hard">Hard</option><option value="mixed">Mixed</option></Select>}</Field>
              <Field label="Starts (IST)" hint="Leave blank to start on publish">{(i) => <Input id={i} type="datetime-local" value={meta.starts_at} onChange={(e) => setMeta({ ...meta, starts_at: e.target.value })} />}</Field>
              <Field label="Ends (IST)" hint="Leave blank to close manually">{(i) => <Input id={i} type="datetime-local" value={meta.ends_at} onChange={(e) => setMeta({ ...meta, ends_at: e.target.value })} />}</Field>
              {kind === 'qr' && <Field label="Delivery" hint={scanFirst ? PACED_HINT[settings.presentation] : { timed: 'Question 1 opens when the assessment starts; each question closes at 00:00 and the next opens automatically.', live: 'You start each question from the live session; its countdown runs on every screen.', self_paced: 'No timers: interns answer any question at their own pace.' }[delivery]}>{(i) => <Select id={i} value={delivery} disabled={scanFirst} onChange={(e) => setMeta({ ...meta, delivery: e.target.value })}><option value="timed">Timed · automatic (recommended)</option><option value="live">Timed · trainer starts each question</option><option value="self_paced">Self-paced · no timer</option></Select>}</Field>}
              {kind === 'qr' && <Field label="Timer for every question" hint="Each question can still have its own duration below.">{() => (
                <div className="flex items-center gap-2">
                  <DurationButton size="md" value={lastSeconds} title="Timer for every question" tooltip="Set the same countdown for every question" onChange={applyAll} disabled={!questions.length} />
                  <span className="text-[12.5px] text-muted">{questions.length ? `${new Set(questions.map((q) => q.time_limit_s)).size === 1 ? 'Same for all' : 'Custom per question'} · total ${fmtDuration(questions.reduce((t, q) => t + (q.time_limit_s || 0), 0))}` : 'Add questions first'}</span>
                </div>)}</Field>}
              <Field label="Description" className="sm:col-span-2">{(i) => <Textarea id={i} rows={2} value={meta.description} onChange={(e) => setMeta({ ...meta, description: e.target.value })} />}</Field>
            </CardBody>
          </Card>

          <Card><CardHeader title="Participants" icon={Users} description="Only these people are notified and can take part" /><CardBody><AudiencePicker value={audience} suggested={!chosen} onChange={(v) => { setChosen(true); setAudience(v) }} assessmentId={id} /></CardBody></Card>
          <ExamSettings mode={kind} value={settings} onChange={setSettings} />

          {questions.some(unverified) && (
            <Callout tone="amber" icon={ShieldCheck} title={`${questions.filter(unverified).length} answer${questions.filter(unverified).length === 1 ? '' : 's'} to verify before publishing`}>
              These answers were suggested by AI or are missing because the paper had no answer key. Choose the correct option, or press “Answer is correct”.
              <span className="mt-2 flex gap-2"><Button size="sm" variant="secondary" onClick={() => setOnlyOpen(!onlyOpen)}>{onlyOpen ? 'Show all questions' : 'Show only these'}</Button></span>
            </Callout>)}
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">Questions <span className="text-muted">({questions.length})</span></h2>
            <Button variant="secondary" size="sm" icon={Plus} onClick={() => setQuestions([...questions, blankQ(4, lastSeconds)])}>Blank question</Button>
          </div>
          {questions.length === 0 ? (
            <Card><EmptyState icon={FilePlus2} title="No questions yet" description="Use the AI panel to draft questions, or add a blank question and write it yourself." /></Card>
          ) : (
            <AnimatePresence initial={false}>
              {questions.map((q, i) => (onlyOpen && questions.some(unverified) && !unverified(q) ? null : (
                <motion.div key={i} layout={questions.length <= 30} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, height: 0 }}>
                  <QuestionCard mobile={kind === 'mobile'} index={i} q={q} total={questions.length} onChange={(v) => updateQ(i, v)} onApplyAll={applyAll} onDelete={() => setQuestions(questions.filter((_, j) => j !== i))} onMove={(d) => move(i, d)} />
                </motion.div>
              )))}
            </AnimatePresence>
          )}
        </div>

        <div className="xl:sticky xl:top-20 xl:h-fit">
          <Card>
            <CardHeader title="AI question studio" description="Drafts are added to the list for your review" icon={Sparkles} />
            <CardBody className="space-y-4">
              {aiStatus.data && !aiStatus.data.configured && <Callout tone="amber" icon={Bot} title="AI unavailable">{aiStatus.data.hint} Manual question creation still works.</Callout>}
              <Tabs value={mode} onChange={setMode} className="w-full [&>button]:flex-1" items={[{ value: 'assist', label: 'A · Assisted' }, { value: 'generate', label: 'B · Generate' }, { value: 'pdf', label: 'C · PDF' }]} />
              {mode === 'pdf' && <PdfPanel difficulty={meta.difficulty} existing={questions.map((q) => q.text)} onQuestions={(r, from) => {
                setQuestions((qs) => [...qs, ...r.questions.map((q) => withTimer(q, lastSeconds))].slice(0, 100))
                setMeta((m) => ({ ...m, title: m.title || (from === 'study' ? r.title : ''), difficulty: from === 'study' ? r.difficulty : m.difficulty }))
              }} />}
              {mode === 'assist' ? <AssistPanel difficulty={meta.difficulty} defaultSeconds={lastSeconds} onAdd={(q) => setQuestions((qs) => [...qs, withTimer(q, lastSeconds)])} /> : mode === 'generate' && <GeneratePanel meta={meta} existing={questions.map((q) => q.text)} onGenerated={(r) => {
                setQuestions((qs) => [...qs, ...r.questions.map((q) => withTimer(q, lastSeconds))])
                setMeta((m) => ({ ...m, title: m.title || r.title, topic: m.topic || r.topic, difficulty: r.difficulty }))
              }} />}
              {aiStatus.data?.configured && <p className="text-center text-xs text-faint" title={aiStatus.data.chain?.length ? `Tried in this order: ${aiStatus.data.chain.join(' → ')}` : undefined}>{aiStatus.data.provider} · {aiStatus.data.last_model ? `last answered by ${aiStatus.data.last_model}` : `${aiStatus.data.chain?.length > 1 ? `${aiStatus.data.chain[0]} + ${aiStatus.data.chain.length - 1} fallback model${aiStatus.data.chain.length > 2 ? 's' : ''}` : aiStatus.data.model}`} · simple arithmetic is computed locally</p>}
            </CardBody>
          </Card>
        </div>
      </div>
    </>
  )
}

function QuestionCard({ mobile, index, q, total, onChange, onDelete, onMove, onApplyAll }) {
  const dups = duplicateIndexes(q.options)
  const check = { ai_unverified: ['amber', 'AI answer: verify'], missing: ['red', 'No answer yet'], key: ['green', 'Answer from key'], verified: ['green', 'Verified'] }[q.answer_check]
  // Choosing the correct option is the trainer's verification.
  const setOpt = (j, patch) => onChange({ ...q, ...(patch.is_correct && q.answer_check ? { answer_check: 'verified' } : {}), options: q.options.map((o, k) => (k === j ? { ...o, ...patch } : patch.is_correct ? { ...o, is_correct: false } : o)) })
  return (
    <Card className="mb-3">
      <CardBody className="space-y-3">
        <div className="flex items-center gap-2">
          <span className="grid size-7 place-items-center rounded-lg bg-navy-900 text-xs font-semibold text-white dark:bg-brand-600">{index + 1}</span>
          <Badge tone={SRC[q.source]?.tone}>{SRC[q.source]?.label}</Badge>
          {check && <Badge tone={check[0]}>{check[1]}</Badge>}
          {q.answer_check === 'ai_unverified' && <Button size="sm" variant="secondary" icon={CheckCircle2} onClick={() => onChange({ ...q, answer_check: 'verified' })}>Answer is correct</Button>}
          <div className="ml-auto flex items-center gap-1">
            {!mobile && <DurationButton value={q.time_limit_s || DEFAULT_SECONDS} title={`Question ${index + 1} timer`} onChange={(v) => onChange({ ...q, time_limit_s: v })} onApplyAll={onApplyAll} />}
            <Button variant="ghost" size="icon-sm" disabled={index === 0} onClick={() => onMove(-1)} aria-label="Move up"><ArrowUp className="size-4" /></Button>
            <Button variant="ghost" size="icon-sm" disabled={index === total - 1} onClick={() => onMove(1)} aria-label="Move down"><ArrowDown className="size-4" /></Button>
            <Button variant="danger-ghost" size="icon-sm" onClick={onDelete} aria-label="Delete question"><Trash2 className="size-4" /></Button>
          </div>
        </div>
        <Textarea rows={2} value={q.text} onChange={(e) => onChange({ ...q, text: e.target.value })} placeholder="Question text" className="font-medium" />
        <div className="space-y-2">
          {q.options.map((o, j) => (
            <div key={j} className={cn('flex items-center gap-2 rounded-lg border p-1.5 pl-2 transition', dups.has(j) ? 'border-rose-300 bg-rose-50/40 dark:border-rose-400/30 dark:bg-rose-500/5' : o.is_correct ? 'border-emerald-300 bg-emerald-50/50 dark:border-emerald-400/30 dark:bg-emerald-500/5' : 'border-line')}>
              <button type="button" onClick={() => setOpt(j, { is_correct: true })} title="Mark as correct" className={cn('shrink-0', o.is_correct ? 'text-emerald-600' : 'text-faint hover:text-muted')}>
                {o.is_correct ? <CheckCircle2 className="size-5" /> : <Circle className="size-5" />}
              </button>
              <span className="w-4 text-xs font-semibold text-muted">{L(j)}</span>
              <input value={o.text} onChange={(e) => setOpt(j, { text: e.target.value })} placeholder={`Option ${L(j)}`} className="min-w-0 flex-1 bg-transparent py-1 text-sm outline-none placeholder:text-faint" />
              {q.options.length > 2 && <Button variant="ghost" size="icon-sm" onClick={() => onChange({ ...q, options: q.options.filter((_, k) => k !== j).map((x, k, arr) => (o.is_correct && k === 0 && !arr.some((y) => y.is_correct) ? { ...x, is_correct: true } : x)) })} aria-label="Remove option"><Trash2 className="size-3.5" /></Button>}
            </div>
          ))}
          {dups.size > 0 && <p className="flex items-center gap-1.5 text-[12.5px] text-rose-600 dark:text-rose-400"><AlertTriangle className="size-3.5" />Two options are the same answer — make each option different.</p>}
          {q.options.length < 10 && <Button variant="ghost" size="sm" icon={Plus} onClick={() => onChange({ ...q, options: [...q.options, { text: '', is_correct: false }] })}>Add option</Button>}
        </div>
        {q.evidence && <p className="rounded-lg bg-subtle px-3 py-2 text-[12.5px] text-muted"><b>From the PDF:</b> “{q.evidence}”</p>}
        <Input value={q.explanation || ''} onChange={(e) => onChange({ ...q, explanation: e.target.value })} placeholder="Explanation shown after results are released (optional)" />
      </CardBody>
    </Card>
  )
}

function AssistPanel({ difficulty, onAdd, defaultSeconds }) {
  const [f, setF] = useState({ question: '', correct_answer: '', num_options: 4 })
  const [draft, setDraft] = useState(null)
  const [busy, setBusy] = useState(false)
  // Any non-blank question and answer is valid: "2+3" → "5", "x", "def", or a long paragraph.
  const ready = f.question.trim().length > 0 && f.correct_answer.trim().length > 0
  const draftDups = draft ? duplicateIndexes(draft.options) : new Set()
  const draftOk = !!draft && draft.text.trim() && !draftDups.size && draft.options.every((o) => o.text.trim()) && draft.options.filter((o) => o.is_correct).length === 1

  const generate = async () => {
    if (!ready || busy) return
    setBusy(true)
    try {
      const body = { question: f.question.trim(), correct_answer: f.correct_answer.trim(), num_options: Number(f.num_options), difficulty }
      const r = await api('/api/assessments/ai/distractors', { method: 'POST', body })
      let opts = r.options
      if (!opts) { // older API: shuffle here
        opts = [{ text: body.correct_answer, is_correct: true }, ...r.distractors.map((d) => ({ text: d, is_correct: false }))]
        for (let i = opts.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [opts[i], opts[j]] = [opts[j], opts[i]] }
      }
      setDraft((d) => ({ text: body.question, explanation: '', source: 'ai_assisted', time_limit_s: d?.time_limit_s || defaultSeconds, options: opts,
        meta: [r.kind_label, r.provider === 'local' ? 'computed locally (no AI request)' : [r.provider, r.model].filter(Boolean).join(' · '), r.latency_ms != null && `${(r.latency_ms / 1000).toFixed(1)} s`, r.topped_up && `${r.topped_up} option${r.topped_up > 1 ? 's' : ''} filled in by rules`, r.note].filter(Boolean).join(' · ') }))
    } catch (e) { toast.error('AI could not generate options', { description: `${e.message} Your question and answer are kept – try again in a moment, or press Manual to type the options yourself.`, duration: 9000 }) } finally { setBusy(false) }
  }
  const setOpt = (j, patch) => setDraft((d) => ({ ...d, options: d.options.map((x, k) => (k === j ? { ...x, ...patch } : patch.is_correct ? { ...x, is_correct: false } : x)) }))

  return (
    <div className="space-y-3">
      <p className="text-xs text-muted">Enter the question and its correct answer — short ones like “2+3” → “5” work too. AI writes realistic incorrect options.</p>
      <Field label="Question">{(i) => <Textarea id={i} rows={2} value={f.question} onChange={(e) => setF({ ...f, question: e.target.value })} placeholder="Which keyword defines a function in Python?" />}</Field>
      <div className="grid grid-cols-[1fr_96px] gap-2">
        <Field label="Correct answer">{(i) => <Input id={i} value={f.correct_answer} onChange={(e) => setF({ ...f, correct_answer: e.target.value })} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); generate() } }} placeholder="def" />}</Field>
        <Field label="Options">{(i) => <Select id={i} value={f.num_options} onChange={(e) => setF({ ...f, num_options: e.target.value })}>{[2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => <option key={n}>{n}</option>)}</Select>}</Field>
      </div>
      <div className="flex gap-2">
        <Button className="flex-1" icon={Wand2} loading={busy} disabled={!ready} onClick={generate}>Generate distractors</Button>
        <Button variant="secondary" disabled={!ready} title="Add without AI and type the other options yourself"
          onClick={() => { const q = blankQ(Number(f.num_options), defaultSeconds); q.text = f.question.trim(); q.options[0].text = f.correct_answer.trim(); onAdd(q); setF({ ...f, question: '', correct_answer: '' }) }}>Manual</Button>
      </div>
      {!ready && (f.question || f.correct_answer) && <p className="text-[12px] text-faint">Enter both the question and its correct answer.</p>}
      {draft && (
        <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="space-y-2 rounded-xl border border-brand-200 bg-brand-50/40 p-3 dark:border-brand-400/20 dark:bg-brand-500/5">
          <div className="flex items-start gap-2">
            <input aria-label="Question text" value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} className="min-w-0 flex-1 bg-transparent text-[13px] font-medium outline-none" />
            <DurationButton value={draft.time_limit_s || defaultSeconds} title="Question timer" onChange={(v) => setDraft({ ...draft, time_limit_s: v })} />
          </div>
          {draft.options.map((o, j) => (
            <div key={j} className={cn('flex items-center gap-2 rounded-md text-[13px]', draftDups.has(j) && 'bg-rose-50 ring-1 ring-rose-300 dark:bg-rose-500/10 dark:ring-rose-400/30')}>
              <button type="button" onClick={() => setOpt(j, { is_correct: true })} title={o.is_correct ? 'Correct answer' : 'Mark as correct'}
                className={cn('grid size-5 place-items-center rounded text-[11px] font-semibold', o.is_correct ? 'bg-emerald-600 text-white' : 'bg-surface ring-1 ring-line hover:ring-emerald-400')}>{L(j)}</button>
              <input aria-label={`Option ${L(j)}`} value={o.text} onChange={(e) => setOpt(j, { text: e.target.value })} className="min-w-0 flex-1 bg-transparent py-0.5 outline-none" />
              {o.is_correct && <span className="text-[10.5px] font-medium text-emerald-700 dark:text-emerald-400">correct</span>}
            </div>
          ))}
          {draftDups.size > 0 && <p className="text-[12px] text-rose-600 dark:text-rose-400">Highlighted options are the same answer — edit one or regenerate.</p>}
          <div className="flex items-center justify-between pt-1">
            <span className="text-[11px] text-faint">{draft.meta}</span>
            <div className="flex gap-1.5"><Button size="sm" variant="ghost" onClick={generate} loading={busy} disabled={!ready}>Regenerate</Button><Button size="sm" icon={CheckCircle2} disabled={!draftOk} onClick={() => { const { meta: _meta, ...q } = draft; onAdd({ ...q, text: q.text.trim(), options: q.options.map((o) => ({ ...o, text: o.text.trim() })) }); setDraft(null); setF({ ...f, question: '', correct_answer: '' }); toast.success('Question added — review it in the list') }}>Approve & add</Button></div>
          </div>
        </motion.div>
      )}
    </div>
  )
}

function GeneratePanel({ meta, existing, onGenerated }) {
  const [f, setF] = useState({ topic: meta.topic || '', difficulty: meta.difficulty || 'medium', num_questions: 5, num_options: 4 })
  const [job, setJob] = useState(null)        // live progress of the running generation
  const [last, setLast] = useState(null)      // result of the last finished run
  const busy = job?.status === 'running'

  useEffect(() => {
    if (!busy) return undefined
    let alive = true
    const timer = setInterval(async () => {
      try {
        const j = await api(`/api/assessments/ai/generate/jobs/${job.id}`)
        if (!alive) return
        setJob(j)
        if (j.status === 'running') return
        clearInterval(timer)
        if (j.status === 'failed') { toast.error('AI generation failed', { description: j.error }); return }
        const r = j.result
        if (r?.questions?.length) onGenerated(r)
        setLast(r)
        const partial = r && r.remaining > 0
        toast[partial ? 'warning' : 'success'](`${r?.questions?.length || 0}${partial ? ` of ${r.requested}` : ''} questions drafted`, { description: partial ? `Use “Generate remaining ${r.remaining}” to add the rest.` : 'Every answer was checked independently — still review them before publishing.' })
      } catch (e) {
        if (!alive) return
        clearInterval(timer)
        setJob(null)
        toast.error('Lost track of the generation', { description: e.message })
      }
    }, 1000)
    return () => { alive = false; clearInterval(timer) }
  }, [busy, job?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const start = async (count) => {
    setLast(null)
    try {
      const j = await api('/api/assessments/ai/generate/jobs', { method: 'POST', body: { ...f, num_questions: Number(count), num_options: Number(f.num_options), avoid: existing.slice(-100) } })
      setJob(j)
    } catch (e) { toast.error('AI generation failed', { description: e.message }) }
  }
  const cancel = async () => { try { setJob(await api(`/api/assessments/ai/generate/jobs/${job.id}/cancel`, { method: 'POST' })) } catch { /* finishing anyway */ } }
  const remaining = last?.remaining || 0
  const n = Number(f.num_questions) || 0
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted">AI writes the questions, options, correct answers and explanations, then checks every answer independently. You review and edit everything before publishing.</p>
      <Field label="Topic or concept">{(i) => <Input id={i} value={f.topic} disabled={busy} onChange={(e) => setF({ ...f, topic: e.target.value })} placeholder="Python Programming" />}</Field>
      <div className="grid grid-cols-3 gap-2">
        <Field label="Difficulty">{(i) => <Select id={i} value={f.difficulty} disabled={busy} onChange={(e) => setF({ ...f, difficulty: e.target.value })}><option value="easy">Easy</option><option value="medium">Medium</option><option value="hard">Hard</option></Select>}</Field>
        <Field label="Questions">{(i) => <Input id={i} type="number" min={1} max={30} value={f.num_questions} disabled={busy} onChange={(e) => setF({ ...f, num_questions: e.target.value })} />}</Field>
        <Field label="Options">{(i) => <Select id={i} value={f.num_options} disabled={busy} onChange={(e) => setF({ ...f, num_options: e.target.value })}>{[2, 3, 4, 5, 6, 7, 8, 9, 10].map((k) => <option key={k}>{k}</option>)}</Select>}</Field>
      </div>
      {busy ? (
        <div className="space-y-2 rounded-xl border border-line bg-subtle p-3" role="status" aria-live="polite">
          <div className="flex items-center justify-between gap-2 text-sm"><span className="font-medium text-ink">{job.message || 'Starting…'}</span><span className="tabular text-xs text-muted">{job.generated || 0}/{job.requested}</span></div>
          <Progress value={job.requested ? ((job.generated || 0) / job.requested) * 100 : 0} />
          <div className="flex items-center justify-between text-xs text-faint"><span>{job.rejected ? `${job.rejected} replaced so far` : 'Large sets are generated in batches'}{job.model ? ` · ${job.model}` : ''}</span><Button size="sm" variant="ghost" onClick={cancel}>Stop</Button></div>
        </div>
      ) : (
        <Button className="w-full" icon={Sparkles} disabled={f.topic.trim().length < 2 || n < 1 || n > 30} onClick={() => start(n)}>Generate questions</Button>
      )}
      {!busy && remaining > 0 && (
        <Callout tone="amber" title={`${last.questions.length} of ${last.requested} questions generated`}>
          <span className="block">The valid questions were added. {last.warnings?.[0]?.split('(')[1]?.split(')')[0] ? `Stopped: ${last.warnings[0].split('(')[1].split(')')[0]}.` : ''}</span>
          <Button size="sm" className="mt-2" icon={Sparkles} onClick={() => start(remaining)}>Generate remaining {remaining}</Button>
        </Callout>
      )}
      {!busy && last && last.dropped?.length > 0 && <p className="text-xs text-faint">{last.dropped.length} weak question{last.dropped.length === 1 ? ' was' : 's were'} rejected and replaced automatically.</p>}
      {!busy && last && <p className="text-center text-xs text-faint">Last run: {last.questions.length} questions · {last.verified} answer-checked · {last.provider}/{last.model}{last.fallback ? ' (fallback)' : ''} · {(last.latency_ms / 1000).toFixed(1)} s</p>}
    </div>
  )
}
