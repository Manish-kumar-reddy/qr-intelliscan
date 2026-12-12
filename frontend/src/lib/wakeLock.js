// Keeps the screen from dimming and locking *by itself* (Screen Wake Lock API, HTTPS only).
// It cannot stop someone from pressing the power button, and the system may still release it (e.g. battery saver).
import { useEffect, useState } from 'react'

/** 'on' | 'off' | 'unsupported' | 'blocked' */
export function useWakeLock(wanted) {
  const supported = typeof navigator !== 'undefined' && 'wakeLock' in navigator
  const [status, setStatus] = useState(supported ? 'off' : 'unsupported')
  useEffect(() => {
    if (!supported || !wanted) return undefined
    let lock = null
    let stopped = false
    let asking = false
    const acquire = async () => {
      if (stopped || asking || lock || document.visibilityState !== 'visible') return
      asking = true
      try {
        const l = await navigator.wakeLock.request('screen')
        if (stopped) { l.release().catch(() => {}); return }
        lock = l
        setStatus('on')
        l.addEventListener('release', () => { lock = null; if (!stopped) setStatus('off') })
      } catch { if (!stopped) setStatus('blocked') } finally { asking = false }
    }
    acquire()
    // The browser drops the lock whenever the page is hidden; take it again on return (and on the next tap, which
    // some browsers require).
    document.addEventListener('visibilitychange', acquire)
    document.addEventListener('pointerdown', acquire)
    return () => {
      stopped = true
      document.removeEventListener('visibilitychange', acquire)
      document.removeEventListener('pointerdown', acquire)
      lock?.release().catch(() => {})
      setStatus('off')
    }
  }, [wanted, supported])
  return status
}
