import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { assetUrl } from '../lib/api'
import { cn, pct } from '../lib/utils'
import { fitFont } from '../lib/fitFont'

/** The question's code: one picture from its start to its end. It is loaded again only when the server names another code. */
function QuestionCode({ src, size, locked }) {
  const [shown, setShown] = useState(null)            // { src, url } once loaded
  useEffect(() => {
    if (!src) { setShown(null); return undefined }
    let alive = true
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => alive && setShown({ src, url: img.src })
    img.src = assetUrl(src)
    return () => { alive = false }
  }, [src])
  const ready = !locked && shown?.src === src && !!src      // never the previous question's code
  return (
    <div className="relative shrink-0 overflow-hidden rounded-2xl bg-white ring-1 ring-line" style={{ width: size, height: size, padding: Math.round(size * 0.045) }} data-testid="question-code" data-ready={ready}>
      {ready && <img src={shown.url} alt="QR code of this question" crossOrigin="anonymous" className="size-full object-contain [image-rendering:pixelated]" draggable={false} />}
      {locked && <div className="absolute inset-0 grid place-items-center bg-surface p-4 text-center"><span className="text-[15px] font-medium text-muted">{locked}</span></div>}
    </div>
  )
}

/**
 * "Scan first, reveal later", phase 1: the number, the code and how many people are ready (ready null, on the
 * projector: without numbers of people). No question, no answers (the
 * server does not send them before the reveal).
 */
