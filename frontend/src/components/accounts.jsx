import { Wand2 } from 'lucide-react'
import { Button, Field, Input } from './ui/primitives'

/** Client-side mirror of the server password policy (the server remains authoritative). */
export function passwordIssues(pw, username) {
  const out = []
  if (pw.length < 8) out.push('at least 8 characters')
  if (!/[a-z]/i.test(pw) || !/\d/.test(pw)) out.push('letters and numbers')
  if (username && username.length >= 3 && pw.toLowerCase().includes(username.toLowerCase())) out.push('must not contain the username')
  return out
}

export function generatePassword() {
  const sets = ['ABCDEFGHJKLMNPQRSTUVWXYZ', 'abcdefghijkmnopqrstuvwxyz', '23456789', '!@#$%&*?']
  const all = sets.join('')
  const rnd = (n) => { const a = new Uint32Array(1); crypto.getRandomValues(a); return a[0] % n }
  const chars = sets.map((x) => x[rnd(x.length)])
  while (chars.length < 14) chars.push(all[rnd(all.length)])
  for (let i = chars.length - 1; i > 0; i--) { const j = rnd(i + 1); [chars[i], chars[j]] = [chars[j], chars[i]] }
  return chars.join('')
}

export function PasswordFields({ value, confirm, onChange, onConfirm, username, label = 'Initial password' }) {
  const issues = value ? passwordIssues(value, username) : []
  const mismatch = confirm && value !== confirm
  return (
    <>
      <Field label={label} required error={issues.length ? `Needs ${issues.join(', ')}` : undefined} hint="Share it securely. The user can change it under Account after signing in.">{(id) => (
        <div className="flex gap-2">
          <Input id={id} type="text" value={value} onChange={(e) => onChange(e.target.value)} required minLength={8} maxLength={128} autoComplete="new-password" className="font-mono" />
          <Button type="button" variant="secondary" icon={Wand2} onClick={() => { const p = generatePassword(); onChange(p); onConfirm(p) }}>Generate</Button>
        </div>)}</Field>
      <Field label="Confirm password" required error={mismatch ? 'Passwords do not match' : undefined}>{(id) => <Input id={id} type="text" value={confirm} onChange={(e) => onConfirm(e.target.value)} required autoComplete="new-password" className="font-mono" />}</Field>
    </>
  )
}

/** Suggest a username like "aarav.sharma" from a person's name. */
export const suggestUsername = (name = '') => name.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim()
  .replace(/[^a-z0-9\s.-]/g, '').split(/\s+/).filter(Boolean).slice(0, 2).join('.').slice(0, 64)
