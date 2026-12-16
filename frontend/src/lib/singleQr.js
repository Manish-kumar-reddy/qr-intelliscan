// One QR code per question: what the phone shows, decided from the server's state (GET /scan/status).
// A pure function, so it can be tested without a camera.

/**
 * @param s     the last answer of /api/assessments/scan/status, or null before the first one
 * @param aid   the assessment, when it is known
 * @returns 'scan' | 'loading' | 'wait' | 'before' | 'ended' | 'finished', and with "scan first, reveal later" also
 *          'ready' (scanned, the question is still hidden) | 'answer' (revealed: choose a letter) | 'missed' (not scanned)
 *          With the projector assessment (no QR) only 'answer' while a question runs, otherwise 'wait'.
 */
export function screenFor(s, aid) {
  if (!aid) return 'scan'                                // opened from the menu: the first code says which assessment it is
  if (!s) return 'loading'
  if (s.rescan) return s.rescan.answer ? 'answer' : 'scan'       // the trainer allowed one more answer
  if (s.total > 0 && s.answered >= s.total) return 'finished'
  if (s.state === 'scheduled') return 'before'
  if (s.state !== 'active') return 'ended'
  if (!s.timed) return 'scan'
  if (!s.current || s.current.answered) return 'wait'
  if (s.presentation === 'projector') return s.current.phase === 'running' && s.answer ? 'answer' : 'wait'   // no code: letters or waiting
  if (s.presentation !== 'scan_first') return 'scan'
  if (s.current.phase === 'scanning') return s.current.ready ? 'ready' : 'scan'
  return s.answer ? 'answer' : 'missed'
}

/** The permission to answer that the server gives after the reveal, in the shape of an opened question. */
export function revealed(s) {
  const a = s?.rescan?.answer || s?.answer
  return a ? { answer_pass: a.answer_pass, letters: a.letters, timing: a.timing, already_answered: a.already_answered, rescan: a.rescan,
    question: { id: a.id, number: a.number, total: a.total } } : null
}

/** Which letters these are, with their time: letters closed because the time ran out stay closed until the server
 *  gives this question a new time (the trainer added time) or a rescan. */
export const lettersKey = (q) => (q ? `${q.question.id}|${q.rescan?.id ?? ''}|${q.timing?.closes_at ?? ''}` : null)

/** An opened question is still the one to answer. Without a timer, or with a rescan, only the server decides. */
export function stillOpen(opened, s) {
  if (!opened || !s || opened.rescan || !s.timed) return true
  if (s.state !== 'active') return false
  return !!s.current && s.current.id === opened.question.id && !s.current.answered
}
