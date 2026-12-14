// What a floating pill says about a detected QR code. Labels never contain tokens, credentials or raw private data:
// IntelliScan codes get a fixed action label, websites show only their domain, other text shows "View Text".
const APP_PATH = /\/(e|s|r|a|q|t)\/([A-Za-z0-9_-]{8,})\/?$/
const LEGACY = /[?&](profile|room|answer)=/
const UNSAFE = /^\s*(javascript|data|vbscript|file|blob|about|chrome|intent):/i

export const KIND_LABEL = {
  employee: 'View Employee', intern: 'View Intern', room: 'View Meeting Room', answer: 'Select Answer', question: 'Open Question', ticket: 'View Booking Ticket',
  attendance: 'Mark Attendance', url: 'Open link', text: 'View Text', unknown: 'Preview Content',
}

const APP_KINDS = { e: 'employee', s: 'intern', r: 'room', a: 'answer', q: 'question', t: 'ticket' }

/** Provisional classification from the payload alone (the server's /api/qr/resolve refines it). */
export function classify(payload) {
  const v = String(payload || '').trim()
  if (!v) return { kind: 'unknown', label: KIND_LABEL.unknown }
  if (UNSAFE.test(v)) return { kind: 'unknown', label: KIND_LABEL.unknown, unsafe: true }
  let url = null
  try { url = /^https?:\/\//i.test(v) ? new URL(v) : null } catch { url = null }
  const m = (url ? url.pathname : v).match(APP_PATH)
  if (m) { const kind = APP_KINDS[m[1]]; return { kind, label: KIND_LABEL[kind], app: true, ...(kind === 'ticket' ? { path: `/t/${m[2]}` } : {}) } }
  if (url && LEGACY.test(url.search)) return { kind: 'unknown', label: KIND_LABEL.unknown, app: true }
  if (url) return { kind: 'url', label: shortHost(url), url: url.href }
  if (/^[a-z][a-z0-9+.-]*:/i.test(v) && !/^(mailto|tel|sms):/i.test(v)) return { kind: 'unknown', label: KIND_LABEL.unknown }
  return { kind: 'text', label: KIND_LABEL.text }
}

export function shortHost(url) {
  const host = url.hostname.replace(/^www\./, '')
  return host.length > 28 ? `${host.slice(0, 26)}…` : host
}

/** Final label once the server has identified the code (`r` from /api/qr/resolve). `intent` = 'attendance' etc. */
export function refine(base, r, intent) {
  if (!r) return base
  if (intent === 'attendance') {
    // Attendance page: only the signed-in user's own ID card counts, and it is processed without a tap.
    if ((r.type === 'employee' || r.type === 'intern') && r.is_own) return { ...base, kind: 'attendance', label: 'Your ID card', own: true }
    if (r.type === 'employee' || r.type === 'intern') return { ...base, kind: 'reject', label: 'Not your ID card', reject: "This is someone else's ID card. Scan your own ID card to mark attendance." }
    return { ...base, kind: 'reject', label: 'Not an ID card', reject: 'This is not an ID card. Scan your own ID card QR to mark attendance.' }
  }
  if (r.path) base = { ...base, path: r.path }
  if (r.type === 'answer') return { ...base, kind: 'answer', label: r.letter ? `Select Answer ${r.letter}` : KIND_LABEL.answer, letter: r.letter }
  if (r.type in KIND_LABEL && r.type !== 'url' && r.type !== 'text') return { ...base, kind: r.type, label: KIND_LABEL[r.type] }
  if (base.app && (r.type === 'url' || r.type === 'text')) return { ...base, kind: 'unknown', label: 'Unknown QR · Preview' }
  return base
}

/** True for http(s) links that may be opened after the user explicitly taps (never automatically). */
export function safeHttpUrl(payload) {
  try {
    const u = new URL(String(payload).trim())
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : null
  } catch { return null }
}
