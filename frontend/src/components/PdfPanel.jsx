import { useRef, useState } from 'react'
import { BookOpenText, FileText, FileUp, ListChecks, ShieldAlert, Upload, X } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { cn } from '../lib/utils'
import { Button, Callout, Field, Input, Progress, Select } from './ui/primitives'

const MAX_MB = 10
const KINDS = [
  { value: 'study', icon: BookOpenText, title: 'Study material', text: 'AI writes new questions using only this PDF' },
  { value: 'paper', icon: ListChecks, title: 'Question paper', text: 'Copies the questions that are already in it' },
]

/** Questions from a PDF. Results go to the editor list, where the trainer reviews and edits them before publishing. */
export function PdfPanel({ difficulty, existing, onQuestions }) {
  const [kind, setKind] = useState('study')
  const [file, setFile] = useState(null)
  const [f, setF] = useState({ num_questions: 20, num_options: 4, difficulty: difficulty === 'mixed' || !difficulty ? 'mixed' : difficulty })
  const [job, setJob] = useState(null)
  const [last, setLast] = useState(null)
  const [consent, setConsent] = useState(false)          // asked again for every file and kind
  const input = useRef(null)
  const busy = job?.status === 'running'
  const n = Number(f.num_questions)

  const pick = (x) => {
    if (!x) return
    if (x.type !== 'application/pdf' && !/\.pdf$/i.test(x.name)) { toast.error('Choose a PDF file.'); return }
    if (x.size > MAX_MB * 1024 * 1024) { toast.error(`The PDF must be smaller than ${MAX_MB} MB.`); return }
    setFile(x); setLast(null); setConsent(false)
  }
  const start = async () => {
    setLast(null)
    const form = new FormData()
    form.append('file', file)
    form.append('kind', kind)
    form.append('num_questions', kind === 'paper' ? 100 : n)
    form.append('num_options', f.num_options)
    form.append('difficulty', f.difficulty)
    form.append('ai_consent', consent)
    form.append('avoid', JSON.stringify(existing.slice(-100)))
    try {
      let j = await api('/api/assessments/ai/pdf/jobs', { method: 'POST', form })
      setJob(j)
      let misses = 0
      while (j.status === 'running') {
        await new Promise((r) => setTimeout(r, 1000))
        try { j = await api(`/api/assessments/ai/generate/jobs/${j.id}`); misses = 0; setJob(j) } catch (e) { if (e.status === 404 || ++misses > 5) throw e }
      }
      if (j.status === 'failed') { setLast({ error: j.error }); return }
      const r = j.result
      setLast(r)
      if (r.questions.length) onQuestions(r, kind)
      toast[r.remaining || r.warnings.length ? 'warning' : 'success'](`${r.questions.length} questions added to the list`, { description: 'Review them before publishing.' })
    } catch (e) { setJob(null); setLast({ error: e.message }) }
  }
  const stop = async () => { try { await api(`/api/assessments/ai/generate/jobs/${job.id}/cancel`, { method: 'POST' }) } catch { /* finishing anyway */ } }

  return (
    <div className="space-y-3" data-testid="pdf-panel">
      <div className="grid grid-cols-2 gap-2">{KINDS.map((k) => (
        <button key={k.value} type="button" disabled={busy} aria-pressed={kind === k.value} onClick={() => { setKind(k.value); setLast(null); setConsent(false) }} className={cn('rounded-xl border p-3 text-left transition disabled:opacity-60', kind === k.value ? 'border-brand-600 bg-brand-50/60 dark:bg-brand-500/10' : 'border-line hover:border-brand-300')}>
          <k.icon className="size-4 text-brand-600 dark:text-brand-300" /><span className="mt-1 block text-[13px] font-semibold">{k.title}</span><span className="block text-[11.5px] text-muted">{k.text}</span></button>))}</div>
      <input ref={input} type="file" accept="application/pdf,.pdf" className="hidden" data-testid="pdf-file" onChange={(e) => { pick(e.target.files?.[0]); e.target.value = '' }} />
      {file ? (
        <div className="flex items-center gap-2 rounded-xl border border-line p-3 text-[13px]"><FileText className="size-4 shrink-0 text-muted" /><span className="min-w-0 flex-1 truncate font-medium">{file.name}</span><span className="text-xs text-muted">{(file.size / 1024 / 1024).toFixed(1)} MB</span>{!busy && <Button variant="ghost" size="icon-sm" aria-label="Remove file" onClick={() => setFile(null)}><X className="size-4" /></Button>}</div>
      ) : (
        <button type="button" onClick={() => input.current.click()} onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); pick(e.dataTransfer.files?.[0]) }} className="flex w-full flex-col items-center gap-1.5 rounded-xl border-2 border-dashed border-line bg-subtle/40 px-4 py-6 hover:border-brand-400"><FileUp className="size-6 text-muted" /><span className="text-[13px] font-medium">Choose or drop a PDF</span><span className="text-xs text-muted">Up to {MAX_MB} MB and 200 pages. Scanned pages work too (up to 40).</span></button>
      )}
      {kind === 'study' ? (
        <div className="grid grid-cols-3 gap-2">
          <Field label="Questions">{(i) => <Input id={i} type="number" min={1} max={100} value={f.num_questions} disabled={busy} onChange={(e) => setF({ ...f, num_questions: e.target.value })} />}</Field>
          <Field label="Options">{(i) => <Select id={i} value={f.num_options} disabled={busy} onChange={(e) => setF({ ...f, num_options: e.target.value })}>{[2, 3, 4, 5, 6, 7, 8, 9, 10].map((k) => <option key={k}>{k}</option>)}</Select>}</Field>
          <Field label="Difficulty">{(i) => <Select id={i} value={f.difficulty} disabled={busy} onChange={(e) => setF({ ...f, difficulty: e.target.value })}><option value="mixed">Mixed</option><option value="easy">Easy</option><option value="medium">Medium</option><option value="hard">Hard</option></Select>}</Field>
        </div>
      ) : <p className="text-xs text-muted">Up to 100 numbered questions with their options are copied word for word, with answers from the answer key. Without a key, AI suggests answers that you must verify.</p>}
      {file && !busy && (
        <Callout tone="amber" icon={ShieldAlert} title={kind === 'study' ? 'This document will be sent to Google Gemini' : 'Keep this document private, or allow AI?'}>
          <span className="block" data-testid="pdf-privacy">{kind === 'study'
            ? 'The text of the whole PDF (and images of scanned pages) leaves this server and goes to Google. On the free tier, Google may use it to improve its products and people may review it. Do not upload confidential, personal or customer information.'
            : 'Papers with normal text and an answer key are read on this server only. AI is needed for scanned pages, unusual layouts and missing answers; that content goes to Google. On the free tier, Google may use it to improve its products and people may review it.'}</span>
          <label className="mt-3 flex cursor-pointer items-start gap-2 font-medium"><input type="checkbox" className="mt-0.5 size-4 shrink-0 accent-brand-600" checked={consent} onChange={(e) => setConsent(e.target.checked)} data-testid="pdf-consent" />
            <span>{kind === 'study' ? 'It contains nothing confidential and may be sent to Google Gemini.' : 'It contains nothing confidential. AI may be used where needed.'}</span></label>
          {kind === 'paper' && <span className="mt-1.5 block text-xs">{consent ? 'AI is allowed for this file.' : 'Not ticked: nothing is sent. Scanned pages are skipped and you mark missing answers yourself.'}</span>}
        </Callout>)}
      {busy ? (
        <div className="space-y-2 rounded-xl border border-line bg-subtle p-3" role="status" aria-live="polite">
          <div className="flex items-start justify-between gap-2 text-sm"><span className="font-medium">{job.message}</span><span className="tabular text-xs text-muted">{job.generated || 0}/{job.requested}</span></div>
          <Progress value={job.requested ? (100 * (job.generated || 0)) / job.requested : 0} />
          <div className="flex items-center justify-between text-xs text-faint"><span>Large sets can take several minutes on the free AI tier</span><Button size="sm" variant="ghost" onClick={stop}>Stop</Button></div>
        </div>
      ) : <Button className="w-full" icon={Upload} disabled={!file || (kind === 'study' && (!consent || !(n >= 1 && n <= 100)))} onClick={start}>{kind === 'study' ? 'Generate questions' : 'Import questions'}</Button>}
      {!busy && last?.error && <Callout tone="red" title="No questions added">{last.error}</Callout>}
      {!busy && last && !last.error && (
        <Callout tone={last.warnings.length ? 'amber' : 'green'} title={`${last.questions.length} questions added`}>
          {last.warnings.map((w) => <span key={w} className="mt-1 block">{w}</span>)}
          {last.warnings.length === 0 && <span>{kind === 'study' ? 'Each answer was checked against the document.' : 'Every answer came from the answer key.'} Review them before publishing.</span>}
        </Callout>)}
      <p className="text-[11.5px] text-faint">Nothing is sent to Google without your permission above. This app does not store the file.</p>
    </div>
  )
}
