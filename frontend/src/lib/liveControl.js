// Starting and revealing a question must work on a weak connection: repeated safely, and always with a clear outcome.
import { timedApi } from './serverClock'

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
/** No answer, or the server failed: the request may or may not have arrived. */
export const unsure = (e) => !e?.status || e.status >= 500

/**
 * POST that is sent again (at most twice) when no answer came back. Safe because the server changes nothing for a
 * repeat: the question was already started or revealed, the time keeps running from the first request, no new code.
 */
export async function sendSafely(path, body, { onRetry, tries = 3 } = {}) {
  for (let n = 0; ; n += 1) {
    try {
      return await timedApi(path, { method: 'POST', body: n ? { ...body, repeat: true } : body, timeout: 25000 })
    } catch (e) {
      if (!unsure(e) || n + 1 >= tries) throw e
      onRetry?.(n + 1)
      await sleep(1500 * (n + 1))
    }
  }
}

/** What to tell the trainer when it failed, after asking the server for the current state (`now`, null if that failed too). */
export function outcome(e, now, { done, label }) {
  if (now && done(now)) return { ok: true }
  if (!unsure(e)) return { title: e.message }
  if (!now) return { title: `${label}: no answer from the server`, description: 'It is not known whether it arrived. Pressing again is safe: a question never starts twice and its time is not reset.' }
  return { title: `${label}: not done yet`, description: `${e.status === 503 ? 'The server is very busy.' : e.status ? 'The server had a problem.' : 'No answer from the server.'} Nothing was lost: scans and answers are kept. Press again.` }
}
