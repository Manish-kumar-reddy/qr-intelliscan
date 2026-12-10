import { useTheme } from '../lib/auth'

/** Shared chart styling so every Recharts chart reads as one system in light & dark mode. */
export function useChartTheme() {
  const { theme } = useTheme()
  const dark = theme === 'dark'
  return {
    grid: dark ? '#222b4f' : '#e9ecf4',
    axis: dark ? '#6a7398' : '#8d95b0',
    tooltip: {
      contentStyle: {
        background: dark ? '#0e1430' : '#fff', border: `1px solid ${dark ? '#222b4f' : '#e4e7f0'}`, borderRadius: 10,
        boxShadow: '0 10px 30px -10px rgb(15 22 48 / .25)', fontSize: 12, padding: '8px 10px', color: dark ? '#e8ebf7' : '#0f1630',
      },
      labelStyle: { fontWeight: 600, marginBottom: 4, color: dark ? '#e8ebf7' : '#0f1630' },
      cursor: { fill: dark ? 'rgb(255 255 255 / .04)' : 'rgb(79 70 229 / .05)' },
    },
    colors: {
      full: '#4f46e5', partial: '#f59e0b', absent: dark ? '#475079' : '#cbd2e6', correct: '#10b981', incorrect: '#f43f5e',
      brand: '#6366f1', brandSoft: dark ? '#312e81' : '#c7d2fe', sky: '#0ea5e9',
    },
  }
}

export const axisProps = (t) => ({ stroke: t.axis, fontSize: 11, tickLine: false, axisLine: false })

export function Legend({ items }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
      {items.map((i) => (
        <span key={i.label} className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: i.color }} />{i.label}</span>
      ))}
    </div>
  )
}
