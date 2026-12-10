import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Link2, ScanLine, Type } from 'lucide-react'
import { api } from '../../lib/api'
import { Dialog } from '../ui/dialog'
import { Badge, Button, Callout } from '../ui/primitives'
import { QrScanner } from '../QrScanner'
import { CopyButton } from '../Qr'
import { safeHttpUrl } from '../../lib/qrLabel'

const TYPE = { employee: 'Employee ID', intern: 'Intern ID', room: 'Meeting room', answer: 'Assessment answer', url: 'Web link', text: 'Text' }

/** Global "Scan QR" decoder: identifies any QR and routes to the right workflow. */
export function UniversalScan({ open, onClose }) {
  const navigate = useNavigate()
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)

  const onScan = async (payload) => {
    setBusy(true)
    try {
      const r = await api('/api/qr/resolve', { method: 'POST', body: { payload } })
      setResult({ ...r, raw: payload })
    } catch (e) {
      setResult({ type: 'error', label: e.message, raw: payload })
    } finally { setBusy(false) }
  }

  const close = () => { setResult(null); onClose() }
  const go = (path) => { close(); navigate(path) }

  return (
    <Dialog open={open} onClose={close} title="Scan a QR code" description="Employee IDs, meeting rooms, assessment answers or any QR content." icon={ScanLine}>
      {!result ? <QrScanner autoStart onResult={onScan} busy={busy} title="Scan QR codes" onCancel={close} /> : (
        <div className="space-y-4">
          <div className="rounded-xl border border-line bg-subtle/50 p-4">
            <div className="mb-2 flex items-center gap-2"><Badge tone={result.type === 'error' ? 'red' : 'brand'}>{TYPE[result.type] || 'Unknown'}</Badge></div>
            <p className="break-words text-sm font-medium">{result.label}</p>
            {['url', 'text'].includes(result.type) && <p className="mt-2 break-all font-mono text-xs text-muted">{result.raw}</p>}
          </div>
          {result.type === 'employee' && result.is_own && (
            <Callout tone="brand" title="This is your ID card">To mark attendance, open the Attendance page and scan it there with location enabled.</Callout>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" onClick={() => setResult(null)}>Scan another</Button>
            {result.type === 'employee' && result.is_own && <Button variant="secondary" onClick={() => go('/attendance')}>Mark attendance</Button>}
            {result.path && <Button icon={ArrowRight} onClick={() => go(result.path)}>Open</Button>}
            {result.type === 'url' && safeHttpUrl(result.raw) && <Button icon={Link2} onClick={() => window.open(safeHttpUrl(result.raw), '_blank', 'noopener,noreferrer')}>Open link</Button>}
            {result.type === 'text' && <CopyButton value={result.raw} label="Copy text" />}
          </div>
        </div>
      )}
      {!result && <p className="mt-3 flex items-center gap-1.5 text-xs text-muted"><Type className="size-3.5" />Decoded content is checked against the database before any action.</p>}
    </Dialog>
  )
}
