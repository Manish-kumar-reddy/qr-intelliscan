import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FileQuestion, Type } from 'lucide-react'
import { api } from '../../lib/api'
import { Dialog } from '../ui/dialog'
import { CopyButton } from '../Qr'
import { LensScanner } from '../LensScanner'
import { safeHttpUrl } from '../../lib/qrLabel'

/**
 * Global "Scan QR" (general mode). Every code in view is outlined with a pill; tapping a pill acts at once, with no
 * intermediate result pop-up:
 * - Employee / Intern ID → the permitted public profile (never attendance: that only happens on the Attendance page);
 * - Assessment answer → the answer confirmation (/a/<token>), where only Confirm submits;
 * - Meeting room → the room page with its booking options;
 * - Website → opened in a new tab (noopener) after the deliberate tap; unsafe schemes are blocked by the scanner;
 * - Plain text / unknown → a small preview with Copy.
 * The server lookup (/api/qr/resolve) decides the destination; access rules still apply on the destination page.
 */
export function UniversalScan({ open, onClose }) {
  const navigate = useNavigate()
  const [preview, setPreview] = useState(null)

  const onSelect = async (payload, info) => {
    if (info?.path) { onClose(); navigate(info.path); return }
    if (info?.kind === 'url' && safeHttpUrl(payload)) { onClose(); window.open(safeHttpUrl(payload), '_blank', 'noopener,noreferrer'); return }
    let r = null
    if (info?.app) { try { r = await api('/api/qr/resolve', { method: 'POST', body: { payload } }) } catch { r = null } }
    if (r?.path) { onClose(); navigate(r.path); return }
    onClose()
    setPreview({ payload, kind: info?.kind === 'text' ? 'text' : 'unknown' })
  }

  return (
    <>
      <LensScanner open={open} onClose={onClose} onSelect={onSelect} title="Scan QR codes" />
      <Dialog open={!!preview} onClose={() => setPreview(null)} icon={preview?.kind === 'text' ? Type : FileQuestion}
        title={preview?.kind === 'text' ? 'Text in this QR code' : 'QR content preview'}
        description="Shown as text only; nothing was opened."
        footer={preview && <CopyButton value={preview.payload} label="Copy text" />}>
        {preview && <p className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-xl bg-subtle p-3 font-mono text-xs" data-testid="qr-text-preview">{preview.payload}</p>}
      </Dialog>
    </>
  )
}
