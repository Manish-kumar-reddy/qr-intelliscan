import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, Search } from 'lucide-react'
import { cn } from '../../lib/utils'
import { Button, EmptyState, Input, Select, Skeleton } from './primitives'

/**
 * Client-side data table with search, sort, filters and pagination.
 * columns: [{ key, header, cell?(row), sortValue?(row), className?, sortable? }]
 * selection (optional): { selected: Set of row keys, onChange(Set), selectable?(row), label?(row) }. Adds a checkbox
 * column before the first column; the header checkbox selects or clears every selectable row that matches the current
 * search (all pages, not only the visible one).
 */
function HeaderCheckbox({ state, onChange, count }) {
  const ref = useRef(null)
  useEffect(() => { if (ref.current) ref.current.indeterminate = state === 'some' }, [state])
  return (
    <input ref={ref} type="checkbox" className="size-4 accent-brand-600" checked={state === 'all'} disabled={!count}
      aria-label={state === 'all' ? `Deselect all ${count}` : `Select all ${count}`} title={state === 'all' ? `Deselect all ${count}` : `Select all ${count} (all pages)`}
      onChange={onChange} data-testid="select-all" />
  )
}

export function DataTable({
  rows, columns, loading, searchKeys = [], searchPlaceholder = 'Search…', filters, toolbar, pageSize = 10,
  empty, onRowClick, rowKey = (r) => r.id, initialSort, dense, selection,
}) {
  const [q, setQ] = useState('')
  const [sort, setSort] = useState(initialSort || null)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(pageSize)

  const filtered = useMemo(() => {
    let out = rows || []
    if (q && searchKeys.length) {
      const needle = q.toLowerCase()
      out = out.filter((r) => searchKeys.some((k) => String(typeof k === 'function' ? k(r) : r[k] ?? '').toLowerCase().includes(needle)))
    }
    if (sort) {
      const col = columns.find((c) => c.key === sort.key)
      const val = col?.sortValue || ((r) => r[sort.key])
      out = [...out].sort((a, b) => {
        const x = val(a), y = val(b)
        if (x === y) return 0
        if (x === null || x === undefined) return 1
        if (y === null || y === undefined) return -1
        return (x > y ? 1 : -1) * (sort.dir === 'asc' ? 1 : -1)
      })
    }
    return out
  }, [rows, q, sort, searchKeys, columns])

  const pages = Math.max(1, Math.ceil(filtered.length / size))
  const current = Math.min(page, pages)
  const view = filtered.slice((current - 1) * size, current * size)

  const canPick = selection?.selectable || (() => true)
  const pickable = selection ? filtered.filter(canPick) : []
  const pickedHere = selection ? pickable.filter((r) => selection.selected.has(rowKey(r))).length : 0
  const headState = !pickable.length || !pickedHere ? 'none' : pickedHere === pickable.length ? 'all' : 'some'
  const toggleAll = () => {
    const next = new Set(selection.selected)
    if (headState === 'all') pickable.forEach((r) => next.delete(rowKey(r)))
    else pickable.forEach((r) => next.add(rowKey(r)))
    selection.onChange(next)
  }
  const toggleOne = (r) => {
    const next = new Set(selection.selected)
    const k = rowKey(r)
    next.has(k) ? next.delete(k) : next.add(k)
    selection.onChange(next)
  }
  const cols = !selection ? columns : [{
    key: '__pick', sortable: false, className: 'w-8 pr-0',
    header: <HeaderCheckbox state={headState} count={pickable.length} onChange={toggleAll} />,
    cell: (r) => <input type="checkbox" className="size-4 accent-brand-600" aria-label={`Select ${selection.label ? selection.label(r) : rowKey(r)}`}
      checked={selection.selected.has(rowKey(r))} disabled={!canPick(r)} onClick={(e) => e.stopPropagation()} onChange={() => toggleOne(r)} data-testid="row-pick" />,
  }, ...columns]

  const toggleSort = (key) => setSort((s) => (!s || s.key !== key ? { key, dir: 'asc' } : s.dir === 'asc' ? { key, dir: 'desc' } : null))

  return (
    <div>
      {(searchKeys.length > 0 || filters || toolbar) && (
        <div className="flex flex-col gap-2 border-b border-line p-3 sm:flex-row sm:items-center">
          {searchKeys.length > 0 && (
            <div className="sm:w-72"><Input icon={Search} value={q} onChange={(e) => { setQ(e.target.value); setPage(1) }} placeholder={searchPlaceholder} /></div>
          )}
          {filters && <div className="flex flex-wrap items-center gap-2" onChange={() => setPage(1)}>{filters}</div>}
          {toolbar && <div className="flex items-center gap-2 sm:ml-auto">{toolbar}</div>}
        </div>
      )}
      <div className="scrollbar-thin overflow-x-auto">
        <table className="w-full text-left text-[13px]">
          <thead>
            <tr className="border-b border-line bg-subtle/60">
              {cols.map((c) => (
                <th key={c.key} className={cn('whitespace-nowrap px-4 py-2.5 text-xs font-medium text-muted', c.className)}>
                  {c.sortable === false || !c.header ? c.header : (
                    <button type="button" onClick={() => toggleSort(c.key)} className="inline-flex items-center gap-1 hover:text-fg">
                      {c.header}
                      {sort?.key === c.key ? (sort.dir === 'asc' ? <ArrowUp className="size-3" /> : <ArrowDown className="size-3" />) : <ArrowUpDown className="size-3 opacity-40" />}
                    </button>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading && !rows ? [...Array(5)].map((_, i) => (
              <tr key={i} className="border-b border-line last:border-0">
                {cols.map((c) => <td key={c.key} className="px-4 py-3"><Skeleton className="h-4 w-full max-w-[140px]" /></td>)}
              </tr>
            )) : view.map((r) => (
              <tr key={rowKey(r)} onClick={onRowClick ? () => onRowClick(r) : undefined}
                className={cn('border-b border-line transition-colors last:border-0 hover:bg-subtle/50', onRowClick && 'cursor-pointer')}>
                {cols.map((c) => <td key={c.key} className={cn('px-4', dense ? 'py-2' : 'py-3', c.className)}>{c.cell ? c.cell(r) : r[c.key] ?? '—'}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
        {!loading && filtered.length === 0 && (empty || <EmptyState title={q ? 'No matching results' : 'Nothing here yet'} description={q ? 'Try a different search term or filter.' : undefined} />)}
      </div>
      {filtered.length > 0 && (
        <div className="flex flex-col items-center justify-between gap-2 border-t border-line px-4 py-2.5 text-xs text-muted sm:flex-row">
          <span className="tabular">Showing {(current - 1) * size + 1}–{Math.min(current * size, filtered.length)} of {filtered.length}</span>
          <div className="flex items-center gap-2">
            <Select value={size} onChange={(e) => { setSize(Number(e.target.value)); setPage(1) }} className="h-8 w-[112px] text-xs">
              {[10, 25, 50, 100].map((n) => <option key={n} value={n}>{n} / page</option>)}
            </Select>
            <Button variant="secondary" size="icon-sm" disabled={current <= 1} onClick={() => setPage(current - 1)} aria-label="Previous page"><ChevronLeft className="size-4" /></Button>
            <span className="tabular">{current} / {pages}</span>
            <Button variant="secondary" size="icon-sm" disabled={current >= pages} onClick={() => setPage(current + 1)} aria-label="Next page"><ChevronRight className="size-4" /></Button>
          </div>
        </div>
      )}
    </div>
  )
}
