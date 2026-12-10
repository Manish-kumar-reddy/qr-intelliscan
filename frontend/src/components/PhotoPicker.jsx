import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../lib/api'
import { Camera, Crop, ImagePlus, RefreshCw, Trash2, ZoomIn, ZoomOut } from 'lucide-react'
import { cn } from '../lib/utils'
import { Avatar, Button } from './ui/primitives'
import { Dialog } from './ui/dialog'

export const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp']
export const PHOTO_MAX = 5 * 1024 * 1024
const OUT = 640            // uploaded photo: OUT x OUT JPEG (the server stores 600 x 600, metadata-free)
const VIEW = 288           // crop frame in CSS pixels

/** The cropped photo as a Blob URL (revoked automatically). */
export function useObjectUrl(blob) {
  const url = useMemo(() => (blob ? URL.createObjectURL(blob) : null), [blob])
  useEffect(() => () => url && URL.revokeObjectURL(url), [url])
  return url
}

/** Object URL for a photo that needs the admin's sign-in (private, pending photos). `key` forces a reload. */
export function usePrivatePhoto(path, key) {
  const [blob, setBlob] = useState(null)
  useEffect(() => {
    let alive = true
    setBlob(null)
    if (path) api(path).then((r) => r.blob()).then((b) => { if (alive) setBlob(b) }).catch(() => {})
    return () => { alive = false }
  }, [path, key])
  return useObjectUrl(blob)
}

export function checkPhotoFile(file) {
  if (!file) return 'No file was chosen.'
  if (!PHOTO_TYPES.includes(file.type)) return 'Use a JPG, PNG or WebP photo.'
  if (file.size > PHOTO_MAX) return 'The photo must be 5 MB or smaller.'
  return null
}

/**
 * Profile photo field: take a photo with the camera or choose one from the gallery, crop it to a square,
 * preview it, replace or remove it. `value` is the cropped JPEG Blob (or null).
 */
export function PhotoPicker({ value, onChange, name = '', previewUrl, error, disabled, testid = 'photo' }) {
  const camRef = useRef(null)
  const galRef = useRef(null)
  const [source, setSource] = useState(null)    // File waiting to be cropped
  const [localError, setLocalError] = useState(null)
  const url = useObjectUrl(value)
  const shown = url || previewUrl

  const pick = (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    const problem = checkPhotoFile(file)
    setLocalError(problem)
    if (!problem) setSource(file)
  }
  return (
    <div className="space-y-2" data-testid={testid}>
      <div className="flex items-center gap-4">
        <div className="relative shrink-0">
          {shown ? <img src={shown} alt="Profile photo preview" className="size-24 rounded-full object-cover ring-2 ring-line" data-testid={`${testid}-preview`} />
            : <Avatar name={name || '?'} size={96} />}
        </div>
        <div className="flex min-w-0 flex-wrap gap-2">
          <input ref={camRef} type="file" accept={PHOTO_TYPES.join(',')} capture="user" className="hidden" onChange={pick} data-testid={`${testid}-camera`} />
          <input ref={galRef} type="file" accept={PHOTO_TYPES.join(',')} className="hidden" onChange={pick} data-testid={`${testid}-gallery`} />
          <Button type="button" variant="secondary" size="sm" icon={Camera} disabled={disabled} onClick={() => camRef.current?.click()}>Take photo</Button>
          <Button type="button" variant="secondary" size="sm" icon={shown ? RefreshCw : ImagePlus} disabled={disabled} onClick={() => galRef.current?.click()}>{shown ? 'Replace' : 'Choose photo'}</Button>
          {value && <Button type="button" variant="ghost" size="sm" icon={Crop} disabled={disabled} onClick={() => setSource(value)}>Crop</Button>}
          {value && <Button type="button" variant="ghost" size="sm" icon={Trash2} disabled={disabled} onClick={() => onChange(null)} className="text-rose-600">Remove</Button>}
        </div>
      </div>
      {(localError || error) && <p className="text-xs text-rose-600" role="alert">{localError || error}</p>}
      <CropDialog file={source} onCancel={() => setSource(null)} onDone={(blob) => { setSource(null); setLocalError(null); onChange(blob) }} onError={(m) => { setSource(null); setLocalError(m) }} />
    </div>
  )
}

