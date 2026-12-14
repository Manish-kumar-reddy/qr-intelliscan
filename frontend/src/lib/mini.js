// The small floating window with the running assessment: which assessment, hidden or not, its size and its corner.
// Kept in this browser per person. It holds only the number of the assessment; everything else comes from the server.
import { useSyncExternalStore } from 'react'

export const MIN_W = 180
export const CORNERS = ['br', 'bl', 'tl', 'tr']
const key = (uid) => `qris-mini-${uid}`
const EMPTY = { id: null, hidden: false, w: null, corner: 'br' }
const listeners = new Set()
let cache = { uid: null, raw: null, value: EMPTY }

export function readMini(uid) {
  let raw = null
  try { raw = localStorage.getItem(key(uid)) } catch { /* private mode: the copy in memory is used */ return cache.uid === uid ? cache.value : EMPTY }
  if (cache.uid !== uid || cache.raw !== raw) {
    let v = {}
    try { v = JSON.parse(raw) || {} } catch { /* damaged entry */ }
    cache = { uid, raw, value: { id: Number(v.id) || null, hidden: !!v.hidden, w: Number(v.w) || null, corner: CORNERS.includes(v.corner) ? v.corner : 'br' } }
  }
  return cache.value
}

export function setMini(uid, patch) {
  const value = { ...readMini(uid), ...patch }
  const raw = JSON.stringify(value)
  cache = { uid, raw, value }
  try { localStorage.setItem(key(uid), raw) } catch { /* private mode */ }
  listeners.forEach((f) => f())
}

/** Follow this assessment. A new one appears even when the preview of an earlier one was hidden. */
export function followAssessment(uid, id) {
  const m = readMini(uid)
  if (m.id !== Number(id)) setMini(uid, { id: Number(id), hidden: false })
}
export const unfollow = (uid, id) => { if (readMini(uid).id === Number(id)) setMini(uid, { id: null, hidden: false }) }

export function useMini(uid) {
  return useSyncExternalStore((f) => {
    listeners.add(f)
    window.addEventListener('storage', f)                  // the same person in another tab
    return () => { listeners.delete(f); window.removeEventListener('storage', f) }
  }, () => readMini(uid))
}

/** Width on this screen: 240 px (168 on a phone) unless resized; never larger than about half of the window. */
export function miniWidth(w, vw, vh) {
  const max = Math.max(MIN_W, Math.min(640, vw * (vw < 640 ? 0.8 : 0.5), (vh * 0.6 * 16) / 9))
  return Math.round(Math.min(max, w ? Math.max(MIN_W, w) : vw < 640 ? 168 : 240))
}

/** The corner nearest to the middle of the window that is being moved. */
export const nearestCorner = (x, y, vw, vh) => `${y < vh / 2 ? 't' : 'b'}${x < vw / 2 ? 'l' : 'r'}`
