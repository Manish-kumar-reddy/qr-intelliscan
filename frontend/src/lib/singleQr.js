// One QR code per question: what the phone shows, decided from the server's state (GET /scan/status).
// A pure function, so it can be tested without a camera.

/** The assessments without any code: Projector Assessment, Board Question (answers on the phones, shuffled) and Board
 *  Question and Answers (people wait, the trainer reveals, only letters on the phones). */
export const NO_QR = ['projector', 'board_question', 'board_letters']
export const noCode = (p) => NO_QR.includes(p)
/** People get ready while no time runs, then the trainer reveals the question. */
export const waits = (p) => p === 'scan_first' || p === 'board_letters'
/** The trainer starts every question (and reveals it, where people wait). */
export const trainerPaced = (p) => p === 'scan_first' || noCode(p)

/**
 * @param s     the last answer of /api/assessments/scan/status, or null before the first one
 * @param aid   the assessment, when it is known
 * @returns 'scan' | 'loading' | 'wait' | 'before' | 'ended' | 'finished', and with "scan first, reveal later" also
 *          'ready' (scanned, the question is still hidden) | 'answer' (revealed: choose a letter) | 'missed' (not scanned)
 *          Without a code only 'answer' while a question runs, otherwise 'wait'; Board Question and Answers also
 *          'ready' while people wait for the reveal (the page itself tells the server that this person is there).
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
  if (s.presentation === 'board_letters' && s.current.phase === 'scanning') return 'ready'
  if (noCode(s.presentation)) return s.current.phase === 'running' && s.answer ? 'answer' : 'wait'   // no code: answer or wait
  if (s.presentation !== 'scan_first') return 'scan'
  if (s.current.phase === 'scanning') return s.current.ready ? 'ready' : 'scan'
  return s.answer ? 'answer' : 'missed'
}

/** The permission to answer that the server gives after the reveal, in the shape of an opened question. */
export function revealed(s) {
  const a = s?.rescan?.answer || s?.answer
  return a ? { answer_pass: a.answer_pass, letters: a.letters, choices: a.choices || null, timing: a.timing, already_answered: a.already_answered, rescan: a.rescan,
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
