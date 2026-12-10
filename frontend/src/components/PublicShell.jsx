import { Link } from 'react-router-dom'
import { BrandLogo } from './Brand'

/** Frame of the pages that open without signing in (scanned QR profiles, onboarding forms): company logo on top. */
export function PublicShell({ children, company, footer = 'Secured by QR IntelliScan · Your details are shared only with the administrators', signIn = 'Sign in' }) {
  return (
    <div className="min-h-dvh bg-canvas">
      <div className="mx-auto max-w-lg pb-10">
        <header className="flex items-center justify-between gap-3 px-5 py-3">
          <div className="flex min-w-0 items-center" data-testid="public-brand"><BrandLogo className="h-8" />{company && <span className="sr-only">{company}</span>}</div>
          <Link to="/login" className="shrink-0 text-xs font-medium text-brand-600">{signIn}</Link>
        </header>
        {children}
        <p className="mt-6 px-5 text-center text-[11px] text-faint">{footer}</p>
        <p className="mt-2 flex justify-center gap-3 px-5 text-[11px] text-faint"><Link to="/privacy" className="hover:underline">Privacy Policy</Link><Link to="/terms" className="hover:underline">Terms of Service</Link></p>
      </div>
    </div>
  )
}