/** Square crop with drag-to-move and zoom (mouse, touch or keyboard). */
export function CropDialog({ file, onCancel, onDone, onError }) {
  const [img, setImg] = useState(null)
  const [zoom, setZoom] = useState(1)
  const [pos, setPos] = useState({ x: 0, y: 0 })
  const drag = useRef(null)
  const src = useObjectUrl(file)

  useEffect(() => {
    setImg(null)
    if (!src) return undefined
    const im = new Image()
    im.onload = () => {
      if (Math.min(im.naturalWidth, im.naturalHeight) < 96) { onError('The photo is too small. Use at least 96 × 96 pixels.'); return }
      setImg(im); setZoom(1)
      const s = Math.max(VIEW / im.naturalWidth, VIEW / im.naturalHeight)
      setPos({ x: (VIEW - im.naturalWidth * s) / 2, y: (VIEW - im.naturalHeight * s) / 2 })
    }
    im.onerror = () => onError('This file could not be opened as an image.')
    im.src = src
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [src])

  const base = img ? Math.max(VIEW / img.naturalWidth, VIEW / img.naturalHeight) : 1
  const scale = base * zoom
  const clamp = useCallback((p, s = scale) => {
    if (!img) return p
    const w = img.naturalWidth * s
    const h = img.naturalHeight * s
    return { x: Math.min(0, Math.max(VIEW - w, p.x)), y: Math.min(0, Math.max(VIEW - h, p.y)) }
  }, [img, scale])
  const setZoomAround = (z) => {
    const nz = Math.min(4, Math.max(1, z))
    const ns = base * nz
    const cx = (VIEW / 2 - pos.x) / scale
    const cy = (VIEW / 2 - pos.y) / scale
    setZoom(nz)
    setPos(clamp({ x: VIEW / 2 - cx * ns, y: VIEW / 2 - cy * ns }, ns))
  }
  const down = (e) => { e.currentTarget.setPointerCapture(e.pointerId); drag.current = { x: e.clientX, y: e.clientY, p: pos } }
  const move = (e) => { if (drag.current) setPos(clamp({ x: drag.current.p.x + e.clientX - drag.current.x, y: drag.current.p.y + e.clientY - drag.current.y })) }
  const up = () => { drag.current = null }
  const key = (e) => {
    const d = { ArrowLeft: [8, 0], ArrowRight: [-8, 0], ArrowUp: [0, 8], ArrowDown: [0, -8] }[e.key]
    if (d) { e.preventDefault(); setPos((p) => clamp({ x: p.x + d[0], y: p.y + d[1] })) }
    if (e.key === '+' || e.key === '=') setZoomAround(zoom + 0.2)
    if (e.key === '-') setZoomAround(zoom - 0.2)
  }
  const done = () => {
    const c = document.createElement('canvas')
    c.width = OUT; c.height = OUT
    const g = c.getContext('2d')
    g.fillStyle = '#fff'; g.fillRect(0, 0, OUT, OUT)
    g.imageSmoothingQuality = 'high'
    g.drawImage(img, -pos.x / scale, -pos.y / scale, VIEW / scale, VIEW / scale, 0, 0, OUT, OUT)
    c.toBlob((b) => (b ? onDone(b) : onError('The photo could not be prepared.')), 'image/jpeg', 0.9)
  }

  return (
    <Dialog open={!!file} onClose={onCancel} title="Crop photo" description="Drag to position your face in the circle; use the slider to zoom." size="sm"
      footer={<><Button variant="ghost" onClick={onCancel}>Cancel</Button><Button onClick={done} disabled={!img} data-testid="crop-done">Use photo</Button></>}>
      <div className="flex flex-col items-center gap-4">
        <div tabIndex={0} role="application" aria-label="Photo crop area. Use arrow keys to move and + or - to zoom." onKeyDown={key}
          onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onWheel={(e) => setZoomAround(zoom - e.deltaY / 500)}
          className="relative touch-none select-none overflow-hidden rounded-xl bg-navy-950 outline-none ring-brand-500 focus-visible:ring-2" style={{ width: VIEW, height: VIEW, cursor: 'grab' }} data-testid="crop-area">
          {img && <img src={src} alt="" draggable={false} className="pointer-events-none absolute max-w-none" style={{ left: pos.x, top: pos.y, width: img.naturalWidth * scale, height: img.naturalHeight * scale }} />}
          <div className="pointer-events-none absolute inset-0 rounded-full ring-[999px] ring-black/45" style={{ boxShadow: 'inset 0 0 0 2px rgba(255,255,255,.9)' }} />
        </div>
        <div className="flex w-full items-center gap-3">
          <ZoomOut className="size-4 text-muted" />
          <input type="range" min={1} max={4} step={0.01} value={zoom} onChange={(e) => setZoomAround(Number(e.target.value))} className={cn('w-full accent-brand-600')} aria-label="Zoom" data-testid="crop-zoom" />
          <ZoomIn className="size-4 text-muted" />
        </div>
      </div>
    </Dialog>
  )
}
