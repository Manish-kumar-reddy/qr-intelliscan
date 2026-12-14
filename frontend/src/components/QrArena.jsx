import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { cn, pct } from '../lib/utils'
import { planQrLayout, resetTextMetrics } from '../lib/qrLayout'
import { QrImage } from './Qr'

const MODE_KEY = 'qris-answer-layout'
const MODES = [
  { value: 'auto', label: 'Auto', hint: 'Answers beside their QR; long answers switch to a list automatically' },
  { value: 'beside', label: 'Beside QR', hint: 'Always show each answer next to its QR code' },
  { value: 'list', label: 'Answer list', hint: 'Large answer list in the centre; QR cards show only their letter' },
]

/** Presentation preference (per browser): auto | beside | list. */
export function useAnswerLayout() {
  const [mode, setMode] = useState(() => {
    try { return MODES.some((m) => m.value === localStorage.getItem(MODE_KEY)) ? localStorage.getItem(MODE_KEY) : 'auto' } catch { return 'auto' }
  })
  useEffect(() => {                                      // chosen on the live page, followed by the projector window
    const f = (e) => { if (e.key === MODE_KEY && MODES.some((m) => m.value === e.newValue)) setMode(e.newValue) }
    window.addEventListener('storage', f)
    return () => window.removeEventListener('storage', f)
  }, [])
  const set = useCallback((m) => { setMode(m); try { localStorage.setItem(MODE_KEY, m) } catch { /* private mode */ } }, [])
  return [mode, set]
}

export function AnswerLayoutSwitch({ value, onChange, className }) {
  return (
    <div role="radiogroup" aria-label="Answer layout" className={cn('inline-flex rounded-lg bg-subtle p-0.5 text-[12px] ring-1 ring-line', className)}>
      {MODES.map((m) => (
        <button key={m.value} type="button" role="radio" aria-checked={value === m.value} title={m.hint} onClick={() => onChange(m.value)}
          className={cn('rounded-md px-2 py-1 font-medium transition', value === m.value ? 'bg-surface text-fg shadow-sm' : 'text-muted hover:text-fg')}>{m.label}</button>
      ))}
    </div>
  )
}

/**
 * Adaptive answer-QR stage used by both Present QR and the live session (classroom projector first).
 *
 * Answer cards are positioned by planQrLayout: equal-size QR codes on the outer edges (maximum separation, quiet
 * zones, never overlapping), each answer in large bold text beside its code, the card as wide as the answer needs.
 * Exceptionally long answers switch to a list layout (answers listed large in the centre, letter-only QR cards)
 * instead of shrinking the text. The centre column holds the countdown, the question and live progress.
 *
 * props
 *   options       [{ id, letter, text, qr_image, count?, is_correct? }]
 *   renderTimer   (size:number) => node        circular countdown, sized to the free centre
 *   eyebrow       node                          e.g. "Question 2 / 5"
 *   question      string
 *   instructions  node
 *   footer        node                          responses / progress
 *   locked        null | string                 overlay text when answers are not open ("Opens on start")
 *   reveal        bool                          highlight the correct option
 *   showCounts    bool                          per-option answer counts (after the question closed)
 *   responses     number                        total answers, for percentages
 *   layoutMode    'auto' | 'beside' | 'list'
 */
