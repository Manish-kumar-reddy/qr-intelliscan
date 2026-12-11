import { useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { CheckCircle2, ClipboardList, Download, Keyboard, LogIn, LogOut, ScanLine, ShieldAlert, ShieldCheck, Users, XCircle } from 'lucide-react'
import { api, download } from '../lib/api'
import { useApi } from '../lib/hooks'
import { useAuth } from '../lib/auth'
import { cn, fmtDateTime, fmtTime, roleLabel, todayISO } from '../lib/utils'
import { Avatar, Badge, Button, Callout, Card, CardBody, CardHeader, EmptyState, ErrorState, Field, Input, PageHeader, Select, Skeleton, Tabs } from '../components/ui/primitives'
import { DataTable } from '../components/ui/table'
import { LensScanner } from '../components/LensScanner'
import { fmtDuration } from '../components/tickets'

/** Door operator console: pick the room, then scan booking tickets (camera or USB / Bluetooth scanner). */
export default function RoomEntry() {
  const access = useApi('/api/room-entry/access')
  const [tab, setTab] = useState('scan')
  if (access.error) return <ErrorState error={access.error} onRetry={access.reload} />
  if (!access.data) return <Skeleton className="h-96" />
  if (!access.data.can_operate) return <EmptyState icon={ShieldAlert} title="Room entry is for door operators" description="Administrators, trainers and users an administrator assigned as room operators can verify booking tickets." />
  return (
    <>
      <PageHeader title="Room Entry" description="Verify meeting-room booking tickets at the door. Every scan is checked on the server against the current booking and the server clock." />
      <Tabs value={tab} onChange={setTab} className="mb-4" items={[
        { value: 'scan', label: 'Scanner', icon: ScanLine },
        { value: 'log', label: 'Entry log', icon: ClipboardList },
        ...(access.data.can_manage ? [{ value: 'operators', label: 'Operators', icon: Users }] : []),
      ]} />
      {tab === 'scan' && <Scanner rooms={access.data.rooms} />}
      {tab === 'log' && <Log rooms={access.data.rooms} />}
      {tab === 'operators' && <Operators />}
    </>
  )
}

function toResult(r) {
  if (r.kind === 'exit') return { ...r, ok: true, title: 'Exit recorded', message: r.booking ? `${r.booking.purpose} · ${r.owner?.name || ''}` : 'Recorded without a ticket', details: [] }
  const details = []
  if (r.owner) details.push(['Owner', `${r.owner.name} (${roleLabel[r.owner.role] || r.owner.role})`])
  if (r.room) details.push(['Room', `${r.room.name} · ${r.room.room_number}`])
  details.push(['Verified', fmtTime(r.verified_at)])
  if (r.granted && r.booking) {
    details.push(['Ends', `${fmtTime(r.booking.end_at)} IST`])
    details.push(['Remaining', fmtDuration(r.booking.remaining_s)])
  }
  const message = r.granted ? (r.duplicate ? 'Already verified a moment ago' : r.booking?.purpose || '') : `${r.reason_label}. ${r.message || ''}`.trim()
  return { ...r, ok: r.granted, title: r.granted ? 'Access granted' : 'Access denied', message, details }
}

function Scanner({ rooms }) {
  const [roomId, setRoomId] = useState(() => {
    const saved = Number(localStorage.getItem('qris-entry-room'))
    return rooms.some((r) => r.id === saved) ? saved : rooms.find((r) => r.is_active)?.id || rooms[0]?.id || ''
  })
  const [mode, setMode] = useState('entry')
  const [open, setOpen] = useState(false)
  const [last, setLast] = useState(null)
  const [recent, setRecent] = useState([])
  const [wedge, setWedge] = useState('')
  const busy = useRef(false)
  const clearT = useRef(null)
  const room = rooms.find((r) => r.id === Number(roomId))
  useEffect(() => { if (roomId) localStorage.setItem('qris-entry-room', String(roomId)) }, [roomId])

  const show = (res) => {
    setLast(res)
    clearTimeout(clearT.current)
    clearT.current = setTimeout(() => setLast(null), res.ok ? 5000 : 7000)
    if (!res.duplicate) setRecent((x) => [res, ...x].slice(0, 30))
  }

  const process = async (payload, source) => {
    if (!room) return { ok: false, title: 'Choose a room first', message: '' }
    try {
      const r = mode === 'exit'
        ? await api('/api/room-entry/exit', { method: 'POST', body: { room_id: room.id, payload, source } })
        : await api('/api/room-entry/verify', { method: 'POST', body: { room_id: room.id, payload, source } })
      const res = toResult(r)
      show(res)
      return res
    } catch (e) {
      const res = { ok: false, title: 'Not verified', message: e.status === 0 || !e.status ? 'No connection to the server. Entry cannot be verified offline.' : e.message, details: [] }
      show(res)
      return res
    }
  }

  const submitWedge = async (e) => {
    e.preventDefault()
    const v = wedge.trim()
    setWedge('')
    if (!v || busy.current) return
    busy.current = true
    try { await process(v, 'scanner') } finally { busy.current = false }
  }

  const exitFor = async (res) => {
    try {
      const r = await api('/api/room-entry/exit', { method: 'POST', body: { room_id: res.room?.id || room.id, booking_id: res.booking?.id, source: 'manual' } })
      show(toResult(r)); toast.success('Exit recorded')
    } catch (e) { toast.error(e.message) }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
      <div className="space-y-4">
        <Card>
          <CardBody className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Room at this door">
                <Select value={roomId} onChange={(e) => setRoomId(Number(e.target.value))} data-testid="entry-room">
                  {rooms.map((r) => <option key={r.id} value={r.id}>{r.name} · Room {r.room_number}{r.is_active ? '' : ' (unavailable)'}</option>)}
                </Select>
              </Field>
              <Field label="Mode">
                <div className="grid grid-cols-2 gap-1 rounded-lg bg-subtle p-1" role="radiogroup">
                  {[['entry', 'Entry', LogIn], ['exit', 'Record exit', LogOut]].map(([v, l, I]) => (
                    <button key={v} type="button" role="radio" aria-checked={mode === v} onClick={() => setMode(v)} data-testid={`entry-mode-${v}`}
                      className={cn('flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-medium', mode === v ? 'bg-surface shadow-sm' : 'text-muted')}><I className="size-4" />{l}</button>
                  ))}
                </div>
              </Field>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button icon={ScanLine} onClick={() => setOpen(true)} disabled={!room} data-testid="entry-open-camera">Start camera scanner</Button>
              <Button variant="secondary" icon={LogOut} disabled={!room} title="Exits never need a ticket" data-testid="entry-exit-noticket"
                onClick={() => api('/api/room-entry/exit', { method: 'POST', body: { room_id: room.id, source: 'manual' } }).then((r) => show(toResult(r))).catch((er) => toast.error(er.message))}>Record exit without ticket</Button>
            </div>
            <form onSubmit={submitWedge}>
              <div className="flex items-end gap-2">
                <Field label="USB / Bluetooth scanner" className="flex-1">
                  <Input icon={Keyboard} value={wedge} onChange={(e) => setWedge(e.target.value)} placeholder="Waiting for scanner input…" autoComplete="off" data-testid="entry-wedge" />
                </Field>
                <Button type="submit" variant="secondary">Verify</Button>
              </div>
              <p className="mt-1.5 text-[12px] text-muted">Click the box, then scan. The scanner types the ticket and presses Enter.</p>
            </form>
          </CardBody>
        </Card>
        <ResultPanel res={last} room={room} mode={mode} />
        <Callout tone="gray" icon={ShieldCheck} title="Digital authorisation only">
          A green result means the ticket is valid for this room right now. It does not unlock any door, it does not prove who is holding the ticket (compare the owner shown) and it is not proof that anyone is inside. Leaving never needs a ticket, and emergency exits must never depend on this system.
        </Callout>
      </div>
      <Card>
        <CardHeader title="Recent scans" description="This session at this device" />
        <CardBody className="pt-0">
          {recent.length === 0 ? <p className="text-[13px] text-muted">No scans yet.</p> : (
            <ul className="space-y-1.5" data-testid="entry-recent">
              {recent.map((r, i) => (
                <li key={`${r.id}-${i}`} className="flex items-center gap-2 rounded-lg bg-subtle/60 px-2.5 py-2 text-[13px]">
                  {r.kind === 'exit' ? <LogOut className="size-4 text-muted" /> : r.ok ? <CheckCircle2 className="size-4 text-emerald-600" /> : <XCircle className="size-4 text-rose-600" />}
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">{r.kind === 'exit' ? 'Exit recorded' : r.ok ? (r.owner?.name || 'Access granted') : r.reason_label || r.title}</p>
                    <p className="text-[11.5px] text-muted">{fmtTime(r.verified_at)}{r.room ? ` · ${r.room.name}` : ''}</p>
                  </div>
                  {r.kind === 'entry' && r.ok && r.booking && <Button variant="ghost" size="sm" icon={LogOut} onClick={() => exitFor(r)} data-testid="entry-record-exit">Exit</Button>}
                </li>
              ))}
            </ul>
          )}
        </CardBody>
      </Card>
      <LensScanner open={open} intent="room_entry" title={room ? `${mode === 'exit' ? 'Record exit' : 'Room entry'} · ${room.name}` : 'Room entry'}
        onClose={() => setOpen(false)} onSelect={(payload) => process(payload, 'camera')} />
    </div>
  )
}

function ResultPanel({ res, room, mode }) {
  if (!res) {
    return (
      <div className="grid min-h-48 place-items-center rounded-2xl border-2 border-dashed border-line p-6 text-center" data-testid="entry-ready">
        <div><ScanLine className="mx-auto size-10 text-faint" /><p className="mt-2 font-semibold">Ready</p>
          <p className="text-[13px] text-muted">{room ? `${mode === 'exit' ? 'Recording exits' : 'Checking tickets'} for ${room.name} · Room ${room.room_number}` : 'Choose a room'}</p></div>
      </div>
    )
  }
  const ok = res.ok
  return (
    <div className={cn('rounded-2xl p-6 text-white shadow-pop', res.kind === 'exit' ? 'bg-navy-800' : ok ? 'bg-emerald-600' : 'bg-rose-600')} data-testid="entry-result" data-granted={ok ? 'true' : 'false'} data-reason={res.reason || ''}>
      <div className="flex items-start gap-4">
        <div className="grid size-16 shrink-0 place-items-center rounded-full bg-white/20">{ok ? <CheckCircle2 className="size-10" /> : <XCircle className="size-10" />}</div>
        <div className="min-w-0 flex-1">
          <p className="text-2xl font-bold">{res.title}</p>
          {res.message && <p className="mt-0.5 text-[14px] text-white/90">{res.message}</p>}
          {res.owner && res.kind !== 'exit' && (
            <div className="mt-4 flex items-center gap-3 rounded-xl bg-white/15 p-3">
              <Avatar name={res.owner.name} src={res.owner.photo_url} size={48} />
              <div className="min-w-0">
                <p className="truncate font-semibold">{res.owner.name}</p>
                <p className="text-[12px] text-white/80">{roleLabel[res.owner.role] || res.owner.role}{res.owner.employee_code ? ` · ${res.owner.employee_code}` : ''}{res.owner.organizer ? ` · organiser ${res.owner.organizer}` : ''}</p>
              </div>
            </div>
          )}
          {res.details?.length > 0 && <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-[13px] sm:grid-cols-3">
            {res.details.map(([k, v]) => <div key={k}><dt className="text-white/70">{k}</dt><dd className="font-semibold">{v}</dd></div>)}
          </dl>}
        </div>
      </div>
    </div>
  )
}

function Log({ rooms }) {
  const [f, setF] = useState({ date_from: todayISO(), date_to: todayISO(), room_id: '', result: '', kind: '' })
  const params = useMemo(() => f, [f])
  const list = useApi('/api/room-entry/logs', { params, interval: 15000 })
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  if (list.error) return <ErrorState error={list.error} onRetry={list.reload} />
  const columns = [
    { key: 'at', header: 'Time', cell: (i) => <span className="tabular">{fmtDateTime(i.at)}</span> },
    { key: 'kind', header: 'Event', cell: (i) => i.kind === 'entry' ? <Badge tone={i.result === 'granted' ? 'green' : 'red'} dot>{i.result === 'granted' ? 'Granted' : 'Denied'}</Badge> : <Badge tone="gray">{i.kind === 'exit' ? 'Exit' : 'Reissued'}</Badge> },
    { key: 'reason_label', header: 'Reason', cell: (i) => <div className="max-w-[260px]"><p>{i.reason_label}</p>{i.message && i.result !== 'granted' && <p className="truncate text-xs text-muted" title={i.message}>{i.message}</p>}</div> },
    { key: 'room', header: 'Room' },
    { key: 'booking_id', header: 'Booking', cell: (i) => i.booking_id ? `#${i.booking_id}` : '—' },
    { key: 'owner', header: 'Owner', cell: (i) => i.owner || '—' },
    { key: 'operator', header: 'Operator', className: 'hidden lg:table-cell' },
  ]
  return (
    <Card>
      <CardBody className="space-y-3">
        <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
          <Field label="From"><Input type="date" value={f.date_from} onChange={set('date_from')} /></Field>
          <Field label="To"><Input type="date" value={f.date_to} onChange={set('date_to')} /></Field>
          <Field label="Room"><Select value={f.room_id} onChange={set('room_id')}><option value="">All rooms</option>{rooms.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select></Field>
          <Field label="Result"><Select value={f.result} onChange={set('result')} data-testid="log-result"><option value="">All</option><option value="granted">Granted</option><option value="denied">Denied</option><option value="recorded">Recorded</option></Select></Field>
          <Field label="Event"><Select value={f.kind} onChange={set('kind')}><option value="">All</option><option value="entry">Entry</option><option value="exit">Exit</option><option value="reissue">Ticket reissued</option></Select></Field>
          <div className="flex items-end"><Button variant="secondary" icon={Download} className="w-full" data-testid="log-csv"
            onClick={() => download('/api/room-entry/logs.csv', 'room-entry-log.csv', { params: f }).catch((e) => toast.error(e.message))}>CSV</Button></div>
        </div>
        <p className="text-[12px] text-muted">{list.data?.note}</p>
      </CardBody>
      <DataTable rows={list.data?.items || []} loading={list.loading && !list.data} columns={columns} searchKeys={['owner', 'operator', 'room', 'reason_label']} searchPlaceholder="Search the log…"
        initialSort={{ key: 'at', dir: 'desc' }} empty={<EmptyState icon={ClipboardList} title="No scans for these filters" />} />
    </Card>
  )
}

function Operators() {
  const { refresh } = useAuth()
  const ops = useApi('/api/room-entry/operators')
  const [sel, setSel] = useState(null)
  const [saving, setSaving] = useState(false)
  useEffect(() => { if (ops.data && sel === null) setSel(new Set(ops.data.assigned)) }, [ops.data, sel])
  if (ops.error) return <ErrorState error={ops.error} onRetry={ops.reload} />
  if (!ops.data || !sel) return <Skeleton className="h-64" />
  const save = async () => {
    setSaving(true)
    try { const r = await api('/api/room-entry/operators', { method: 'PUT', body: { user_ids: [...sel] } }); ops.setData(r); setSel(new Set(r.assigned)); toast.success('Room operators saved'); refresh?.() } catch (e) { toast.error(e.message) } finally { setSaving(false) }
  }
  return (
    <Card>
      <CardHeader title="Room operators" description={`${ops.data.always} Choose employee or support accounts that may also verify tickets at the door.`} />
      <CardBody className="pt-0">
        {ops.data.candidates.length === 0 ? <p className="text-[13px] text-muted">No employee or support accounts yet.</p> : (
          <ul className="max-h-96 divide-y divide-line overflow-y-auto rounded-xl border border-line">
            {ops.data.candidates.map((u) => (
              <li key={u.id}><label className="flex cursor-pointer items-center gap-3 px-3 py-2 text-[13px]">
                <input type="checkbox" checked={sel.has(u.id)} onChange={(e) => setSel((s) => { const n = new Set(s); if (e.target.checked) n.add(u.id); else n.delete(u.id); return n })} className="size-4 accent-brand-600" />
                <span className="font-medium">{u.name}</span><span className="text-muted">@{u.username} · {roleLabel[u.role] || u.role}</span>
              </label></li>
            ))}
          </ul>
        )}
        <div className="mt-3 flex justify-end"><Button onClick={save} loading={saving} data-testid="operators-save">Save operators</Button></div>
      </CardBody>
    </Card>
  )
}
