// When does "two faces in one picture" become an incident? Pure logic without a camera, so it can be tested exactly
// (tests/faceRules.test.mjs). Input: one sample about every second. Output: incidents to open and close.
//
// - A condition must last (multi_face_s / no_face_s) before anything is reported; a face that appears briefly is nothing.
// - A gap shorter than GAP_MS belongs to the same condition: detectors miss single frames, above all in poor light.
// - One continuous situation is one incident, and it ends after CLEAR_MS without the condition.
// - Nothing about a face is kept: only how many there were and whether the picture was dark.
export const GAP_MS = 2200
export const CLEAR_MS = 2500
const DARK = 28                                    // mean brightness 0-255
const FLAT = 9                                     // hardly any contrast: something lies on the lens
const COVERED_S = 5

export class FaceRules {
  constructor(cfg) { this.cfg = cfg; this.state = { multi_face: {}, no_face: {}, camera_obstructed: {} } }

  /** The camera stopped, the page was hidden or the exam ended: whatever was counted so far no longer holds. */
  reset() {
    const open = Object.keys(this.state).filter((k) => this.state[k].open)
    this.state = { multi_face: {}, no_face: {}, camera_obstructed: {} }
    return open.map((kind) => ({ op: 'close', kind }))
  }

  /** s: { faces: number | null (detector not available), light: 0-255, contrast: 0-255 } */
  push(t, s) {
    const c = this.cfg
    const none = s.faces === 0 || s.faces == null
    const covered = none && (s.contrast < FLAT || s.light < DARK / 2)
    const seen = {
      multi_face: c.multi_face && s.faces > 1,
      no_face: c.no_face && s.faces === 0 && !covered,
      camera_obstructed: c.no_face && covered,
    }
    const need = { multi_face: c.multi_face_s, no_face: c.no_face_s, camera_obstructed: Math.min(c.no_face_s, COVERED_S) }
    const out = []
    for (const kind of Object.keys(seen)) {
      const x = this.state[kind]
      if (seen[kind]) {
        if (x.since == null || (!x.open && t - x.last > GAP_MS)) x.since = t
        x.last = t
        x.faces = Math.max(x.faces || 0, s.faces || 0)
        if (!x.open && t - x.since >= need[kind] * 1000) { x.open = true; out.push({ op: 'open', kind, start: x.since, detail: this.detail(kind, x, s) }) }
        else if (x.open && x.faces > (x.sent || 0) && kind === 'multi_face') out.push({ op: 'open', kind, start: x.since, detail: this.detail(kind, x, s) })
        if (x.open) x.sent = x.faces
      } else if (x.open ? t - x.last > CLEAR_MS : x.since != null && t - x.last > GAP_MS) {
        if (x.open) out.push({ op: 'close', kind })
        this.state[kind] = {}
      }
    }
    return out
  }

  detail(kind, x, s) { return { ...(kind === 'multi_face' ? { faces: x.faces } : {}), ...(s.light < DARK ? { low_light: true } : {}) } }
}

/** Two overlapping squares (side by side, or one above the other on an upright picture) that cover the upper part. */
export function parts(w, h) {
  const size = Math.round(Math.max(w, h) * 0.56)
  const s = Math.min(size, w, h)
  return w >= h ? [[0, 0, s], [w - s, 0, s]] : [[0, 0, s], [w - s, 0, s], [Math.round((w - s) / 2), Math.round((h - s) / 2), s]]
}

/** How many different faces: boxes of the same face from two parts of the picture overlap or lie inside each other. */
export function distinct(boxes) {
  const kept = []
  for (const b of [...boxes].sort((x, y) => y.w * y.h - x.w * x.h)) {
    const same = kept.some((k) => {
      const w = Math.min(k.x + k.w, b.x + b.w) - Math.max(k.x, b.x)
      const h = Math.min(k.y + k.h, b.y + b.h) - Math.max(k.y, b.y)
      return w > 0 && h > 0 && (w * h) / (b.w * b.h) > 0.4
    })
    if (!same) kept.push(b)
  }
  return kept.length
}
