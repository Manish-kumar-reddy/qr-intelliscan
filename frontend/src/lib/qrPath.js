// QR-Only scanner: a recognised code is drawn again from its content. No pixel of the camera picture is used, so
// nothing that stood around the code on the big screen can appear on the phone.
import qrcode from 'qrcode-generator'

const QUIET = 2                                        // white border, in modules
const cache = new Map()

/** { n, d }: size in modules (with border) and one SVG path of all dark modules. null when it cannot be encoded. */
export function qrPath(text) {
  if (cache.has(text)) return cache.get(text)
  let out = null
  try {
    const q = qrcode(0, 'L')
    q.addData(text)
    q.make()
    const n = q.getModuleCount()
    let d = ''
    for (let y = 0; y < n; y++) {
      for (let x = 0; x < n; x++) {
        if (!q.isDark(y, x)) continue
        let w = 1
        while (x + w < n && q.isDark(y, x + w)) w += 1         // one rectangle for neighbours: a short path, fast to draw
        d += `M${x + QUIET} ${y + QUIET}h${w}v1h-${w}z`
        x += w
      }
    }
    out = { n: n + 2 * QUIET, quiet: QUIET, d }
  } catch { /* too long or not encodable: only the frame is shown */ }
  if (cache.size > 60) cache.clear()
  cache.set(text, out)
  return out
}

/** SVG transform that lays the drawing (n modules wide) on the corners of the code: top left, top right, (bottom right), bottom left. */
export function onCorners([a, b, , c], { n, quiet }) {
  const m = n - 2 * quiet
  const ux = (b.x - a.x) / m; const uy = (b.y - a.y) / m
  const vx = (c.x - a.x) / m; const vy = (c.y - a.y) / m
  const f = (v) => v.toFixed(4)
  return `matrix(${f(ux)} ${f(uy)} ${f(vx)} ${f(vy)} ${f(a.x - quiet * (ux + vx))} ${f(a.y - quiet * (uy + vy))})`
}
