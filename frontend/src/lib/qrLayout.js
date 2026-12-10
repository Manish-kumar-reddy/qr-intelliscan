// Adaptive QR answer layout for projected assessments (classroom projectors, students far from the screen).
//
// Priorities, in order:
//   1. Scan safety - every QR has the same size (>= a scannable minimum), a quiet zone, and the codes are as far
//      apart as the screen allows (QR codes sit on the OUTER edges of the screen; nothing overlaps).
//   2. Answer readability from the back row - bold, high-contrast answer text at about 30 px on a 1080p projector,
//      never truncated. Side cards are horizontal ([QR | answer] on the left, [answer | QR] on the right), and each
//      card is as wide as its answer needs, so short answers stay compact and long ones get room instead of wrapping
//      into a narrow column.
//   3. The centre stays free for the countdown, the question and the progress bar.
//
// Modes
//   beside - answer text next to its QR (default whenever it fits at >= 80% of the target font size)
//   list   - for exceptionally long answers (or many options on a small screen): the answers are listed in large
//            type in the centre and each QR card shows only its big letter. Text is never shrunk below 80 %.
//   Pagination is the last resort (QR codes are never shrunk below the scannable minimum).
//
// Every arrangement is "k cards down each side + b cards along the bottom" (2k + b = n); the best one is chosen
// by measured QR separation for the actual screen size and answers, so nothing is hard-coded per option count.

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v))

// ------------------------------------------------------------------------------------------- text measurement
const SANS = '"Inter Variable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif'
const MONO = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
let ctx = null
const widths = new Map()

function canvas() {
  if (ctx === null) {
    try { ctx = typeof document !== 'undefined' ? document.createElement('canvas').getContext('2d') || false : false } catch { ctx = false }
  }
  return ctx
}

/** Forget cached widths (call once the web font has loaded, so measurements use the real font). */
export function resetTextMetrics() { widths.clear() }

/** Rendered width of `s` in the answer font (bold sans, or monospace for code). Canvas-measured in the browser. */
export function textWidth(s, font, mono = false) {
  const key = `${mono ? 'm' : 's'}${font}|${s}`
  let w = widths.get(key)
  if (w === undefined) {
    const c = canvas()
    if (c) { c.font = `${mono ? 600 : 700} ${font}px ${mono ? MONO : SANS}`; w = c.measureText(s).width }
    else w = s.length * font * (mono ? 0.61 : 0.6)
    if (widths.size > 4000) widths.clear()
    widths.set(key, w)
  }
  return w
}

