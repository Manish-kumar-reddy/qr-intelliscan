// Trainer view of a mobile exam with live cameras. Every open picture costs the phone upload and the trainer's browser
// decoding, so only cards that are on the screen are connected, never more than MAX_LIVE, and in a size made for cards.
// Enlarging one person raises that one connection up to Full HD; closing it lowers it again. See lib/videoQuality.js.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Camera, CameraOff, Expand, Loader2, MessageSquareWarning, OctagonX, Pause, Pin, PinOff, Play, RefreshCw, SignalHigh, SignalLow, SignalMedium, Users, WifiOff } from 'lucide-react'
import { useLive } from '../lib/live'
import { CameraViewer } from '../lib/rtc'
import { useCountdown } from '../lib/serverClock'
import { cn } from '../lib/utils'
import { CHOICES, connection, shortSide, sizeName, wanted } from '../lib/videoQuality'
import { Badge, Button, Callout, EmptyState, Progress, Select } from './ui/primitives'
import { Dialog } from './ui/dialog'

export const MAX_LIVE = 9
export const OVERLAY_LABEL = 'Suspected Circle to Search / External Overlay'
export const COUNTER_LABEL = { overlay: 'Suspected overlay', multi_face: 'Several faces', no_face: 'No face', obstructed: 'Camera covered', camera: 'Camera stopped', navigation: 'Blocked page', network: 'Connection' }
const RING = { green: 'border-emerald-500', yellow: 'border-amber-400', red: 'border-rose-600', grey: 'border-navy-300 dark:border-navy-600' }
const CAM = { scanning: ['sky', 'Scanning with the rear camera'], starting: ['gray', 'Camera starting'], live: ['green', 'Camera on'], interrupted: ['amber', 'Camera stopped'], denied: ['red', 'Camera blocked'], unavailable: ['red', 'No camera'] }
const KEY = 'qris-camera-quality'
const LINK = { good: [SignalHigh, 'Good connection', 'text-emerald-400'], fair: [SignalMedium, 'Fair connection', 'text-amber-300'], poor: [SignalLow, 'Poor connection', 'text-rose-400'] }
const isWriting = (p) => ['writing', 'away', 'disconnected'].includes(p.status)
const faceText = (p) => (p.camera?.faces == null ? null : p.camera.faces === 0 ? 'No face' : p.camera.faces === 1 ? '1 face' : `${p.camera.faces} faces`)

/** One connection to one phone while `on`. Starts again after the live connection to the server was lost. */
function useViewer(aid, uid, on, quality) {
  const { connected, subscribe, send } = useLive()
  const [s, setS] = useState({ mode: 'off' })
  const viewer = useRef(null)
  const want = useRef(quality)
  want.current = String(quality)
  useEffect(() => {
    if (!on || !connected) { setS({ mode: 'off' }); return undefined }
    const v = viewer.current = new CameraViewer({ aid, uid, send, quality: want.current, onChange: setS })
    const off = subscribe((m) => { if (m.type === 'rtc' || m.type === 'camera') v.on(m) })
    return () => { off(); v.close(); viewer.current = null }
  }, [aid, uid, on, connected, subscribe, send])
  useEffect(() => { viewer.current?.setQuality(String(quality)) }, [quality])      // same connection, another size
  return [s, () => viewer.current?.start()]
}

/** What really arrives, measured in this browser. Never the setting. */
function Received({ s, full }) {
  const link = LINK[connection(s.stats)]
  if (s.mode !== 'live' || !shortSide(s.stats)) return null
  const Icon = link?.[0]
  return (
    <span className="flex items-center gap-1 whitespace-nowrap" data-testid="received" data-width={s.stats.width} data-height={s.stats.height} data-fps={s.stats.fps ?? ''} data-link={connection(s.stats) || ''} title={`Received: ${s.stats.width} × ${s.stats.height}${s.stats.kbps ? `, ${s.stats.kbps} kbit/s` : ''}${link ? `. ${link[1]}` : ''}`}>
      {Icon && <Icon className={cn('size-3.5', link[2])} aria-label={link[1]} />}{full ? `${sizeName(s.stats)}, ${s.stats.width} × ${s.stats.height}` : `${shortSide(s.stats)}p`}{s.stats.fps != null && ` · ${s.stats.fps} FPS`}{full && link && ` · ${link[1]}`}{full && s.stats.kbps ? ` · ${(s.stats.kbps / 1000).toFixed(1)} Mbit/s` : ''}
    </span>
  )
}

