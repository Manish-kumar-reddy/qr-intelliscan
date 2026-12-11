import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { toast } from 'sonner'
import { Clock, DoorClosed, DoorOpen, Download, FileText, LogIn, LogOut, Maximize2, RefreshCw, StopCircle, Ticket, X } from 'lucide-react'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { fmtDateTime, fmtTime, fmtDay } from '../lib/utils'
import { Badge, Button, Callout, ErrorState, Skeleton } from './ui/primitives'
import { Dialog, useConfirm } from './ui/dialog'
import { BrandLogo } from './Brand'

export const TICKET_STATE = {
  not_started: { label: 'Valid · not started yet', tone: 'brand' },
  active: { label: 'Valid now', tone: 'green' },
  expired: { label: 'Expired', tone: 'gray' },
  ended_early: { label: 'Ended early', tone: 'gray' },
  cancelled: { label: 'Cancelled', tone: 'red' },
}

/** Live countdown against the SERVER clock (offset measured when the ticket was loaded), never the device clock alone. */
export function useServerCountdown(serverNow, target) {
  const [now, setNow] = useState(() => Date.now())
  const [offset] = useState(() => (serverNow ? new Date(serverNow).getTime() - Date.now() : 0))
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t) }, [])
  return target ? Math.max(0, Math.floor((new Date(target).getTime() - (now + offset)) / 1000)) : 0
}

export function fmtDuration(s) {
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60
  return h ? `${h} h ${String(m).padStart(2, '0')} m` : `${m}:${String(sec).padStart(2, '0')}`
}

export function useEndEarly(onDone) {
  const confirm = useConfirm()
  return (b) => confirm({
    title: 'End this meeting now?', danger: true, confirmLabel: 'End meeting',
    description: `“${b.purpose}” in ${b.room_name}. The room is released immediately and the QR ticket stops working. This cannot be undone.`,
    action: async () => {
      try { const r = await api(`/api/rooms/bookings/${b.id}/end`, { method: 'POST' }); toast.success('Meeting ended', { description: `${b.room_name} is free again.` }); onDone?.(r) } catch (e) { toast.error(e.message); throw e }
    },
  })
}

