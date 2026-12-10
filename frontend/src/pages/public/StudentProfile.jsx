import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { BadgeCheck, GraduationCap, ShieldAlert } from 'lucide-react'
import { api, assetUrl } from '../../lib/api'
import { Avatar, Badge, Spinner } from '../../components/ui/primitives'
import { PublicShell as Shell } from '../../components/PublicShell'
import { CompanySections } from '../../components/PublicCompany'

/** Public page opened by scanning a student ID QR. Shows only what the printed card shows. */
export default function StudentProfile() {
  const { token } = useParams()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    api(`/api/public/students/${token}`).then((d) => { setData(d); document.title = `${d.student.full_name} · ${d.company.name}` }).catch(setError)
  }, [token])
  const footer = 'Verified by QR IntelliScan · Contact details are never shown'
  if (error) return (
    <Shell footer={footer}><div className="flex flex-col items-center px-6 py-16 text-center">
      <div className="grid size-14 place-items-center rounded-full bg-rose-50 text-rose-600 dark:bg-rose-500/10"><ShieldAlert className="size-7" /></div>
      <h1 className="mt-4 text-lg font-semibold">{error.status === 410 ? 'ID no longer active' : 'ID not recognised'}</h1>
      <p className="mt-1 max-w-xs text-[13.5px] text-muted">{error.message}</p>
    </div></Shell>
  )
  if (!data) return <Shell footer={footer}><div className="grid place-items-center py-24"><Spinner /></div></Shell>
  const { student: s, company: c } = data
  return (
    <Shell company={c.name} footer={footer}>
      <div className="mx-4 rounded-2xl border border-line bg-surface p-6 text-center shadow-card" data-testid="student-profile">
        <div className="mx-auto w-fit">{s.photo_url ? <img src={assetUrl(s.photo_url)} alt="" className="size-[88px] rounded-full object-cover ring-2 ring-line" data-testid="student-photo" /> : <Avatar name={s.full_name} size={88} />}</div>
        <h1 className="mt-3 text-[22px] font-semibold tracking-tight">{s.full_name}</h1>
        <p className="mt-0.5 flex items-center justify-center gap-1.5 text-[14px] text-muted"><GraduationCap className="size-4" />{s.program}</p>
        <div className="mt-3 flex flex-wrap justify-center gap-1.5">
          <Badge tone="green"><BadgeCheck className="size-3.5" />Verified student</Badge>
          {s.batch && <Badge tone="brand">{s.batch}</Badge>}
          <Badge><span className="font-mono">{s.student_code}</span></Badge>
        </div>
        {s.institution && <p className="mt-4 text-[13px] text-muted">{s.institution}</p>}
      </div>
      <div className="mx-4 mt-3"><CompanySections company={c} /></div>
    </Shell>
  )
}
