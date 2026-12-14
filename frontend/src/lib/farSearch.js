// Reading small codes from the back row. The whole picture is made smaller before it is searched, which is fast but loses
// the details of a far code (it needs about 1.8 camera pixels per module). So between two looks at the whole picture one
// part of it is searched in the full resolution of the camera: the middle every second time, the other parts in turn.
// Pure: no camera and no canvas here.

const OVERLAP = 0.2

/** Parts of a w × h picture, at most `size` long, overlapping, the middle first. */
export function tiles(w, h, size) {
  const tw = Math.min(w, size); const th = Math.min(h, size)
  const count = (all, t) => (all <= t ? 1 : Math.ceil((all - t * OVERLAP) / (t * (1 - OVERLAP))))
  const nx = count(w, tw); const ny = count(h, th)
  const middle = { x: (w - tw) / 2, y: (h - th) / 2, w: tw, h: th }
  const rest = []
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) rest.push({ x: nx > 1 ? (i * (w - tw)) / (nx - 1) : 0, y: ny > 1 ? (j * (h - th)) / (ny - 1) : 0, w: tw, h: th })
  return [middle, ...rest.filter((r) => Math.abs(r.x - middle.x) + Math.abs(r.y - middle.y) > 1).sort((a, b) => far(a, middle) - far(b, middle))]
}
const far = (a, b) => Math.hypot(a.x - b.x, a.y - b.y)

export class FarSearch {
  constructor() { Object.assign(this, { turn: 0, i: 0, pos: 1, hit: null, hitAt: -Infinity, wholeAt: -Infinity, cost: 0 }) }

  /** A slow phone looks at smaller parts, less often, and rests longer. */
  get slow() { return this.cost > 250 }

  /** null: the whole picture; otherwise the part to search now. w, h: the visible picture in camera pixels; whole: the size it is reduced to. */
  next(w, h, whole, size, now) {
    this.turn += 1
    this.size = { w, h }
    if (Math.max(w, h) <= whole * 1.05) return null                                   // nothing is lost by reducing it
    const often = now - this.hitAt < 2500 ? 2 : now - this.wholeAt < 800 ? 5 : this.slow ? 3 : 2
    if (this.turn % often) return null
    this.i += 1
    if (now - this.hitAt < 2500 && this.i % 3) return this.hit                         // keep following a far code
    const list = tiles(w, h, this.slow ? Math.min(size, 720) : size)
    if (this.i % 2 || list.length === 1) return list[0]
    this.pos = (this.pos % (list.length - 1)) + 1
    return list[this.pos]
  }

  /** The result of one look: the codes, and how long it took (ms). The part that is followed is centred on far codes. */
  saw(part, codes, ms, now) {
    this.cost = this.cost ? this.cost * 0.8 + ms * 0.2 : ms
    if (!codes.length) return
    if (!part) { this.wholeAt = now; return }
    const all = codes.flatMap((c) => c.corners || [])
    const put = (k, length, from, total) => {
      const at = all.length ? from + (Math.min(...all.map((p) => p[k])) + Math.max(...all.map((p) => p[k]))) / 2 - length / 2 : from
      return Math.round(Math.min(Math.max(0, total - length), Math.max(0, at)))
    }
    this.hit = { x: put('x', part.w, part.x, this.size.w), y: put('y', part.h, part.y, this.size.h), w: part.w, h: part.h }
    this.hitAt = now
  }

  /** Pause until the next look: at least a third of the time is left to the rest of the page. */
  rest(least) { return Math.min(600, Math.max(least, this.cost * 0.5)) }
}

/**
 * What else to try while nothing is found. "more": film in up to 4K, only where the camera and the phone allow it and for
 * at most 20 s without a far code (heat, battery). `zoom`: step through the camera's own zoom, only with one code per
 * question (several codes would leave the picture) and only until the person zooms.
 */
export class Escalation {
  constructor({ more = false, zoom = null, now = 0 } = {}) { Object.assign(this, { more, zoom, high: false, at: now, lowAt: -Infinity, step: 0, stepAt: now }) }

  /** idle: ms since any code was seen; farIdle: ms since a far one. Returns { high } or { zoom } or null. */
  push({ now, idle, farIdle, slow }) {
    if (this.high && (slow || (now - this.at > 20000 && farIdle > 20000))) { this.high = false; this.lowAt = now; if (slow) this.more = false; return { high: false } }
    if (!this.high && this.more && !slow && idle > 2500 && now - this.lowAt > 20000) { this.high = true; this.at = now; return { high: true } }
    if (this.zoom && idle > 4000 && now - this.stepAt > 2500) {
      const steps = [1, 2, 3].map((k) => k * Math.max(1, this.zoom.min)).filter((z) => z <= this.zoom.max)
      if (steps.length > 1) { this.step = (this.step + 1) % steps.length; this.stepAt = now; return { zoom: steps[this.step] } }
    }
    return null
  }
}
/** Filming in 4K needs a camera that has it and a phone with enough memory (unknown on iPhones: allowed). */
export const canFilmMore = (caps, memory) => Math.max(caps?.width?.max || 0, caps?.height?.max || 0) >= 2500 && !(memory && memory < 4)
export const rear = (high) => ({ width: { ideal: high ? 3840 : 1920 }, height: { ideal: high ? 2160 : 1080 }, frameRate: { ideal: high ? 24 : 30, max: 30 }, resizeMode: { ideal: 'none' } })
