// Release or hide the results of one assessment: the question that is asked first, and the small action in the list.
import { toast } from 'sonner'
import { api } from '../lib/api'
import { Badge } from './ui/primitives'
import { useConfirm } from './ui/dialog'

/** Title, text and button of the question. The "show correct answers" setting of the assessment is only described, never changed. */
export const releaseQuestion = (a) => (a.results_released
  ? { title: 'Hide results from interns?', description: 'Interns will no longer see scores or correct answers.', confirmLabel: 'Hide results' }
  : { title: 'Release results to interns?', confirmLabel: 'Release results',
    description: a.exam_settings && a.exam_settings.show_answers === false ? 'Participants will see their score. Correct answers stay hidden (exam settings).' : `Participants will see their score, the correct answers and explanations.${a.mode === 'mobile' ? '' : ' Rescans are no longer possible once results are released.'}` })

/** Badge with the action under it. onDone receives the fresh assessment. The server decides who may do this. */
export function ResultsCell({ a, onDone }) {
  const confirm = useConfirm()
  const released = a.results_released
  const writing = !released && a.mode === 'mobile' && a.state !== 'ended'      // the server refuses: others are still writing
  const q = releaseQuestion(a)
  const ask = (e) => {
    e.stopPropagation()                                                        // the row itself opens the assessment
    confirm({ ...q, description: <><b className="text-fg">{a.title}</b><br />{q.description}</>, action: async () => {
      try {
        onDone(await api(`/api/assessments/${a.id}/release`, { method: 'POST', params: { released: !released } }))
        toast.success(released ? 'Results hidden' : 'Results released')
      } catch (err) { toast.error(err.message); throw err }
    } })
  }
  return (
    <div className="flex flex-col items-start gap-1">
      {released ? <Badge tone="green">Released</Badge> : <Badge>Hidden</Badge>}
      {/* No width of its own, so that the columns stay as wide as they were. */}
      {a.status !== 'draft' && <span className="w-0 min-w-full"><button type="button" onClick={ask} onKeyDown={(e) => e.stopPropagation()} disabled={writing} title={writing ? 'End the assessment first' : undefined} data-testid={`results-action-${a.id}`}
        className="whitespace-nowrap rounded text-[11px] font-medium text-brand-600 hover:underline focus-visible:outline-2 focus-visible:outline-brand-500 disabled:cursor-not-allowed disabled:text-faint disabled:no-underline dark:text-brand-300 dark:disabled:text-faint">{q.confirmLabel}</button></span>}
    </div>
  )
}
