import { useEffect, useState } from 'react'

/** Shown while API requests are unusually slow - on the free cloud plan the server sleeps when idle and takes up
 * to a minute to start. Requests keep waiting (and safe ones are retried), so the user only needs to wait. */
export function WakeNotice() {
  const [waking, setWaking] = useState(false)
  useEffect(() => {
    const on = (e) => setWaking(!!e.detail)
    window.addEventListener('qris:waking', on)
    return () => window.removeEventListener('qris:waking', on)
  }, [])
  if (!waking) return null
  return (
    <div role="status" aria-live="polite" className="fixed inset-x-0 bottom-4 z-[100] mx-auto flex w-fit max-w-[92vw] items-center gap-3 rounded-full border border-line bg-surface px-4 py-2 text-[13px] shadow-lg">
      <span className="size-2.5 shrink-0 animate-pulse rounded-full bg-brand-500" />
      <span><span className="font-medium">Starting the server…</span> <span className="text-muted">This can take up to a minute after a quiet period. Please keep this page open.</span></span>
    </div>
  )
}
