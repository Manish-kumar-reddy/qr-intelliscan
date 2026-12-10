import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { motion } from 'framer-motion'
import { BadgeCheck, Mail, Phone, ShieldAlert } from 'lucide-react'
import { api, assetUrl } from '../../lib/api'
import { Avatar, Badge, Spinner } from '../../components/ui/primitives'
import { PublicShell } from '../../components/PublicShell'
import { CompanySections } from '../../components/PublicCompany'

const FOOTER = 'Verified by QR IntelliScan · Only approved professional details are shown'

/**
 * Public, mobile-first page opened by scanning an employee ID with any phone camera (no sign-in).
 * The server sends only approved fields; company details always come from the current company profile, so printed
 * QR codes show the latest information without being regenerated.
 */
export default function EmployeeProfile() {
  const { token } = useParams()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    api(`/api/public/employees/${token}`).then((d) => { setData(d); document.title = `${d.employee.full_name} · ${d.company.name}` }).catch(setError)
  }, [token])

  if (error) return (
    <PublicShell footer={FOOTER} signIn="Staff sign in"><div className="flex flex-col items-center px-6 py-16 text-center" data-testid="profile-error">
      <div className="grid size-14 place-items-center rounded-full bg-rose-50 text-rose-600 dark:bg-rose-500/10"><ShieldAlert className="size-7" /></div>
      <h1 className="mt-4 text-lg font-semibold">{error.status === 410 ? 'ID no longer active' : 'ID not recognised'}</h1>
      <p className="mt-1 max-w-xs text-[13.5px] text-muted">{error.message}</p>
    </div></PublicShell>
  )
  if (!data) return <PublicShell footer={FOOTER} signIn="Staff sign in"><div className="grid place-items-center py-24"><Spinner /></div></PublicShell>
  const { employee: e, company: c } = data

  return (
    <PublicShell company={c.name} footer={FOOTER} signIn="Staff sign in">
      <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} className="space-y-3 px-4">
        <section className="overflow-hidden rounded-2xl border border-line bg-surface shadow-card" data-testid="employee-card">
          <div className="relative h-24 bg-navy-900" aria-hidden="true">
            <div className="absolute inset-0 opacity-40" style={{ backgroundImage: 'radial-gradient(circle at 80% 0%, #6366f1, transparent 55%)' }} />
          </div>
          {/* relative + z-10 keeps the photo above the banner (the banner is positioned, so it would paint on top). */}
          <div className="relative z-10 -mt-12 flex flex-col items-center px-5 pb-5 text-center">
            <div className="rounded-full bg-surface p-1 shadow-card" data-testid="profile-avatar">
              {e.photo_url ? <img src={assetUrl(e.photo_url)} alt={e.full_name} className="size-24 rounded-full object-cover" data-testid="profile-photo" /> : <Avatar name={e.full_name} size={96} />}
            </div>
            <h1 className="mt-3 text-[22px] font-semibold leading-tight tracking-tight">{e.full_name}</h1>
            {e.designation && <p className="mt-0.5 text-[14px] text-muted">{e.designation}</p>}
            <div className="mt-3 flex flex-wrap justify-center gap-1.5">
              {e.verified && <Badge tone="green"><BadgeCheck className="size-3.5" />Verified employee</Badge>}
              {e.department && <Badge tone="brand">{e.department}</Badge>}
              <Badge><span className="font-mono">{e.employee_code}</span></Badge>
            </div>
            {(e.work_email || e.work_phone) && (
              <div className="mt-4 grid w-full gap-2" data-testid="employee-contact">
                {e.work_email && <a href={`mailto:${e.work_email}`} className="flex min-w-0 items-center gap-3 rounded-xl border border-line px-4 py-2.5 text-left text-[13.5px] transition hover:border-brand-300"><Mail className="size-4 shrink-0 text-brand-600" /><span className="truncate">{e.work_email}</span></a>}
                {e.work_phone && <a href={`tel:${e.work_phone.replace(/[^\d+]/g, '')}`} className="flex items-center gap-3 rounded-xl border border-line px-4 py-2.5 text-left text-[13.5px] transition hover:border-brand-300"><Phone className="size-4 shrink-0 text-brand-600" />{e.work_phone}</a>}
              </div>
            )}
          </div>
        </section>
        <CompanySections company={c} />
      </motion.div>
    </PublicShell>
  )
}
