import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { motion } from 'framer-motion'
import { CalendarClock, CheckCircle2, Lock, Send, ShieldAlert } from 'lucide-react'
import { api } from '../../lib/api'
import { fmtDateTime } from '../../lib/utils'
import { Button, Callout, Field, Input, Select, Spinner } from '../../components/ui/primitives'
import { PhotoPicker } from '../../components/PhotoPicker'
import { DateField } from '../../components/DateField'
import { PublicShell as Shell } from '../../components/PublicShell'

/**
 * Public, mobile-first onboarding form opened from a shared link or QR code.
 * It only submits details for administrator review: it never creates an account and never shows anyone's data.
 */
export default function OnboardingForm() {
  const { token } = useParams()
  const [form, setForm] = useState(null)
  const [error, setError] = useState(null)
  const [values, setValues] = useState({})
  const [errors, setErrors] = useState({})
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(null)
  const [trap, setTrap] = useState('')
  const [photo, setPhoto] = useState(null)
  const [photoPublic, setPhotoPublic] = useState(true)

  useEffect(() => {
    api(`/api/public/forms/${token}`).then((d) => { setForm(d); document.title = `${d.title} · ${d.company}` }).catch(setError)
  }, [token])

  const submit = async (e) => {
    e.preventDefault()
    const missing = {}
    form.fields.forEach((f) => {
      if (f.type === 'photo') { if (f.required && !photo) missing.photo = 'A profile photo is required.' } else if (f.required && !String(values[f.key] || '').trim()) missing[f.key] = `${f.label} is required.`
      else if (f.type === 'date' && values[f.key] && !/^\d{4}-\d{2}-\d{2}$/.test(values[f.key])) missing[f.key] = 'Enter a valid date as DD/MM/YYYY, or pick it from the calendar.'
    })
    setErrors(missing)
    if (Object.keys(missing).length) return
    setBusy(true)
    try {
      const payload = { values, website: trap || undefined, photo_public: photoPublic }
      let body
      if (photo) {
        body = new FormData()
        body.append('payload', JSON.stringify(payload))
        body.append('photo', photo, 'photo.jpg')
      }
      setDone(await api(`/api/public/forms/${token}/submit`, photo ? { method: 'POST', form: body } : { method: 'POST', body: payload }))
      window.scrollTo({ top: 0 })
    } catch (err) {
      if (err.data?.errors) setErrors(Object.fromEntries(err.data.errors.map((x) => [x.field, x.message])))
      else if (err.status === 410) setForm((f) => ({ ...f, accepting: false, closed_reason: err.message }))
      else setErrors({ _: err.message })
    } finally {
      setBusy(false)
    }
  }

  if (error) return (
    <Shell><div className="flex flex-col items-center px-6 py-16 text-center" data-testid="form-invalid">
      <div className="grid size-14 place-items-center rounded-full bg-rose-50 text-rose-600 dark:bg-rose-500/10"><ShieldAlert className="size-7" /></div>
      <h1 className="mt-4 text-lg font-semibold">Link not available</h1>
      <p className="mt-1 max-w-xs text-[13.5px] text-muted">{error.message}</p>
    </div></Shell>
  )
  if (!form) return <Shell><div className="grid place-items-center py-24"><Spinner /></div></Shell>

  const who = form.audience === 'student' ? 'student' : 'employee'
  return (
    <Shell company={form.company}>
      <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="px-4">
        <div className="rounded-2xl border border-line bg-surface p-5 shadow-card">
          <p className="text-xs font-medium uppercase tracking-wide text-brand-600 dark:text-brand-400">{who === 'student' ? 'Student details' : 'Employee details'}</p>
          <h1 className="mt-1 text-xl font-semibold tracking-tight">{form.title}</h1>
          {form.description && <p className="mt-2 whitespace-pre-line text-[13.5px] text-muted">{form.description}</p>}
          {form.deadline && form.accepting && <p className="mt-3 flex items-center gap-1.5 text-[12.5px] text-muted"><CalendarClock className="size-3.5" />Open until {fmtDateTime(form.deadline)}</p>}
        </div>

        {done ? (
          <div className="mt-4 rounded-2xl border border-line bg-surface p-6 text-center shadow-card" data-testid="form-done">
            <CheckCircle2 className="mx-auto size-12 text-emerald-500" />
            <h2 className="mt-3 text-lg font-semibold">Details received</h2>
            <p className="mt-1 text-[13.5px] text-muted">{done.message}</p>
            <p className="mt-4 text-xs text-muted">Reference</p>
            <p className="font-mono text-lg font-semibold" data-testid="form-reference">{done.reference}</p>
            <p className="mt-4 text-[12px] text-faint">Keep this reference if you need to contact your administrator. You can close this page.</p>
          </div>
        ) : !form.accepting ? (
          <Callout tone="amber" icon={Lock} className="mt-4" title="This form is not accepting responses">{form.closed_reason}</Callout>
        ) : (
          <form onSubmit={submit} noValidate className="mt-4 space-y-4 rounded-2xl border border-line bg-surface p-5 shadow-card" data-testid="onboarding-form">
            {form.fields.map((f) => f.type === 'photo' ? (
              <Field key={f.key} label={f.label} required={f.required} hint={errors.photo ? undefined : f.help}>
                <PhotoPicker value={photo} onChange={(b) => { setPhoto(b); setErrors((x) => ({ ...x, photo: undefined })) }} name={values.full_name} error={errors.photo} />
                {photo && (
                  <label className="mt-2 flex items-start gap-2 text-[13px] text-muted">
                    <input type="checkbox" className="mt-0.5 size-4 accent-brand-600" checked={photoPublic} onChange={(e) => setPhotoPublic(e.target.checked)} name="photo_public" />
                    <span>Show my photo when someone scans my ID QR code. (It is always printed on the ID card.)</span>
                  </label>
                )}
              </Field>
            ) : f.type === 'date' ? (
              <Field key={f.key} label={f.label} required={f.required} hint={errors[f.key] ? undefined : f.help} error={errors[f.key]}>
                {(id) => <DateField id={id} name={f.key} value={values[f.key] || ''} inputClassName="h-11 text-base sm:h-10 sm:text-sm"
                  onChange={(v) => { setValues((x) => ({ ...x, [f.key]: v })); setErrors((x) => ({ ...x, [f.key]: undefined })) }} />}
              </Field>
            ) : f.type === 'select' ? (
              <Field key={f.key} label={f.label} required={f.required} hint={errors[f.key] ? undefined : f.help} error={errors[f.key]}>
                <Select name={f.key} value={values[f.key] || ''} className="h-11 text-base sm:h-10 sm:text-sm"
                  onChange={(e) => { setValues((v) => ({ ...v, [f.key]: e.target.value })); setErrors((x) => ({ ...x, [f.key]: undefined })) }}>
                  <option value="">Select…</option>
                  {f.options.map((o) => <option key={o} value={o}>{o}</option>)}
                </Select>
              </Field>
            ) : (
              <Field key={f.key} label={f.label} required={f.required} hint={errors[f.key] ? undefined : f.help} error={errors[f.key]}>
                <Input name={f.key} type={f.type === 'tel' ? 'tel' : f.type === 'email' ? 'email' : f.type === 'date' ? 'date' : 'text'}
                  inputMode={f.type === 'tel' ? 'tel' : f.type === 'email' ? 'email' : undefined}
                  autoComplete={{ full_name: 'name', email: 'email', phone: 'tel' }[f.key] || 'off'}
                  value={values[f.key] || ''} maxLength={160} className="h-11 text-base sm:h-10 sm:text-sm"
                  onChange={(e) => { setValues((v) => ({ ...v, [f.key]: e.target.value })); setErrors((x) => ({ ...x, [f.key]: undefined })) }} />
              </Field>
            ))}
            {/* Honeypot: hidden from people, filled in by bots. */}
            <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
              <label>Website<input tabIndex={-1} autoComplete="off" value={trap} onChange={(e) => setTrap(e.target.value)} name="website" /></label>
            </div>
            {errors._ && <Callout tone="red">{errors._}</Callout>}
            <Callout tone="gray" icon={Lock}>Your details are visible only to the administrators who review them. Do not enter any password: after approval you receive an e-mail with your ID card and a secure link to choose your own password.</Callout>
            <Button type="submit" size="lg" className="w-full" icon={Send} loading={busy}>Submit details</Button>
          </form>
        )}
      </motion.div>
    </Shell>
  )
}

export { PublicShell as Shell } from '../../components/PublicShell'
