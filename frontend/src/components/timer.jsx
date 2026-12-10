import { useEffect, useId, useRef, useState } from 'react'
import { motion } from 'framer-motion'
import { Clock3, CopyCheck, TimerReset } from 'lucide-react'
import { cn } from '../lib/utils'
import { describeDuration, fmtClock, fmtDuration } from '../lib/serverClock'
import { Button } from './ui/primitives'
import { Dialog } from './ui/dialog'

export const MAX_SECONDS = 5999 // 99:59

/* =================================================================== Circular countdown */
const TONES = {
  brand: { a: '#6366f1', b: '#8b5cf6', glow: 'rgb(99 102 241 / 0.45)', text: 'text-fg' },
  amber: { a: '#f59e0b', b: '#f97316', glow: 'rgb(245 158 11 / 0.45)', text: 'text-amber-600 dark:text-amber-400' },
  rose: { a: '#f43f5e', b: '#e11d48', glow: 'rgb(244 63 94 / 0.55)', text: 'text-rose-600 dark:text-rose-400' },
  done: { a: '#94a3b8', b: '#64748b', glow: 'transparent', text: 'text-muted' },
}

/**
 * Premium circular countdown. `remainingMs` comes from useCountdown (server-synchronised); `totalMs` is the
 * question's configured duration. phase: pending (ready, full ring) | running | ended (00:00).
 */
export function CountdownRing({ totalMs, remainingMs, phase = 'running', size = 260, label, className }) {
  const gid = useId().replace(/:/g, '')
  const total = Math.max(1, totalMs || 1)
  const rem = phase === 'pending' ? total : phase === 'ended' ? 0 : Math.max(0, Math.min(total, remainingMs ?? total))
  const frac = rem / total
  const secsLeft = Math.ceil(rem / 1000)
  const tone = phase === 'ended' || (phase === 'running' && rem <= 0) ? 'done'
    : phase === 'running' && (secsLeft <= 5 || frac <= 0.1) ? 'rose'
    : phase === 'running' && frac <= 0.3 ? 'amber' : 'brand'
  const t = TONES[tone]
  const R = 86
  const C = 2 * Math.PI * R
  const angle = frac * 2 * Math.PI - Math.PI / 2
  const head = { x: 100 + R * Math.cos(angle), y: 100 + R * Math.sin(angle) }
  const urgent = tone === 'rose' && phase === 'running' && rem > 0
  const text = phase === 'pending' ? fmtClock(total) : fmtClock(rem)
  const caption = label ?? (phase === 'pending' ? 'Ready' : phase === 'ended' || rem <= 0 ? "Time's up" : 'remaining')

  return (
    <div className={cn('relative shrink-0 select-none', className)} style={{ width: size, height: size }}
      role="timer" aria-live="off" aria-label={`${caption}: ${text}`}>
      <motion.div className="absolute inset-0" animate={urgent ? { scale: [1, 1.025, 1] } : { scale: 1 }}
        transition={urgent ? { duration: 1, repeat: Infinity, ease: 'easeInOut' } : { duration: 0.3 }}>
        <svg viewBox="0 0 200 200" className="size-full overflow-visible">
          <defs>
            <linearGradient id={`g${gid}`} x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor={t.a} style={{ transition: 'stop-color .6s' }} />
              <stop offset="100%" stopColor={t.b} style={{ transition: 'stop-color .6s' }} />
            </linearGradient>
            <filter id={`f${gid}`} x="-30%" y="-30%" width="160%" height="160%">
              <feDropShadow dx="0" dy="0" stdDeviation="4" floodColor={t.glow} />
            </filter>
          </defs>
          {/* bezel ticks: one per 1/60 of the duration, dimmed once elapsed */}
          {Array.from({ length: 60 }, (_, i) => {
            const a = (i / 60) * 2 * Math.PI - Math.PI / 2
            const major = i % 5 === 0
            const r1 = major ? 94 : 95.5
            const lit = i / 60 < frac
            return <line key={i} x1={100 + r1 * Math.cos(a)} y1={100 + r1 * Math.sin(a)} x2={100 + 99 * Math.cos(a)} y2={100 + 99 * Math.sin(a)}
              stroke="currentColor" strokeWidth={major ? 1.4 : 0.8} strokeLinecap="round"
              className={cn('transition-colors duration-500', lit && phase !== 'ended' ? 'text-faint' : 'text-line')} />
          })}
          <circle cx="100" cy="100" r={R} fill="none" stroke="var(--line)" strokeWidth="9" opacity="0.7" />
          <circle cx="100" cy="100" r={R - 12} fill="var(--surface)" opacity="0.65" />
          <circle cx="100" cy="100" r={R} fill="none" stroke={`url(#g${gid})`} strokeWidth="9" strokeLinecap="round"
            strokeDasharray={C} strokeDashoffset={C * (1 - frac)} transform="rotate(-90 100 100)"
            filter={tone === 'done' ? undefined : `url(#f${gid})`}
            style={{ transition: phase === 'running' ? 'none' : 'stroke-dashoffset .6s cubic-bezier(.2,.8,.2,1)' }} />
          {frac > 0.004 && phase !== 'ended' && <circle cx={head.x} cy={head.y} r="6.5" fill="var(--surface)" stroke={t.b} strokeWidth="3" />}
        </svg>
      </motion.div>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className={cn('font-semibold tabular-nums tracking-tight transition-colors duration-500', t.text)}
          style={{ fontSize: size * 0.2, lineHeight: 1, fontFeatureSettings: '"tnum"' }}>{text}</span>
        <span className="mt-2 font-medium uppercase tracking-[0.18em] text-muted" style={{ fontSize: Math.max(10, size * 0.045) }}>{caption}</span>
      </div>
    </div>
  )
}