/** Program code / output that must keep its spacing and line breaks (rendered monospace). */
export function isCode(text) {
  const t = String(text || '')
  return /\n/.test(t) || /[;{}]|=>|===?|!=|\+\+|\b(print|printf|console\.log|System\.out|def|return|lambda|#include)\b/.test(t)
}

/** Number of lines `text` needs in a box `width` px wide (greedy word wrap, long tokens break anywhere). */
export function wrapLines(text, width, font, mono = false) {
  if (width < font * 1.5) return 99
  const space = textWidth(' ', font, mono)
  let lines = 0
  for (const para of String(text || '').split('\n')) {
    lines += 1
    let line = 0
    const indent = mono ? textWidth(para.match(/^\s*/)[0], font, true) : 0
    for (const word of para.trim().split(/\s+/).filter(Boolean)) {
      const ww = textWidth(word, font, mono)
      if (ww > width) {                                  // a token longer than the line: wraps anywhere
        if (line > 0) lines += 1
        lines += Math.ceil(ww / width) - 1
        line = ww - Math.floor(ww / width) * width
        continue
      }
      const need = line ? line + space + ww : indent + ww
      if (need > width) { lines += 1; line = ww } else line = need
    }
  }
  return Math.max(1, lines)
}

function naturalWidth(text, font, mono) {
  return Math.max(...String(text || '').split('\n').map((l) => textWidth(mono ? l : l.trim(), font, mono)), font)
}

// ------------------------------------------------------------------------------------------------- metrics
/** Size constants derived from the arena; exported for tests. */
export function metrics(W, H) {
  const m = Math.min(W, H)
  return {
    pad: Math.round(clamp(m * 0.022, 10, 32)),           // outer margin
    gap: Math.round(clamp(m * 0.035, 16, 44)),           // minimum whitespace between any two cards
    minQr: Math.round(clamp(m * 0.16, 100, 160)),         // never smaller than this (paginate instead)
    maxQr: Math.round(clamp(m * 0.3, 136, 320)),
    centerW: Math.round(clamp(W * 0.26, 240, 600)),       // free centre column for timer + question
    centerH: Math.round(clamp(H * 0.42, 220, 600)),
    font: Math.round(clamp(Math.min(W / 52, H / 31), 17, 32)),   // answer text: 30-32 px on a 1080p projector
  }
}

/** Fixed parts of a card for answer font `F` and QR size `qr`. */
export function cardParts(F, qr, showCounts) {
  const inner = Math.round(clamp(qr * 0.06, 8, 16))     // white quiet zone inside the card around the QR
  const badge = Math.round(F * 1.4)                      // option letter
  const tpad = Math.round(clamp(F * 0.45, 8, 16))
  const bgap = Math.round(F * 0.4)
  return { inner, qb: qr + 2 * inner, badge, tpad, bgap, lineH: Math.round(F * 1.25), counts: showCounts ? 42 : 0, font: F }
}

function textBlock(text, F, P, width) {
  const mono = isCode(text)
  const avail = width - 2 * P.tpad - P.badge - P.bgap
  const lines = wrapLines(text, avail, F, mono)
  return { lines, mono, h: Math.max(P.badge, lines * P.lineH) + 2 * P.tpad + P.counts }
}

function wantWidth(text, F, P) {
  return Math.ceil(naturalWidth(text, F, isCode(text))) + 2 * P.tpad + P.badge + P.bgap + 4
}

// ------------------------------------------------------------------------------------------------ placement
// Reading order: rows top to bottom; in the last row (when there is a bottom row) L, bottom cards, R.
function slotOrder(k, b) {
  const order = []
  for (let r = 0; r < k; r++) {
    const last = r === k - 1 && k > 1 && b > 0
    order.push({ side: 'L', row: r })
    if (last) for (let j = 0; j < b; j++) order.push({ side: 'B', row: r, col: j })
    order.push({ side: 'R', row: r })
  }
  if (!(k > 1 && b > 0)) for (let j = 0; j < b; j++) order.push({ side: 'B', row: k, col: j })
  return order
}

function place(n, k, b, qr, W, H, M, texts, opt) {
  const { pad, gap } = M
  const F = opt.font
  const P = cardParts(F, qr, opt.showCounts)
  const order = slotOrder(k, b).slice(0, n)
  const maxLines = opt.maxLines
  const sideMaxW = Math.floor((W - 2 * pad - 2 * gap - M.centerW) / 2)
  if (sideMaxW < P.qb) return null
  const cards = order.map((s, i) => ({ ...s, i, text: texts[i] ?? '' }))

  // Width and lines of every card.
  for (const c of cards) {
    if (opt.list) {                                       // letter-only card: big letter above the QR
      c.w = P.qb
      c.tb = { lines: 0, mono: false, h: Math.round(F * 1.9) + P.counts }
      continue
    }
    if (c.side === 'B') continue                         // bottom widths depend on the row - below
    const T = clamp(wantWidth(c.text, F, P), P.badge + 2 * P.tpad + P.bgap + F * 2, sideMaxW - P.qb)
    c.w = P.qb + T
    c.tb = textBlock(c.text, F, P, T)
    if (c.tb.lines > maxLines) return null
  }
  const side = cards.filter((c) => c.side !== 'B')
  const bottom = cards.filter((c) => c.side === 'B')
  const hs = side.length ? Math.max(...side.map((c) => (opt.list ? P.qb + c.tb.h : Math.max(P.qb, c.tb.h)))) : 0
  if (k * hs + (k - 1) * gap > H - 2 * pad) return null
  const leftW = Math.max(0, ...side.filter((c) => c.side === 'L').map((c) => c.w))
  const rightW = Math.max(0, ...side.filter((c) => c.side === 'R').map((c) => c.w))
  const x0 = pad + leftW + gap
  const x1 = W - pad - rightW - gap
  const innerW = x1 - x0
  if (innerW < M.centerW) return null

  let hb = 0
  if (bottom.length) {
    const share = Math.floor((innerW - (b - 1) * gap) / b)
    if (share < P.qb) return null
    for (const c of bottom) {
      if (!opt.list) {
        c.w = clamp(wantWidth(c.text, F, P), P.qb, share)
        c.tb = textBlock(c.text, F, P, c.w)
        if (c.tb.lines > maxLines) return null
      }
    }
    hb = Math.max(...bottom.map((c) => P.qb + c.tb.h))
    if (b * Math.max(...bottom.map((c) => c.w)) + (b - 1) * gap > innerW) return null
  }
  const lastRowBottom = k > 1 && b > 0
  const sideBottom = !lastRowBottom && b > 0 ? H - pad - hb - gap : H - pad   // k=1 + bottom row: sides go up
  const centerBottom = b > 0 ? H - pad - hb - gap : H - pad
  if (centerBottom - pad < M.centerH) return null
  if (!lastRowBottom && b > 0 && k * hs + (k - 1) * gap > sideBottom - pad) return null

  // Positions. Side cards hug the outer edges (their QR is outermost); rows are spread over the full height.
  for (const c of side) {
    const y = k === 1 ? (b > 0 ? pad : (H - hs) / 2) : pad + (c.row * (H - 2 * pad - hs)) / (k - 1)
    c.h = hs
    c.x = c.side === 'L' ? pad : W - pad - c.w
    c.y = y
    const qx = c.side === 'L' || opt.list ? c.x + P.inner : c.x + c.w - P.qb + P.inner
    const qy = opt.list ? c.y + c.tb.h + P.inner : c.y + (hs - P.qb) / 2 + P.inner
    c.qr = { x: Math.round(qx), y: Math.round(qy), size: qr }
  }
  if (bottom.length) {
    const total = bottom.reduce((s, c) => s + c.w, 0)
    const spare = innerW - total
    let x = bottom.length === 1 ? (W - bottom[0].w) / 2 : x0
    for (const c of bottom) {
      c.h = hb
      c.x = x
      c.y = H - pad - hb
      c.qr = { x: Math.round(c.x + (c.w - P.qb) / 2 + P.inner), y: Math.round(c.y + hb - P.qb + P.inner), size: qr }
      x += c.w + (bottom.length > 1 ? spare / (bottom.length - 1) : 0)
    }
  }
  const out = cards.map((c) => ({
    x: Math.round(c.x), y: Math.round(c.y), w: Math.round(c.w), h: Math.round(c.h), side: c.side, qr: c.qr,
    lines: c.tb.lines, mono: c.tb.mono, textH: c.tb.h,
  }))
  return { cards: out, card: P, center: { x: x0, y: pad, w: innerW, h: centerBottom - pad } }
}

const CANONICAL_K = { 2: 1, 3: 1, 4: 2, 5: 2, 6: 3, 7: 3, 8: 4 }

function rectGap(a, b) {
  const dx = Math.max(0, Math.max(a.x, b.x) - Math.min(a.x + a.size, b.x + b.size))
  const dy = Math.max(0, Math.max(a.y, b.y) - Math.min(a.y + a.size, b.y + b.size))
  return Math.hypot(dx, dy)
}

export function minQrGap(cards) {
  let g = Infinity
  for (let i = 0; i < cards.length; i++) for (let j = i + 1; j < cards.length; j++) g = Math.min(g, rectGap(cards[i].qr, cards[j].qr))
  return g
}

/**
 * Best layout for exactly the given answers at answer font `font`, or null if they cannot fit with QR codes >=
 * minQr and answers within `maxLines` lines. `list: true` lays out letter-only cards (answers listed centrally).
 */
export function layoutFor(texts, W, H, { showCounts = false, font, list = false, maxLines = 4 } = {}) {
  const n = texts.length
  const M = metrics(W, H)
  const opt = { showCounts, font: font || M.font, list, maxLines }
  const candidates = []
  for (let k = 1; 2 * k <= n; k++) {
    const b = n - 2 * k
    if (b > 4) continue
    if (!place(n, k, b, M.minQr, W, H, M, texts, opt)) continue
    let lo = M.minQr
    let hi = M.maxQr
    while (lo < hi) {                                     // largest QR that still fits this arrangement
      const mid = Math.ceil((lo + hi) / 2)
      if (place(n, k, b, mid, W, H, M, texts, opt)) lo = mid
      else hi = mid - 1
    }
    const p = place(n, k, b, lo, W, H, M, texts, opt)
    candidates.push({ ...p, k, b, qrSize: lo, separation: n > 1 ? Math.round(minQrGap(p.cards)) : null, metrics: M, font: opt.font, mode: list ? 'list' : 'beside' })
  }
  let best = null
  for (const c of candidates) {
    // Separation first; a bigger code breaks ties (within 4 px) because it scans from further away.
    if (!best || c.separation > best.separation + 4 || (Math.abs(c.separation - best.separation) <= 4 && c.qrSize > best.qrSize)) best = c
  }
  // Prefer the familiar shape for this count unless another arrangement separates the codes clearly better (>25%).
  const canonical = candidates.find((c) => c.k === CANONICAL_K[n])
  if (best && canonical && canonical !== best && canonical.separation * 1.25 >= best.separation) best = canonical
  if (!best && n === 1) {
    const P = cardParts(opt.font, M.minQr, showCounts)
    const T = clamp(wantWidth(texts[0], opt.font, P), P.badge * 3, Math.max(P.badge * 3, W - 3 * M.pad - M.centerW - P.qb))
    const tb = textBlock(texts[0], opt.font, P, T)
    const w = list ? P.qb : P.qb + T
    const h = list ? P.qb + Math.round(opt.font * 1.9) + P.counts : Math.max(P.qb, tb.h)
    const x = W - M.pad - w
    const y = (H - h) / 2
    best = { cards: [{ x, y, w, h, side: 'R', lines: tb.lines, mono: tb.mono, textH: tb.h, qr: { x: x + w - P.qb + P.inner, y: y + (h - P.qb) / 2 + P.inner, size: M.minQr } }],
      card: P, qrSize: M.minQr, separation: null, metrics: M, font: opt.font, mode: list ? 'list' : 'beside',
      center: { x: M.pad, y: M.pad, w: x - 2 * M.pad, h: H - 2 * M.pad }, k: 0, b: 0 }
  }
  return best
}

function fonts(M) {
  // Target size first; at most 20 % smaller before switching to the list layout (never "tiny text").
  return [M.font, Math.round(M.font * 0.9), Math.round(M.font * 0.8)].filter((f, i, a) => f >= 16 && a.indexOf(f) === i)
}

function besideLayout(texts, W, H, opts, maxLines = 4) {
  // Readability first: the largest font, then the fewest lines per answer (2, then 3, ...), and only then the
  // largest QR that still fits - QR codes never go below the scannable minimum.
  for (const f of fonts(metrics(W, H))) {
    for (let lines = 2; lines <= maxLines; lines++) {
      const L = layoutFor(texts, W, H, { ...opts, font: f, maxLines: lines })
      if (L) return L
    }
  }
  return null
}

/** Height the centred answer list needs at font F in a column `width` px wide. */
export function listHeight(texts, width, F) {
  const badge = Math.round(F * 1.4)
  return texts.reduce((h, t) => h + Math.max(badge, wrapLines(t, width - badge - 12, F, isCode(t)) * Math.round(F * 1.25)) + Math.round(F * 0.45), 0)
}

function listLayout(texts, W, H, opts) {
  const M = metrics(W, H)
  const L = layoutFor(texts, W, H, { ...opts, font: M.font, list: true })
  if (!L) return null
  // Largest list font (>= 80 % of target) whose list fits the centre below a compact timer and the question.
  const room = L.center.h - Math.min(L.center.w * 0.22, L.center.h * 0.2, 170) - 150
  const f = fonts(M).find((x) => listHeight(texts, L.center.w - 24, x) <= room) || fonts(M).at(-1)
  return { ...L, font: f, listFits: listHeight(texts, L.center.w - 24, f) <= room }
}

// Pages of >= 2 options (balanced: 7 over 2 pages -> 4 + 3, not 6 + 1), or null if `make` cannot lay out 2.
function paginate(texts, make) {
  const n = texts.length
  for (let per = n - 1; per >= 2; per--) {
    if (!make(texts.slice(0, per))) continue
    const pageCount = Math.ceil(n / per)
    const size = Math.ceil(n / pageCount)
    const pages = []
    for (let p = 0; p < pageCount; p++) {
      const idx = Array.from({ length: Math.min(size, n - p * size) }, (_, i) => p * size + i)
      const layout = make(idx.map((i) => texts[i]))
      if (!layout) return null
      pages.push({ indexes: idx, layout })
    }
    return pages
  }
  return null
}

/**
 * Full plan for `texts` (answer strings): pages of option indexes plus a layout per page.
 * opts.mode: 'auto' (default) | 'beside' | 'list'.
 *   auto:   answers beside their QR if every answer fits (<= 4 lines at >= 80 % of the target font); otherwise the
 *           list layout if all QR codes fit on one screen; otherwise pages.
 */
export function planQrLayout(texts, W, H, opts = {}) {
  const n = texts.length
  const all = texts.map((t) => String(t ?? ''))
  if (!n || W < 200 || H < 200) return { pages: [], perPage: 0, mode: 'beside' }
  const { mode = 'auto', ...o } = opts
  const beside = (sub) => besideLayout(sub, W, H, o, mode === 'beside' ? 8 : 4)
  const list = (sub) => listLayout(sub, W, H, o)
  const one = (L) => ({ pages: [{ indexes: all.map((_, i) => i), layout: L }], perPage: n, mode: L.mode })
  const many = (pages) => ({ pages, perPage: pages[0].indexes.length, mode: pages[0].layout.mode })
  // Order of preference. A forced "beside" that cannot work even on pages falls back to the list layout rather
  // than to one option per page; QR codes are never shrunk below the scannable minimum.
  const steps = {
    auto: [() => beside(all), () => list(all), () => paginate(all, beside), () => paginate(all, list)],
    beside: [() => beside(all), () => paginate(all, beside), () => list(all), () => paginate(all, list)],
    list: [() => list(all), () => paginate(all, list), () => beside(all), () => paginate(all, beside)],
  }[mode] || []
  for (const step of steps) {
    const r = step()
    if (r) return Array.isArray(r) ? many(r) : one(r)
  }
  // Tiny screens only: one option per page at the minimum sizes.
  const pages = all.map((t, i) => ({ indexes: [i], layout: layoutFor([t], W, H, { ...o, font: 16, list: true }) }))
  return { pages, perPage: 1, mode: 'list' }
}
