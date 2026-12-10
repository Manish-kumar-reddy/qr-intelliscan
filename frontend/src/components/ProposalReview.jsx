import { useState } from 'react'
import { motion } from 'framer-motion'
import { AlertTriangle, Check, CheckCircle2, Sparkles, Trash2, X } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { Badge, Button, Callout } from './ui/primitives'

const OP_LABEL = {
  set_field: (o) => `Set ${o.field?.replaceAll('_', ' ')} → “${o.value}”`,
  adjust_reported_headcount: (o) => `Reported headcount ${o.number > 0 ? '+' : ''}${o.number}`,
  set_reported_headcount: (o) => `Reported headcount = ${o.number}`,
  add_branch: (o) => `Add branch · ${o.city}${o.address ? `, ${o.address}` : ''}`,
  remove_branch: (o) => `Remove branch · ${o.city}`,
  add_service: (o) => `Add service · ${o.value}`,
  remove_service: (o) => `Remove service · ${o.value}`,
  add_hiring: (o) => `Hiring · ${o.number} × ${o.role}`,
  remove_hiring: (o) => `Close hiring · ${o.role}`,
}

function Diff({ label, before, after }) {
  const fmt = (v) => (Array.isArray(v) ? v.map((x) => (typeof x === 'string' ? x : x.city || `${x.openings} × ${x.role}`)).join(', ') || '—' : v ?? '—')
  if (JSON.stringify(before) === JSON.stringify(after)) return null
  return (
    <div className="grid grid-cols-[110px_1fr] gap-3 border-b border-line py-2 text-[13px] last:border-0">
      <span className="text-muted">{label}</span>
      <div className="space-y-0.5">
        <p className="text-rose-600 line-through decoration-rose-300 dark:text-rose-400">{fmt(before)}</p>
        <p className="font-medium text-emerald-700 dark:text-emerald-400">{fmt(after)}</p>
      </div>
    </div>
  )
}

/** Shows an AI-prepared company change set with a before/after preview. Nothing is saved until approved. */
export function ProposalReview({ proposal, onDone }) {
  const [ops, setOps] = useState(proposal.operations)
  const [busy, setBusy] = useState(null)
  const edited = ops.length !== proposal.operations.length
  const decided = proposal.status !== 'pending'

  const act = async (kind) => {
    setBusy(kind)
    try {
      if (kind === 'apply') {
        const r = await api(`/api/company/ai/proposals/${proposal.id}/apply`, { method: 'POST', body: edited ? { operations: ops } : {} })
        toast.success('Company information updated', { description: `${r.changes.length} change(s) applied. All employee QR profiles now show the new details.` })
        onDone?.('applied', r.company)
      } else {
        await api(`/api/company/ai/proposals/${proposal.id}/reject`, { method: 'POST' })
        toast('Proposal discarded')
        onDone?.('rejected')
      }
    } catch (e) { toast.error(e.message) } finally { setBusy(null) }
  }

  const b = proposal.before, a = proposal.after
  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="overflow-hidden rounded-xl border border-brand-200 bg-surface dark:border-brand-400/25">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-brand-50/50 px-4 py-3 dark:bg-brand-500/5">
        <div className="flex items-center gap-2">
          <Sparkles className="size-4 text-brand-600 dark:text-brand-400" />
          <p className="text-[13.5px] font-semibold">{proposal.summary}</p>
        </div>
        <div className="flex items-center gap-1.5">
          <Badge tone="gray">{proposal.provider} · {proposal.model}</Badge>
          {decided && <Badge tone={proposal.status === 'applied' ? 'green' : 'gray'}>{proposal.status}</Badge>}
        </div>
      </div>
      <div className="grid gap-4 p-4 lg:grid-cols-2">
        <div>
          <p className="mb-2 text-xs font-medium uppercase tracking-wider text-faint">Structured changes</p>
          <ul className="space-y-1.5">
            {ops.map((o, i) => (
              <li key={i} className="flex items-center justify-between gap-2 rounded-lg border border-line px-3 py-2 text-[13px]">
                <span className="flex items-center gap-2"><Check className="size-3.5 text-emerald-600" />{OP_LABEL[o.op]?.(o) || o.op}</span>
                {!decided && ops.length > 1 && <Button variant="ghost" size="icon-sm" onClick={() => setOps(ops.filter((_, j) => j !== i))} aria-label="Remove change"><Trash2 className="size-3.5" /></Button>}
              </li>
            ))}
          </ul>
          {(proposal.warnings || []).map((w, i) => <Callout key={i} tone="amber" icon={AlertTriangle} className="mt-3">{w}</Callout>)}
          {edited && <p className="mt-2 text-xs text-muted">You removed {proposal.operations.length - ops.length} change(s); the preview reflects the original proposal.</p>}
        </div>
        <div>
          <p className="mb-2 text-xs font-medium uppercase tracking-wider text-faint">Preview</p>
          <div className="rounded-lg border border-line px-3">
            <Diff label="Headcount" before={b.reported_headcount ?? `${b.registered_headcount} (registered)`} after={a.reported_headcount ?? `${a.registered_headcount} (registered)`} />
            <Diff label="Branches" before={b.branches} after={a.branches} />
            <Diff label="Services" before={b.services} after={a.services} />
            <Diff label="Hiring" before={b.hiring} after={a.hiring} />
            {['name', 'tagline', 'description', 'website', 'contact_email', 'contact_phone', 'headquarters'].map((k) => <Diff key={k} label={k.replaceAll('_', ' ')} before={b[k]} after={a[k]} />)}
          </div>
          <p className="mt-2 text-xs text-muted">Registered employees stay at <b>{a.registered_headcount}</b> — that number always comes from employee records.</p>
        </div>
      </div>
      {!decided && (
        <div className="flex justify-end gap-2 border-t border-line bg-subtle/50 px-4 py-3">
          <Button variant="secondary" icon={X} onClick={() => act('reject')} loading={busy === 'reject'} disabled={!!busy}>Discard</Button>
          <Button variant="success" icon={CheckCircle2} onClick={() => act('apply')} loading={busy === 'apply'} disabled={!!busy}>Approve & apply</Button>
        </div>
      )}
    </motion.div>
  )
}
