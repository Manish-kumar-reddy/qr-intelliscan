import { useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, CalendarPlus, Camera, Clock, DoorOpen, Plus, X } from 'lucide-react'
import { motion } from 'framer-motion'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { cn, fmtDateTime, fmtPlainDate, fmtTime, fromLocalInput, roleLabel, toLocalInput, tzParts } from '../lib/utils'
import { useApi } from '../lib/hooks'
import { Dialog, useConfirm } from './ui/dialog'
import { Badge, Button, Callout, Card, CardBody, Field, Input, Select, Spinner, Switch } from './ui/primitives'

const defaultStart = () => { const d = new Date(); d.setMinutes(d.getMinutes() < 30 ? 30 : 60, 0, 0); return d }

/** Booking form (admins and trainers).
 * The form is initialised once per opening — background refreshes of the room list never overwrite what the user typed.
 * Overlaps are checked live against the room's schedule, then authoritatively by the server (and a DB trigger). */
export function BookingDialog({ open, onClose, rooms, initial, onSaved }) {
  const [f, setF] = useState({})
  const [busy, setBusy] = useState(false)
  const [conflict, setConflict] = useState(null)
  const editing = initial?.id
  const roomsRef = useRef(rooms)
  roomsRef.current = rooms
  useEffect(() => {
    if (!open) return
    setConflict(null)
    const start = initial?.start_at ? new Date(initial.start_at) : defaultStart()
    const end = initial?.end_at ? new Date(initial.end_at) : new Date(start.getTime() + 3600e3)
    setF({ room_id: String(initial?.room_id || roomsRef.current?.[0]?.id || ''), purpose: initial?.purpose || '', organizer: initial?.organizer || '', attendees: initial?.attendees || '', start_at: toLocalInput(start), end_at: toLocalInput(end) })
  }, [open, initial]) // deliberately not `rooms`: polling must not reset the form
  const room = rooms?.find((r) => r.id === Number(f.room_id))
  const day = (f.start_at || '').slice(0, 10)
  const schedule = useApi('/api/rooms/bookings', { params: { room_id: f.room_id, start: `${day}T00:00`, end: `${day}T23:59` }, enabled: open && !!f.room_id && day.length === 10 })
  const others = (schedule.data || []).filter((b) => b.id !== initial?.id)
  const reqStart = fromLocalInput(f.start_at)?.getTime()
  const reqEnd = fromLocalInput(f.end_at)?.getTime()
  const overlapping = reqStart && reqEnd ? others.filter((b) => new Date(b.start_at).getTime() < reqEnd && new Date(b.end_at).getTime() > reqStart) : []
  const invalidRange = reqStart && reqEnd && reqEnd <= reqStart

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setConflict(null)
    try {
      const body = { ...f, room_id: Number(f.room_id), attendees: f.attendees ? Number(f.attendees) : null, organizer: f.organizer || null }
      const b = editing ? await api(`/api/rooms/bookings/${initial.id}`, { method: 'PUT', body }) : await api('/api/rooms/bookings', { method: 'POST', body })
      toast.success(editing ? 'Booking updated' : 'Booking confirmed', { description: `${b.room_name} · ${fmtDateTime(b.start_at)} – ${fmtTime(b.end_at)} IST` })
      onSaved?.(b)
    } catch (err) {
      if (err.status === 409) { setConflict({ message: err.message, ...err.data }); schedule.reload(true) }
      else toast.error(err.message)
    } finally { setBusy(false) }
  }
  const applySlot = (start_at, end_at, room_id = f.room_id) => { setConflict(null); setF({ ...f, room_id: String(room_id), start_at: toLocalInput(start_at), end_at: toLocalInput(end_at) }) }

  return (
    <Dialog open={open} onClose={onClose} title={editing ? 'Modify booking' : 'Book a meeting room'} description="All times are IST. Availability is verified on the server when you confirm." icon={CalendarPlus}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="book-form" loading={busy} disabled={invalidRange}>{editing ? 'Save changes' : 'Confirm booking'}</Button></>}>
      <form id="book-form" onSubmit={submit} className="space-y-4">
        <Field label="Room" required>{(id) => (
          <Select id={id} value={f.room_id || ''} onChange={(e) => { setConflict(null); setF({ ...f, room_id: e.target.value }) }} required>
            {(rooms || []).map((r) => <option key={r.id} value={r.id}>{r.name} · {r.room_number} · {r.capacity} seats</option>)}
          </Select>)}</Field>
        <Field label="Meeting purpose" required>{(id) => <Input id={id} value={f.purpose || ''} onChange={(e) => setF({ ...f, purpose: e.target.value })} required minLength={2} maxLength={200} placeholder="Sprint planning" />}</Field>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Start (IST)" required>{(id) => <Input id={id} type="datetime-local" step={300} value={f.start_at || ''} onChange={(e) => { setConflict(null); setF({ ...f, start_at: e.target.value }) }} required />}</Field>
          <Field label="End (IST)" required>{(id) => <Input id={id} type="datetime-local" step={300} value={f.end_at || ''} onChange={(e) => { setConflict(null); setF({ ...f, end_at: e.target.value }) }} required />}</Field>
          <Field label="Organizer" hint="Defaults to you">{(id) => <Input id={id} value={f.organizer || ''} onChange={(e) => setF({ ...f, organizer: e.target.value })} />}</Field>
          <Field label="Attendees" hint={room ? `Max ${room.capacity}` : undefined}>{(id) => <Input id={id} type="number" min={1} max={room?.capacity} value={f.attendees || ''} onChange={(e) => setF({ ...f, attendees: e.target.value })} />}</Field>
        </div>
        {invalidRange && <Callout tone="amber" icon={AlertTriangle}>End time must be after the start time.</Callout>}

        {day.length === 10 && room && (
          <div className="rounded-xl border border-line bg-subtle/60 p-3">
            <div className="mb-2 flex items-center justify-between gap-2">
              <p className="text-xs font-medium text-muted">{room.name} · booked times on {fmtPlainDate(day, { weekday: 'short', day: 'numeric', month: 'short' })}</p>
              {!schedule.data ? <Spinner className="size-3.5" /> : !conflict && !invalidRange && (overlapping.length
                ? <Badge tone="red" dot>Overlaps {overlapping.length}</Badge>
                : <Badge tone="green" dot>Slot looks free</Badge>)}
            </div>
            {schedule.data && (others.length === 0 ? <p className="text-xs text-faint">No bookings — the whole day is free.</p> : (
              <div className="flex flex-wrap gap-1.5">
                {others.map((b) => {
                  const clash = overlapping.includes(b)
                  return <span key={b.id} title={`${b.purpose} · ${b.booked_by || ''}`} className={cn('rounded-md px-2 py-1 text-[11.5px] tabular ring-1', clash ? 'bg-rose-50 text-rose-700 ring-rose-200 dark:bg-rose-500/10 dark:text-rose-300 dark:ring-rose-500/30' : 'bg-surface text-muted ring-line')}>{fmtTime(b.start_at)} – {fmtTime(b.end_at)}</span>
                })}
              </div>
            ))}
          </div>
        )}

        {conflict && (
          <Callout tone="red" icon={AlertTriangle} title="That time is already booked">
            {conflict.conflict ? (
              <p>{conflict.conflict.room_name} is reserved <b>{fmtDateTime(conflict.conflict.start_at)} – {fmtTime(conflict.conflict.end_at)} IST</b> for “{conflict.conflict.purpose}”{conflict.conflict.booked_by ? ` (booked by ${conflict.conflict.booked_by})` : ''}.</p>
            ) : <p>{conflict.message}</p>}
            {(conflict.next_available || conflict.alternative_rooms?.length > 0) && (
              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {conflict.next_available && <Button type="button" size="sm" variant="secondary" icon={Clock} onClick={() => applySlot(conflict.next_available.start_at, conflict.next_available.end_at)}>Use next free slot · {fmtDateTime(conflict.next_available.start_at)}</Button>}
                {(conflict.alternative_rooms || []).filter((r) => rooms?.some((x) => x.id === r.id)).map((r) => (
                  <Button key={r.id} type="button" size="sm" variant="secondary" icon={DoorOpen} onClick={() => applySlot(conflict.requested.start_at, conflict.requested.end_at, r.id)}>Same time in {r.name}</Button>
                ))}
              </div>
            )}
          </Callout>
        )}
      </form>
    </Dialog>
  )
}

