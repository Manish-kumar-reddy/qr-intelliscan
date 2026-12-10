import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { motion } from 'framer-motion'
import { Bot, CalendarDays, CalendarPlus, ChevronLeft, ChevronRight, DoorOpen, LayoutGrid, ListChecks, Pencil, Plus, Search, Sparkles, Users } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useApi } from '../lib/hooks'
import { cn, fmtDateTime, fmtPlainDate, fmtTime, fromLocalInput, todayISO, tzParts } from '../lib/utils'
import { Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, ErrorState, Input, PageHeader, Skeleton, Tabs } from '../components/ui/primitives'
import { RoomState } from '../components/status'
import { BookingDetail, BookingDialog, FacilityList, RoomForm, Timeline, useCancelBooking } from '../components/rooms'
import { assetUrl } from '../lib/api'

const shift = (iso, d) => { const [y, m, dd] = iso.split('-').map(Number); return new Date(Date.UTC(y, m - 1, dd + d)).toISOString().slice(0, 10) }

export default function Rooms() {
  const { user } = useAuth()
  const admin = user.role === 'admin'
  const canBook = admin || user.role === 'trainer'
  const navigate = useNavigate()
  const rooms = useApi('/api/rooms', { interval: 30000 })
  const [view, setView] = useState('rooms')
  const [date, setDate] = useState(todayISO())
  const weekStart = useMemo(() => { const d = new Date(date + 'T00:00:00Z'); return shift(date, -((d.getUTCDay() + 6) % 7)) }, [date])
  const range = view === 'week' ? { start: `${weekStart}T00:00`, end: `${shift(weekStart, 7)}T00:00` } : { start: `${date}T00:00`, end: `${shift(date, 1)}T00:00` }
  const bookings = useApi('/api/rooms/bookings', { params: range, interval: 30000 })
  const [booking, setBooking] = useState(null) // initial values for dialog
  const [roomEdit, setRoomEdit] = useState(null)
  const [selected, setSelected] = useState(null)

  const refresh = () => { rooms.reload(true); bookings.reload(true) }
  const cancel = useCancelBooking(() => { setSelected(null); refresh() })

  if (rooms.error) return <ErrorState error={rooms.error} onRetry={rooms.reload} />
  const list = rooms.data || []

  return (
    <>
      <PageHeader title="Meeting rooms" description={admin ? 'Live availability from the booking schedule. Scan a door QR to open a room directly.' : canBook ? 'Live availability. Book a free room for training sessions, assessments, workshops and meetings.' : 'Live availability. Rooms are booked by administrators and trainers.'}
        actions={canBook && <>{!admin && <Button variant="secondary" icon={ListChecks} onClick={() => navigate('/bookings')}>My bookings</Button>}{admin && <Button variant="secondary" icon={Plus} onClick={() => setRoomEdit({})}>Add room</Button>}<Button icon={CalendarPlus} onClick={() => setBooking({})} disabled={!list.length}>New booking</Button></>} />

      {canBook && <AIRoomFinder onBook={(init) => setBooking(init)} />}

      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <Tabs value={view} onChange={setView} items={[{ value: 'rooms', label: 'Rooms', icon: LayoutGrid }, { value: 'timeline', label: 'Timeline', icon: CalendarDays }, { value: 'week', label: 'Week', icon: CalendarDays }]} />
        {view !== 'rooms' && (
          <div className="flex items-center gap-1.5">
            <Button variant="secondary" size="icon-sm" onClick={() => setDate(shift(date, view === 'week' ? -7 : -1))} aria-label="Previous"><ChevronLeft className="size-4" /></Button>
            <Input type="date" value={date} onChange={(e) => e.target.value && setDate(e.target.value)} className="h-8 w-40" />
            <Button variant="secondary" size="icon-sm" onClick={() => setDate(shift(date, view === 'week' ? 7 : 1))} aria-label="Next"><ChevronRight className="size-4" /></Button>
            <Button variant="ghost" size="sm" onClick={() => setDate(todayISO())}>Today</Button>
          </div>
        )}
      </div>

      {view === 'rooms' && (
        rooms.loading && !rooms.data ? <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{[...Array(3)].map((_, i) => <Skeleton key={i} className="h-64" />)}</div> :
        list.length === 0 ? <Card><EmptyState icon={DoorOpen} title="No meeting rooms" action={admin && <Button onClick={() => setRoomEdit({})}>Add room</Button>} /></Card> : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {list.map((r, i) => (
              <motion.div key={r.id} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.04 }}>
                <Card className="group overflow-hidden transition hover:shadow-pop">
                  <Link to={`/rooms/${r.id}`} className="block">
                    <div className="relative h-32 bg-gradient-to-br from-navy-800 to-navy-950">
                      {r.image_url ? <img src={assetUrl(r.image_url)} alt="" className="size-full object-cover opacity-90 transition group-hover:scale-[1.02]" /> : <DoorOpen className="absolute bottom-4 right-4 size-14 text-white/10" />}
                      <div className="absolute left-3 top-3"><RoomState state={r.status.state} /></div>
                    </div>
                  </Link>
                  <CardBody className="space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <Link to={`/rooms/${r.id}`}><p className="font-semibold hover:underline">{r.name}</p><p className="text-xs text-muted">Room {r.room_number} · Floor {r.floor || '—'}</p></Link>
                      <span className="flex items-center gap-1 text-xs text-muted"><Users className="size-3.5" />{r.capacity}</span>
                    </div>
                    <FacilityList items={r.facilities} />
                    <div className="rounded-lg bg-subtle px-3 py-2 text-xs">
                      {r.status.current_booking ? <p><b>Now:</b> {r.status.current_booking.purpose} · until {fmtTime(r.status.current_booking.end_at)}</p>
                        : r.status.next_booking ? <p><b>Next:</b> {r.status.next_booking.purpose} · {fmtDateTime(r.status.next_booking.start_at)}</p> : <p className="text-muted">No upcoming bookings</p>}
                      {r.status.state === 'occupied' && <p className="mt-0.5 text-muted">Free from {fmtTime(r.status.next_available_at)}</p>}
                    </div>
                    {canBook && (
                      <div className="flex gap-2">
                        <Button size="sm" className="flex-1" icon={CalendarPlus} onClick={() => setBooking({ room_id: r.id })}>Book</Button>
                        {admin && <Button size="sm" variant="secondary" icon={Pencil} onClick={() => setRoomEdit(r)}>Edit</Button>}
                      </div>
                    )}
                  </CardBody>
                </Card>
              </motion.div>
            ))}
          </div>
        )
      )}

      {view === 'timeline' && (
        <Card>
          <CardHeader title={fmtPlainDate(date, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })} description={canBook ? 'Click an empty slot to book it · click a booking for details' : 'Click a booking for details'} />
          <CardBody>{!bookings.data ? <Skeleton className="h-60" /> : (
            <Timeline rooms={list} bookings={bookings.data} date={date} onBooking={setSelected}
              onSlot={canBook ? (r, h) => { const hh = String(Math.floor(h)).padStart(2, '0'); const mm = h % 1 ? '30' : '00'; const s = fromLocalInput(`${date}T${hh}:${mm}`); setBooking({ room_id: r.id, start_at: s.toISOString(), end_at: new Date(s.getTime() + 3600e3).toISOString() }) } : undefined} />
          )}</CardBody>
        </Card>
      )}

      {view === 'week' && (
        <Card className="overflow-hidden">
          <div className="grid grid-cols-1 divide-y divide-line md:grid-cols-7 md:divide-x md:divide-y-0">
            {[...Array(7)].map((_, i) => {
              const day = shift(weekStart, i)
              const items = (bookings.data || []).filter((b) => { const p = tzParts(b.start_at); return `${p.year}-${p.month}-${p.day}` === day })
              const today = day === todayISO()
              return (
                <div key={day} className="min-h-[220px] p-2.5">
                  <p className={cn('mb-2 text-xs font-medium', today ? 'text-brand-600' : 'text-muted')}>{fmtPlainDate(day, { weekday: 'short', day: 'numeric' })}{today && ' · Today'}</p>
                  <div className="space-y-1.5">
                    {items.map((b) => (
                      <button key={b.id} onClick={() => setSelected(b)} className="w-full rounded-md border-l-[3px] border-brand-600 bg-brand-50 px-2 py-1.5 text-left text-[11.5px] transition hover:bg-brand-100 dark:bg-brand-500/10 dark:hover:bg-brand-500/20">
                        <p className="font-semibold tabular">{fmtTime(b.start_at)}</p><p className="truncate">{b.purpose}</p><p className="truncate text-muted">{b.room_name}</p>
                      </button>
                    ))}
                    {bookings.data && !items.length && <p className="text-[11px] text-faint">No bookings</p>}
                  </div>
                </div>
              )
            })}
          </div>
        </Card>
      )}

      <BookingDetail booking={selected} onClose={() => setSelected(null)} onEdit={(b) => { setSelected(null); setBooking(b) }} onCancel={cancel} />
      <BookingDialog open={!!booking} initial={booking} rooms={list} onClose={() => setBooking(null)} onSaved={() => { setBooking(null); refresh() }} />
      <RoomForm open={!!roomEdit} room={roomEdit?.id ? roomEdit : null} onClose={() => setRoomEdit(null)} onSaved={() => { setRoomEdit(null); refresh() }} />
    </>
  )
}