export function QrArena({ options, renderTimer, eyebrow, question, instructions, footer, locked, reveal, showCounts, responses = 0, layoutMode = 'auto', className }) {
  const box = useRef(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [page, setPage] = useState(0)
  const [fontTick, setFontTick] = useState(0)

  useLayoutEffect(() => {
    const el = box.current
    if (!el) return undefined
    const measure = () => setSize({ w: Math.floor(el.clientWidth), h: Math.floor(el.clientHeight) })
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  useEffect(() => {                                      // measure answers with the real bold web font
    if (typeof document === 'undefined' || !document.fonts?.load) return undefined
    let alive = true
    document.fonts.load('700 32px "Inter Variable"').then(() => { if (alive) { resetTextMetrics(); setFontTick((t) => t + 1) } }).catch(() => {})
    return () => { alive = false }
  }, [])

  const texts = useMemo(() => options.map((o) => o.text), [options])
  const plan = useMemo(() => planQrLayout(texts, size.w, size.h, { showCounts, mode: layoutMode }),
    [texts, size.w, size.h, showCounts, layoutMode, fontTick]) // eslint-disable-line react-hooks/exhaustive-deps
  const key = options.map((o) => o.id).join(',')
  useEffect(() => setPage(0), [key, layoutMode])
  const pages = plan.pages
  const current = pages[Math.min(page, pages.length - 1)]

  useEffect(() => {
    if (pages.length < 2) return undefined
    const onKey = (e) => {
      if (e.key === 'PageDown' || e.key === ']') setPage((p) => Math.min(pages.length - 1, p + 1))
      if (e.key === 'PageUp' || e.key === '[') setPage((p) => Math.max(0, p - 1))
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [pages.length])

  const L = current?.layout
  const list = L?.mode === 'list'
  const center = L?.center
  const F = L?.font || 20
  // The timer is a little smaller than before so the answers get the space; smaller still in the list layout.
  // A list that does not fit gets the room from the timer and the question - never from the answers.
  const tight = list && L.listFits === false
  let timerSize = 0
  if (center) timerSize = Math.round(list ? Math.max(tight ? 64 : 72, Math.min(center.w * 0.22, center.h * (tight ? 0.13 : 0.2), 170)) : Math.max(88, Math.min(center.w * 0.34, center.h * 0.3, 240)))
  const qLen = (question || '').length
  const qScale = (qLen > 260 ? 0.55 : qLen > 140 ? 0.7 : qLen > 70 ? 0.85 : 1) * (list ? 0.85 : 1) * (tight ? 0.8 : 1)
  const qFont = center ? Math.round(Math.max(16, Math.min(center.w / 18, 46) * qScale)) : 20
  const shown = current ? current.indexes.map((i) => options[i]) : []

  return (
    <div ref={box} className={cn('relative size-full min-h-[320px] overflow-hidden', className)}
      data-qr-layout={L ? `${L.k}x2${L.b ? '+' + L.b : ''}` : ''} data-qr-size={L?.qrSize} data-qr-separation={L?.separation ?? ''}
      data-qr-pages={pages.length} data-qr-mode={L?.mode || ''} data-answer-font={F}>
      {center && (
        <div className="absolute flex flex-col items-center text-center" style={{ left: center.x, top: center.y, width: center.w, height: center.h }}>
          {renderTimer && <div className="shrink-0">{renderTimer(timerSize)}</div>}
          <div className="flex min-h-0 w-full flex-1 flex-col items-center justify-center gap-2 overflow-y-auto px-2 py-2" data-qr-center>
            {eyebrow && <p className="text-sm font-medium text-brand-600 dark:text-brand-400">{eyebrow}</p>}
            <h2 className="max-w-full font-semibold tracking-tight [overflow-wrap:anywhere]" style={{ fontSize: qFont, lineHeight: 1.2 }}>{question}</h2>
            {instructions && <p className="text-[13px] text-muted">{instructions}</p>}
            {list && (
              <ol className="mt-1 w-full space-y-[0.45em] text-left" style={{ fontSize: F }} data-answer-list>
                {shown.map((o) => (
                  <li key={o.id} className={cn('flex items-start gap-3 rounded-xl px-2 py-0.5', reveal && o.is_correct && 'bg-emerald-50 ring-2 ring-emerald-400/60 dark:bg-emerald-500/10', reveal && !o.is_correct && 'opacity-55')}>
                    <Letter letter={o.letter} size={Math.round(F * 1.4)} correct={reveal && o.is_correct} />
                    <AnswerText text={o.text} font={F} />
                  </li>
                ))}
              </ol>
            )}
          </div>
          {(footer || pages.length > 1) && (
            <div className="w-full shrink-0 space-y-2 pb-1">
              {pages.length > 1 && (
                <div className="flex items-center justify-center gap-2 text-[13px] text-muted" aria-label="Answer pages">
                  <button type="button" className="grid size-8 place-items-center rounded-lg hover:bg-subtle disabled:opacity-40" disabled={page === 0} onClick={() => setPage(page - 1)} aria-label="Previous options"><ChevronLeft className="size-4" /></button>
                  <span className="tabular">Options {current.indexes[0] + 1}–{current.indexes.at(-1) + 1} of {options.length} · page {page + 1}/{pages.length}</span>
                  <button type="button" className="grid size-8 place-items-center rounded-lg hover:bg-subtle disabled:opacity-40" disabled={page === pages.length - 1} onClick={() => setPage(page + 1)} aria-label="More options"><ChevronRight className="size-4" /></button>
                </div>
              )}
              {footer}
            </div>
          )}
        </div>
      )}

      <AnimatePresence initial={false}>
        {L && shown.map((o, slot) => {
          const c = L.cards[slot]
          const P = L.card
          const correct = reveal && o.is_correct
          const counts = showCounts && <Counts o={o} responses={responses} correct={correct} />
          const qrBlock = (
            <div className="relative shrink-0" style={{ padding: P.inner }}>
              <QrImage src={o.qr_image} size={L.qrSize} alt={`Answer ${o.letter}: ${o.text}`} className="p-[6%]" />
              {locked && (
                <div className="absolute grid place-items-center rounded-xl bg-surface/90 backdrop-blur-[3px]" style={{ inset: P.inner - 1 }}>
                  <span className="rounded-full bg-subtle px-3 py-1 text-[12px] font-medium text-muted ring-1 ring-line">{locked}</span>
                </div>
              )}
            </div>
          )
          let body
          if (list) {
            body = (
              <div className="flex size-full flex-col items-center">
                <div className="flex w-full flex-1 flex-col items-center justify-center gap-1 px-2" style={{ minHeight: c.textH }}>
                  <Letter letter={o.letter} size={Math.round(F * 1.5)} correct={correct} big />
                  {counts}
                </div>
                {qrBlock}
              </div>
            )
          } else {
            const text = (
              <div className="flex min-w-0 flex-1 flex-col justify-center" style={{ padding: P.tpad }}>
                <div className="flex items-start" style={{ gap: P.bgap }}>
                  <Letter letter={o.letter} size={P.badge} correct={correct} />
                  <AnswerText text={o.text} font={F} mono={c.mono} />
                </div>
                {counts}
              </div>
            )
            body = c.side === 'B'
              ? <div className="flex size-full flex-col items-stretch">{text}<div className="flex justify-center">{qrBlock}</div></div>
              : <div className={cn('flex size-full items-center', c.side === 'R' && 'flex-row-reverse')}>{qrBlock}{text}</div>
          }
          return (
            <motion.div key={`${o.id}`} data-qr-card={o.letter} data-side={c.side} initial={{ opacity: 0, scale: 0.97 }}
              animate={{ opacity: reveal && !o.is_correct ? 0.55 : 1, scale: 1, left: c.x, top: c.y }}
              exit={{ opacity: 0 }} transition={{ duration: 0.25 }}
              className={cn('absolute overflow-hidden rounded-2xl border-2 bg-surface shadow-card', correct ? 'border-emerald-500 ring-4 ring-emerald-400/40' : 'border-line')}
              style={{ width: c.w, height: c.h }}>
              {body}
            </motion.div>
          )
        })}
      </AnimatePresence>
    </div>
  )
}

function Letter({ letter, size, correct, big }) {
  return (
    <span className={cn('grid shrink-0 place-items-center font-bold text-white', big ? 'rounded-xl' : 'rounded-lg', correct ? 'bg-emerald-600' : 'bg-navy-900 dark:bg-brand-600')}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.58) }}>{letter}</span>
  )
}

/** Answer text: bold, high contrast, never truncated; code keeps its spacing and line breaks. */
function AnswerText({ text, font, mono }) {
  const code = mono ?? /\n|[;{}]|=>|===?|!=|\+\+|\b(print|printf|console\.log|System\.out|def|return|lambda|#include)\b/.test(text || '')
  return (
    <p data-answer-text className={cn('min-w-0 flex-1 text-left text-fg', code ? 'whitespace-pre-wrap font-mono font-semibold [overflow-wrap:anywhere]' : 'font-bold [overflow-wrap:break-word]')}
      style={{ fontSize: font, lineHeight: 1.25 }}>{text}</p>
  )
}

function Counts({ o, responses, correct }) {
  return (
    <div className="mt-1.5 w-full">
      <div className="mb-1 flex justify-between text-[13px] text-muted"><span>{o.count ?? 0} answer{o.count === 1 ? '' : 's'}</span><span className="tabular">{responses ? pct((100 * (o.count || 0)) / responses) : '—'}</span></div>
      <div className="h-1.5 overflow-hidden rounded-full bg-subtle"><div className={cn('h-full rounded-full transition-all', correct ? 'bg-emerald-500' : 'bg-brand-500')} style={{ width: `${responses ? (100 * (o.count || 0)) / responses : 0}%` }} /></div>
    </div>
  )
}
