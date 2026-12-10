import { useEffect, useState } from 'react'

/** Non-blocking progress indicator for slow requests (e.g. the first request after the free cloud server has been
 * idle). A slim bar along the top edge appears after 1.5 s; only if the wait passes 10 s does a small caption explain
 * it. Nothing covers the page and nothing needs to be dismissed; screen readers get one polite status message. */
export function WakeNotice() {
  const [slow, setSlow] = useState(false)
  const [long, setLong] = useState(false)
  useEffect(() => {
    const on = (e) => setSlow(!!e.detail)
    window.addEventListener('qris:waking', on)
    return () => window.removeEventListener('qris:waking', on)
  }, [])
  useEffect(() => {
    if (!slow) { setLong(false); return }
    const t = setTimeout(() => setLong(true), 8500)
    return () => clearTimeout(t)
  }, [slow])
  if (!slow) return null
  return (
    <div className="pointer-events-none fixed inset-x-0 top-0 z-[100]" role="status" aria-live="polite">
      <div className="h-[3px] w-full overflow-hidden bg-brand-500/15">
        <div className="qris-progress h-full w-1/3 rounded-full bg-brand-500" />
      </div>
      {long
        ? <p className="mx-auto mt-2 w-fit rounded-md bg-surface/90 px-2.5 py-1 text-[12px] text-muted shadow-sm ring-1 ring-line backdrop-blur">Connecting to the server… this can take a little longer after a quiet period.</p>
        : <span className="sr-only">Loading</span>}
    </div>
  )
}
