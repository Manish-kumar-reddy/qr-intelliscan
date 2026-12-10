import { Briefcase, ExternalLink, Eye, Globe, Mail, MapPin, Navigation, Package, Phone, Sparkles, Target, Users } from 'lucide-react'
import { BrandLogo } from './Brand'
import { Badge } from './ui/primitives'

const host = (url) => (url || '').replace(/^https?:\/\//i, '').replace(/^www\./i, '').replace(/\/$/, '')

/**
 * Company information on the public QR pages (and the administrator's preview). It receives the server's public view
 * of the company, which already contains only approved sections and no placeholder values; a section without content
 * is not rendered at all.
 */
export function CompanySections({ company: c }) {
  if (!c) return null
  const hasMV = c.mission || c.vision
  return (
    <div className="space-y-3" data-testid="company-sections">
      <Section testid="company-about">
        <div className="flex flex-col items-start gap-2">
          <BrandLogo brand={c} className="h-11" />
          <div>
            {!(c.logo_url || c.logo_dark_url) ? null : <p className="sr-only">{c.name}</p>}
            {c.tagline && <p className="text-[13.5px] font-medium text-brand-700 dark:text-brand-300">{c.tagline}</p>}
            {c.legal_name && c.legal_name !== c.name && <p className="text-xs text-muted">{c.legal_name}</p>}
          </div>
        </div>
        {c.description && <p className="mt-3 text-[13.5px] leading-relaxed text-muted" data-testid="company-description">{c.description}</p>}
        {c.employee_count != null && (
          <p className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-subtle px-2.5 py-1.5 text-[12.5px]" data-testid="company-headcount"><Users className="size-3.5 text-brand-600" /><b className="tabular">{c.employee_count}</b> employees</p>
        )}
      </Section>

      {hasMV && (
        <Section testid="company-mission">
          <div className="grid gap-3">
            {c.mission && <Statement icon={Target} title="Mission" text={c.mission} />}
            {c.vision && <Statement icon={Eye} title="Vision" text={c.vision} />}
          </div>
        </Section>
      )}

      {c.services?.length > 0 && (
        <Section title="Services" icon={Sparkles} testid="company-services">
          <div className="flex flex-wrap gap-1.5">{c.services.map((s) => <Badge key={s} tone="brand">{s}</Badge>)}</div>
        </Section>
      )}

      {c.products?.length > 0 && (
        <Section title="Products" icon={Package} testid="company-products">
          <ul className="space-y-3">
            {c.products.map((p) => (
              <li key={p.name} className="text-[13.5px]">
                <p className="flex items-center gap-1.5 font-medium">{p.url ? <a href={p.url} target="_blank" rel="noopener noreferrer" className="hover:text-brand-700 dark:hover:text-brand-300">{p.name}</a> : p.name}</p>
                {p.description && <p className="mt-0.5 leading-relaxed text-muted">{p.description}</p>}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {c.locations?.length > 0 && (
        <Section title={c.locations.length > 1 ? 'Locations' : 'Location'} icon={MapPin} testid="company-locations">
          <ul className="space-y-3">
            {c.locations.map((l, i) => (
              <li key={i} className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0 text-[13.5px]">
                  <p className="font-medium">{[l.label, l.city].filter(Boolean).join(' · ') || 'Office'}</p>
                  {l.address && <p className="mt-0.5 leading-relaxed text-muted">{l.address}</p>}
                </div>
                {l.directions_url && (
                  <a href={l.directions_url} target="_blank" rel="noopener noreferrer" data-testid="directions-link"
                    className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-brand-600 px-3 text-[13px] font-medium text-white shadow-sm transition hover:bg-brand-700">
                    <Navigation className="size-4" />Get directions
                  </a>
                )}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {(c.website || c.contact_email || c.contact_phone) && (
        <Section title="Official contact" icon={Globe} testid="company-contact">
          <div className="grid gap-2">
            {c.website && <Row href={c.website} external icon={Globe} testid="company-website">{host(c.website)}</Row>}
            {c.contact_email && <Row href={`mailto:${c.contact_email}`} icon={Mail}>{c.contact_email}</Row>}
            {c.contact_phone && <Row href={`tel:${c.contact_phone.replace(/[^\d+]/g, '')}`} icon={Phone}>{c.contact_phone}</Row>}
          </div>
        </Section>
      )}

      {(c.hiring?.length > 0 || c.careers_url) && (
        <Section title={c.hiring?.length ? "We're hiring" : 'Careers'} icon={Briefcase} testid="company-careers">
          {c.hiring?.length > 0 && (
            <ul className="divide-y divide-line">
              {c.hiring.map((h) => (
                <li key={h.role} className="flex items-start justify-between gap-3 py-2 text-[13.5px] first:pt-0">
                  <div className="min-w-0"><p className="font-medium">{h.role}</p>{h.notes && <p className="text-xs text-muted">{h.notes}</p>}</div>
                  {h.openings ? <Badge tone="green">{h.openings} open</Badge> : null}
                </li>
              ))}
            </ul>
          )}
          {c.careers_url && (
            <a href={c.careers_url} target="_blank" rel="noopener noreferrer" data-testid="careers-link" className="mt-3 inline-flex items-center gap-1.5 text-[13px] font-medium text-brand-700 hover:underline dark:text-brand-300">
              View careers<ExternalLink className="size-3.5" />
            </a>
          )}
        </Section>
      )}

      {c.social_links?.length > 0 && (
        <Section title="Follow us" icon={ExternalLink} testid="company-social">
          <div className="flex flex-wrap gap-2">
            {c.social_links.map((s) => (
              <a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 rounded-full border border-line px-3 py-1.5 text-[12.5px] font-medium transition hover:border-brand-300 hover:text-brand-700 dark:hover:text-brand-300">
                {s.platform}<ExternalLink className="size-3 text-faint" />
              </a>
            ))}
          </div>
        </Section>
      )}
    </div>
  )
}

function Section({ title, icon: Icon, children, testid }) {
  return (
    <section className="rounded-2xl border border-line bg-surface p-5 shadow-card" data-testid={testid}>
      {title && <h2 className="mb-3 flex items-center gap-1.5 text-[12px] font-semibold uppercase tracking-wider text-muted">{Icon && <Icon className="size-3.5" />}{title}</h2>}
      {children}
    </section>
  )
}

function Statement({ icon: Icon, title, text }) {
  return (
    <div className="flex gap-3">
      <div className="grid size-8 shrink-0 place-items-center rounded-lg bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-300"><Icon className="size-4" /></div>
      <div><p className="text-[12px] font-semibold uppercase tracking-wider text-muted">{title}</p><p className="mt-0.5 text-[13.5px] leading-relaxed">{text}</p></div>
    </div>
  )
}

function Row({ href, icon: Icon, children, external, testid }) {
  return (
    <a href={href} {...(external ? { target: '_blank', rel: 'noopener noreferrer' } : {})} data-testid={testid}
      className="flex min-w-0 items-center gap-3 rounded-xl border border-line px-3.5 py-2.5 text-[13.5px] transition hover:border-brand-300">
      <Icon className="size-4 shrink-0 text-brand-600" /><span className="truncate">{children}</span>
    </a>
  )
}
