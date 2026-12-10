import { Component } from 'react'
import { AlertTriangle, LifeBuoy, RefreshCw, RotateCcw } from 'lucide-react'
import { reportClientError, APP_VERSION } from '../lib/monitor'

/**
 * Catches rendering errors so one broken screen never leaves the user on a blank page.
 * The error is reported (sanitized) to the help desk; the user can try again, reload, or report it.
 * `resetKey` (e.g. the current path) clears the error when the user navigates elsewhere.
 */
export class ErrorBoundary extends Component {
  state = { error: null, reference: null }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    const reference = `UI-${Date.now().toString(36).toUpperCase()}`
    this.setState({ reference })
    // The reference travels as the request id, not in the message, so identical crashes still group into one incident.
    reportClientError({ kind: 'render', message: `${error?.name || 'Error'}: ${error?.message || error}`, request_id: reference,
      stack: error?.stack, component_stack: info?.componentStack })
  }

  componentDidUpdate(prev) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null, reference: null })
  }

  retry = () => this.setState({ error: null, reference: null })

  render() {
    if (!this.state.error) return this.props.children
    const full = this.props.fullPage
    const report = () => {
      const q = new URLSearchParams({ tab: 'new', subject: 'A screen stopped working',
        description: `The page ${window.location.pathname} showed "Something went wrong".\nReference: ${this.state.reference || '-'}\nWhat I was doing: `,
        category: 'technical' })
      window.location.href = `/help?${q}`
    }
    return (
      <div role="alert" className={full ? 'grid min-h-dvh place-items-center bg-canvas p-6' : 'grid min-h-[55vh] place-items-center p-2'}>
        <div className="card w-full max-w-md p-6 text-center">
          <div className="mx-auto grid size-12 place-items-center rounded-full bg-amber-50 text-amber-600 dark:bg-amber-500/10 dark:text-amber-300"><AlertTriangle className="size-6" /></div>
          <h1 className="mt-4 text-lg font-semibold tracking-tight">Something went wrong on this screen</h1>
          <p className="mt-1.5 text-[13.5px] text-muted">Your saved data is safe. The problem was reported automatically{this.state.reference ? <> (reference <span className="font-mono">{this.state.reference}</span>)</> : null}.
            Nothing you submitted before this message was lost or sent twice.</p>
          <div className="mt-5 flex flex-wrap justify-center gap-2">
            <button type="button" onClick={this.retry} className="inline-flex h-9 items-center gap-2 rounded-lg bg-brand-600 px-3.5 text-sm font-medium text-white hover:bg-brand-700"><RotateCcw className="size-4" />Try again</button>
            <button type="button" onClick={() => window.location.reload()} className="inline-flex h-9 items-center gap-2 rounded-lg border border-line bg-surface px-3.5 text-sm font-medium hover:bg-subtle"><RefreshCw className="size-4" />Reload page</button>
            {!this.props.public && <button type="button" onClick={report} className="inline-flex h-9 items-center gap-2 rounded-lg border border-line bg-surface px-3.5 text-sm font-medium hover:bg-subtle"><LifeBuoy className="size-4" />Report problem</button>}
          </div>
          <p className="mt-4 text-[11px] text-faint">QR IntelliScan {APP_VERSION}</p>
        </div>
      </div>
    )
  }
}