export function AIRoomFinder({ onBook, compact }) {
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState(null)
  const find = async (text = q) => {
    if (text.trim().length < 5) return
    setBusy(true)
    setRes(null)
    try { setRes(await api('/api/rooms/ai/find', { method: 'POST', body: { query: text } })) } catch (e) { toast.error('AI room search failed', { description: e.message }) } finally { setBusy(false) }
  }
  const it = res?.interpretation
  return (
    <Card className={cn('mb-4 overflow-hidden', compact && 'mb-0')}>
      <CardBody className="space-y-3">
        <div className="flex items-center gap-2"><Sparkles className="size-4 text-brand-600" /><p className="text-[13.5px] font-semibold">AI meeting assistant</p><span className="text-xs text-muted">Describe what you need — suggestions use real availability</span></div>
        <form onSubmit={(e) => { e.preventDefault(); find() }} className="flex gap-2">
          <Input icon={Search} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find an available room for 10 people tomorrow from 2 PM to 3 PM" />
          <Button type="submit" icon={Bot} loading={busy} disabled={q.trim().length < 5}>Find</Button>
        </form>
        {res && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-3">
            <div className="flex flex-wrap gap-1.5 text-xs">
              <Badge tone="brand">{fmtPlainDate(it.date, { weekday: 'short', day: 'numeric', month: 'short' })}</Badge>
              <Badge tone="brand">{it.start_time} – {it.end_time}</Badge>
              <Badge tone="brand">{it.attendees} people</Badge>
              {it.facilities.map((f) => <Badge key={f} tone="violet">{f}</Badge>)}
              <Badge>{res.provider} · {res.model}</Badge>
            </div>
            {res.in_past && <Callout tone="amber">That time is in the past. Adjust your request.</Callout>}
            {res.suggestions.length === 0 ? <Callout tone="gray">No room is free for that slot{it.facilities.length ? ' with those facilities' : ''}.{res.without_facilities.length > 0 && ` ${res.without_facilities.length} room(s) are free without the requested facilities.`}</Callout> : (
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {res.suggestions.map((r) => (
                  <div key={r.id} className="flex items-center justify-between gap-2 rounded-xl border border-line p-3">
                    <div className="min-w-0"><p className="truncate text-[13px] font-semibold">{r.name}</p><p className="text-xs text-muted">{r.capacity} seats · Floor {r.floor}</p></div>
                    <Button size="sm" disabled={res.in_past} onClick={() => onBook({ room_id: r.id, start_at: it.start_at, end_at: it.end_at, attendees: it.attendees, purpose: it.purpose || '' })}>Book</Button>
                  </div>
                ))}
              </div>
            )}
            <p className="text-xs text-faint">AI only interprets your request. Availability comes from the database and the booking is created only after you confirm.</p>
          </motion.div>
        )}
      </CardBody>
    </Card>
  )
}
