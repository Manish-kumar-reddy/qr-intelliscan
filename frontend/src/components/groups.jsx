// Pieces of "Groups & Batches" used on several pages.
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Layers } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useApi } from '../lib/hooks'
import { plural } from '../lib/utils'
import { Dialog } from './ui/dialog'
import { Button, Callout, Field, Select, Skeleton } from './ui/primitives'

/** Bulk action on the employee and intern lists. People without a login account cannot be in a group. */
export function AddToGroupDialog({ open, people, onClose, onDone }) {
  const navigate = useNavigate()
  const groups = useApi('/api/groups', { enabled: open })
  const [gid, setGid] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) { setGid(''); groups.reload(true) } }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  const ids = people.map((p) => p.user_id).filter(Boolean)
  const usable = (groups.data || []).filter((g) => g.status !== 'archived')
  const add = async () => {
    setBusy(true)
    try {
      const r = await api(`/api/groups/${gid}/members`, { method: 'POST', body: { user_ids: ids } })
      toast.success(`${plural(r.added, 'person', 'people')} added to “${r.name}”`, { description: r.already ? `${r.already} already in the group` : undefined })
      onDone(); onClose()
    } catch (e) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <Dialog open={open} onClose={() => !busy && onClose()} title="Add to group" description={plural(people.length, 'person selected', 'people selected')} icon={Layers} size="sm"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!gid || !ids.length} onClick={add} data-testid="add-to-group">Add</Button></>}>
      {!groups.data ? <Skeleton className="h-16" /> : usable.length === 0 ? <div className="space-y-3 text-[13.5px]"><p>There is no group yet.</p><Button onClick={() => navigate('/groups?new=1')}>Create a group</Button></div> : (
        <div className="space-y-3">
          <Field label="Group">{(id) => <Select id={id} value={gid} onChange={(e) => setGid(e.target.value)}><option value="">Choose…</option>{usable.map((g) => <option key={g.id} value={g.id}>{g.name} ({g.members})</option>)}</Select>}</Field>
          {ids.length < people.length && <Callout tone="amber">{plural(people.length - ids.length, 'person has', 'people have')} no login account and cannot be added.</Callout>}
        </div>)}
    </Dialog>
  )
}
