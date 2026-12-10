import { forwardRef, useId } from 'react'
import { motion } from 'framer-motion'
import { Loader2, Inbox } from 'lucide-react'
import { cn, initials } from '../../lib/utils'
import { assetUrl } from '../../lib/api'

/* ------------------------------------------------------------------ Button */
const variants = {
  primary: 'bg-brand-600 text-white hover:bg-brand-700 shadow-sm shadow-brand-600/20 disabled:bg-brand-600/60',
  secondary: 'bg-surface text-fg border border-line hover:bg-subtle shadow-card',
  ghost: 'text-muted hover:text-fg hover:bg-subtle',
  danger: 'bg-rose-600 text-white hover:bg-rose-700 shadow-sm',
  'danger-ghost': 'text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-500/10',
  success: 'bg-emerald-600 text-white hover:bg-emerald-700 shadow-sm',
  navy: 'bg-navy-900 text-white hover:bg-navy-800 dark:bg-white dark:text-navy-950 dark:hover:bg-navy-100',
}
const sizes = {
  sm: 'h-8 px-3 text-[13px] gap-1.5 rounded-lg',
  md: 'h-9 px-3.5 text-sm gap-2 rounded-lg',
  lg: 'h-11 px-5 text-[15px] gap-2 rounded-xl',
  icon: 'h-9 w-9 rounded-lg',
  'icon-sm': 'h-8 w-8 rounded-lg',
}

export const Button = forwardRef(function Button(
  { variant = 'primary', size = 'md', loading, icon: Icon, className, children, disabled, type = 'button', ...props }, ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      className={cn('inline-flex shrink-0 items-center justify-center font-medium whitespace-nowrap transition-all duration-150 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer select-none', variants[variant], sizes[size], className)}
      {...props}
    >
      {loading ? <Loader2 className="size-4 animate-spin" /> : Icon ? <Icon className="size-4" strokeWidth={2} /> : null}
      {children}
    </button>
  )
})

/* ------------------------------------------------------------------ Form controls */
const field = 'w-full rounded-lg border border-line bg-surface px-3 text-sm text-fg placeholder:text-faint shadow-[inset_0_1px_0_rgb(0_0_0/0.02)] transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-500/15 disabled:opacity-60'

export const Input = forwardRef(function Input({ className, icon: Icon, ...props }, ref) {
  if (!Icon) return <input ref={ref} className={cn(field, 'h-9', className)} {...props} />
  return (
    <div className="relative w-full min-w-0">
      <Icon className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
      <input ref={ref} className={cn(field, 'h-9 pl-9', className)} {...props} />
    </div>
  )
})

export const Textarea = forwardRef(function Textarea({ className, ...props }, ref) {
  return <textarea ref={ref} className={cn(field, 'min-h-[84px] py-2 leading-relaxed', className)} {...props} />
})

export const Select = forwardRef(function Select({ className, children, ...props }, ref) {
  return (
    <select ref={ref} className={cn(field, 'h-9 cursor-pointer appearance-none bg-[length:16px] bg-[right_10px_center] bg-no-repeat pr-8', className)}
      style={{ backgroundImage: "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%238d95b0' stroke-width='2'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E\")" }}
      {...props}>
      {children}
    </select>
  )
})

export function Label({ className, ...props }) {
  return <label className={cn('text-[13px] font-medium text-fg', className)} {...props} />
}

export function Field({ label, hint, error, children, className, required }) {
  const id = useId()
  return (
    <div className={cn('space-y-1.5', className)}>
      {label && <Label htmlFor={id}>{label}{required && <span className="text-rose-500"> *</span>}</Label>}
      {typeof children === 'function' ? children(id) : children}
      {error ? <p className="text-xs text-rose-600">{error}</p> : hint ? <p className="text-xs text-muted">{hint}</p> : null}
    </div>
  )
}

export function Switch({ checked, onChange, label, description, disabled }) {
  return (
    <label className={cn('flex items-start justify-between gap-4', disabled ? 'opacity-60' : 'cursor-pointer')}>
      {(label || description) && (
        <span>
          <span className="block text-sm font-medium">{label}</span>
          {description && <span className="block text-xs text-muted">{description}</span>}
        </span>
      )}
      <button type="button" role="switch" aria-checked={checked} disabled={disabled} onClick={() => onChange(!checked)}
        className={cn('relative mt-0.5 inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors', checked ? 'bg-brand-600' : 'bg-navy-200 dark:bg-navy-700')}>
        <span className={cn('inline-block size-4 rounded-full bg-white shadow transition-transform', checked ? 'translate-x-[18px]' : 'translate-x-0.5')} />
      </button>
    </label>
  )
}

