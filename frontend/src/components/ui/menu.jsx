import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { MoreHorizontal } from 'lucide-react'
import { cn } from '../../lib/utils'
import { Button } from './primitives'

/**
 * Accessible action menu (three-dot button). Rendered in a portal so it is never clipped by table overflow.
 * items: [{ label, icon, onSelect, danger, hidden, divider }]
 */
export function ActionMenu({ items, label = 'Actions' }) {
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState(null)
  const btn = useRef(null)
  const menu = useRef(null)
  const visible = items.filter((i) => !i.hidden)

  useLayoutEffect(() => {
    if (!open || !btn.current) return
    const place = () => {
      const r = btn.current.getBoundingClientRect()
      const h = menu.current?.offsetHeight || visible.length * 36 + 12
      const below = r.bottom + 6 + h < window.innerHeight
      setPos({ top: below ? r.bottom + 6 : r.top - 6 - h, right: Math.max(8, window.innerWidth - r.right) })
    }
    place()
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    return () => { window.removeEventListener('resize', place); window.removeEventListener('scroll', place, true) }
  }, [open, visible.length])

  useEffect(() => {
    if (!open) return
    const onDown = (e) => { if (!menu.current?.contains(e.target) && !btn.current?.contains(e.target)) setOpen(false) }
    const onKey = (e) => {
      const els = [...(menu.current?.querySelectorAll('[role=menuitem]') || [])]
      const i = els.indexOf(document.activeElement)
      if (e.key === 'Escape') { setOpen(false); btn.current?.focus() }
      else if (e.key === 'ArrowDown') { e.preventDefault(); els[(i + 1) % els.length]?.focus() }
      else if (e.key === 'ArrowUp') { e.preventDefault(); els[(i - 1 + els.length) % els.length]?.focus() }
      else if (e.key === 'Tab') setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    requestAnimationFrame(() => menu.current?.querySelector('[role=menuitem]')?.focus())
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])

  return (
    <>
      <Button ref={btn} variant="ghost" size="icon-sm" aria-label={label} aria-haspopup="menu" aria-expanded={open}
        onClick={(e) => { e.stopPropagation(); setOpen((o) => !o) }}>
        <MoreHorizontal className="size-4" />
      </Button>
      {createPortal(
        <AnimatePresence>
          {open && (
            <motion.div ref={menu} role="menu" aria-label={label} initial={{ opacity: 0, scale: 0.97, y: -4 }} animate={{ opacity: 1, scale: 1, y: 0 }} exit={{ opacity: 0, scale: 0.97 }}
              transition={{ duration: 0.12 }} onClick={(e) => e.stopPropagation()}
              style={{ position: 'fixed', top: pos?.top ?? -9999, right: pos?.right ?? 0 }}
              className="z-[60] min-w-[208px] rounded-xl border border-line bg-surface p-1 shadow-pop">
              {visible.map((it, i) => it.divider ? <div key={`d${i}`} className="my-1 h-px bg-line" /> : (
                <button key={it.label} type="button" role="menuitem" onClick={() => { setOpen(false); it.onSelect?.() }}
                  className={cn('flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] outline-none transition-colors focus-visible:bg-subtle hover:bg-subtle',
                    it.danger ? 'text-rose-600 dark:text-rose-400' : 'text-fg')}>
                  {it.icon && <it.icon className={cn('size-4', it.danger ? '' : 'text-muted')} />}{it.label}
                </button>
              ))}
            </motion.div>
          )}
        </AnimatePresence>, document.body)}
    </>
  )
}
