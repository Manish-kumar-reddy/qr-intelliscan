import { useEffect, useRef, useState } from 'react'
import { Maximize2, Minimize2, MonitorOff, WifiOff } from 'lucide-react'
import { cn } from '../lib/utils'
import { useProjectorFeed } from '../lib/projector'
import { useWakeLock } from '../lib/wakeLock'
import { Button, Spinner } from '../components/ui/primitives'
import { ProjectorStage } from '../components/ProjectorStage'

/** The window for the projector or second screen: the assessment and nothing else. See lib/projector.js. */
export default function Projector() {
  const id = window.location.pathname.split('/')[2]
  const { data: p, status, reload } = useProjectorFeed(id)
  const [full, setFull] = useState(!!document.fullscreenElement)
  const [idle, setIdle] = useState(false)
  const retry = useRef([])
  useWakeLock(status !== 'closed' && p?.state !== 'ended')
  useEffect(() => { document.title = p ? `${p.title} · Projector` : 'Projector' }, [p?.title]) // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.())?.catch?.(() => {})
  useEffect(() => {
    const fs = () => setFull(!!document.fullscreenElement)
    const onKey = (e) => { if (e.key.toLowerCase() === 'f' && !e.metaKey && !e.ctrlKey && !e.altKey) toggle() }
    let t
    const move = () => { setIdle(false); clearTimeout(t); t = setTimeout(() => setIdle(true), 3500) }
    move()
    document.addEventListener('fullscreenchange', fs)
    window.addEventListener('keydown', onKey)
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerdown', move)
    return () => { clearTimeout(t); document.removeEventListener('fullscreenchange', fs); window.removeEventListener('keydown', onKey); window.removeEventListener('pointermove', move); window.removeEventListener('pointerdown', move) }
  }, [])
  useEffect(() => () => retry.current.forEach(clearTimeout), [])
  const timeUp = () => { retry.current = [250, 1200].map((ms) => setTimeout(reload, ms)) }       // the server decides

  if (!p) {
    return (
      <div className="grid h-dvh place-items-center bg-canvas p-6 text-center" data-testid="projector-empty" data-status={status}>
        {status === 'closed' ? (
          <div className="max-w-md"><MonitorOff className="mx-auto size-10 text-faint" /><h1 className="mt-4 text-xl font-semibold">This projector window is not connected</h1>
            <p className="mt-2 text-muted">Open it with “Open Projector View” on the live assessment page. Nothing in the assessment has changed.</p></div>
        ) : <div className="flex flex-col items-center gap-3"><Spinner /><p className="text-muted">{status === 'offline' ? 'No connection. Trying again…' : 'Connecting…'}</p></div>}
      </div>
    )
  }
  return (
    <div className={cn('relative h-dvh overflow-hidden', idle && 'cursor-none')} data-testid="projector" data-status={status}>
      <ProjectorStage p={p} onTimeUp={timeUp} />
      {status === 'offline' && <p className="absolute bottom-3 left-3 flex items-center gap-2 rounded-full bg-surface px-3 py-1.5 text-[13px] font-medium text-amber-600 shadow-pop ring-1 ring-line dark:text-amber-400" role="status" data-testid="projector-offline"><WifiOff className="size-4" />Reconnecting…</p>}
      <div className={cn('absolute left-1/2 top-1.5 flex -translate-x-1/2 items-center gap-3 transition-opacity duration-300', idle ? 'pointer-events-none opacity-0' : 'opacity-100')} data-testid="projector-tools">
        {!full && <span className="hidden rounded-full bg-surface px-3 py-1.5 text-[12.5px] text-muted shadow-pop ring-1 ring-line md:block">Move this window to the projector, then press F</span>}
        <Button variant="secondary" icon={full ? Minimize2 : Maximize2} onClick={toggle}>{full ? 'Exit full screen' : 'Fullscreen Projector'}</Button>
      </div>
    </div>
  )
}