export function RoomForm({ open, onClose, room, onSaved }) {
  const [f, setF] = useState({})
  const [fac, setFac] = useState('')
  const [img, setImg] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) { setF(room ? { ...room } : { name: '', room_number: '', floor: '', capacity: 6, facilities: [], is_active: true }); setImg(null); setFac('') } }, [open, room])
  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const body = { name: f.name, room_number: f.room_number, floor: f.floor || null, capacity: Number(f.capacity), facilities: f.facilities, is_active: f.is_active }
      let r = room ? await api(`/api/rooms/${room.id}`, { method: 'PUT', body }) : await api('/api/rooms', { method: 'POST', body })
      if (img) { const fd = new FormData(); fd.append('file', img); r = await api(`/api/rooms/${r.id}/image`, { method: 'POST', form: fd }) }
      toast.success(room ? 'Room updated' : 'Room created · door QR generated')
      onSaved(r)
    } catch (err) { toast.error(err.message) } finally { setBusy(false) }
  }
  const addFac = () => { const v = fac.trim(); if (v && !f.facilities.includes(v)) setF({ ...f, facilities: [...f.facilities, v] }); setFac('') }
  return (
    <Dialog open={open} onClose={onClose} side title={room ? 'Edit room' : 'Add meeting room'} description="Each room gets a permanent QR code for its door." icon={DoorOpen}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="room-form" loading={busy}>{room ? 'Save' : 'Create room'}</Button></>}>
      <form id="room-form" onSubmit={submit} className="space-y-4">
        <label className="block cursor-pointer overflow-hidden rounded-xl border border-dashed border-line">
          {img || room?.image_url ? <img src={img ? URL.createObjectURL(img) : room.image_url} alt="" className="h-40 w-full object-cover" /> : <div className="flex h-32 flex-col items-center justify-center gap-1 text-sm text-muted"><Camera className="size-5" />Upload room image</div>}
          <input type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={(e) => setImg(e.target.files?.[0] || null)} />
        </label>
        <Field label="Room name" required>{(id) => <Input id={id} value={f.name || ''} onChange={(e) => setF({ ...f, name: e.target.value })} required />}</Field>
        <div className="grid grid-cols-3 gap-3">
          <Field label="Room no." required>{(id) => <Input id={id} value={f.room_number || ''} onChange={(e) => setF({ ...f, room_number: e.target.value })} required />}</Field>
          <Field label="Floor">{(id) => <Input id={id} value={f.floor || ''} onChange={(e) => setF({ ...f, floor: e.target.value })} />}</Field>
          <Field label="Seats" required>{(id) => <Input id={id} type="number" min={1} value={f.capacity || ''} onChange={(e) => setF({ ...f, capacity: e.target.value })} required />}</Field>
        </div>
        <Field label="Facilities">
          <div className="flex gap-2"><Input value={fac} onChange={(e) => setFac(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addFac() } }} placeholder="Projector, Whiteboard…" /><Button variant="secondary" icon={Plus} onClick={addFac}>Add</Button></div>
          <div className="mt-2 flex flex-wrap gap-1.5">{(f.facilities || []).map((x) => <Badge key={x} tone="brand">{x}<button type="button" onClick={() => setF({ ...f, facilities: f.facilities.filter((y) => y !== x) })}><X className="size-3" /></button></Badge>)}</div>
        </Field>
        <Switch checked={!!f.is_active} onChange={(v) => setF({ ...f, is_active: v })} label="Active" description="Inactive rooms cannot be booked and are hidden from lists." />
      </form>
    </Dialog>
  )
}

