import { clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

export const cn = (...a) => twMerge(clsx(a))

// All times are displayed in the office timezone (set from /api/public/config).
let TZ = 'Asia/Kolkata'
export const setTimezone = (tz) => { if (tz) TZ = tz }
export const getTimezone = () => TZ

const fmt = (opts) => new Intl.DateTimeFormat('en-IN', { timeZone: TZ, ...opts })
const d = (v) => (v instanceof Date ? v : new Date(v))

export const fmtTime = (v) => (v ? fmt({ hour: 'numeric', minute: '2-digit', hour12: true }).format(d(v)) : '—')
export const fmtDate = (v) => (v ? fmt({ day: 'numeric', month: 'short', year: 'numeric' }).format(d(v)) : '—')
export const fmtDay = (v) => (v ? fmt({ weekday: 'short', day: 'numeric', month: 'short' }).format(d(v)) : '—')
export const fmtDateTime = (v) => (v ? `${fmtDate(v)}, ${fmtTime(v)}` : '—')

/** Format a plain YYYY-MM-DD calendar date without timezone shifting. */
export const fmtPlainDate = (s, opts = { day: 'numeric', month: 'short' }) => {
  if (!s) return '—'
  const [y, m, dd] = s.split('-').map(Number)
  return new Intl.DateTimeFormat('en-IN', { timeZone: 'UTC', ...opts }).format(new Date(Date.UTC(y, m - 1, dd)))
}

/** Parts of a Date in the office timezone. */
export function tzParts(v = new Date()) {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
    timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
  }).formatToParts(d(v)).map((x) => [x.type, x.value]))
  if (p.hour === '24') p.hour = '00'
  return p
}

/** Value for <input type="datetime-local"> expressed in office time (backend interprets naive values in office tz). */
export const toLocalInput = (v) => { const p = tzParts(v); return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}` }
/** Inverse of toLocalInput: 'YYYY-MM-DDTHH:MM' in office time -> Date (works for any office timezone). */
export function fromLocalInput(v) {
  if (!v) return null
  const guess = new Date(`${v}:00Z`)
  const p = tzParts(guess)
  const shown = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute)
  return new Date(guess.getTime() - (shown - guess.getTime()))
}
export const todayISO = () => { const p = tzParts(); return `${p.year}-${p.month}-${p.day}` }

export function relativeTime(v) {
  if (!v) return ''
  const diff = (d(v).getTime() - Date.now()) / 1000
  const abs = Math.abs(diff)
  const rtf = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
  if (abs < 60) return rtf.format(Math.round(diff), 'second')
  if (abs < 3600) return rtf.format(Math.round(diff / 60), 'minute')
  if (abs < 86400) return rtf.format(Math.round(diff / 3600), 'hour')
  return rtf.format(Math.round(diff / 86400), 'day')
}

export const initials = (name = '') => name.split(/\s+/).filter(Boolean).slice(0, 2).map((s) => s[0]).join('').toUpperCase()
export const pct = (v, digits = 0) => (v === null || v === undefined ? '—' : `${Number(v).toFixed(digits)}%`)
export const plural = (n, w, p = `${w}s`) => `${n} ${n === 1 ? w : p}`
export const roleLabel = { admin: 'Administrator', employee: 'Employee', trainer: 'Trainer', student: 'Student', tech_support: 'Technical Support' }

/** Same rule as the API's answer_key: case/space-insensitive; numerically equal values match ("5" = "5.0" = "05"). */
const NUMBER_RE = /^[+-]?((\d{1,3}(,\d{3})+|\d+)(\.\d*)?|\.\d+)$/
export function answerKey(text) {
  let t = String(text ?? '').split(/\s+/).filter(Boolean).join(' ').toLowerCase()
  if (t.endsWith('.') && !NUMBER_RE.test(t)) t = t.slice(0, -1).trimEnd()
  if (NUMBER_RE.test(t)) { const n = Number(t.replace(/,/g, '')); if (Number.isFinite(n)) return `#${n === 0 ? 0 : n}` }
  return t
}
