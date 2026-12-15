// Server-synchronised clock for live countdowns.
//
// Every device computes "now" as Date.now() + offset, where offset is estimated from the server's
// `server_now` timestamp and the request round-trip (NTP-style midpoint). The sample with the smallest
// round-trip in the last minute wins, so a slow response never skews the clock. Countdowns are then
// derived from the server's absolute `closes_at`, which means every phone, laptop and projector shows
// the same remaining time, and a page refresh cannot reset or extend a timer.
import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from './api'
import { newer, oneAtATime } from './flight'

let offsetMs = 0
let best = null // { rtt, at }

export function noteServerTime(serverIso, sentAt, receivedAt) {
  if (!serverIso) return
  const server = Date.parse(serverIso)
  if (Number.isNaN(server)) return
  const rtt = Math.max(0, receivedAt - sentAt)
  const stale = !best || receivedAt - best.at > 60000
  if (stale || rtt <= best.rtt) {
    offsetMs = server - (sentAt + receivedAt) / 2
    best = { rtt, at: receivedAt }
  }
}

export const serverNow = () => Date.now() + offsetMs
export const clockOffset = () => offsetMs

/** api() that also feeds the clock with the response's server_now. */
export async function timedApi(path, opts) {
  const sentAt = Date.now()
  const r = await api(path, opts)
  const at = r?.server_now || r?.live?.server_now
  noteServerTime(at, sentAt, Date.now())
  return r
}

/** Poll an endpoint that returns server_now; keeps the clock in sync. Pauses while the tab is hidden. */
export function useServerPoll(path, { interval = 2000, enabled = true } = {}) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const pathRef = useRef(path)
  pathRef.current = path
  // One request at a time: messages, timers and countdowns that ask together cause one more request, never a pile.
  // (Without this a phone once sent hundreds per second and the server stood still for everybody.)
  const load = useMemo(() => {
    const one = oneAtATime(async () => {
      try {
        const r = await timedApi(path)
        if (pathRef.current === path) { setData((d) => newer(d, r)); setError(null) }
        return r
      } catch (e) {
        if (pathRef.current === path) setError(e)
        return null
      }
    })
    return (opts) => (enabled && path ? one(opts?.idle ? opts : undefined) : Promise.resolve(null))
  }, [path, enabled])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (!enabled || !interval) return
    const t = setInterval(() => { if (document.visibilityState === 'visible') load({ idle: true }) }, interval)
    const onVis = () => { if (document.visibilityState === 'visible') load() }
    document.addEventListener('visibilitychange', onVis)
    return () => { clearInterval(t); document.removeEventListener('visibilitychange', onVis) }
  }, [interval, load, enabled])
  return { data, error, reload: load, setData }
}

/**
 * Remaining milliseconds until `closesAt` (ISO), on the synchronised clock. Re-renders every animation frame
 * while running (smooth ring), or only every `every` ms, and calls onExpire once when it reaches zero.
 */
export function useCountdown(closesAt, { running = true, onExpire, every } = {}) {
  const deadline = closesAt ? Date.parse(closesAt) : null
  const calc = () => (deadline == null ? null : Math.max(0, deadline - serverNow()))
  const [remaining, setRemaining] = useState(calc)
  const fired = useRef(null)
  const expireRef = useRef(onExpire)
  expireRef.current = onExpire

  useEffect(() => {
    if (deadline == null) { setRemaining(null); return undefined }
    let raf
    let timer
    const tick = () => {
      const r = Math.max(0, deadline - serverNow())
      setRemaining(r)
      if (r <= 0) {
        if (fired.current !== deadline) { fired.current = deadline; expireRef.current?.() }
        return
      }
      if (every) timer = setTimeout(tick, every)
      else raf = requestAnimationFrame(tick)
    }
    if (running) tick()
    else setRemaining(Math.max(0, deadline - serverNow()))
    // Background tabs throttle rAF; resync instantly when the tab becomes visible again.
    const onVis = () => { if (document.visibilityState === 'visible' && running) { cancelAnimationFrame(raf); clearTimeout(timer); tick() } }
    document.addEventListener('visibilitychange', onVis)
    return () => { cancelAnimationFrame(raf); clearTimeout(timer); document.removeEventListener('visibilitychange', onVis) }
  }, [deadline, running, every])

  return remaining
}

/** 83 -> "1:23", 7 -> "0:07", 600 -> "10:00". */
export function fmtDuration(totalSeconds) {
  const s = Math.max(0, Math.round(totalSeconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** Clock face text: always MM:SS, rounding up so 00:00 appears exactly at the deadline. */
export function fmtClock(ms) {
  const s = Math.max(0, Math.ceil(ms / 1000))
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

export function describeDuration(totalSeconds) {
  const m = Math.floor(totalSeconds / 60)
  const s = totalSeconds % 60
  return [m && `${m} minute${m === 1 ? '' : 's'}`, s && `${s} second${s === 1 ? '' : 's'}`].filter(Boolean).join(' ') || '0 seconds'
}
