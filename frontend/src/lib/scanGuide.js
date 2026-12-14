// What the privacy scanner says. Without a camera picture the words have to tell where to point the phone.
// Pure functions, so they can be tested without a camera.

/** The codes of one question that may be chosen now. Codes of two questions in view are never mixed. */
export function choices(tracks) {
  const valid = tracks.filter((t) => t.info.valid && t.info.letter)
  const groups = new Map()
  for (const t of valid) { const k = `${t.info.aid}/${t.info.question}`; groups.set(k, [...(groups.get(k) || []), t]) }
  const sorted = [...groups.values()].sort((a, b) => b.length - a.length)
  const mixed = sorted.length > 1 && sorted[0].length === sorted[1].length
  const list = mixed ? [] : (sorted[0] || []).slice().sort((a, b) => (a.info.letter < b.info.letter ? -1 : 1))
  return { list, mixed, question: list[0]?.info.question ?? null, options: list[0]?.info.options ?? 0 }
}

const mid = (pts, k) => pts.reduce((s, p) => s + p[k], 0) / pts.length

/** One short instruction. `size` is the screen, `idle` how long no code was seen (ms). */
export function guidance({ status, error, dark, list, mixed, options, others, checking, size, idle, single, found, refused }) {
  if (status === 'error') return error
  if (status !== 'live') return 'Starting the camera…'
  if (found) return `Question ${found} found.`
  if (mixed) return 'Two questions are in view. Point at the codes of one question.'
  if (!list.length) {
    if (checking) return 'Checking the code…'
    if (others && refused) return refused
    if (others) return single ? 'This is not the code of the question. Point at the large QR code on the big screen.' : 'This code is not part of your assessment. Point at the codes beside the answers.'
    if (dark) return 'Too dark, or the camera is covered. Uncover the camera or turn on the flashlight.'
    return idle > 5000 ? 'No code found yet. Hold the phone upright and steady, move closer or zoom in.' : `Point the back camera at the QR code${single ? '' : 's'} on the big screen.`
  }
  if (list.length >= options) return 'Tap the letter of your answer.'
  const all = list.flatMap((t) => t.disp)
  const dx = mid(all, 'x') / (size.w || 1) - 0.5
  const dy = mid(all, 'y') / (size.h || 1) - 0.5
  const way = Math.max(Math.abs(dx), Math.abs(dy)) < 0.2 ? null : Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? 'right' : 'left') : dy > 0 ? 'down' : 'up'
  return `${list.length} of ${options} answers in view. ${way ? `Move the phone a little ${way}` : 'Step back or zoom out'} to see all.`
}

/** Places round letter buttons on their codes; buttons that would overlap are moved apart. */
export function placeLetters(list, size, d = 56) {
  const items = list.map((t) => ({ t, x: mid(t.disp, 'x'), y: mid(t.disp, 'y') })).sort((a, b) => a.y - b.y || a.x - b.x)
  const top = 84 + d / 2
  const bottom = Math.max(top, (size.h || 640) - 250 - d / 2)      // clear of the bars
  for (const a of items) { a.x = Math.min((size.w || 360) - d / 2 - 8, Math.max(d / 2 + 8, a.x)); a.y = Math.min(bottom, Math.max(top, a.y)) }
  for (let round = 0; round < 12; round++) {
    let moved = false
    for (let i = 0; i < items.length; i++) for (let j = i + 1; j < items.length; j++) {
      const a = items[i]; const b = items[j]
      const gap = d + 6 - Math.hypot(a.x - b.x, a.y - b.y)
      if (gap <= 0.5) continue
      const l = Math.hypot(b.x - a.x, b.y - a.y)
      const ux = l > 1 ? (b.x - a.x) / l : 0; const uy = l > 1 ? (b.y - a.y) / l : 1
      a.x -= (ux * gap) / 2; a.y -= (uy * gap) / 2; b.x += (ux * gap) / 2; b.y += (uy * gap) / 2
      moved = true
    }
    for (const a of items) { a.x = Math.min((size.w || 360) - d / 2 - 8, Math.max(d / 2 + 8, a.x)); a.y = Math.min(bottom, Math.max(top, a.y)) }
    if (!moved) break
  }
  return items
}
