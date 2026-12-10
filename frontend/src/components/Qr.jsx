import { useState } from 'react'
import { Check, Copy, Download, ExternalLink } from 'lucide-react'
import { toast } from 'sonner'
import { assetUrl, downloadUrl } from '../lib/api'
import { cn } from '../lib/utils'
import { Button, Skeleton } from './ui/primitives'

export function QrImage({ src, alt = 'QR code', size = 160, className }) {
  const [loaded, setLoaded] = useState(false)
  return (
    <div className={cn('relative shrink-0 overflow-hidden rounded-xl bg-white p-2 ring-1 ring-line', className)} style={{ width: size, height: size }}>
      {!loaded && <Skeleton className="absolute inset-2" />}
      <img src={assetUrl(src)} alt={alt} crossOrigin="anonymous" onLoad={() => setLoaded(true)} className="size-full object-contain" draggable={false} />
    </div>
  )
}

export function CopyButton({ value, label = 'Copy link' }) {
  const [done, setDone] = useState(false)
  return (
    <Button variant="secondary" size="sm" icon={done ? Check : Copy} onClick={async () => {
      try { await navigator.clipboard.writeText(value); setDone(true); setTimeout(() => setDone(false), 1500) } catch { toast.error('Clipboard is not available') }
    }}>{done ? 'Copied' : label}</Button>
  )
}

export function QrActions({ image, url, filename }) {
  return (
    <div className="flex flex-wrap gap-2">
      <Button variant="secondary" size="sm" icon={Download} onClick={() => downloadUrl(`${image}?size=20`, filename).catch((e) => toast.error(e.message))}>PNG</Button>
      {url && <CopyButton value={url} />}
      {url && <Button variant="ghost" size="sm" icon={ExternalLink} onClick={() => window.open(url, '_blank', 'noopener')}>Open</Button>}
    </div>
  )
}
