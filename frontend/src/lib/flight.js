// Requests that must not pile up. Pure, so it can be tested without a browser.

/**
 * One call of `fn` at a time. A call while one runs does not start another: it waits for one more run after the
 * current one, however many calls arrived meanwhile (a burst of hints becomes at most two requests).
 * `idle` calls (timers) are simply skipped while one runs.
 */
export function oneAtATime(fn) {
  let now = null
  let next = null
  const run = () => {
    now = Promise.resolve().then(fn).finally(() => { now = null })
    return now
  }
  const call = ({ idle = false } = {}) => {
    if (!now) return run()
    if (idle) return now
    next ||= now.catch(() => {}).then(() => { next = null; return run() })
    return next
  }
  return call
}

/** The newer of two server answers (by server_now): an answer that left the server earlier never replaces a later one. */
export function newer(prev, r) {
  if (!prev?.server_now || !r?.server_now) return r
  return Date.parse(r.server_now) < Date.parse(prev.server_now) ? prev : r
}
