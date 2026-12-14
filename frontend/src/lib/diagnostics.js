// TEMPORARY: records which browser events a phone really sends (Circle to Search, Google Lens, floating windows, the
// notification shade). Only in builds made with VITE_DIAGNOSTICS=true. It decides nothing: no incident, no warning and
// no request to the server. The log stays in this tab until the tester copies it. It never reads page text or pictures.
const KEY = 'qris-diag'
const start = Date.now()
let log = []
try { log = JSON.parse(sessionStorage.getItem(KEY)) || [] } catch { /* private mode */ }
let listEl = null
let badge = null
let open = false
let seen = 0

const pad = (n, w = 2) => String(n).padStart(w, '0')
const clock = (t) => { const d = new Date(t); return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}.${pad(d.getMilliseconds(), 3)}` }
const fs = () => !!(document.fullscreenElement || document.webkitFullscreenElement)
const state = () => `${document.visibilityState === 'visible' ? 'visible' : 'HIDDEN'} ${document.hasFocus() ? 'focus' : 'NO-FOCUS'} ${fs() ? 'full' : 'not-full'} ${window.innerWidth}x${window.innerHeight}`
function add(what, kind = 'event') {
  log.push({ t: Date.now(), what, s: state(), kind })
  if (log.length > 600) log = log.slice(-600)
  try { sessionStorage.setItem(KEY, JSON.stringify(log)) } catch { /* full */ }
  paint()
}

const on = (target, types, fn, opts = { capture: true, passive: true }) => types.split(' ').forEach((t) => target?.addEventListener(t, fn, opts))
on(document, 'visibilitychange freeze resume fullscreenchange webkitfullscreenchange fullscreenerror', (e) => add(e.type))
on(window, 'pagehide pageshow orientationchange online offline', (e) => add(e.type + (e.persisted ? ' (kept in memory)' : '')))
on(window, 'blur focus', (e) => { if (e.target === window) add(`window ${e.type}`) })
let size = ''
on(window, 'resize', () => add(`resize outer ${window.outerWidth}x${window.outerHeight}`))
on(window.visualViewport, 'resize', () => { const v = window.visualViewport; const s = `${Math.round(v.width)}x${Math.round(v.height)} zoom ${v.scale.toFixed(2)}`; if (s !== size) { size = s; add(`visible area ${s}`) } })
// A touch that the system takes away (gesture bar, long press on Home) ends with "cancel" instead of "up".
on(document, 'touchcancel', (e) => add(`touchcancel at ${Math.round(e.changedTouches[0]?.clientX)},${Math.round(e.changedTouches[0]?.clientY)}`))
on(document, 'pointercancel', (e) => add(`pointercancel (${e.pointerType})`))
on(document, 'contextmenu selectstart', (e) => add(e.type))
on(window, 'keydown', (e) => { if (/^(F\d+|Escape|PrintScreen|BrowserBack|GoBack|AudioVolume.*|Meta|Alt|Tab)$/.test(e.key)) add(`key ${e.key}`) })
on(navigator.mediaDevices, 'devicechange', () => add('camera list changed'))
on(window, 'qris:diag', (e) => add(`app: ${e.detail.what}${e.detail.detail ? ` ${e.detail.detail}` : ''}`, e.detail.what === 'counted' ? 'counted' : 'app'))

// Focus, seen without an event.
let had = document.hasFocus()
setInterval(() => { const h = document.hasFocus(); if (h !== had) { had = h; add(`asked every 50 ms: focus ${h ? 'back' : 'lost'}`) } }, 50)
// The page stopped being drawn although it says that it is visible.
let frame = performance.now()
const draw = (now) => { if (now - frame > 250 && document.visibilityState === 'visible') add(`no drawing for ${Math.round(now - frame)} ms`); frame = now; requestAnimationFrame(draw) }
requestAnimationFrame(draw)
// Camera: what happens to the track and to its pictures.
const gum = navigator.mediaDevices?.getUserMedia?.bind(navigator.mediaDevices)
if (gum) navigator.mediaDevices.getUserMedia = async (c) => {
  try {
    const s = await gum(c)
    const t = s.getVideoTracks()[0]
    if (t) { add('camera started'); on(t, 'mute unmute ended', (e) => add(`camera ${e.type}`)) }
    return s
  } catch (e) { add(`camera error ${e.name}`); throw e }
}
const watched = new WeakSet()
setInterval(() => document.querySelectorAll('video').forEach((v) => {
  if (watched.has(v) || !v.requestVideoFrameCallback) return
  watched.add(v)
  let last = performance.now()
  const f = (now) => { if (now - last > 600) add(`no camera picture for ${Math.round(now - last)} ms`); last = now; v.requestVideoFrameCallback(f) }
  v.requestVideoFrameCallback(f)
  on(v, 'pause playing stalled suspend enterpictureinpicture leavepictureinpicture', (e) => add(`video ${e.type}`))
}), 500)

const report = () => [`QR IntelliScan browser event report`, `Browser: ${navigator.userAgent}`, `Screen: ${screen.width}x${screen.height} @${devicePixelRatio}`, `Full screen offered: ${!!document.documentElement.requestFullscreen}`, '',
  ...log.map((x) => `${clock(x.t)}  ${x.kind === 'mark' ? '>>> ' : x.kind === 'counted' ? '!!! ' : ''}${x.what}   [${x.s}]`)].join('\n')

// Outside <body>, so the black screen and the scanner never hide it.
const box = document.createElement('div')
box.id = 'qris-diag'
box.innerHTML = `<style>#qris-diag{position:fixed;left:6px;bottom:6px;z-index:2147483647;font:12px/1.4 ui-monospace,Menlo,monospace;color:#fff}
#qris-diag button{font:600 12px system-ui;border:0;border-radius:8px;padding:8px 10px;background:#374151;color:#fff}
#qris-diag .pill{background:#b45309;opacity:.85}#qris-diag .panel{width:min(94vw,420px);background:#111827f2;border:1px solid #4b5563;border-radius:12px;padding:8px;position:absolute;bottom:42px;left:0}
#qris-diag .row{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:6px}#qris-diag .log{height:210px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;touch-action:pan-y;user-select:text;-webkit-user-select:text}
#qris-diag .mark{color:#fcd34d}#qris-diag .counted{color:#fca5a5}#qris-diag .app{color:#93c5fd}#qris-diag i{color:#9ca3af;font-style:normal}</style>
<button class="pill" data-a="toggle">Events <span></span></button><div class="panel" hidden><div class="row"><button data-a="mark" data-m="Circle to Search next">Mark: Circle to Search</button><button data-a="mark" data-m="Other test next">Mark: other</button><button data-a="copy">Copy report</button><button data-a="clear">Clear</button></div><div class="log"></div></div>`
box.addEventListener('click', async (e) => {
  const b = e.target.closest('button')
  if (!b) return
  if (b.dataset.a === 'toggle') { open = !open; box.querySelector('.panel').hidden = !open; seen = log.length; paint() }
  if (b.dataset.a === 'mark') add(b.dataset.m, 'mark')
  if (b.dataset.a === 'clear') { log = []; seen = 0; add('log cleared', 'mark') }
  if (b.dataset.a === 'copy') {
    const t = report()
    try { await navigator.clipboard.writeText(t) } catch { const x = document.createElement('textarea'); x.value = t; box.append(x); x.select(); document.execCommand('copy'); x.remove() }
    b.textContent = 'Copied'
    setTimeout(() => { b.textContent = 'Copy report' }, 1500)
  }
})
function paint() {
  if (!badge) return
  if (open) seen = log.length
  badge.textContent = open ? '' : log.length - seen > 0 ? `+${log.length - seen}` : ''
  if (!open) return
  listEl.replaceChildren(...log.slice(-120).reverse().map((x) => {
    const d = document.createElement('div')
    d.className = x.kind
    const i = document.createElement('i')
    i.textContent = `  ${x.s}`
    d.append(`${clock(x.t)} ${x.what}`, i)
    return d
  }))
}
document.documentElement.append(box)
listEl = box.querySelector('.log')
badge = box.querySelector('.pill span')
add(`page loaded (${Math.round(performance.now())} ms)${document.wasDiscarded ? ', the browser had thrown the page away' : ''}`, 'mark')
window.__qrisDiag = { report, start }
