// One QR code per question: what the phone shows, decided from the server's state (GET /scan/status).
// A pure function, so it can be tested without a camera.

/**
 * @param s     the last answer of /api/assessments/scan/status, or null before the first one
 * @param aid   the assessment, when it is known
 * @returns 'scan' | 'loading' | 'wait' | 'before' | 'ended' | 'finished'
 */
export function screenFor(s, aid) {
  if (!aid) return 'scan'                                // opened from the menu: the first code says which assessment it is
  if (!s) return 'loading'
  if (s.rescan) return 'scan'                            // the trainer allowed one more answer
  if (s.total > 0 && s.answered >= s.total) return 'finished'
  if (s.state === 'scheduled') return 'before'
  if (s.state !== 'active') return 'ended'
  if (!s.timed) return 'scan'
  return s.current && !s.current.answered ? 'scan' : 'wait'
}

/** An opened question is still the one to answer. Without a timer, or with a rescan, only the server decides. */
export function stillOpen(opened, s) {
  if (!opened || !s || opened.rescan || !s.timed) return true
  if (s.state !== 'active') return false
  return !!s.current && s.current.id === opened.question.id && !s.current.answered
}
