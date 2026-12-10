import { useEffect, useSyncExternalStore } from 'react'
import { api } from '../lib/api'
import { cn } from '../lib/utils'
import { Logo } from './Logo'

/*
 * Company branding, in one place.
 *
 * The company profile on the server decides the logo (for light and for dark backgrounds), the square icon and the
 * company name. Every screen uses the components below, so changing the logo on the Company page changes the login
 * page, navigation, ID cards, public QR pages, print-outs and the favicon together. "QR IntelliScan" stays the
 * product name; the company brand is shown next to it.
 */

const KEY = 'qris-brand'
let state = (() => { try { return JSON.parse(localStorage.getItem(KEY)) || null } catch { return null } })()
let inflight = null
const listeners = new Set()

function publish(next) {
  state = next
  try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* private mode */ }
  applyFavicon(next)
  listeners.forEach((l) => l())
}

/** Fetch the current branding (once per page load unless forced, e.g. after an administrator changes the logo). */
export function refreshBrand(force = false) {
  if (inflight && !force) return inflight
  inflight = api('/api/public/branding').then(publish).catch(() => {})
  return inflight
}

function applyFavicon(b) {
  if (!b?.icon_url) return
  let link = document.querySelector('link[rel="icon"][data-brand]')
  if (!link) {
    document.querySelectorAll('link[rel="icon"]').forEach((l) => l.remove())
    link = document.createElement('link')
    link.rel = 'icon'
    link.dataset.brand = '1'
    document.head.appendChild(link)
  }
  link.type = 'image/png'
  link.href = b.icon_url
}

/** { name, legal_name, tagline, website, logo_url, logo_dark_url, icon_url } or null while unknown. */
export function useBrand() {
  const b = useSyncExternalStore((cb) => { listeners.add(cb); return () => listeners.delete(cb) }, () => state)
  useEffect(() => { refreshBrand() }, [])
  return b
}

/**
 * The company logo. variant: 'auto' follows the light/dark theme, 'dark' is for dark surfaces (navy panels, the ID
 * card header), 'light' for light surfaces. Height comes from className (e.g. "h-7"); the width follows the image,
 * so the logo is never stretched or cropped. Without a logo the company name is shown (or the QR IntelliScan mark).
 */
export function BrandLogo({ variant = 'auto', className, brand: given, fallbackText = true, ...rest }) {
  const live = useBrand()
  const b = given || live
  const light = b?.logo_url || b?.logo_dark_url
  const dark = b?.logo_dark_url || b?.logo_url
  const alt = b?.name ? `${b.name} logo` : 'Company logo'
  if (!light) {
    if (!fallbackText) return null
    return <span className={cn('inline-flex items-center gap-2 font-semibold tracking-tight', className?.replace(/\bh-\S+/g, ''))} data-testid="brand-fallback"><Logo className="size-6" />{b?.name || 'QR IntelliScan'}</span>
  }
  const img = (src, extra) => <img src={src} alt={alt} draggable={false} className={cn('block w-auto max-w-none select-none object-contain', className, extra)} data-testid="brand-logo" {...rest} />
  if (variant === 'dark') return img(dark)
  if (variant === 'light') return img(light)
  return <>{img(light, 'dark:hidden')}{img(dark, 'hidden dark:block')}</>
}

/** Square company icon (collapsed navigation, small badges). Falls back to the QR IntelliScan mark. */
export function BrandIcon({ className }) {
  const b = useBrand()
  if (!b?.icon_url) return <Logo className={className} />
  return <img src={b.icon_url} alt={b.name ? `${b.name} icon` : ''} className={cn('size-8 object-contain', className)} data-testid="brand-icon" />
}

/** Company logo + product name, used in the navigation and on sign-in screens. */
export function Wordmark({ className, sub = true, variant = 'auto', logoClass = 'h-8' }) {
  const b = useBrand()
  if (!b?.logo_url && !b?.logo_dark_url) {
    return (
      <div className={cn('flex items-center gap-2.5', className)}>
        <BrandIcon className="size-8" />
        <div className="leading-tight">
          <p className="text-[15px] font-semibold tracking-tight">QR IntelliScan</p>
          {sub && <p className="text-[11px] text-muted">{b?.name || 'AI-powered workplace'}</p>}
        </div>
      </div>
    )
  }
  // With a logo the company name is already in the image: show the logo, a divider and the product name.
  return (
    <div className={cn('flex min-w-0 items-center gap-2.5', className)} data-testid="wordmark">
      <BrandLogo variant={variant} className={cn(logoClass, 'shrink-0')} />
      <span className={cn('h-6 w-px shrink-0', variant === 'dark' ? 'bg-white/20' : 'bg-line')} aria-hidden="true" />
      <p className="min-w-0 truncate text-[13.5px] font-semibold leading-tight tracking-tight">QR IntelliScan</p>
    </div>
  )
}

/** Logo line for print-outs (assessment sheets, room posters): hidden on screen, printed at the top. */
export function PrintBrand({ title }) {
  const b = useBrand()
  return (
    <div className="hidden items-center justify-between border-b border-navy-100 pb-3 print:flex">
      <BrandLogo variant="light" className="h-9" />
      <div className="text-right text-[11px] text-navy-500"><p className="font-semibold text-navy-900">{title}</p><p>QR IntelliScan{b?.website ? ` · ${b.website.replace(/^https?:\/\//, '').replace(/\/$/, '')}` : ''}</p></div>
    </div>
  )
}

/** Absolute URL of the light-background logo, for HTML written into print windows. */
export function brandLogoAbsolute(b) {
  const src = b?.logo_url || b?.logo_dark_url
  return src ? new URL(src, window.location.origin).href : null
}
