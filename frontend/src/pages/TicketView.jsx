import { Link, useParams } from 'react-router-dom'
import { CalendarClock, DoorClosed, TicketX } from 'lucide-react'
import { useApi } from '../lib/hooks'
import { Button, Card, CardBody, EmptyState, ErrorState, PageHeader, Skeleton } from '../components/ui/primitives'
import { TicketInfo } from '../components/tickets'

/** A scanned booking ticket opened from the general scanner or a link: details only, never an entry. */
export default function TicketView() {
  const { token } = useParams()
  const t = useApi(`/api/room-entry/tickets/${encodeURIComponent(token)}`)
  if (t.error?.status === 404) {
    return <EmptyState icon={TicketX} title={t.error.data?.reason === 'revoked' ? 'This ticket was replaced' : 'Ticket not found'}
      description={t.error.data?.reason === 'revoked' ? 'The booking owner issued a newer ticket. This copy no longer works.' : 'No booking matches this QR code. It may be damaged or forged.'} />
  }
  if (t.error) return <ErrorState error={t.error} onRetry={t.reload} />
  if (!t.data) return <Skeleton className="h-72" />
  return (
    <div className="mx-auto max-w-lg">
      <PageHeader title="Meeting room ticket" />
      <Card><CardBody><TicketInfo data={t.data} /></CardBody></Card>
      <div className="mt-4 flex flex-wrap gap-2">
        {t.data.can_operate && <Link to="/room-entry"><Button icon={DoorClosed}>Open Room Entry scanner</Button></Link>}
        {t.data.is_mine && <Link to="/bookings"><Button variant="secondary" icon={CalendarClock}>My bookings</Button></Link>}
      </div>
    </div>
  )
}