export function ScanStage({ code, number, total, ready = 0, enrolled = 0, waiting = false, noCode = false }) {
  const box = useRef(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  useLayoutEffect(() => {
    const el = box.current
    const measure = () => setSize({ w: el.clientWidth, h: el.clientHeight })
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const wide = size.w >= 700
  const qr = Math.round(Math.max(160, Math.min(size.w * (wide ? 0.5 : 0.8), size.h - (wide ? 8 : 190), 820)))
  const left = Math.max(0, enrolled - ready)
  return (
    <div ref={box} className={cn('flex size-full min-h-[320px] items-center justify-center gap-6 overflow-hidden', wide ? 'flex-row' : 'flex-col')} data-testid="scan-stage" data-waiting={waiting}>
      <div className={cn('min-w-0 text-center', wide && 'flex-1')}>
        <p className="font-semibold tracking-tight" style={{ fontSize: wide ? Math.max(30, Math.min(92, (size.w - qr - 40) * 0.17)) : 34, lineHeight: 1.05 }}>Question {number}</p>
        <p className="mt-1 text-[15px] text-muted">of {total}</p>
        <p className={cn('mx-auto mt-4 max-w-md font-medium', wide ? 'text-[20px]' : 'text-[14px]')}>{noCode ? (waiting ? 'The question stays hidden until it is revealed. Keep the assessment open on your phone.' : 'Get ready on your phone. The question appears when your trainer reveals it.')
          : waiting ? 'The question stays hidden until it is revealed. First everybody scans the code.' : 'Scan the code now. The question appears when your trainer reveals it.'}</p>
        {!waiting && ready != null && <dl className="mx-auto mt-5 grid max-w-sm grid-cols-3 gap-2 text-center" aria-live="polite">
          {[['Ready', ready, 'text-emerald-600 dark:text-emerald-400'], ['Pending', left, left ? 'text-amber-600 dark:text-amber-400' : ''], ['Total', enrolled, '']].map(([k, v, c]) => <div key={k} className="rounded-xl border border-line px-2 py-2"><dt className="text-xs text-muted">{k}</dt><dd className={cn('text-2xl font-semibold tabular', c)} data-testid={`scan-${k.toLowerCase()}`}>{v}</dd></div>)}
        </dl>}
      </div>
      {!noCode && <QuestionCode src={waiting ? null : code?.image} size={qr} locked={waiting ? 'The code appears when scanning opens' : null} />}
    </div>
  )
}

/**
 * Big screen for "one QR code per question": question and answers on the left, as large as they fit, the code and the
 * countdown on the right. The same data and states as QrArena.
 *   code  { url, image } | null      the same from the question's start to its end
 *   noCode                           "scan first", phase 2: scanning is over, so the place of the code goes to the text
 */
export function SingleQrStage({ code, options, renderTimer, eyebrow, question, instructions, footer, locked, reveal, showCounts, responses = 0, noCode = false, className }) {
  const box = useRef(null)
  const text = useRef(null)
  const inner = useRef(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [font, setFont] = useState(24)
  useLayoutEffect(() => {
    const el = box.current
    const measure = () => setSize({ w: el.clientWidth, h: el.clientHeight })
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const wide = size.w >= 700
  const timer = renderTimer ? Math.round(Math.max(72, Math.min(size.h * 0.2, size.w * 0.14, 170))) : 0
  const key = options.map((o) => o.text).join('\u0000') + question
  // Long texts get space from the code, which stays large enough to scan: 100 %, 85 %, 70 %.
  const layout = `${key}|${size.w}x${size.h}`
  const [less, setLess] = useState({ layout: '', n: 0 })
  const step = less.layout === layout ? less.n : 0
  const qr = Math.round(Math.max(150, Math.min(size.w * (wide ? 0.4 : 0.7), size.h * (wide ? 1 : 0.42) - (wide ? timer + 84 : 60), 760) * (1 - step * 0.15)))
  // Two columns when that allows larger letters (many short answers).
  const [cols, setCols] = useState(1)
  useLayoutEffect(() => {
    const el = inner.current
    const area = text.current
    if (!el || !area || !size.w) return undefined
    const fit = () => {
      const fits = (px, c) => { el.style.fontSize = `${px}px`; el.style.setProperty('--cols', c); return el.scrollHeight <= area.clientHeight && el.scrollWidth <= area.clientWidth + 1 && (px <= 24 || whole()) }
      // Large letters must not cut a word or a number in two ("42" as "4" above "2"). A very long word (a web
      // address) may be cut from 24 px down, so that it does not make everything else tiny.
      const texts = [...el.querySelectorAll('h2, [data-answer-text]')]
      const whole = () => { for (const x of texts) x.style.overflowWrap = 'normal'; const ok = texts.every((x) => x.scrollWidth <= x.clientWidth + 1); for (const x of texts) x.style.overflowWrap = ''; return ok }
      const one = fitFont((px) => fits(px, 1), 14, 54)
      const two = wide && options.length > 3 ? fitFont((px) => fits(px, 2), 14, 54) : 0
      const best = two > one * 1.12 ? { px: two, c: 2 } : { px: one, c: 1 }
      el.style.fontSize = `${best.px}px`; el.style.setProperty('--cols', best.c)
      setFont(best.px); setCols(best.c)
      if (wide && best.px < 17 && step < 2) setLess({ layout, n: step + 1 })
    }
    fit()
    let alive = true
    document.fonts?.ready.then(() => alive && fit())
    return () => { alive = false }
  }, [key, size.w, size.h, wide, showCounts, qr, options.length, layout, step])
  return (
    <div ref={box} className={cn('flex size-full min-h-[320px] gap-4 overflow-hidden', wide ? 'flex-row items-stretch' : 'flex-col-reverse items-center', className)} data-testid="single-stage" data-answer-font={font}>
      <div className={cn('flex min-h-0 min-w-0 flex-1 flex-col', !wide && 'w-full')}>
        <div ref={text} className="min-h-0 flex-1 overflow-y-auto">
          <div ref={inner} style={{ fontSize: font, '--cols': cols }}>
            {eyebrow && <p className="pb-1 text-sm font-medium text-brand-600 dark:text-brand-400">{eyebrow}</p>}
            <h2 className="font-semibold leading-tight tracking-tight [overflow-wrap:anywhere]" style={{ fontSize: '1.12em' }}>{question}</h2>
            <ol className="mt-[0.6em] grid gap-x-[0.6em] gap-y-[0.4em]" style={{ gridTemplateColumns: 'repeat(var(--cols), minmax(0, 1fr))' }} data-answer-list>
              {options.map((o) => {
                const right = reveal && o.is_correct
                return (
                  <li key={o.id} className={cn('rounded-xl border-2 px-[0.5em] py-[0.3em]', right ? 'border-emerald-500 bg-emerald-50 dark:bg-emerald-500/10' : 'border-line bg-surface', reveal && !o.is_correct && 'opacity-55')}>
                    <div className="flex items-start gap-[0.5em]">
                      <span className={cn('grid size-[1.5em] shrink-0 place-items-center rounded-[0.35em] font-bold text-white', right ? 'bg-emerald-600' : 'bg-navy-900 dark:bg-brand-600')}>{o.letter}</span>
                      <p data-answer-text className="min-w-0 flex-1 whitespace-pre-wrap font-semibold leading-snug [overflow-wrap:anywhere]" style={{ paddingTop: '0.06em' }}>{o.text}</p>
                      {showCounts && <span className="shrink-0 self-center text-[max(13px,0.6em)] tabular text-muted">{o.count ?? 0}{responses ? ` · ${pct((100 * (o.count || 0)) / responses)}` : ''}</span>}
                    </div>
                  </li>
                )
              })}
            </ol>
          </div>
        </div>
        {footer && <div className="shrink-0 pt-2">{footer}</div>}
      </div>
      <div className={cn('flex shrink-0 items-center justify-center gap-3', wide ? 'flex-col' : 'flex-row')}>
        {renderTimer?.(timer)}
        {noCode ? instructions && <p className="max-w-[220px] text-center text-[14px] font-medium text-muted">{instructions}</p> : <div className="flex flex-col items-center gap-2"><QuestionCode src={locked ? null : code?.image} size={qr} locked={locked} />
          {instructions && <p className="text-center text-[14px] font-medium text-muted" style={{ maxWidth: qr }}>{instructions}</p>}</div>}
      </div>
    </div>
  )
}
