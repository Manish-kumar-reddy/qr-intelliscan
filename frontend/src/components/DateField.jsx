import { forwardRef, useEffect, useRef, useState } from 'react'
import { CalendarDays } from 'lucide-react'
import { cn, fmtDMY, parseDMY } from '../lib/utils'
import { Input } from './ui/primitives'

/**
 * Date input shown and typed as DD/MM/YYYY, with a calendar picker button.
 * `value` and `onChange` use ISO dates ('YYYY-MM-DD'); an incomplete or impossible date is passed on as typed so the
 * form (or the server) can report it.
 */
export const DateField = forwardRef(function DateField({ value, onChange, min, max, className, inputClassName, id, name, required, disabled, ...rest }, ref) {
  const [text, setText] = useState(fmtDMY(value || ''))
  const picker = useRef(null)
  useEffect(() => {
    // Follow changes from outside (calendar, reset) without disturbing what is being typed.
    setText((t) => (parseDMY(t) === (value || null) || (!value && !t) ? t : fmtDMY(value || '')))
  }, [value])
  const typed = (t) => {
    const clean = t.replace(/[^\d/.-]/g, '').slice(0, 10)
    setText(clean)
    onChange?.(clean ? (parseDMY(clean) || clean) : '')
  }
  const open = () => {
    const el = picker.current
    if (!el || disabled) return
    try { el.showPicker() } catch { el.focus(); el.click() }
  }
  return (
    <div className={cn('relative w-full min-w-0', className)}>
      <Input ref={ref} id={id} name={name} value={text} onChange={(e) => typed(e.target.value)} placeholder="DD/MM/YYYY" inputMode="numeric"
        autoComplete="off" required={required} disabled={disabled} className={cn('pr-10', inputClassName)} pattern="\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}" title="DD/MM/YYYY" {...rest} />
      <button type="button" onClick={open} disabled={disabled} aria-label="Open calendar"
        className="absolute right-1 top-1/2 grid size-8 -translate-y-1/2 place-items-center rounded-md text-muted hover:bg-subtle hover:text-fg disabled:opacity-50">
        <CalendarDays className="size-4" />
      </button>
      <input ref={picker} type="date" tabIndex={-1} aria-hidden="true" min={min} max={max}
        value={parseDMY(text) || ''} onChange={(e) => { setText(fmtDMY(e.target.value)); onChange?.(e.target.value) }}
        className="pointer-events-none absolute bottom-0 right-0 size-px opacity-0" />
    </div>
  )
})
