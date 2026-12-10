// Multi-QR detection on a single image region.
//
// jsQR decodes one code per pass, so after each hit the code's area is painted white and the region is decoded
// again. This reveals whether more than one QR code sits inside the scanner's targeting box - in which case the
// scanner refuses to submit and asks the student to aim at a single code.
import jsQR from 'jsqr'

/**
 * @param {ImageData} img   pixels of the targeting region only
 * @param {number} max      stop after this many codes
 * @returns {{data: string, box: {x:number,y:number,w:number,h:number}}[]}
 */
export function detectQrCodes(img, max = 4) {
  const { width: w, height: h } = img
  const px = new Uint8ClampedArray(img.data)       // work on a copy; masking must not touch the caller's frame
  const found = []
  for (let i = 0; i < max; i++) {
    const r = jsQR(px, w, h, { inversionAttempts: 'attemptBoth' })
    if (!r || !r.data) break
    const L = r.location
    const xs = [L.topLeftCorner.x, L.topRightCorner.x, L.bottomLeftCorner.x, L.bottomRightCorner.x]
    const ys = [L.topLeftCorner.y, L.topRightCorner.y, L.bottomLeftCorner.y, L.bottomRightCorner.y]
    const x0 = Math.min(...xs); const x1 = Math.max(...xs); const y0 = Math.min(...ys); const y1 = Math.max(...ys)
    found.push({ data: r.data, box: { x: x0, y: y0, w: x1 - x0, h: y1 - y0 } })
    // Paint the code (plus a margin for its finder patterns) white, then look again.
    const m = Math.max(x1 - x0, y1 - y0) * 0.12
    const ax = Math.max(0, Math.floor(x0 - m)); const bx = Math.min(w, Math.ceil(x1 + m))
    const ay = Math.max(0, Math.floor(y0 - m)); const by = Math.min(h, Math.ceil(y1 + m))
    for (let y = ay; y < by; y++) {
      for (let x = ax; x < bx; x++) {
        const o = (y * w + x) * 4
        px[o] = px[o + 1] = px[o + 2] = 255
      }
    }
  }
  return found
}

/** Distinct payloads only: the same code seen twice (reflection, duplicate print) is still one answer. */
export const distinct = (codes) => [...new Set(codes.map((c) => c.data))]

function crop(img, x, y, w, h) {
  const out = new Uint8ClampedArray(w * h * 4)
  for (let r = 0; r < h; r++) out.set(img.data.subarray(((y + r) * img.width + x) * 4, ((y + r) * img.width + x + w) * 4), r * w * 4)
  return { data: out, width: w, height: h }
}

// Overlapping windows (fractions of the region). When two codes share the region, jsQR often decodes neither on
// the full image because it sees six finder patterns; each half on its own usually contains just one code.
const WINDOWS = [[0, 0, 0.62, 1], [0.38, 0, 0.62, 1], [0, 0, 1, 0.62], [0, 0.38, 1, 0.62]]

// Whole photos can hold codes anywhere, small and close together: add sliding grids at two scales.
const grid = (size, steps) => {
  const out = []
  for (let i = 0; i < steps; i++) for (let j = 0; j < steps; j++) out.push([(i * (1 - size)) / (steps - 1), (j * (1 - size)) / (steps - 1), size, size])
  return out
}
const PHOTO_WINDOWS = [...WINDOWS, ...grid(0.5, 3), ...grid(0.34, 5)]

/**
 * Safe single-answer scan of a region.
 *   codes    distinct payloads seen anywhere in the region (full pass + overlapping windows)
 *   answer   the payload to accept, only when exactly one code is present AND it decoded on the full region
 *            (a code found only in a window means another code may be interfering, so nothing is accepted)
 */
export function scanRegion(img, { windows = WINDOWS } = {}) {
  const full = detectQrCodes(img, 3)
  const all = [...full]
  if (windows && distinct(full).length < 2) {
    for (const [fx, fy, fw, fh] of windows) {
      const x = Math.floor(fx * img.width); const y = Math.floor(fy * img.height)
      const w = Math.floor(fw * img.width); const h = Math.floor(fh * img.height)
      const r = jsQR(crop(img, x, y, w, h).data, w, h, { inversionAttempts: 'dontInvert' })
      if (r?.data) all.push({ data: r.data })
      if (distinct(all).length > 1) break
    }
  }
  const codes = distinct(all)
  return { codes, answer: codes.length === 1 && full.length > 0 ? codes[0] : null }
}

/** Decode an uploaded photo; returns distinct payloads found anywhere in it. */
export async function detectInFile(file, maxSide = 1600) {
  const bmp = await createImageBitmap(file)
  const scale = Math.min(1, maxSide / Math.max(bmp.width, bmp.height))
  const c = document.createElement('canvas')
  c.width = Math.round(bmp.width * scale)
  c.height = Math.round(bmp.height * scale)
  const ctx = c.getContext('2d', { willReadFrequently: true })
  ctx.drawImage(bmp, 0, 0, c.width, c.height)
  const { codes, answer } = scanRegion(ctx.getImageData(0, 0, c.width, c.height), { windows: PHOTO_WINDOWS })
  return codes.length > 1 ? codes : answer ? [answer] : []
}
