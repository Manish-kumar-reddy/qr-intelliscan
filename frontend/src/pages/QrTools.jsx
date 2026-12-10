import { useEffect, useState } from 'react'
import { ArrowRight, Download, QrCode, ScanLine } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { api, saveBlob } from '../lib/api'
import { useDebounced } from '../lib/hooks'
import { Badge, Button, Callout, Card, CardBody, CardHeader, Field, Input, PageHeader, Select, Skeleton, Textarea } from '../components/ui/primitives'
import { QrScanner } from '../components/QrScanner'
import { CopyButton } from '../components/Qr'

/** General-purpose QR encoder (server-side Python qrcode) and decoder (camera / image / scanner device). */
export default function QrTools() {
  const navigate = useNavigate()
  const [f, setF] = useState({ data: 'https://example.com', level: 'M', fill: '#0B1530', back: '#FFFFFF', size: 10 })
  const dq = useDebounced(f, 350)
  const [img, setImg] = useState(null)
  const [blob, setBlob] = useState(null)
  const [err, setErr] = useState(null)
  const [decoded, setDecoded] = useState(null)

  useEffect(() => {
    if (!dq.data.trim()) { setImg(null); return }
    let url
    api('/api/qr/encode', { method: 'POST', body: { ...dq, size: Number(dq.size) } })
      .then((r) => r.blob()).then((b) => { url = URL.createObjectURL(b); setBlob(b); setImg(url); setErr(null) })
      .catch((e) => setErr(e.message))
    return () => url && URL.revokeObjectURL(url)
  }, [dq])

  const decode = async (payload) => {
    try { setDecoded({ raw: payload, ...(await api('/api/qr/resolve', { method: 'POST', body: { payload } })) }) } catch (e) { setDecoded({ raw: payload, type: 'text', label: payload }); toast.error(e.message) }
  }

  return (
    <>
      <PageHeader title="QR tools" description="Encode any text or link into a QR code, or decode a QR from the camera, an image or a scanner device." />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="Encoder" description="Generated on the server with the Python qrcode library" icon={QrCode} />
          <CardBody className="space-y-4">
            <Field label="Content">{(id) => <Textarea id={id} rows={3} value={f.data} onChange={(e) => setF({ ...f, data: e.target.value })} maxLength={2000} placeholder="Text, URL, Wi-Fi string…" />}</Field>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Field label="Error correction">{(id) => <Select id={id} value={f.level} onChange={(e) => setF({ ...f, level: e.target.value })}><option value="L">L · 7%</option><option value="M">M · 15%</option><option value="Q">Q · 25%</option><option value="H">H · 30%</option></Select>}</Field>
              <Field label="Module size">{(id) => <Input id={id} type="number" min={2} max={40} value={f.size} onChange={(e) => setF({ ...f, size: e.target.value })} />}</Field>
              <Field label="Foreground">{(id) => <Input id={id} type="color" value={f.fill} onChange={(e) => setF({ ...f, fill: e.target.value.toUpperCase() })} className="p-1" />}</Field>
              <Field label="Background">{(id) => <Input id={id} type="color" value={f.back} onChange={(e) => setF({ ...f, back: e.target.value.toUpperCase() })} className="p-1" />}</Field>
            </div>
            <div className="flex flex-col items-center gap-3 rounded-xl bg-subtle/60 p-6">
              {err ? <Callout tone="red">{err}</Callout> : img ? <img src={img} alt="Generated QR" className="size-56 rounded-lg bg-white object-contain p-2 shadow-card" /> : <Skeleton className="size-56" />}
              <Button icon={Download} disabled={!blob} onClick={() => saveBlob(blob, 'qr-code.png')}>Download PNG</Button>
            </div>
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Decoder" description="Identifies IntelliScan QR codes and shows any other content" icon={ScanLine} />
          <CardBody className="space-y-4">
            <QrScanner onResult={decode} />
            {decoded && (
              <div className="space-y-3 rounded-xl border border-line p-4">
                <Badge tone="brand">{{ employee: 'Employee ID', room: 'Meeting room', answer: 'Assessment answer', url: 'URL', text: 'Text' }[decoded.type]}</Badge>
                <p className="break-all text-sm font-medium">{decoded.label}</p>
                <p className="break-all font-mono text-xs text-muted">{decoded.raw}</p>
                <div className="flex flex-wrap gap-2">
                  <CopyButton value={decoded.raw} label="Copy content" />
                  {decoded.path && <Button size="sm" icon={ArrowRight} onClick={() => navigate(decoded.path)}>Open</Button>}
                  {decoded.type === 'url' && <Button size="sm" variant="secondary" onClick={() => window.open(decoded.raw, '_blank', 'noopener')}>Open link</Button>}
                </div>
              </div>
            )}
          </CardBody>
        </Card>
      </div>
    </>
  )
}
