import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { motion } from 'framer-motion'
import { ArrowLeft, CalendarClock, CalendarPlus, Clock3, DoorOpen, Info, Printer, RefreshCw, Users } from 'lucide-react'
import { toast } from 'sonner'
import { api, assetUrl } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime, fmtTime, relativeTime, roleLabel, todayISO } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, ErrorState, Skeleton } from '../components/ui/primitives'
import { useConfirm } from '../components/ui/dialog'
import { RoomState } from '../components/status'
import { BookingDetail, BookingDialog, FacilityList, Timeline, useCancelBooking } from '../components/rooms'
import { QrActions, QrImage } from '../components/Qr'
import { BrandLogo } from '../components/Brand'

/** Room page — opened from the room list or by scanning the door QR (/r/:token). */
export default function RoomDetail() {
  const { id, token } = useParams()
  const { user } = useAuth()
  const admin = user.role === 'admin'
  const canBook = admin || user.role === 'trainer'
  const navigate = useNavigate()
  const confirm = useConfirm()
  const path = token ? `/api/rooms/by-token/${token}` : `/api/rooms/${id}`
  const { data: r, error, reload, setData } = useApi(path, { interval: 20000 })
  const day = useApi('/api/rooms/bookings', { params: r ? { room_id: r.id, start: `${todayISO()}T00:00`, end: `${todayISO()}T23:59` } : undefined, enabled: !!r, interval: 20000 })
  const [booking, setBooking] = useState(null)
  const [selected, setSelected] = useState(null)
  const allRooms = useApi('/api/rooms', { enabled: !!booking })
  const refresh = () => { reload(true); day.reload(true) }
  const cancel = useCancelBooking(() => { setSelected(null); refresh() })

  if (error) return <ErrorState error={error} onRetry={reload} />
  if (!r) return <Skeleton className="h-96" />
  const s = r.status
  const tone = { available: 'from-emerald-500/15 border-emerald-300 dark:border-emerald-400/30', reserved: 'from-amber-500/15 border-amber-300 dark:border-amber-400/30', occupied: 'from-rose-500/15 border-rose-300 dark:border-rose-400/30' }[s.state]

  const regen = () => confirm({ title: 'Re-issue door QR?', danger: true, confirmLabel: 'Re-issue', description: 'The printed QR on the door will stop working. Print and replace it after re-issuing.',
    action: async () => { try { setData(await api(`/api/rooms/${r.id}/regenerate-qr`, { method: 'POST' })); toast.success('New door QR issued') } catch (e) { toast.error(e.message); throw e } } })

  return (
    <>
      <div className="mb-4 flex items-center justify-between">
        <Button variant="ghost" icon={ArrowLeft} onClick={() => navigate('/rooms')}>All rooms</Button>
        {token && <span className="text-xs text-muted">Opened from door QR</span>}
      </div>
      <div className="grid gap-4 xl:grid-cols-3">
        <div className="space-y-4 xl:col-span-2">
          <Card className="overflow-hidden">
            <div className="relative h-44 bg-gradient-to-br from-navy-800 to-navy-950 sm:h-56">
              {r.image_url ? <img src={assetUrl(r.image_url)} alt="" className="size-full object-cover" /> : <DoorOpen className="absolute bottom-6 right-6 size-24 text-white/10" />}
              <div className="absolute inset-0 bg-gradient-to-t from-navy-950/80 to-transparent" />
              <div className="absolute bottom-4 left-5 text-white">
                <h1 className="text-2xl font-semibold tracking-tight">{r.name}</h1>
                <p className="text-sm text-white/75">Room {r.room_number} · Floor {r.floor || '—'} · <Users className="inline size-3.5" /> {r.capacity} seats</p>
              </div>
            </div>
            <CardBody className="space-y-4">
              <motion.div initial={{ scale: 0.98, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} className={cn('rounded-xl border bg-gradient-to-r to-transparent p-4', tone)}>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <RoomState state={s.state} />
                    <p className="mt-2 text-lg font-semibold">
                      {s.state === 'occupied' ? `In use: ${s.current_booking.purpose}` : s.state === 'reserved' ? `Reserved from ${fmtTime(s.next_booking.start_at)}` : 'Available now'}
                    </p>
                    <p className="text-[13px] text-muted">
                      {s.state === 'occupied' ? <>Booked by {s.current_booking.organizer || s.current_booking.booked_by} · until {fmtTime(s.current_booking.end_at)} · free from <b>{fmtTime(s.next_available_at)}</b></>
                        : s.next_booking ? <>Next booking {relativeTime(s.next_booking.start_at)} · {s.next_booking.purpose}</> : 'No upcoming bookings'}
                    </p>
                  </div>
                  {canBook ? <Button icon={CalendarPlus} onClick={() => setBooking({ room_id: r.id })} disabled={!r.is_active}>Book this room</Button> : <p className="flex items-center gap-1.5 text-xs text-muted"><Info className="size-3.5" />Rooms are booked by administrators and trainers</p>}
                </div>
              </motion.div>
              <FacilityList items={r.facilities} max={10} />
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Today" description="Timeline from 8 AM to 8 PM" icon={CalendarClock} />
            <CardBody>{day.data ? <Timeline rooms={[r]} bookings={day.data} date={todayISO()} onBooking={setSelected} /> : <Skeleton className="h-16" />}</CardBody>
          </Card>
          <Card>
            <CardHeader title="Upcoming bookings" icon={Clock3} />
            <CardBody className="pt-3">
              {s.upcoming.length === 0 ? <EmptyState title="Nothing scheduled" description="This room is free for the foreseeable future." className="py-6" /> : (
                <ul className="divide-y divide-line">
                  {s.upcoming.map((b) => (
                    <li key={b.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-[13px]">
                      <button type="button" onClick={() => setSelected(b)} className="text-left"><p className="font-medium hover:underline">{b.purpose}</p><p className="text-xs text-muted">{b.organizer || b.booked_by}{b.booked_by_role ? ` · ${roleLabel[b.booked_by_role]}` : ''}{b.attendees ? ` · ${b.attendees} attendees` : ''}</p></button>
                      <div className="flex items-center gap-2"><span className="tabular text-muted">{fmtDateTime(b.start_at)} – {fmtTime(b.end_at)}</span>{b.is_mine && <Badge tone="brand">Yours</Badge>}</div>
                    </li>
                  ))}
                </ul>
              )}
            </CardBody>
          </Card>
        </div>
        <Card className="h-fit">
          <CardHeader title="Door QR code" description="Print and attach outside the room. Anyone signed in can scan it with a phone camera." />
          <CardBody className="flex flex-col items-center gap-4">
            <div className="print-area rounded-2xl border border-line p-4 text-center">
              <div className="mb-3 flex justify-center"><BrandLogo className="h-7" fallbackText={false} /></div>
              <QrImage src={r.qr_image} size={200} className="mx-auto ring-0" />
              <p className="mt-2 font-semibold">{r.name}</p><p className="text-xs text-muted">Room {r.room_number} · Scan for availability</p>
            </div>
            {admin && (
              <div className="flex flex-wrap justify-center gap-2">
                <QrActions image={r.qr_image} url={r.qr_url} filename={`Room-${r.room_number}-QR.png`} />
                <Button variant="ghost" size="sm" icon={Printer} onClick={() => window.print()}>Print</Button>
                <Button variant="ghost" size="sm" icon={RefreshCw} onClick={regen}>Re-issue</Button>
              </div>
            )}
            {admin && <Callout tone="gray" className="w-full"><span className="break-all font-mono text-[11px]">{r.qr_url}</span></Callout>}
          </CardBody>
        </Card>
      </div>
      <BookingDetail booking={selected} onClose={() => setSelected(null)} onEdit={(b) => { setSelected(null); setBooking(b) }} onCancel={cancel} />
      <BookingDialog open={!!booking} initial={booking} rooms={allRooms.data || [r]} onClose={() => setBooking(null)} onSaved={() => { setBooking(null); refresh() }} />
    </>
  )
}
