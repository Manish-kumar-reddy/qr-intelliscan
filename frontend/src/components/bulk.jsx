import { useState } from 'react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useConfirm } from './ui/dialog'

/**
 * E-mail the ID card and account details to many people (one request each). The server refuses duplicates, so:
 * people whose e-mail is being sent right now are left out, and people who already received it are resent only after
 * an explicit confirmation. people: [{ user_id, full_name, is_active }]; noun: 'employee' | 'intern'.
 */
export function useBulkAccountEmail(noun = 'person') {
  const confirm = useConfirm()
  const [busy, setBusy] = useState(false)
  const run = async (people) => {
    const usable = people.filter((p) => p.user_id && p.is_active !== false)
    const sendOne = (p, resend) => api(`/api/onboarding/accounts/${p.user_id}/send`, { method: 'POST', body: { resend } })
    setBusy(true)
    try {
      let queued = 0
      const already = [], sending = [], failed = []
      for (const p of usable) {
        try { await sendOne(p, false); queued++ } catch (err) {
          if (err.data?.reason === 'already_sent') already.push(p)
          else if (err.data?.reason === 'in_progress') sending.push(p)
          else failed.push(`${p.full_name}: ${err.message}`)
        }
      }
      if (queued) toast.success(`${queued} e-mail${queued === 1 ? '' : 's'} queued`)
      const skipped = people.length - usable.length
      if (skipped) toast.info(`${skipped} left out: no login account or inactive.`)
      if (sending.length) toast.info(`${sending.length} left out: their e-mail is being sent right now.`)
      if (failed.length) toast.error(`${failed.length} not sent`, { description: failed.slice(0, 3).join(' · ') })
      const many = `${noun}s`
      if (already.length && await confirm({
        title: `Resend to ${already.length} ${already.length === 1 ? noun : many} who already received it?`,
        description: `${already.slice(0, 5).map((p) => p.full_name).join(', ')}${already.length > 5 ? ` and ${already.length - 5} more` : ''} already received the welcome e-mail. Resending includes a new activation link for accounts that are not active yet; older links stop working.`,
        confirmLabel: `Resend ${already.length}`,
      })) {
        let n = 0
        for (const p of already) { try { await sendOne(p, true); n++ } catch (err) { toast.error(`${p.full_name}: ${err.message}`) } }
        if (n) toast.success(`${n} e-mail${n === 1 ? '' : 's'} resent`)
      }
      return queued
    } finally { setBusy(false) }
  }
  return { run, busy }
}
