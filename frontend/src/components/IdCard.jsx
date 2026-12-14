import { forwardRef, useRef, useState } from 'react'
import { toPng } from 'html-to-image'
import { Download, Printer } from 'lucide-react'
import { toast } from 'sonner'
import { assetUrl } from '../lib/api'
import { fmtDMY } from '../lib/utils'
import { Avatar, Button } from './ui/primitives'
import { BrandLogo } from './Brand'

const PLACEHOLDER = /(^|\.)(example\.(com|org|net)|example|localhost|test|invalid)$/i

/** The company website as printed on the card, or '' for an empty or placeholder address (www.example.com). Same rule as the server's card_site. */
export function cardSite(website) {
  const site = (website || '').trim().replace(/^https?:\/\//i, '').replace(/\/+$/, '')
  const host = site.split('/')[0].split(':')[0].toLowerCase()
  if (!host || (!host.includes('.') && host !== 'localhost') || PLACEHOLDER.test(host)) return ''
  return site
}

const THEME = {
  employee: { head: 'bg-navy-900', glow: 'radial-gradient(circle at 85% 20%, #818cf8 0, transparent 45%), radial-gradient(circle at 10% 120%, #4f46e5 0, transparent 50%)', tag: 'bg-brand-50 text-brand-700', bar: 'from-brand-600 via-indigo-400 to-brand-600', pill: 'bg-white/10 px-2 py-0.5 text-[10px] font-medium', badge: 'Employee', idLabel: 'Employee ID' },
  intern: { head: 'bg-[#7C3AED]', glow: 'radial-gradient(circle at 85% 20%, #ffffff 0, transparent 45%), radial-gradient(circle at 10% 120%, #4c1d95 0, transparent 50%)', tag: 'bg-violet-50 text-[#6D28D9]', bar: 'from-[#7C3AED] via-violet-400 to-[#7C3AED]', pill: 'bg-[#4C1D95] px-2.5 py-1 text-[12px] font-bold text-white ring-1 ring-white', qr: 'contrast-[4]', badge: 'Intern', idLabel: 'Intern ID' },
}

/**
 * Digital ID card (CR80 proportions) rendered in HTML so it can be exported as a crisp PNG.
 * kind="employee" (navy, default) or kind="intern" (purple; also shows the internship end date). For an intern pass
 * the record with employee_code set to the intern ID.
 */
export const IdCard = forwardRef(function IdCard({ employee, company, kind = 'employee' }, ref) {
  const t = THEME[kind] || THEME.employee
  return (
    <div ref={ref} className="print-area relative w-[340px] overflow-hidden rounded-[22px] bg-white text-navy-950 shadow-pop ring-1 ring-navy-100" style={{ fontFamily: 'Inter Variable, sans-serif' }} data-testid={`id-card-${kind}`}>
      <div className={`relative h-[118px] ${t.head} px-5 pt-4 text-white`}>
        <div className="absolute inset-0 opacity-[0.18]" style={{ backgroundImage: t.glow }} />
        <div className="relative flex items-center justify-between gap-3">
          <div className="flex min-w-0 items-center" data-testid="card-brand"><BrandLogo variant="dark" brand={company?.logo_url || company?.logo_dark_url ? company : undefined} className="h-[34px]" crossOrigin="anonymous" /></div>
          <span className={`shrink-0 rounded-full uppercase tracking-wider ${t.pill}`} data-testid="card-badge">{t.badge}</span>
        </div>
      </div>
      <div className="relative z-10 -mt-12 flex flex-col items-center px-6 pb-5">
        <div className="rounded-full bg-white p-1 shadow-card">
          {employee.photo_url ? <img src={assetUrl(employee.photo_url)} crossOrigin="anonymous" alt="" className="size-[88px] rounded-full object-cover" data-testid="card-photo" /> : <Avatar name={employee.full_name} size={88} />}
        </div>
        <h3 className="mt-3 text-center text-[19px] font-semibold leading-tight tracking-tight">{employee.full_name}</h3>
        <p className="mt-0.5 text-center text-[13px] text-navy-500">{employee.designation}</p>
        {employee.department && <span className={`mt-2 rounded-md px-2 py-0.5 text-[11px] font-medium ${t.tag}`}>{employee.department}</span>}
        <div className="mt-4 rounded-2xl bg-white p-2 ring-1 ring-navy-100">
          <img src={assetUrl(`${employee.qr_image}?size=8`)} crossOrigin="anonymous" alt={`${t.badge} QR`} className={`size-[148px] ${t.qr || ''}`} />
        </div>
        <div className="mt-3 flex w-full items-center justify-between border-t border-dashed border-navy-100 pt-3 text-[11px]">
          <div className="min-w-0"><p className="text-navy-400">{t.idLabel}</p><p className="font-mono text-[13px] font-semibold tracking-wide">{employee.employee_code}</p>
            {employee.joined_on && <p className="mt-0.5 whitespace-nowrap text-[10.5px] text-navy-500" data-testid="card-doj">{kind === 'intern' ? 'Joined' : 'Date of Joining'}: {fmtDMY(employee.joined_on)}</p>}
            {kind === 'intern' && employee.end_on && <p className="whitespace-nowrap text-[10.5px] text-navy-500" data-testid="card-end">Valid till: {fmtDMY(employee.end_on)}</p>}
          </div>
          <div className="min-w-0 text-right"><p className="text-navy-400">Scan to verify</p>{cardSite(company?.website) && <p className="font-medium" data-testid="card-site">{cardSite(company?.website)}</p>}</div>
        </div>
      </div>
      <div className={`h-1.5 bg-gradient-to-r ${t.bar}`} />
    </div>
  )
})

export function IdCardActions({ cardRef, employee }) {
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    try {
      const url = await toPng(cardRef.current, { pixelRatio: 3, cacheBust: true })
      const a = document.createElement('a')
      a.href = url
      a.download = `ID-${employee.employee_code}.png`
      a.click()
      toast.success('ID card downloaded')
    } catch {
      toast.error('Could not render the card. Check that images are reachable and try again.')
    } finally { setBusy(false) }
  }
  const print = async () => {
    try {
      const url = await toPng(cardRef.current, { pixelRatio: 3, cacheBust: true })
      const w = window.open('', '_blank')
      w.document.write(`<title>ID ${employee.employee_code}</title><body style="margin:0;display:grid;place-items:center;height:100vh"><img src="${url}" style="width:86mm" onload="setTimeout(()=>{print()},200)"></body>`)
      w.document.close()
    } catch { toast.error('Could not prepare the card for printing.') }
  }
  return (
    <div className="flex gap-2">
      <Button icon={Download} onClick={save} loading={busy}>Download PNG</Button>
      <Button variant="secondary" icon={Printer} onClick={print}>Print</Button>
    </div>
  )
}

export function useCardRef() { return useRef(null) }
