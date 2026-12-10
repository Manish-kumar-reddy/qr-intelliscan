import { useRef, useState } from 'react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { PhotoPicker, usePrivatePhoto } from '../components/PhotoPicker'
import { Camera, IdCard as IdIcon, Info, Send, ShieldCheck, XCircle } from 'lucide-react'
import { useApi } from '../lib/hooks'
import { fmtDate } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, ErrorState, KeyValue, PageHeader, Skeleton } from '../components/ui/primitives'
import { IdCard, IdCardActions } from '../components/IdCard'
import { CopyButton } from '../components/Qr'

export default function Profile() {
  const me = useApi('/api/employees/me')
  const company = useApi('/api/public/company')
  const cardRef = useRef(null)
  if (me.error?.status === 404) return <EmptyState icon={IdIcon} title="No employee record linked" description="Your account isn't linked to an employee ID. Ask an administrator to link one." />
  if (me.error) return <ErrorState error={me.error} onRetry={me.reload} />
  const e = me.data
  return (
    <>
      <PageHeader title="My ID card" description="Your permanent digital employee ID. Scanning the QR opens your verified public profile." />
      {!e ? <Skeleton className="h-96" /> : (
        <div className="grid gap-6 lg:grid-cols-[auto_1fr]">
          <div className="flex flex-col items-center gap-4">
            <IdCard ref={cardRef} employee={e} company={company.data} />
            <IdCardActions cardRef={cardRef} employee={e} />
          </div>
          <div className="space-y-4">
            <Card>
              <CardHeader title="Profile details" icon={ShieldCheck} />
              <CardBody className="divide-y divide-line">
                <KeyValue label="Employee ID">{e.employee_code}</KeyValue>
                <KeyValue label="Designation">{e.designation}</KeyValue>
                <KeyValue label="Department">{e.department}</KeyValue>
                <KeyValue label="Work email">{e.work_email} {e.work_email && <span className="text-xs text-muted">({e.show_email_public ? 'public' : 'private'})</span>}</KeyValue>
                <KeyValue label="Work phone">{e.work_phone} {e.work_phone && <span className="text-xs text-muted">({e.show_phone_public ? 'public' : 'private'})</span>}</KeyValue>
                <KeyValue label="Joined">{fmtDate(e.joined_on)}</KeyValue>
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Public profile link" description="This is what a normal phone camera opens when someone scans your ID" />
              <CardBody className="space-y-3"><p className="break-all rounded-lg bg-subtle p-3 font-mono text-xs">{e.qr_url}</p><CopyButton value={e.qr_url} /></CardBody>
            </Card>
            <PhotoRequestCard name={e.full_name} />
            <Callout tone="brand" icon={Info}>Use this same QR on the Attendance page to check in. Your QR only works for your own account — another employee cannot use it to mark attendance.</Callout>
          </div>
        </div>
      )}
    </>
  )
}

const REQ_TONE = { pending: 'amber', approved: 'green', rejected: 'red', cancelled: 'gray' }

/** Ask an administrator for a new profile photo. The QR code and employee ID never change. */
function PhotoRequestCard({ name }) {
  const req = useApi('/api/employees/me/photo-request')
  const [photo, setPhoto] = useState(null)
  const [busy, setBusy] = useState(false)
  const r = req.data?.request
  const pending = r?.status === 'pending'
  const pendingUrl = usePrivatePhoto(pending ? '/api/employees/me/photo-request/photo' : null, r?.id)
  const send = async () => {
    setBusy(true)
    try {
      const fd = new FormData(); fd.append('file', photo, 'photo.jpg')
      req.setData(await api('/api/employees/me/photo-request', { method: 'POST', form: fd }))
      setPhoto(null)
      toast.success('Sent to an administrator for approval')
    } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }
  const cancel = async () => {
    setBusy(true)
    try { req.setData(await api('/api/employees/me/photo-request', { method: 'DELETE' })); toast.success('Request cancelled') } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }
  return (
    <Card data-testid="photo-request-card">
      <CardHeader title="Profile photo" icon={Camera} description="Ask for a new photo on your profile and ID card. Your QR code and employee ID stay the same." />
      <CardBody className="space-y-3">
        {r && <p className="flex flex-wrap items-center gap-2 text-[13px]" data-testid="photo-request-status">Latest request: <Badge tone={REQ_TONE[r.status]} dot>{r.status}</Badge>{r.note && <span className="text-muted">{r.note}</span>}</p>}
        {pending ? (
          <div className="flex items-center gap-3">
            {pendingUrl && <img src={pendingUrl} alt="Requested photo" className="size-16 rounded-full object-cover ring-2 ring-line" />}
            <p className="flex-1 text-[13px] text-muted">Waiting for an administrator. Sending another photo replaces this request.</p>
            <Button size="sm" variant="ghost" icon={XCircle} onClick={cancel} disabled={busy}>Cancel</Button>
          </div>
        ) : null}
        <PhotoPicker value={photo} onChange={setPhoto} name={name} previewUrl={req.data?.photo_url || undefined} disabled={busy} testid="request-photo" />
        <Button icon={Send} disabled={!photo} loading={busy} onClick={send} data-testid="send-photo-request">Send for approval</Button>
      </CardBody>
    </Card>
  )
}
