import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { AlertTriangle, X } from 'lucide-react'
import { cn } from '../../lib/utils'
import { Button } from './primitives'

export function Dialog({ open, onClose, title, description, children, footer, size = 'md', side = false, icon: Icon, top = false }) {
  const ref = useRef(null)
  // Callers usually pass an inline onClose, which is a new function on every render (every keystroke in a form).
  // Keep it in a ref so the effect below runs only when the dialog opens or closes. Depending on onClose re-ran the
  // initial autofocus after each keystroke and pulled the cursor back to the first field.
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose
  useEffect(() => {
    if (!open) return
    const onKey = (e) => e.key === 'Escape' && onCloseRef.current?.()
    document.addEventListener('keydown', onKey)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    // Autofocus once per opening, and never take focus away from a field the user has already chosen.
    const t = setTimeout(() => {
      const box = ref.current
      if (!box || box.contains(document.activeElement)) return
      box.querySelector('input:not([type=hidden]):not([type=file]):not([disabled]):not([readonly]),textarea:not([disabled]),select:not([disabled]),button[data-autofocus]')?.focus()
    }, 60)
    return () => { clearTimeout(t); document.removeEventListener('keydown', onKey); document.body.style.overflow = prev }
  }, [open])

  const width = { sm: 'sm:max-w-md', md: 'sm:max-w-lg', lg: 'sm:max-w-2xl', xl: 'sm:max-w-4xl' }[size]
  return createPortal(
    <AnimatePresence>
      {open && (
        <div className={cn('fixed inset-0', top ? 'z-[300]' : 'z-50')}>
          <motion.div className="absolute inset-0 bg-navy-950/40 backdrop-blur-[2px]" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
          <div className={cn('pointer-events-none absolute inset-0 flex', side ? 'justify-end' : 'items-end justify-center sm:items-center sm:p-4')}>
            <motion.div
              ref={ref} role="dialog" aria-modal="true"
              initial={side ? { x: 40, opacity: 0 } : { y: 16, opacity: 0, scale: 0.98 }}
              animate={side ? { x: 0, opacity: 1 } : { y: 0, opacity: 1, scale: 1 }}
              exit={side ? { x: 40, opacity: 0 } : { y: 12, opacity: 0, scale: 0.98 }}
              transition={{ type: 'spring', bounce: 0.1, duration: 0.35 }}
              className={cn('pointer-events-auto flex max-h-[92dvh] w-full flex-col border border-line bg-surface shadow-pop',
                side ? 'h-full max-h-none max-w-xl rounded-none sm:rounded-l-2xl' : cn('rounded-t-2xl sm:rounded-2xl', width))}
            >
              {(title || description) && (
                <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
                  <div className="flex items-start gap-3">
                    {Icon && <div className="grid size-9 shrink-0 place-items-center rounded-lg bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-300"><Icon className="size-4.5" /></div>}
                    <div>
                      <h2 className="text-base font-semibold tracking-tight">{title}</h2>
                      {description && <p className="mt-0.5 text-[13px] text-muted">{description}</p>}
                    </div>
                  </div>
                  <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="Close"><X className="size-4" /></Button>
                </div>
              )}
              <div className="scrollbar-thin flex-1 overflow-y-auto px-5 py-4">{children}</div>
              {footer && <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line bg-subtle/50 px-5 py-3 sm:rounded-b-2xl">{footer}</div>}
            </motion.div>
          </div>
        </div>
      )}
    </AnimatePresence>,
    document.body,
  )
}

/* ------------------------------------------------------------------ Confirmation dialogs */
const ConfirmCtx = createContext(null)

export function ConfirmProvider({ children }) {
  const [state, setState] = useState(null)
  const [busy, setBusy] = useState(false)
  const confirm = useCallback((opts) => new Promise((resolve) => setState({ ...opts, resolve })), [])
  const close = (v) => { state?.resolve(v); setState(null); setBusy(false) }
  const onConfirm = async () => {
    if (state?.action) {
      setBusy(true)
      try { await state.action() } catch { setBusy(false); return }
    }
    close(true)
  }
  return (
    <ConfirmCtx.Provider value={confirm}>
      {children}
      <Dialog open={!!state} onClose={() => !busy && close(false)} size="sm">
        {state && (
          <div className="flex gap-4 pt-1">
            <div className={cn('grid size-10 shrink-0 place-items-center rounded-full', state.danger ? 'bg-rose-50 text-rose-600 dark:bg-rose-500/10' : 'bg-brand-50 text-brand-600 dark:bg-brand-500/10')}>
              <AlertTriangle className="size-5" />
            </div>
            <div className="space-y-1">
              <h2 className="text-base font-semibold">{state.title}</h2>
              <div className="text-[13.5px] text-muted">{state.description}</div>
            </div>
          </div>
        )}
        {state && (
          <div className="mt-6 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => close(false)} disabled={busy}>{state.cancelLabel || 'Cancel'}</Button>
            <Button variant={state.danger ? 'danger' : 'primary'} onClick={onConfirm} loading={busy} data-autofocus>{state.confirmLabel || 'Confirm'}</Button>
          </div>
        )}
      </Dialog>
    </ConfirmCtx.Provider>
  )
}

export const useConfirm = () => useContext(ConfirmCtx)