/* ------------------------------------------------------------------ Card */
export function Card({ className, children, ...props }) {
  return <div className={cn('card', className)} {...props}>{children}</div>
}
export function CardHeader({ title, description, action, icon: Icon, className }) {
  return (
    <div className={cn('flex items-start justify-between gap-4 px-5 pt-5', className)}>
      <div className="flex min-w-0 items-start gap-3">
        {Icon && <div className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-300"><Icon className="size-4" /></div>}
        <div className="min-w-0">
          <h3 className="text-[15px] font-semibold tracking-tight">{title}</h3>
          {description && <p className="mt-0.5 text-[13px] text-muted">{description}</p>}
        </div>
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  )
}
export const CardBody = ({ className, ...p }) => <div className={cn('p-5', className)} {...p} />

/* ------------------------------------------------------------------ Badge */
const tones = {
  gray: 'bg-navy-50 text-navy-600 ring-navy-200/70 dark:bg-white/5 dark:text-navy-200 dark:ring-white/10',
  brand: 'bg-brand-50 text-brand-700 ring-brand-200/70 dark:bg-brand-500/10 dark:text-brand-300 dark:ring-brand-400/20',
  green: 'bg-emerald-50 text-emerald-700 ring-emerald-200/70 dark:bg-emerald-500/10 dark:text-emerald-300 dark:ring-emerald-400/20',
  amber: 'bg-amber-50 text-amber-700 ring-amber-200/70 dark:bg-amber-500/10 dark:text-amber-300 dark:ring-amber-400/20',
  red: 'bg-rose-50 text-rose-700 ring-rose-200/70 dark:bg-rose-500/10 dark:text-rose-300 dark:ring-rose-400/20',
  sky: 'bg-sky-50 text-sky-700 ring-sky-200/70 dark:bg-sky-500/10 dark:text-sky-300 dark:ring-sky-400/20',
  violet: 'bg-violet-50 text-violet-700 ring-violet-200/70 dark:bg-violet-500/10 dark:text-violet-300 dark:ring-violet-400/20',
}
export function Badge({ tone = 'gray', dot, className, children }) {
  return (
    <span className={cn('inline-flex items-center gap-1.5 whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset', tones[tone], className)}>
      {dot && <span className="size-1.5 rounded-full bg-current" />}
      {children}
    </span>
  )
}

/* ------------------------------------------------------------------ Feedback */
export function Skeleton({ className }) {
  return <div className={cn('animate-pulse rounded-md bg-navy-100/70 dark:bg-white/5', className)} />
}

export function Spinner({ className }) {
  return <Loader2 className={cn('size-5 animate-spin text-brand-600', className)} />
}

export function EmptyState({ icon: Icon = Inbox, title, description, action, className }) {
  return (
    <div className={cn('flex flex-col items-center justify-center px-6 py-12 text-center', className)}>
      <div className="mb-3 grid size-11 place-items-center rounded-xl border border-line bg-subtle text-muted"><Icon className="size-5" /></div>
      <p className="font-medium">{title}</p>
      {description && <p className="mt-1 max-w-sm text-[13px] text-muted">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function ErrorState({ error, onRetry }) {
  return (
    <EmptyState title="Couldn't load this data" description={error?.message || 'Unexpected error'}
      action={onRetry && <Button variant="secondary" size="sm" onClick={() => onRetry()}>Try again</Button>} />
  )
}

export function Callout({ tone = 'brand', icon: Icon, title, children, className }) {
  const t = {
    brand: 'border-brand-200 bg-brand-50/60 text-brand-900 dark:border-brand-400/20 dark:bg-brand-500/5 dark:text-brand-100',
    amber: 'border-amber-200 bg-amber-50/70 text-amber-900 dark:border-amber-400/20 dark:bg-amber-500/5 dark:text-amber-100',
    red: 'border-rose-200 bg-rose-50/70 text-rose-900 dark:border-rose-400/20 dark:bg-rose-500/5 dark:text-rose-100',
    green: 'border-emerald-200 bg-emerald-50/70 text-emerald-900 dark:border-emerald-400/20 dark:bg-emerald-500/5 dark:text-emerald-100',
    gray: 'border-line bg-subtle text-fg',
  }[tone]
  return (
    <div className={cn('flex gap-3 rounded-xl border p-3.5 text-[13px]', t, className)}>
      {Icon && <Icon className="mt-0.5 size-4 shrink-0 opacity-80" />}
      <div className="min-w-0 space-y-0.5">{title && <p className="font-semibold">{title}</p>}<div className="opacity-90">{children}</div></div>
    </div>
  )
}

/* ------------------------------------------------------------------ Avatar */
const avatarColors = ['bg-indigo-100 text-indigo-700', 'bg-sky-100 text-sky-700', 'bg-emerald-100 text-emerald-700', 'bg-amber-100 text-amber-800', 'bg-rose-100 text-rose-700', 'bg-violet-100 text-violet-700']
export function Avatar({ name = '', src, size = 36, className }) {
  const color = avatarColors[[...name].reduce((a, c) => a + c.charCodeAt(0), 0) % avatarColors.length]
  return src ? (
    <img src={assetUrl(src)} alt={name} style={{ width: size, height: size }} className={cn('shrink-0 rounded-full object-cover ring-1 ring-line', className)} />
  ) : (
    <div style={{ width: size, height: size, fontSize: size * 0.38 }} className={cn('grid shrink-0 place-items-center rounded-full font-semibold', color, className)}>{initials(name) || '?'}</div>
  )
}

/* ------------------------------------------------------------------ Tabs / Segmented */
export function Tabs({ value, onChange, items, className }) {
  return (
    <div className={cn('inline-flex rounded-lg border border-line bg-subtle p-0.5', className)}>
      {items.map((it) => {
        const v = it.value ?? it
        const active = v === value
        return (
          <button key={v} type="button" onClick={() => onChange(v)}
            className={cn('relative flex items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-3 py-1.5 text-[13px] font-medium transition-colors', active ? 'text-fg' : 'text-muted hover:text-fg')}>
            {active && <motion.span layoutId={`tab-${items.map((i) => i.value ?? i).join()}`} className="absolute inset-0 rounded-md bg-surface shadow-card ring-1 ring-line" transition={{ type: 'spring', bounce: 0.15, duration: 0.4 }} />}
            <span className="relative flex items-center gap-1.5">{it.icon && <it.icon className="size-3.5" />}{it.label ?? it}{it.count !== undefined && <span className="rounded bg-navy-100 px-1.5 text-[11px] tabular dark:bg-white/10">{it.count}</span>}</span>
          </button>
        )
      })}
    </div>
  )
}

/* ------------------------------------------------------------------ Page layout */
export function PageHeader({ title, description, actions, eyebrow }) {
  return (
    <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        {eyebrow && <p className="mb-1 text-xs font-medium uppercase tracking-wider text-brand-600 dark:text-brand-400">{eyebrow}</p>}
        <h1 className="text-[22px] font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 text-[13.5px] text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

export function StatCard({ label, value, icon: Icon, hint, tone = 'brand', loading, trend }) {
  const toneCls = {
    brand: 'bg-brand-50 text-brand-600 dark:bg-brand-500/10 dark:text-brand-300',
    green: 'bg-emerald-50 text-emerald-600 dark:bg-emerald-500/10 dark:text-emerald-300',
    amber: 'bg-amber-50 text-amber-600 dark:bg-amber-500/10 dark:text-amber-300',
    red: 'bg-rose-50 text-rose-600 dark:bg-rose-500/10 dark:text-rose-300',
    sky: 'bg-sky-50 text-sky-600 dark:bg-sky-500/10 dark:text-sky-300',
    violet: 'bg-violet-50 text-violet-600 dark:bg-violet-500/10 dark:text-violet-300',
  }[tone]
  return (
    <Card className="p-4">
      <div className="flex items-start justify-between gap-3">
        <p className="text-[13px] font-medium text-muted">{label}</p>
        {Icon && <div className={cn('grid size-8 place-items-center rounded-lg', toneCls)}><Icon className="size-4" /></div>}
      </div>
      {loading ? <Skeleton className="mt-2 h-7 w-20" /> : (
        <p className="mt-1 text-[26px] font-semibold tracking-tight tabular">{value ?? '—'}</p>
      )}
      {/* While loading, the hint is a placeholder too: hints are built from the same data, so showing them early
          would display made-up zeros ("0 present", "0 absent"). */}
      {loading ? ((hint || trend) && <Skeleton className="mt-1.5 h-3 w-28" />)
        : (hint || trend) && <p className="mt-0.5 text-xs text-muted">{trend}{hint}</p>}
    </Card>
  )
}

export function Progress({ value = 0, tone = 'brand', className }) {
  const c = { brand: 'bg-brand-600', green: 'bg-emerald-500', amber: 'bg-amber-500', red: 'bg-rose-500' }[tone]
  return (
    <div className={cn('h-1.5 w-full overflow-hidden rounded-full bg-navy-100 dark:bg-white/10', className)}>
      <motion.div className={cn('h-full rounded-full', c)} initial={{ width: 0 }} animate={{ width: `${Math.max(0, Math.min(100, value))}%` }} transition={{ duration: 0.6, ease: 'easeOut' }} />
    </div>
  )
}

export const Kbd = ({ children }) => <kbd className="rounded border border-line bg-subtle px-1.5 py-0.5 font-mono text-[11px] text-muted">{children}</kbd>

export function Divider({ className }) { return <div className={cn('h-px bg-line', className)} /> }

export function KeyValue({ label, children }) {
  return (
    <div className="flex items-start justify-between gap-4 py-2 text-[13px]">
      <span className="text-muted">{label}</span>
      <span className="text-right font-medium">{children ?? '—'}</span>
    </div>
  )
}