/** Day timeline: one row per room, 08:00–20:00 office time. Clicking a free slot starts a booking (admins). */
export function Timeline({ rooms, bookings, date, onSlot, onBooking }) {
  const START = 8, END = 20, span = END - START
  const nowP = tzParts()
  const isToday = `${nowP.year}-${nowP.month}-${nowP.day}` === date
  const nowPos = isToday ? ((Number(nowP.hour) + Number(nowP.minute) / 60 - START) / span) * 100 : null
  const pos = (iso) => { const p = tzParts(iso); const dd = `${p.year}-${p.month}-${p.day}`; const h = dd < date ? START : dd > date ? END : Number(p.hour) + Number(p.minute) / 60; return Math.max(0, Math.min(100, ((h - START) / span) * 100)) }
  const byRoom = useMemo(() => Object.groupBy ? Object.groupBy(bookings || [], (b) => b.room_id) : (bookings || []).reduce((a, b) => ((a[b.room_id] ||= []).push(b), a), {}), [bookings])
  return (
    <div className="scrollbar-thin overflow-x-auto">
      <div className="min-w-[760px]">
        <div className="ml-[170px] grid border-b border-line text-[11px] text-faint" style={{ gridTemplateColumns: `repeat(${span}, 1fr)` }}>
          {[...Array(span)].map((_, i) => <span key={i} className="border-l border-line py-1.5 pl-1.5">{((START + i + 11) % 12) + 1}{START + i < 12 ? 'am' : 'pm'}</span>)}
        </div>
        {rooms.map((r) => (
          <div key={r.id} className="flex border-b border-line last:border-0">
            <div className="w-[170px] shrink-0 py-3 pr-3"><p className="truncate text-[13px] font-medium">{r.name}</p><p className="text-xs text-muted">{r.capacity} seats · Fl {r.floor}</p></div>
            <div className={cn('relative h-[58px] flex-1', onSlot && 'cursor-pointer')} style={{ backgroundImage: `repeating-linear-gradient(90deg, transparent 0, transparent calc(100% / ${span} - 1px), var(--line) calc(100% / ${span} - 1px), var(--line) calc(100% / ${span}))` }}
              onClick={(e) => { if (!onSlot) return; const rect = e.currentTarget.getBoundingClientRect(); const h = START + ((e.clientX - rect.left) / rect.width) * span; onSlot(r, Math.floor(h * 2) / 2) }}>
              {(byRoom[r.id] || []).map((b) => (
                <button key={b.id} onClick={(e) => { e.stopPropagation(); onBooking?.(b) }} title={`${b.purpose} · ${fmtTime(b.start_at)}–${fmtTime(b.end_at)}`}
                  className="absolute inset-y-1.5 overflow-hidden rounded-md border-l-[3px] border-brand-600 bg-brand-100/90 px-2 text-left text-[11.5px] text-brand-900 transition hover:bg-brand-200 dark:bg-brand-500/20 dark:text-brand-100"
                  style={{ left: `${pos(b.start_at)}%`, width: `${Math.max(1.5, pos(b.end_at) - pos(b.start_at))}%` }}>
                  <p className="truncate font-semibold">{b.purpose}</p><p className="truncate opacity-75">{fmtTime(b.start_at)} · {b.organizer || b.booked_by}</p>
                </button>
              ))}
              {nowPos !== null && nowPos >= 0 && nowPos <= 100 && <div className="pointer-events-none absolute inset-y-0 w-0.5 bg-rose-500" style={{ left: `${nowPos}%` }}><span className="absolute -left-[3px] -top-1 size-2 rounded-full bg-rose-500" /></div>}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

export const FacilityList = ({ items = [], max = 4, className }) => (
  <div className={cn('flex flex-wrap gap-1', className)}>
    {items.slice(0, max).map((f) => <Badge key={f}>{f}</Badge>)}
    {items.length > max && <Badge>+{items.length - max}</Badge>}
  </div>
)

/** Confirm-and-cancel flow shared by the room pages and My bookings. */
export function useCancelBooking(onDone) {
  const confirm = useConfirm()
  return (b) => confirm({
    title: 'Cancel this booking?', danger: true, confirmLabel: 'Cancel booking',
    description: `“${b.purpose}” in ${b.room_name}, ${fmtDateTime(b.start_at)} – ${fmtTime(b.end_at)} IST. The slot becomes available immediately.`,
    action: async () => {
      try { await api(`/api/rooms/bookings/${b.id}/cancel`, { method: 'POST' }); toast.success('Booking cancelled', { description: `${b.room_name} is free again for that time.` }); onDone?.(b) } catch (e) { toast.error(e.message); throw e }
    },
  })
}

export function BookingDetail({ booking: b, onClose, onEdit, onCancel }) {
  if (!b) return null
  return (
    <div className="fixed inset-x-0 bottom-0 z-40 p-4 sm:bottom-4 sm:left-auto sm:right-4 sm:w-[380px] sm:p-0">
      <motion.div initial={{ y: 20, opacity: 0 }} animate={{ y: 0, opacity: 1 }}>
        <Card className="shadow-pop">
          <CardBody>
            <div className="flex items-start justify-between gap-2"><div><p className="font-semibold">{b.purpose}</p><p className="text-xs text-muted">{b.room_name}</p></div><Button variant="ghost" size="icon-sm" onClick={onClose}><X className="size-4" /></Button></div>
            <dl className="mt-3 grid grid-cols-2 gap-2 text-[13px]">
              <div><dt className="text-xs text-muted">Start</dt><dd className="font-medium">{fmtDateTime(b.start_at)}</dd></div>
              <div><dt className="text-xs text-muted">End</dt><dd className="font-medium">{fmtTime(b.end_at)}</dd></div>
              <div><dt className="text-xs text-muted">Organizer</dt><dd className="font-medium">{b.organizer || '—'}</dd></div>
              <div><dt className="text-xs text-muted">Booked by</dt><dd className="font-medium">{b.booked_by || '—'}{b.booked_by_role && <span className="ml-1 text-xs font-normal text-muted">· {roleLabel[b.booked_by_role] || b.booked_by_role}</span>}</dd></div>
              {b.attendees && <div><dt className="text-xs text-muted">Attendees</dt><dd className="font-medium">{b.attendees}</dd></div>}
            </dl>
            {b.can_manage && <div className="mt-4 flex justify-end gap-2"><Button size="sm" variant="danger-ghost" onClick={() => onCancel(b)}>Cancel booking</Button><Button size="sm" variant="secondary" onClick={() => onEdit(b)}>Modify</Button></div>}
          </CardBody>
        </Card>
      </motion.div>
    </div>
  )
}