function Feed({ s, retry, className, idle }) {
  const set = (el) => { if (el && el.srcObject !== (s.stream || null)) { el.srcObject = s.stream || null; if (s.stream) el.play().catch(() => {}) } }
  const note = { connecting: [Loader2, 'Connecting…'], offline: [CameraOff, 'Camera is off'], busy: [Users, 'Three people are already watching'], off: [Pause, idle || 'Paused'] }[s.mode]
  return (
    <div className={cn('relative grid place-items-center overflow-hidden bg-black', className)} data-testid="feed" data-mode={s.mode}>
      {s.mode === 'live' && <video ref={set} autoPlay playsInline muted className="size-full object-contain" />}
      {s.mode === 'still' && <img src={s.jpeg} alt="" className="size-full object-contain" />}
      {s.mode === 'still' && <span className="absolute left-1.5 top-1.5 rounded bg-black/60 px-1.5 py-0.5 text-[10px] text-white">Picture every 3 s</span>}
      {note && (() => { const [Icon, text] = note; return <span className="flex flex-col items-center gap-1.5 px-2 text-center text-xs text-white/70"><Icon className={cn('size-5', s.mode === 'connecting' && 'animate-spin')} />{text}{['offline', 'busy'].includes(s.mode) && <button type="button" className="underline" onClick={(e) => { e.stopPropagation(); retry() }}>Try again</button>}</span> })()}
    </div>
  )
}

function Left({ at }) {
  const s = Math.ceil((useCountdown(at) ?? 0) / 1000)
  return <span className="tabular">{Math.floor(s / 60)}:{String(s % 60).padStart(2, '0')}</span>
}