/* =================================================================== Clock-style duration picker */
const ITEM = 40
const VISIBLE = 5

/** One scroll-snapping wheel column (0..max). Scroll, drag, mouse wheel, click or arrow keys. */
function Wheel({ value, max, onChange, label, disabled }) {
  const ref = useRef(null)
  const [pos, setPos] = useState(value * ITEM)
  const settle = useRef(null)
  const interacting = useRef(false)
  const frame = useRef(null)

  // Follow external value changes (typing, apply-to-all) without fighting the user's own scrolling.
  useEffect(() => {
    const el = ref.current
    if (!el || interacting.current) return
    if (Math.round(el.scrollTop / ITEM) !== value) el.scrollTo({ top: value * ITEM, behavior: el.dataset.ready ? 'smooth' : 'auto' })
    el.dataset.ready = '1'
  }, [value])

  const onScroll = () => {
    const el = ref.current
    cancelAnimationFrame(frame.current)
    frame.current = requestAnimationFrame(() => setPos(el.scrollTop))
    interacting.current = true
    clearTimeout(settle.current)
    settle.current = setTimeout(() => {
      interacting.current = false
      const i = Math.max(0, Math.min(max, Math.round(el.scrollTop / ITEM)))
      if (i !== value) onChange(i)
      if (Math.abs(el.scrollTop - i * ITEM) > 1) el.scrollTo({ top: i * ITEM, behavior: 'smooth' })
    }, 110)
  }
  useEffect(() => () => { clearTimeout(settle.current); cancelAnimationFrame(frame.current) }, [])

  const step = (d) => { const v = Math.max(0, Math.min(max, value + d)); if (v !== value) onChange(v) }
  const onKey = (e) => {
    const map = { ArrowUp: -1, ArrowDown: 1, PageUp: -10, PageDown: 10 }
    if (e.key in map) { e.preventDefault(); step(map[e.key]) }
    else if (e.key === 'Home') { e.preventDefault(); onChange(0) }
    else if (e.key === 'End') { e.preventDefault(); onChange(max) }
  }

  return (
    <div className="flex flex-col items-center">
      <div className="relative" style={{ height: ITEM * VISIBLE, width: 76 }}>
        <div className="pointer-events-none absolute inset-x-0 rounded-xl bg-subtle ring-1 ring-line" style={{ top: ITEM * 2, height: ITEM }} />
        <div ref={ref} onScroll={onScroll} onKeyDown={onKey} tabIndex={disabled ? -1 : 0}
          role="spinbutton" aria-label={label} aria-valuemin={0} aria-valuemax={max} aria-valuenow={value} aria-valuetext={`${value} ${label.toLowerCase()}`}
          className={cn('relative h-full snap-y snap-mandatory overflow-y-scroll overscroll-contain rounded-xl outline-none [scrollbar-width:none] focus-visible:ring-2 focus-visible:ring-brand-500 [&::-webkit-scrollbar]:hidden',
            '[mask-image:linear-gradient(to_bottom,transparent,black_28%,black_72%,transparent)]', disabled && 'pointer-events-none opacity-50')}
          style={{ paddingBlock: ITEM * 2 }}>
          {Array.from({ length: max + 1 }, (_, i) => {
            const dist = Math.min(2.5, Math.abs(i * ITEM - pos) / ITEM)
            return (
              <button key={i} type="button" tabIndex={-1} onClick={() => { onChange(i); ref.current.scrollTo({ top: i * ITEM, behavior: 'smooth' }) }}
                className="flex w-full snap-center items-center justify-center font-semibold tabular-nums text-fg"
                style={{ height: ITEM, fontSize: 24 - dist * 3, opacity: 1 - dist * 0.32, transform: `perspective(240px) rotateX(${(i * ITEM - pos) / ITEM * -18}deg)` }}>
                {String(i).padStart(2, '0')}
              </button>
            )
          })}
        </div>
      </div>
      <span className="mt-1.5 text-[11px] font-medium uppercase tracking-wider text-faint">{label}</span>
    </div>
  )
}