/** "View QR Ticket": branding, room, owner, purpose, slot, the QR, validity with a live countdown, downloads, history. */
export function TicketDialog({ bookingId, onClose, onChanged }) {
  const t = useApi(bookingId ? `/api/room-entry/bookings/${bookingId}/ticket` : null, { enabled: !!bookingId, interval: 30000 })
  const [full, setFull] = useState(false)
  const confirm = useConfirm()
  const endEarly = useEndEarly(() => { t.reload(true); onChanged?.() })
  const d = t.data
  const b = d?.booking
  const st = TICKET_STATE[d?.state] || TICKET_STATE.expired

  const reissue = () => confirm({
    title: 'Reissue this ticket?', confirmLabel: 'Reissue',
    description: 'A new QR is created. Every earlier copy (screenshots, prints, forwarded images) stops working immediately.',
    action: async () => { try { const r = await api(`/api/room-entry/bookings/${bookingId}/ticket/reissue`, { method: 'POST' }); t.setData(r); toast.success('New ticket issued') } catch (e) { toast.error(e.message); throw e } },
  })
  const file = (fmt) => download(`/api/room-entry/bookings/${bookingId}/ticket.${fmt}`, `room-ticket-${bookingId}.${fmt}`).catch((e) => toast.error(e.message))

  return (
    <Dialog open={!!bookingId} onClose={onClose} title="Meeting room ticket" icon={Ticket} size="md"
      footer={d?.qr ? <>
        <Button variant="ghost" size="sm" icon={RefreshCw} onClick={reissue} data-testid="ticket-reissue">Reissue</Button>
        <Button variant="secondary" size="sm" icon={Download} onClick={() => file('png')} data-testid="ticket-png">PNG</Button>
        <Button variant="secondary" size="sm" icon={FileText} onClick={() => file('pdf')} data-testid="ticket-pdf">Print PDF</Button>
        {b?.can_end_early && <Button variant="danger" size="sm" icon={StopCircle} onClick={() => endEarly(b)} data-testid="ticket-end-early">End meeting early</Button>}
      </> : null}>
      {t.error ? <ErrorState error={t.error} onRetry={t.reload} /> : !d ? <Skeleton className="h-96" /> : (
        <div data-testid="ticket-dialog" data-state={d.state}>
          <div className="overflow-hidden rounded-2xl border border-line">
            <div className="flex items-center justify-between gap-3 bg-navy-950 px-4 py-3 text-white">
              <BrandLogo variant="dark" className="h-7" />
              <span className="text-[11px] font-semibold uppercase tracking-wider text-indigo-200">Room ticket</span>
            </div>
            <div className="space-y-3 p-4">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-lg font-semibold" data-testid="ticket-room">{b.room_name}</p>
                  <p className="text-[13px] text-muted">Room {b.room_number}</p>
                </div>
                <span data-testid="ticket-state"><Badge tone={st.tone} dot>{st.label}</Badge></span>
              </div>
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-[13px]">
                <dt className="text-muted">Date</dt><dd className="font-medium">{fmtDay(b.start_at)}</dd>
                <dt className="text-muted">Time</dt><dd className="font-medium tabular">{fmtTime(b.start_at)} – {fmtTime(b.end_at)} IST</dd>
                <dt className="text-muted">Purpose</dt><dd className="font-medium">{b.purpose}</dd>
                <dt className="text-muted">Booked by</dt><dd className="font-medium">{b.booked_by}</dd>
                <dt className="text-muted">Booking</dt><dd className="font-medium">#{b.id}</dd>
              </dl>
              {d.qr ? (
                <>
                  <button type="button" onClick={() => setFull(true)} className="group relative mx-auto block rounded-2xl bg-white p-3 ring-1 ring-line" aria-label="Show the QR full screen" data-testid="ticket-qr">
                    <img src={d.qr} alt="Booking ticket QR code" className="size-56 [image-rendering:pixelated]" draggable={false} />
                    <span className="absolute bottom-2 right-2 grid size-8 place-items-center rounded-full bg-navy-950/80 text-white opacity-80 group-hover:opacity-100"><Maximize2 className="size-4" /></span>
                  </button>
                  <Countdown d={d} />
                </>
              ) : (
                <Callout tone="gray" icon={DoorClosed} title="This ticket no longer opens the room">
                  {d.state === 'ended_early' ? `The meeting was ended early at ${fmtTime(d.ended_early_at)} and the room was released.` : d.state === 'cancelled' ? 'The booking was cancelled.' : 'The booking time is over.'}
                </Callout>
              )}
            </div>
          </div>
          <p className="mt-3 text-[12px] text-muted">The QR contains only a random code, no personal details. It works only during the booked time, at this room, and can be shown again after a break. Leaving the room never needs the ticket. The door operator checks the booking owner's identity.</p>
          <History items={d.history} />
          {full && d.qr && <FullQr d={d} onClose={() => setFull(false)} />}
        </div>
      )}
    </Dialog>
  )
}

function Countdown({ d }) {
  const b = d.booking
  const startsIn = useServerCountdown(d.server_now, b.start_at)
  const left = useServerCountdown(d.server_now, b.end_at)
  const live = d.state === 'active' || (d.state === 'not_started' && startsIn === 0)
  return (
    <p className="flex items-center justify-center gap-1.5 text-center text-[13px] font-medium tabular" data-testid="ticket-countdown">
      <Clock className="size-4 text-muted" />
      {live ? (left > 0 ? `${fmtDuration(left)} remaining` : 'Booking time is over') : `Starts in ${fmtDuration(startsIn)}`}
    </p>
  )
}

