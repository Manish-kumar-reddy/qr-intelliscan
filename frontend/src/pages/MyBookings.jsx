import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { CalendarCheck, CalendarPlus, CalendarX2, DoorOpen, History, Pencil, StopCircle, Ticket, XCircle } from 'lucide-react'
import { useApi } from '../lib/hooks'
import { fmtDateTime, fmtPlainDate, fmtTime, relativeTime, tzParts } from '../lib/utils'
import { Badge, Button, Card, EmptyState, ErrorState, PageHeader, Tabs } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { BookingDialog, useCancelBooking } from '../components/rooms'
import { TicketDialog, useEndEarly } from '../components/tickets'

/** Booking history for the signed-in admin or trainer: upcoming, past and cancelled reservations. */
export default function MyBookings() {
  const navigate = useNavigate()
  const [scope, setScope] = useState('upcoming')
  const list = useApi('/api/rooms/bookings/mine', { params: { scope }, interval: 30000 })
  const rooms = useApi('/api/rooms')
  const [booking, setBooking] = useState(null)
  const refresh = () => list.reload(true)
  const cancel = useCancelBooking(refresh)
  const endEarly = useEndEarly(refresh)
  const [ticketId, setTicketId] = useState(null)
  const counts = list.data?.counts || {}

  if (list.error) return <ErrorState error={list.error} onRetry={list.reload} />

  const columns = [
    { key: 'start_at', header: 'When', cell: (b) => (
      <div><p className="font-medium tabular">{fmtPlainDate(dayOf(b.start_at), { weekday: 'short', day: 'numeric', month: 'short' })}</p>
        <p className="text-xs text-muted tabular">{fmtTime(b.start_at)} – {fmtTime(b.end_at)} IST</p></div>) },
    { key: 'room_name', header: 'Room', cell: (b) => <Link to={`/rooms/${b.room_id}`} className="font-medium hover:underline">{b.room_name}<span className="block text-xs font-normal text-muted">Room {b.room_number}</span></Link> },
    { key: 'purpose', header: 'Purpose', cell: (b) => <div className="max-w-[260px]"><p className="truncate">{b.purpose}</p>{b.attendees && <p className="text-xs text-muted">{b.attendees} attendees</p>}</div> },
    { key: 'status', header: 'Status', className: 'hidden md:table-cell', cell: (b) => <Status b={b} /> },
    { key: 'actions', header: '', sortable: false, cell: (b) => (b.can_manage || b.has_ticket || b.status === 'confirmed') ? (
      <div className="flex flex-wrap justify-end gap-1">
        {b.status === 'confirmed' && <Button variant={b.has_ticket ? 'secondary' : 'ghost'} size="sm" icon={Ticket} onClick={() => setTicketId(b.id)} data-testid="view-ticket">{b.has_ticket ? 'View QR Ticket' : 'Door history'}</Button>}
        {b.can_end_early && <Button variant="danger-ghost" size="sm" icon={StopCircle} onClick={() => endEarly(b)} data-testid="end-early">End early</Button>}
        {b.can_manage && !b.can_end_early && <Button variant="ghost" size="sm" icon={Pencil} onClick={() => setBooking(b)}>Modify</Button>}
        {b.can_manage && !b.can_end_early && <Button variant="danger-ghost" size="sm" icon={XCircle} onClick={() => cancel(b)}>Cancel</Button>}
        {b.can_manage && b.can_end_early && <Button variant="ghost" size="sm" icon={Pencil} onClick={() => setBooking(b)}>Modify</Button>}
      </div>) : null },
  ]

  return (
    <>
      <PageHeader title="My bookings" description="Meeting rooms you have reserved. Open the QR ticket to enter the room, modify or cancel upcoming bookings, or end a running meeting early."
        actions={<><Button variant="secondary" icon={DoorOpen} onClick={() => navigate('/rooms')}>Room availability</Button><Button icon={CalendarPlus} onClick={() => setBooking({})} disabled={!rooms.data?.length}>New booking</Button></>} />
      <Tabs value={scope} onChange={setScope} className="mb-4" items={[
        { value: 'upcoming', label: 'Upcoming', icon: CalendarCheck, count: counts.upcoming },
        { value: 'past', label: 'Past', icon: History, count: counts.past },
        { value: 'cancelled', label: 'Cancelled', icon: CalendarX2, count: counts.cancelled },
      ]} />
      <Card>
        <DataTable rows={list.data?.items || []} loading={list.loading && !list.data} columns={columns} searchKeys={['room_name', 'purpose', 'organizer']} searchPlaceholder="Search bookings…"
          initialSort={{ key: 'start_at', dir: scope === 'upcoming' ? 'asc' : 'desc' }}
          empty={<EmptyState icon={CalendarCheck} title={scope === 'upcoming' ? 'No upcoming bookings' : scope === 'past' ? 'No past bookings' : 'No cancelled bookings'}
            description={scope === 'upcoming' ? 'Find a free room and reserve it for a training session, assessment, workshop or meeting.' : undefined}
            action={scope === 'upcoming' && <Button icon={CalendarPlus} onClick={() => setBooking({})} disabled={!rooms.data?.length}>Book a room</Button>} />} />
      </Card>
      <TicketDialog bookingId={ticketId} onClose={() => setTicketId(null)} onChanged={refresh} />
      <BookingDialog open={!!booking} initial={booking} rooms={rooms.data || []} onClose={() => setBooking(null)} onSaved={() => { setBooking(null); setScope('upcoming'); refresh() }} />
    </>
  )
}

const dayOf = (iso) => { const p = tzParts(iso); return `${p.year}-${p.month}-${p.day}` }

function Status({ b }) {
  if (b.ended_early_at) return <div><Badge tone="gray">Ended early</Badge><p className="mt-1 text-[11px] text-muted">{fmtTime(b.ended_early_at)} IST</p></div>
  if (b.status === 'cancelled') return <div><Badge tone="gray" dot>Cancelled</Badge>{b.cancelled_at && <p className="mt-1 text-[11px] text-muted">{fmtDateTime(b.cancelled_at)}{b.cancelled_by ? ` by ${b.cancelled_by}` : ''}</p>}</div>
  const now = Date.now()
  if (new Date(b.end_at).getTime() <= now) return <Badge tone="gray">Completed</Badge>
  if (new Date(b.start_at).getTime() <= now) return <Badge tone="red" dot>In progress</Badge>
  return <div><Badge tone="green" dot>Confirmed</Badge><p className="mt-1 text-[11px] text-muted">{relativeTime(b.start_at)}</p></div>
}
