import { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { EyeOff, Maximize2, Move, PictureInPicture2 } from 'lucide-react'
import { toast } from 'sonner'
import { useAuth } from '../lib/auth'
import { useLive, useLiveReload } from '../lib/live'
import { CORNERS, MIN_W, miniWidth, nearestCorner, setMini, unfollow, useMini } from '../lib/mini'
import { fmtClock, useCountdown, useServerPoll } from '../lib/serverClock'
import { cn } from '../lib/utils'
import { ProjectorStage } from './ProjectorStage'

const VIEW = { w: 1280, h: 720 }          // the preview draws the projector at this size and shrinks the picture
const BAR = 30
const GAP = 16

/** The running assessment in a corner of every other page (admins and trainers). `left`: width of the sidebar. */
export function FloatingAssessment({ left = 0 }) {
  const { user } = useAuth()
  const { pathname } = useLocation()
  const mini = useMini(user.id)
  if (!mini.id || !['admin', 'trainer'].includes(user.role) || pathname === `/assessments/${mini.id}/live`) return null
  return <Floating key={mini.id} uid={user.id} mini={mini} left={left} />
}

function useViewport() {
  const read = () => ({ vw: window.innerWidth, vh: window.innerHeight })
  const [v, setV] = useState(read)
  useEffect(() => { const f = () => setV(read()); window.addEventListener('resize', f); return () => window.removeEventListener('resize', f) }, [])
  return v
}

function Floating({ uid, mini, left }) {
  const { id } = mini
  const navigate = useNavigate()
  const { connected, watch } = useLive()
  const { data: p, error, reload } = useServerPoll(`/api/assessments/${id}/projector`, { interval: connected ? 15000 : 4000 })
  useEffect(() => watch(id), [watch, id])
  useLiveReload((m) => m.type === 'stage' && m.assessment_id === id, reload, 30)
  useEffect(() => {
    if (p?.state === 'ended') { toast.info(`“${p.title}” has ended`, { id: `mini-${id}`, description: 'The preview was closed.' }); unfollow(uid, id) }
    else if ([403, 404, 409].includes(error?.status)) unfollow(uid, id)           // deleted, or no longer yours
  }, [p, error, uid, id])

  const { vw, vh } = useViewport()
  const [drag, setDrag] = useState(null)            // { dx, dy } while moving, { w } while resizing
  const start = useRef(null)
  const box = useRef(null)
  const { corner } = mini
  const lg = vw >= 1024
  const w = miniWidth(drag?.w ?? mini.w, vw, vh)
  const right = corner[1] === 'r'
  const bottom = corner[0] === 'b'
  const place = { [right ? 'right' : 'left']: right ? GAP : GAP + (lg ? left : 0), [bottom ? 'bottom' : 'top']: bottom ? GAP : GAP + (lg ? 64 : 56) }
  const expand = () => navigate(`/assessments/${id}/live`)

  // One pointer handler for the whole window: moving it, resizing it, and a plain click on the picture.
  const down = (e) => {
    if (e.button || e.target.closest('[data-mini-action]')) return
    const kind = e.target.closest('[data-mini-resize]') ? 'size' : 'move'
    start.current = { x: e.clientX, y: e.clientY, w, kind, moved: false }
    box.current.setPointerCapture(e.pointerId)
  }
  const move = (e) => {
    const s = start.current
    if (!s) return
    const dx = e.clientX - s.x
    const dy = e.clientY - s.y
    if (!s.moved && Math.hypot(dx, dy) < 5) return
    s.moved = true
    if (s.kind === 'size') {
      const x = right ? -dx : dx
      const y = ((bottom ? -dy : dy) * 16) / 9
      setDrag({ w: Math.max(MIN_W, s.w + (Math.abs(x) > Math.abs(y) ? x : y)) })
    } else setDrag({ dx, dy })
  }
  const up = (e) => {
    const s = start.current
    start.current = null
    if (!s) return
    if (s.moved && s.kind === 'size') setMini(uid, { w })
    else if (s.moved) { const r = box.current.getBoundingClientRect(); setMini(uid, { corner: nearestCorner(r.left + r.width / 2, r.top + r.height / 2, vw, vh) }) }
    else if (s.kind === 'move' && e.type === 'pointerup' && e.target.closest) { const r = box.current.getBoundingClientRect(); if (e.clientY - r.top > BAR) expand() }
    setDrag(null)
  }

  if (mini.hidden) {
    return <button type="button" onClick={() => setMini(uid, { hidden: false })} className="fixed z-[35] flex h-9 items-center gap-2 rounded-full bg-navy-900 px-3.5 text-[12.5px] font-medium text-white shadow-pop ring-1 ring-white/15 hover:bg-navy-800 print:hidden" style={place} data-testid="restore-preview"><span className="size-2 animate-pulse rounded-full bg-rose-500" /><PictureInPicture2 className="size-4" />Restore Preview</button>
  }
  const q = p?.question
  return (
    <section ref={box} aria-label="Running assessment" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
      className={cn('group fixed z-[35] touch-none select-none overflow-hidden rounded-xl bg-navy-900 shadow-pop ring-1 ring-navy-900/20 dark:ring-white/15 print:hidden', drag?.dx !== undefined ? 'cursor-grabbing' : 'transition-[width] duration-150')}
      style={{ ...place, width: w, transform: drag?.dx !== undefined ? `translate(${drag.dx}px, ${drag.dy}px)` : undefined }} data-testid="floating-assessment" data-corner={corner} data-phase={q?.phase || 'waiting'}>
      <div className="flex cursor-grab items-center gap-1 pl-2.5 pr-1 text-white" style={{ height: BAR }}>
        <span className={cn('size-2 shrink-0 rounded-full', q && q.phase !== 'ended' ? 'animate-pulse bg-rose-500' : 'bg-navy-400')} />
        <span className="min-w-0 flex-1 truncate pl-1 text-[11.5px] font-semibold tabular" data-testid="mini-status">{q ? `Q${q.number}${w < 200 ? '' : `/${p.total}`}` : p ? 'Waiting' : '…'}{q?.phase === 'running' && <MiniTime at={q.closes_at} />}{q?.phase === 'scanning' && ' · scan'}</span>
        <Act icon={Move} label="Move to the next corner" onClick={() => setMini(uid, { corner: CORNERS[(CORNERS.indexOf(corner) + 1) % 4] })} />
        <Act icon={EyeOff} label="Hide Preview" onClick={() => setMini(uid, { hidden: true })} />
        <Act icon={Maximize2} label="Expand Assessment" onClick={expand} />
      </div>
      <div className="relative cursor-pointer overflow-hidden bg-canvas" style={{ height: (w * VIEW.h) / VIEW.w }} title="Open the assessment controls" data-testid="mini-picture">
        {p && <div aria-hidden="true" inert className="pointer-events-none absolute left-0 top-0" style={{ width: VIEW.w, height: VIEW.h, transform: `scale(${w / VIEW.w})`, transformOrigin: '0 0' }}>
          <ProjectorStage p={p} every={250} onTimeUp={() => { setTimeout(reload, 300); setTimeout(reload, 1300) }} />
        </div>}
      </div>
      <span data-mini-resize title="Drag to resize" className={cn('absolute z-10 size-4 opacity-0 transition-opacity group-hover:opacity-100', bottom ? 'top-0' : 'bottom-0', right ? 'left-0' : 'right-0', (bottom === right) ? 'cursor-nwse-resize' : 'cursor-nesw-resize')}>
        <span className={cn('absolute size-2 border-brand-400', bottom ? 'top-1 border-t-2' : 'bottom-1 border-b-2', right ? 'left-1 border-l-2' : 'right-1 border-r-2')} /></span>
    </section>
  )
}

const Act = ({ icon: Icon, label, onClick }) => <button type="button" data-mini-action onClick={onClick} aria-label={label} title={label} className="grid size-6 shrink-0 place-items-center rounded-md text-white/80 hover:bg-white/15 hover:text-white"><Icon className="size-3.5" /></button>

function MiniTime({ at }) {
  const ms = useCountdown(at, { every: 250 })
  return <> · {fmtClock(ms ?? 0)}</>
}