function FullQr({ d, onClose }) {
  useEffect(() => {
    const k = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', k)
    return () => document.removeEventListener('keydown', k)
  }, [onClose])
  return createPortal(
    <div className="fixed inset-0 z-[300] flex flex-col items-center justify-center gap-4 bg-white p-6 text-navy-950" data-testid="ticket-fullscreen" onClick={onClose}>
      <button type="button" className="absolute right-4 top-4 grid size-11 place-items-center rounded-full bg-navy-950/10" aria-label="Close"><X className="size-5" /></button>
      <p className="text-lg font-semibold">{d.booking.room_name} · Room {d.booking.room_number}</p>
      <img src={d.qr} alt="Booking ticket QR code" className="aspect-square w-[min(86vw,70vh)] [image-rendering:pixelated]" />
      <p className="text-sm tabular">{fmtTime(d.booking.start_at)} – {fmtTime(d.booking.end_at)} IST · turn the screen brightness up</p>
    </div>,
    document.body,
  )
}

function History({ items = [] }) {
  const entries = items.filter((i) => i.kind === 'entry')
  const exits = items.filter((i) => i.kind === 'exit')
  return (
    <div className="mt-4" data-testid="ticket-history">
      <p className="text-[13px] font-semibold">Door history</p>
      <p className="text-[12px] text-muted">{entries.filter((e) => e.result === 'granted').length} entries granted · {entries.filter((e) => e.result === 'denied').length} denied · {exits.length} exits recorded. A verified entry is not proof that anyone is inside the room.</p>
      {items.length === 0 ? <p className="mt-2 text-[12px] text-faint">No scans yet.</p> : (
        <ul className="mt-2 max-h-48 space-y-1 overflow-y-auto pr-1 scrollbar-thin">
          {items.map((i) => (
            <li key={i.id} className="flex items-center gap-2 rounded-lg bg-subtle/60 px-2.5 py-1.5 text-[12.5px]">
              {i.kind === 'exit' ? <LogOut className="size-3.5 text-muted" /> : i.kind === 'reissue' ? <RefreshCw className="size-3.5 text-muted" /> : <LogIn className={`size-3.5 ${i.result === 'granted' ? 'text-emerald-600' : 'text-rose-600'}`} />}
              <span className="tabular text-muted">{fmtDateTime(i.at)}</span>
              <span className="min-w-0 flex-1 truncate font-medium">{i.kind === 'entry' ? (i.result === 'granted' ? 'Entry granted' : `Denied · ${i.reason_label}`) : i.reason_label}</span>
              {i.operator && <span className="hidden text-muted sm:inline">{i.operator}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** Read-only view of a scanned ticket (general scanner / link). No entry is granted here. */
export function TicketInfo({ data }) {
  const st = TICKET_STATE[data.state] || TICKET_STATE.expired
  return (
    <div className="space-y-3" data-testid="ticket-info" data-state={data.state}>
      <div className="flex items-start justify-between gap-3">
        <div><p className="text-lg font-semibold">{data.room.name}</p><p className="text-[13px] text-muted">Room {data.room.room_number}{data.room.floor ? ` · Floor ${data.room.floor}` : ''}</p></div>
        <Badge tone={st.tone} dot>{st.label}</Badge>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-[13px]">
        <dt className="text-muted">Date</dt><dd className="font-medium">{fmtDay(data.start_at)}</dd>
        <dt className="text-muted">Time</dt><dd className="font-medium tabular">{fmtTime(data.start_at)} – {fmtTime(data.end_at)} IST</dd>
        {data.purpose && <><dt className="text-muted">Purpose</dt><dd className="font-medium">{data.purpose}</dd></>}
        {data.owner && <><dt className="text-muted">Booked by</dt><dd className="font-medium">{data.owner.name}</dd></>}
        {data.booking_id && <><dt className="text-muted">Booking</dt><dd className="font-medium">#{data.booking_id}</dd></>}
      </dl>
      <Callout tone="brand" icon={DoorOpen} title="Viewing only">Scanning a ticket here does not grant entry. Entry is checked by a room operator with the Room Entry scanner.</Callout>
    </div>
  )
}

