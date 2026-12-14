// Black screen: hides questions, answers and QR codes the moment the page notices an interruption.
//
// Plain DOM on purpose: it runs inside the browser event itself, without waiting for React to render. The page behind
// it is also made invisible, so nothing of it is painted under the cover.
// What it cannot do: the browser is told about an interruption only after it began, and about some (screenshots, many
// floating windows) not at all. Circle to Search takes its picture before any event could reach this page.
const reasons = new Map()                       // reason -> { title, text, actions: [{ label, run, quiet }] }
let el = null
let onTap = null
let shown = null                                // what the cover says now

const trace = (what) => { if (import.meta.env?.VITE_DIAGNOSTICS === 'true') window.dispatchEvent(new CustomEvent('qris:diag', { detail: { what } })) }
const TEXT = 'Assessment hidden'
function build() {
  const style = document.createElement('style')
  style.textContent = 'html[data-blackout] body > *:not(#qris-blackout){visibility:hidden!important}'
    + 'html[data-blackout] body > *:not(#qris-blackout) *{visibility:hidden!important}'
    + '#qris-blackout{position:fixed;inset:0;z-index:2147483647;background:#000;color:#9aa3b5;display:none;place-items:center;padding:24px;'
    + 'text-align:center;font:500 15px/1.5 inherit;font-family:inherit;touch-action:manipulation;user-select:none;-webkit-user-select:none}'
    + 'html[data-blackout] #qris-blackout{display:grid}#qris-blackout b{display:block;color:#fff;font-size:18px;margin-bottom:6px}'
    + '#qris-blackout button{margin-top:18px;border:0;border-radius:10px;background:#2a5bd7;color:#fff;font:600 15px inherit;padding:12px 22px}#qris-blackout button.quiet{display:block;margin:14px auto 0;background:none;color:#9aa3b5;font-weight:500;text-decoration:underline;padding:8px 14px}'
  document.head.append(style)
  el = document.createElement('div')
  el.id = 'qris-blackout'
  el.setAttribute('role', 'alert')
  el.dataset.testid = 'blackout'
  el.addEventListener('contextmenu', (e) => e.preventDefault())
  el.addEventListener('click', (e) => {
    const i = e.target.tagName === 'BUTTON' ? Number(e.target.dataset.i) : -1
    if (i >= 0) shown?.actions?.[i]?.run()
    else onTap?.()
  })
  document.body.append(el)
}

function paint() {
  if (!reasons.size) { delete document.documentElement.dataset.blackout; shown = null; return }
  if (!el?.isConnected) build()
  document.documentElement.dataset.blackout = [...reasons.keys()].join(' ')
  const r = [...reasons.values()].find((x) => x.actions) || [...reasons.values()][0]
  if (r === shown && el.childElementCount) return                   // unchanged: never swap a button under a finger
  shown = r
  el.replaceChildren()
  const box = document.createElement('div')
  const title = document.createElement('b')
  title.textContent = r.title || TEXT
  box.append(title, r.text || 'Return to this page to continue. The time keeps running.')
  r.actions?.forEach((a, i) => {
    const b = document.createElement('button')
    b.type = 'button'
    b.textContent = a.label
    b.dataset.i = i
    if (a.quiet) b.className = 'quiet'
    box.append(document.createElement('br'), b)
  })
  el.append(box)
}

export function cover(reason, info = {}) {
  if (reasons.has(reason) && !info.actions) return
  reasons.set(reason, info)
  paint()
  trace(`black screen on: ${reason}`)
}
export function uncover(reason) { if (reasons.delete(reason)) { paint(); trace(`black screen off: ${reason}`) } }
export function uncoverAll() { reasons.clear(); paint() }
export const covered = (reason) => (reason ? reasons.has(reason) : reasons.size > 0)
/** Called when the person taps the black screen (a tap proves that the page is in front again). */
export function setTapHandler(fn) { onTap = fn }
if (typeof document !== 'undefined' && document.body) build()