/** Typed two-digit field; ArrowUp/Down nudge. Commits as you type, normalises on blur. */
function NumberBox({ label, value, max, onCommit, disabled, id }) {
  const [text, setText] = useState(String(value).padStart(2, '0'))
  const [focused, setFocused] = useState(false)
  useEffect(() => { if (!focused) setText(String(value).padStart(2, '0')) }, [value, focused])
  return (
    <label htmlFor={id} className="flex flex-col gap-1">
      <span className="text-[11px] font-medium uppercase tracking-wider text-muted">{label}</span>
      <input id={id} inputMode="numeric" pattern="[0-9]*" maxLength={2} disabled={disabled} value={text} aria-label={label}
        onFocus={(e) => { setFocused(true); e.target.select() }}
        onBlur={() => { setFocused(false); setText(String(value).padStart(2, '0')) }}
        onChange={(e) => { const d = e.target.value.replace(/\D/g, '').slice(0, 2); setText(d); onCommit(d === '' ? 0 : Number(d)) }}
        onKeyDown={(e) => {
          if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); const v = Math.max(0, Math.min(max, value + (e.key === 'ArrowUp' ? 1 : -1))); setText(String(v).padStart(2, '0')); onCommit(v) }
          if (e.key === 'Enter') e.currentTarget.blur()
        }}
        className="h-14 w-[76px] rounded-xl border border-line bg-surface text-center text-[28px] font-semibold tabular-nums text-fg outline-none transition focus:border-brand-500 focus:ring-4 focus:ring-brand-500/15 disabled:opacity-60" />
    </label>
  )
}

/**
 * Any duration from 0:01 to 99:59. Minutes and Seconds can be typed directly or set by scrolling the
 * clock-style wheels. `value`/`onChange` are in seconds. Typing 75 into Seconds normalises to 1:15.
 */
export function DurationPicker({ value, onChange, disabled, idPrefix = 'dur', className }) {
  const v = Math.max(0, Math.min(MAX_SECONDS, Math.round(value || 0)))
  const m = Math.floor(v / 60)
  const s = v % 60
  const set = (mm, ss) => onChange(Math.max(0, Math.min(MAX_SECONDS, mm * 60 + ss)))
  return (
    <div className={cn('flex flex-col items-center gap-4', className)}>
      <div className="flex items-end gap-2">
        <NumberBox id={`${idPrefix}-m`} label="Minutes" value={m} max={99} disabled={disabled} onCommit={(mm) => set(Math.min(99, mm), s)} />
        <span className="pb-3 text-2xl font-semibold text-faint">:</span>
        <NumberBox id={`${idPrefix}-s`} label="Seconds" value={s} max={59} disabled={disabled} onCommit={(ss) => set(m, ss)} />
      </div>
      <div className="flex items-start gap-2 rounded-2xl border border-line bg-canvas/60 px-3 py-2">
        <Wheel label="Minutes" value={m} max={99} disabled={disabled} onChange={(mm) => set(mm, s)} />
        <span className="self-center pb-5 text-xl font-semibold text-faint">:</span>
        <Wheel label="Seconds" value={s} max={59} disabled={disabled} onChange={(ss) => set(m, ss)} />
      </div>
      <p aria-live="polite" className={cn('text-[12.5px]', v < 1 ? 'font-medium text-rose-600 dark:text-rose-400' : 'text-muted')}>
        {v < 1 ? 'Choose at least 1 second.' : describeDuration(v)}
      </p>
    </div>
  )
}