export function CameraGrid({ aid, people, labels, onOpen, onAct, limit }) {
  const [visible, setVisible] = useState(() => new Set())
  const [pinned, setPinned] = useState(() => new Set())
  const [paused, setPaused] = useState(false)
  const [big, setBig] = useState(null)
  const [choice, setChoice] = useState(() => { const c = localStorage.getItem(KEY); return CHOICES.some((x) => x.value === c) ? c : 'auto' })
  const choose = (c) => { setChoice(c); try { localStorage.setItem(KEY, c) } catch { /* private window */ } }
  const seen = useRef(null)
  const cards = useRef(new Map())
  useEffect(() => {
    const io = seen.current = new IntersectionObserver((list) => setVisible((prev) => { const n = new Set(prev); list.forEach((e) => { const id = Number(e.target.dataset.uid); if (e.isIntersecting) n.add(id); else n.delete(id) }); return n }), { rootMargin: '80px' })
    cards.current.forEach((el) => io.observe(el))
    return () => io.disconnect()
  }, [])
  // Stable, so a card is registered once and not again with every refresh of the list.
  const register = useCallback((uid, el) => {
    cards.current.set(uid, el)
    seen.current?.observe(el)
    return () => { seen.current?.unobserve(el); cards.current.delete(uid); setVisible((prev) => { if (!prev.has(uid)) return prev; const n = new Set(prev); n.delete(uid); return n }) }
  }, [])
  const can = (p) => isWriting(p) && p.camera && !p.camera.exempt
  const order = useMemo(() => [...people.filter((p) => pinned.has(p.user_id)), ...people.filter((p) => !pinned.has(p.user_id))], [people, pinned])
  const live = useMemo(() => new Set(paused ? [] : order.filter((p) => can(p) && (pinned.has(p.user_id) || visible.has(p.user_id))).slice(0, MAX_LIVE).map((p) => p.user_id)), [order, visible, pinned, paused])
  const waiting = order.filter((p) => can(p) && visible.has(p.user_id) && !live.has(p.user_id)).length
  const level = wanted(big ? 'auto' : choice, big ? MAX_LIVE : live.size)        // while one is enlarged, the cards behind it stay small
  const pin = (uid) => setPinned((s) => { const n = new Set(s); if (!n.delete(uid)) n.add(uid); return n })
  return (
    <div data-testid="camera-grid">
      <div className="mb-3 flex flex-wrap items-center gap-3 text-[13px] text-muted">
        <span>{live.size} of at most {MAX_LIVE} cameras connected. Scroll to change them, or pin the ones you want to keep.</span>
        <label className="flex items-center gap-2">Camera quality<span className="w-44"><Select value={choice} onChange={(e) => choose(e.target.value)} data-testid="camera-quality">{CHOICES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</Select></span></label>
        <Button size="sm" variant="ghost" icon={paused ? Play : Pause} onClick={() => setPaused((x) => !x)}>{paused ? 'Show cameras' : 'Pause all cameras'}</Button>
      </div>
      <p className="mb-3 text-xs text-muted">{choice === 'auto' ? 'Auto: small pictures on the cards, up to Full HD when you enlarge one person.' : ['720', '1080'].includes(choice) ? 'The cards stay smaller to protect phones and your connection. Enlarge one person for the full quality.' : 'Used for the cards and the enlarged picture.'} Each phone lowers the quality by itself when its connection or speed is not enough. The numbers on a picture show what really arrives.</p>
      {waiting > 0 && !paused && <Callout tone="gray" className="mb-3">{waiting} more on this screen {waiting === 1 ? 'is' : 'are'} not connected, to protect the phones and your connection.</Callout>}
      {order.length === 0 ? <EmptyState icon={Users} title="Nobody here" /> : (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
          {order.map((p) => <GridCard key={p.user_id} register={register} aid={aid} p={p} limit={limit} on={live.has(p.user_id) || big === p.user_id} quality={big === p.user_id ? wanted(choice, 1, true) : level} big={big === p.user_id} onClose={() => setBig(null)} labels={labels} pinned={pinned.has(p.user_id)} onPin={() => pin(p.user_id)} onOpen={() => onOpen(p.user_id)} onBig={() => setBig(p.user_id)} onAct={onAct} paused={paused} />)}
        </div>)}
    </div>
  )
}

function GridCard({ register, aid, p, on, labels, pinned, onPin, onOpen, onBig, onAct, limit, paused, quality, big, onClose }) {
  const [s, retry] = useViewer(aid, p.user_id, on, quality)
  const box = useRef(null)
  useEffect(() => register(p.user_id, box.current), [register, p.user_id])
  const writing = isWriting(p)
  const idle = !writing ? labels[p.status] : p.camera?.exempt ? 'Allowed without a camera' : p.camera?.state === 'scanning' ? 'Scanning (rear camera in use)' : paused ? 'Paused' : 'Not connected'
  const faces = faceText(p)
  const cam = p.camera?.state && CAM[p.camera.state]
  return (
    <div ref={box} data-uid={p.user_id} data-testid={`cam-${p.username}`} data-colour={p.colour} className={cn('overflow-hidden rounded-xl border-2 bg-surface', RING[p.colour])}>
      <div className="relative">
        <Feed s={on ? s : { mode: 'off' }} retry={retry} idle={idle} className="aspect-[4/3] w-full" />
        <div className="absolute right-1.5 top-1.5 flex gap-1">
          <button type="button" onClick={onPin} aria-pressed={pinned} aria-label={pinned ? 'Do not keep connected' : 'Keep connected'} title={pinned ? 'Do not keep connected' : 'Keep connected'} className="grid size-7 place-items-center rounded-lg bg-black/55 text-white hover:bg-black/80">{pinned ? <PinOff className="size-3.5" /> : <Pin className="size-3.5" />}</button>
          {writing && p.camera && !p.camera.exempt && <button type="button" onClick={onBig} aria-label={`Enlarge ${p.full_name}`} title="Enlarge" className="grid size-7 place-items-center rounded-lg bg-black/55 text-white hover:bg-black/80"><Expand className="size-3.5" /></button>}
        </div>
        {on && s.mode === 'live' && s.stats && <span className="absolute bottom-1.5 right-1.5 rounded bg-black/65 px-1.5 py-0.5 text-[11px] text-white tabular"><Received s={s} /></span>}
        {!p.online && writing && <span className="absolute bottom-1.5 left-1.5 flex items-center gap-1 rounded bg-black/65 px-1.5 py-0.5 text-[11px] text-white"><WifiOff className="size-3" />Offline</span>}
      </div>
      <button type="button" onClick={onOpen} className="block w-full space-y-1.5 p-2.5 text-left text-xs hover:bg-subtle">
        <span className="flex items-baseline justify-between gap-2"><b className="truncate text-[13px]">{p.full_name}</b>{writing && p.deadline_at && <Left at={p.deadline_at} />}</span>
        <span className="block truncate text-muted">{p.code} · {p.online ? 'online' : 'offline'}</span>
        <span className="flex flex-wrap gap-1"><Badge tone={{ green: 'green', yellow: 'amber', red: 'red', grey: 'gray' }[p.colour]}>{labels[p.status]}</Badge>{cam && <Badge tone={cam[0]}>{cam[1]}</Badge>}{faces && <Badge tone={p.camera.faces === 1 ? 'green' : 'amber'}>{faces}</Badge>}</span>
        <Progress value={p.progress_pct} />
        <span className="block text-muted">{p.answered}/{p.total} answered · {p.switches}{limit ? `/${limit}` : ''} switches · {p.overlay.count}{p.overlay.limit ? `/${p.overlay.limit}` : ''} overlays · {p.camera_warnings} camera · {p.warnings} warnings</span>
      </button>
      {writing && p.attempt_id && <div className="flex gap-1 border-t border-line p-1.5"><Button size="sm" variant="ghost" icon={MessageSquareWarning} onClick={() => onAct('warn', p)}>Warn</Button><Button size="sm" variant="ghost" icon={OctagonX} className="text-rose-600" onClick={() => onAct('terminate', p)}>End</Button></div>}
      <BigFeed p={p} open={big} s={s} retry={retry} quality={quality} onClose={onClose} onOpen={onOpen} onAct={onAct} />
    </div>
  )
}

/** The same connection as the card, so the picture is there at once and becomes sharper after a moment. */
function BigFeed({ p, open, s, retry, quality, onClose, onOpen, onAct }) {
  const [since, setSince] = useState(0)
  useEffect(() => { if (open) setSince(Date.now()) }, [open, quality])
  const less = s.mode === 'live' && s.stats && shortSide(s.stats) < quality * 0.95 && Date.now() - since > 15000
  return (
    <Dialog open={open} onClose={onClose} size="xl" title={p.full_name} description={`${p.code} · ${p.answered} of ${p.total} answered`} icon={Camera}
      footer={<><Button variant="ghost" icon={RefreshCw} onClick={retry}>Reconnect</Button><Button variant="secondary" onClick={() => { onClose(); onOpen() }}>History</Button><Button variant="secondary" icon={MessageSquareWarning} onClick={() => onAct('warn', p)}>Warn</Button><Button variant="danger" icon={OctagonX} onClick={() => onAct('terminate', p)}>End attempt</Button></>}>
      <Feed s={s} retry={retry} className="h-[60dvh] w-full rounded-xl" />
      <div className="mt-2 min-h-5 text-[13px] font-medium tabular" data-testid="big-received">{s.mode === 'still' ? 'Small still pictures: no direct video connection to this phone.' : <Received s={s} full />}</div>
      {less && <p className="text-xs text-muted" data-testid="big-less">{quality}p was requested. This camera, phone or connection delivers less at the moment.</p>}
      <p className="mt-1 text-xs text-muted">Live picture only. Nothing is recorded and there is no sound.</p>
    </Dialog>
  )
}
