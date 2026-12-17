// Which camera requests may show the browser's permission question (and so may take the focus from the page).
//
// Only those run inside quiet() (proctor.js), where lost focus and size changes are not counted. Once the camera is
// allowed - the browser says so, or, where it cannot tell, a request in this page already got past the question - a
// repeated try (e.g. every few seconds while another app holds the camera) keeps every lost focus counted.
const PAST_QUESTION = new Set(['NotReadableError', 'AbortError', 'OverconstrainedError', 'TrackStartError'])

export function cameraAsker(quiet, permissions = () => globalThis.navigator?.permissions) {
  let allowed = false
  const mayAsk = async () => {
    try {
      const p = await permissions()?.query?.({ name: 'camera' })
      if (p?.state) return p.state !== 'granted'
    } catch { /* the browser cannot tell */ }
    return !allowed
  }
  const ask = async (fn) => {
    const question = await mayAsk()
    try {
      const s = await (question ? quiet(fn) : fn())
      allowed = true
      return s
    } catch (e) {
      if (PAST_QUESTION.has(e?.name)) allowed = true
      throw e
    }
  }
  return { ask, mayAsk }
}