/**
 * Compact duration chip ("0:23") that opens the picker in a dialog. onApplyAll (optional) adds
 * "Apply to all questions".
 */
export function DurationButton({ value, onChange, onApplyAll, applyAllLabel = 'Apply to all questions', disabled, title = 'Question timer', tooltip = 'Set the countdown for this question', size = 'sm', className }) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(value)
  const id = useId().replace(/:/g, '')
  const show = () => { setDraft(value); setOpen(true) }
  const valid = draft >= 1 && draft <= MAX_SECONDS
  return (
    <>
      <button type="button" disabled={disabled} onClick={show} title={tooltip}
        className={cn('inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface font-semibold tabular-nums text-fg transition hover:border-brand-400 hover:text-brand-700 disabled:cursor-not-allowed disabled:opacity-60 dark:hover:text-brand-300',
          size === 'sm' ? 'h-8 px-2.5 text-[13px]' : 'h-10 px-3.5 text-[15px]', className)}>
        <Clock3 className="size-4 text-brand-600 dark:text-brand-400" />{fmtDuration(value)}
      </button>
      <Dialog open={open} onClose={() => setOpen(false)} title={title} icon={Clock3} size="sm"
        description="Type minutes and seconds, or scroll the wheels. Any duration from 0:01 to 99:59."
        footer={<>
          {onApplyAll && <Button variant="ghost" icon={CopyCheck} disabled={!valid} onClick={() => { onApplyAll(draft); setOpen(false) }}>{applyAllLabel}</Button>}
          <Button variant="secondary" onClick={() => setOpen(false)}>Cancel</Button>
          <Button disabled={!valid} onClick={() => { onChange(draft); setOpen(false) }}>Set {fmtDuration(draft)}</Button>
        </>}>
        <DurationPicker value={draft} onChange={setDraft} idPrefix={id} className="py-2" />
      </Dialog>
    </>
  )
}

/** Small inline live timer for lists / student cards. */
export function TimerPill({ remainingMs, phase, className }) {
  const low = phase === 'running' && remainingMs != null && remainingMs <= 5000
  return (
    <span className={cn('inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[12px] font-semibold tabular-nums',
        phase === 'running' ? (low ? 'bg-rose-100 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300' : 'bg-brand-50 text-brand-700 dark:bg-brand-500/15 dark:text-brand-200')
          : 'bg-subtle text-muted', className)}>
        {phase === 'running' ? <span className="relative flex size-2"><span className="absolute inline-flex size-full animate-ping rounded-full bg-current opacity-60" /><span className="relative inline-flex size-2 rounded-full bg-current" /></span> : <TimerReset className="size-3.5" />}
        {phase === 'running' ? fmtClock(remainingMs ?? 0) : phase === 'ended' ? 'Closed' : 'Not started'}
      </span>
  )
}

/** Remaining-time controls for the running question: −15 s, +15 s, +1 min, or set it exactly. */
export function AdjustTime({ onAdjust, disabled, remainingMs }) {
  const left = Math.max(1, Math.ceil((remainingMs ?? 0) / 1000))
  return (
    <div className="inline-flex flex-wrap items-center gap-1.5" role="group" aria-label="Adjust remaining time">
      <Button variant="secondary" size="sm" disabled={disabled} onClick={() => onAdjust({ add_seconds: -15 }, 'Removed 15 seconds')}>−15s</Button>
      <Button variant="secondary" size="sm" disabled={disabled} onClick={() => onAdjust({ add_seconds: 15 }, 'Added 15 seconds')}>+15s</Button>
      <Button variant="secondary" size="sm" disabled={disabled} onClick={() => onAdjust({ add_seconds: 60 }, 'Added 1 minute')}>+1 min</Button>
      <DurationButton value={left} title="Set remaining time" tooltip="Set exactly how much time is left" disabled={disabled}
        onChange={(v) => onAdjust({ remaining_s: v }, `Time left set to ${fmtDuration(v)}`)} />
    </div>
  )
}
