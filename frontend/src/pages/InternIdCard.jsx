import { useRef } from 'react'
import { FileDown, IdCard as IdIcon, Info, ShieldCheck } from 'lucide-react'
import { toast } from 'sonner'
import { download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { fmtDMY } from '../lib/utils'
import { Button, Callout, Card, CardBody, CardHeader, EmptyState, ErrorState, KeyValue, PageHeader, Skeleton } from '../components/ui/primitives'
import { IdCard, IdCardActions } from '../components/IdCard'
import { CopyButton } from '../components/Qr'

/** The signed-in intern's emerald ID card: PNG / print from the browser, or the server-rendered PDF. */
export default function InternIdCard() {
  const me = useApi('/api/interns/me')
  const company = useApi('/api/public/company')
  const cardRef = useRef(null)
  if (me.error?.status === 404) return <EmptyState icon={IdIcon} title="No intern record linked yet" description="Your intern account doesn't have an intern ID yet. An administrator can create it on the Interns page; your answers and results are kept." />
  if (me.error) return <ErrorState error={me.error} onRetry={me.reload} />
  const p = me.data
  const card = p && { ...p, employee_code: p.intern_code }
  const pdf = () => download('/api/interns/me/id-card.pdf', `${p.intern_code}_ID-card.pdf`).catch((e) => toast.error(e.message))
  return (
    <>
      <PageHeader title="My ID card" description="Your digital intern ID. Scanning the QR opens your verified public intern profile." />
      {!p ? <Skeleton className="h-96" /> : (
        <div className="grid gap-6 lg:grid-cols-[auto_1fr]">
          {p.missing?.length ? (
            <Card className="lg:w-[360px]" data-testid="card-incomplete">
              <CardBody className="space-y-3 text-center">
                <IdIcon className="mx-auto size-8 text-emerald-600" />
                <p className="font-semibold">Your ID card is almost ready</p>
                <p className="text-[13px] text-muted">An administrator still needs to add: <span className="font-medium text-fg">{p.missing.join(', ')}</span>. Your card appears here as soon as they do.</p>
              </CardBody>
            </Card>
          ) : (
          <div className="flex flex-col items-center gap-4">
            <IdCard ref={cardRef} employee={card} company={company.data} kind="intern" />
            <div className="flex flex-wrap justify-center gap-2">
              <IdCardActions cardRef={cardRef} employee={card} />
              <Button variant="secondary" icon={FileDown} onClick={pdf} data-testid="intern-card-pdf">PDF</Button>
            </div>
          </div>
          )}
          <div className="space-y-4">
            <Card>
              <CardHeader title="Internship details" icon={ShieldCheck} />
              <CardBody className="divide-y divide-line">
                <KeyValue label="Intern ID">{p.intern_code}</KeyValue>
                <KeyValue label="Designation">{p.designation || '—'}</KeyValue>
                <KeyValue label="Department">{p.department || '—'}</KeyValue>
                <KeyValue label="College">{p.institution || '—'}</KeyValue>
                <KeyValue label="Roll number">{p.roll_number || '—'}</KeyValue>
                <KeyValue label="Date of joining">{p.joined_on ? fmtDMY(p.joined_on) : '—'}</KeyValue>
                <KeyValue label="Internship ends">{p.end_on ? fmtDMY(p.end_on) : '—'}</KeyValue>
                <KeyValue label="Blood group">{p.blood_group ? <>{p.blood_group} <span className="text-xs text-muted">(confidential)</span></> : '—'}</KeyValue>
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Public profile link" description="This is what a normal phone camera opens when someone scans your ID" />
              <CardBody className="space-y-3"><p className="break-all rounded-lg bg-subtle p-3 font-mono text-xs">{p.qr_url}</p><CopyButton value={p.qr_url} /></CardBody>
            </Card>
            <Callout tone="brand" icon={Info}>Use this same QR on the Attendance page to check in. Your QR only works for your own account.</Callout>
          </div>
        </div>
      )}
    </>
  )
}
