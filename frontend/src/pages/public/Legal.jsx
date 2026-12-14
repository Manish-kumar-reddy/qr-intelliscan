import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { FileText, ShieldCheck } from 'lucide-react'
import { BrandLogo } from '../../components/Brand'

/*
 * Public Privacy Policy and Terms of Service (no sign-in needed). Keep the content accurate to what the code does:
 * any change in data handling (new scopes, new processors, new data) must be reflected here and in docs/LEGAL.md.
 */
const UPDATED = '13 December 2026'
const OPERATOR = 'AI Samrat Private Limited'
const CONTACT = 'info@aisamrat.com'
const APP = 'QR IntelliScan'

function Shell({ title, icon: Icon, children, other }) {
  useEffect(() => { document.title = `${title} · ${APP}`; window.scrollTo(0, 0) }, [title])
  return (
    <div className="min-h-dvh bg-canvas">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-3xl items-center justify-between gap-3 px-5 py-3">
          <Link to="/login" className="flex min-w-0 items-center" aria-label={`${APP} sign in`}><BrandLogo className="h-8" /></Link>
          <nav className="flex shrink-0 gap-4 text-[13px] font-medium">
            <Link to={other.to} className="text-muted hover:text-fg">{other.label}</Link>
            <Link to="/login" className="text-brand-600">Sign in</Link>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-3xl px-5 py-8">
        <div className="flex items-start gap-3">
          <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand-50 text-brand-600 dark:bg-brand-500/15 dark:text-brand-300"><Icon className="size-5" /></span>
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
            <p className="mt-1 text-[13px] text-muted">{APP} · operated by {OPERATOR} · Last updated {UPDATED}</p>
          </div>
        </div>
        <article className="legal mt-8 space-y-6 text-[14.5px] leading-relaxed text-fg/90 [&_h2]:mt-8 [&_h2]:text-lg [&_h2]:font-semibold [&_h2]:text-fg [&_h3]:mt-4 [&_h3]:font-semibold [&_li]:mt-1.5 [&_ul]:list-disc [&_ul]:space-y-1 [&_ul]:pl-5 [&_a]:text-brand-600 [&_a]:underline">
          {children}
        </article>
        <footer className="mt-12 border-t border-line pt-5 text-[12.5px] text-muted">
          <p>Questions or requests: <a className="text-brand-600 underline" href={`mailto:${CONTACT}`}>{CONTACT}</a></p>
          <p className="mt-2 flex gap-4"><Link to="/privacy" className="hover:text-fg">Privacy Policy</Link><Link to="/terms" className="hover:text-fg">Terms of Service</Link><Link to="/login" className="hover:text-fg">Sign in</Link></p>
        </footer>
      </main>
    </div>
  )
}

export function Privacy() {
  return (
    <Shell title="Privacy Policy" icon={ShieldCheck} other={{ to: '/terms', label: 'Terms of Service' }}>
      <p>{APP} is a workplace application operated by {OPERATOR} ("we", "us") for its employees, interns, trainers and administrators. It provides QR identity cards, attendance, assessments, meeting-room booking and employee onboarding. This policy explains what personal data the application processes, why, where it is stored, and the choices you have. It applies to the website at this address and its API.</p>

      <h2>1. Who is responsible</h2>
      <p>{OPERATOR} is responsible for the personal data processed in {APP}. Contact us at <a href={`mailto:${CONTACT}`}>{CONTACT}</a> for any privacy question or request.</p>

      <h2>2. Data we process</h2>
      <h3>Employee and intern records</h3>
      <ul>
        <li>Identity and work details entered by an administrator, imported from a spreadsheet, or submitted by you on an onboarding form: full name, employee or intern ID, designation or course, department or batch, branch, work e-mail, work phone, Date of Joining and a profile photo.</li>
        <li>Optional confidential details: personal phone number and blood group. These are visible only to administrators and to you. They are never shown on public QR profiles, printed on ID cards or credential slips, or included in e-mails.</li>
        <li>Onboarding form submissions are kept for administrator review; nothing is created until an administrator approves them.</li>
      </ul>
      <h3>Accounts</h3>
      <ul>
        <li>Username (by default your employee or intern ID), e-mail address, role, sign-in times and a password stored only as a one-way bcrypt hash. Nobody, including administrators, can see your password.</li>
        <li>Account activation links are random, single-use and expire (72 hours by default). We store only a cryptographic hash of each link, never the link itself.</li>
      </ul>
      <h3>QR codes and public profile</h3>
      <ul>
        <li>Each ID card carries a QR code containing a random token (no personal data in the code itself). Scanning it opens a public verification page showing only what your administrator allows: name, designation, department, company, active status and, if enabled, your photo, work e-mail and work phone.</li>
        <li>An administrator can re-issue a QR code if a card is lost; the old code then stops working.</li>
      </ul>
      <h3>Attendance and location (GPS)</h3>
      <ul>
        <li>When you mark attendance, your browser asks for permission to read your location once, at that moment. The coordinates, their accuracy and the distance from the configured office location are saved with the attendance record to confirm you were on site.</li>
        <li>We do not track your location in the background or at any other time. You can refuse or withdraw location permission in your browser; attendance that requires a location check then cannot be marked from that device.</li>
      </ul>
      <h3>Assessments, bookings and support</h3>
      <ul>
        <li>Assessment answers, scores and attempt times; meeting-room bookings; help-desk tickets, messages and any screenshots you attach.</li>
      </ul>
      <h3>Monitoring during assessments</h3>
      <ul>
        <li>While you take an assessment, the page records when it was hidden, lost focus, became much smaller, left full screen or lost its connection, with the time and duration. Your trainer uses this to review the attempt. We cannot see which other app, website or window you opened, and we do not read your screen.</li>
        <li><b>Live camera (only exams marked “Live AI proctoring”).</b> You are told before the exam and must agree; without agreement the camera stays off, and you can ask your trainer for another way to take part. Authorised trainers and administrators can see the live picture while you write. We do not record video, store pictures or use the microphone. Your device counts how many faces are visible; the picture is not sent to an AI service, you are not recognised or compared with a photo, and no facial data is created. Only text events (for example “no face seen, 12 seconds”) are saved. They never disqualify you automatically.</li>
        <li>Normally the picture goes directly and encrypted from your device to the trainer’s browser. If that is not possible, small still pictures pass through our server without being saved.</li>
      </ul>
      <h3>Technical data</h3>
      <ul>
        <li>Security and audit logs (who did what and when, IP address of sign-ins and administrative actions), and error reports from the application. Passwords, activation links and API credentials are never written to logs; e-mail addresses in logs are masked.</li>
        <li>Your browser stores your sign-in session token and display preferences (such as dark mode) in local storage. We do not use advertising or third-party analytics cookies and we do not track you across other websites.</li>
      </ul>

      <h2>3. How we use the data</h2>
      <ul>
        <li>To create and manage accounts, issue QR identity cards and let you sign in.</li>
        <li>To record and report attendance, run assessments, manage room bookings and answer support requests.</li>
        <li>To send you a welcome e-mail after your onboarding is approved (see section 4).</li>
        <li>To keep the service secure: access control, rate limiting, audit trails and error monitoring.</li>
      </ul>
      <p>We do not sell personal data, use it for advertising, or make automated decisions with legal effects about you.</p>

      <h2>4. Google user data and the Gmail API</h2>
      <p>{APP} uses Google APIs only on Google accounts belonging to {OPERATOR}; it never asks employees or interns to connect their own Google accounts.</p>
      <ul>
        <li><b>Gmail API - scope <code>gmail.send</code> (plus <code>openid</code> and <code>email</code>).</b> An administrator authorises the organisation's sender mailbox once. The application uses this permission only to send onboarding e-mails: a welcome message with your ID, username, sign-in address and a single-use activation link, with your ID card and credential slip attached as PDF files. It cannot and does not read, search, store, modify or delete any e-mail in that mailbox. The <code>openid</code>/<code>email</code> scopes are used only to confirm which mailbox was authorised.</li>
        <li>The resulting OAuth credentials are stored only as encrypted environment settings on our hosting provider and in the administrator's local keychain. They are never exposed in the application, logs or source code.</li>
        <li><b>Google Sheets / Drive (read-only, optional).</b> If an administrator shares a Google Form response sheet with the application's service account, the application reads those responses to queue them for review. It never writes to Google.</li>
        <li>Data obtained through Google APIs is not shared with third parties, not used for advertising, not sold, and not used to train artificial-intelligence or machine-learning models.</li>
      </ul>
      <p>{APP}'s use and transfer of information received from Google APIs adheres to the <a href="https://developers.google.com/terms/api-services-user-data-policy" target="_blank" rel="noreferrer">Google API Services User Data Policy</a>, including the Limited Use requirements.</p>

      <h2>5. AI features</h2>
      <p>Some optional features (for example, drafting assessment questions or the administrator assistant) may send text to an AI service (Google Gemini). Personal details such as names, e-mail addresses, phone numbers and identifiers are removed before text leaves our server, and employee spreadsheets and onboarding records are never sent to AI services.</p>

      <h2>6. Where data is stored and who processes it</h2>
      <ul>
        <li><b>Render</b> (render.com) hosts the website and application server (Singapore region).</li>
        <li><b>Supabase</b> (supabase.com) hosts the database and file storage for photos and attachments (Asia-Pacific region). Private files, such as photos awaiting review and support screenshots, are kept in non-public storage.</li>
        <li><b>Google</b> delivers onboarding e-mails (Gmail) and, if used, provides AI and Sheets services as described above.</li>
      </ul>
      <p>These providers process data on our behalf under their own security and privacy commitments. Data may therefore be processed outside your state or country.</p>

      <h2>7. Security</h2>
      <ul>
        <li>All traffic is encrypted with HTTPS. Passwords are hashed with bcrypt; activation links are stored only as hashes, work once and expire.</li>
        <li>Role-based access: only administrators can manage employee records, accounts and onboarding e-mails. Sign-in attempts are rate-limited and important actions are recorded in an audit log.</li>
        <li>No system is perfectly secure. If we become aware of a breach affecting your data we will notify you and the authorities as required by law.</li>
      </ul>

      <h2>8. Retention</h2>
      <ul>
        <li>Employee, intern and account records are kept while you are associated with the organisation and as needed for its legitimate records. Deactivated accounts are kept so attendance and assessment history stays accurate, unless deletion is requested and no legal reason requires keeping them.</li>
        <li>Error reports and health data are deleted after 30 days. Support screenshots are deleted 180 days after the ticket is closed. Unused activation links expire automatically.</li>
      </ul>

      <h2>9. Your rights and choices</h2>
      <ul>
        <li>You can view your profile and ID card after signing in, and ask your administrator to correct inaccurate details or change what your public QR profile shows.</li>
        <li>You can request access to, correction of, or deletion of your personal data, or withdraw consent where processing relies on consent (for example, location for attendance or showing your photo publicly), by writing to <a href={`mailto:${CONTACT}`}>{CONTACT}</a>. We will respond within the time required by applicable law, including India's Digital Personal Data Protection Act, 2023.</li>
      </ul>

      <h2>10. Children</h2>
      <p>{APP} is intended for employees, trainers and enrolled interns of the organisation. It is not directed at children under 18 outside an organisation-managed context; where interns are minors, their institution is responsible for obtaining any required consent.</p>

      <h2>11. Changes</h2>
      <p>We will update this page when our data practices change and revise the "Last updated" date. Significant changes will be announced in the application.</p>
    </Shell>
  )
}

export function Terms() {
  return (
    <Shell title="Terms of Service" icon={FileText} other={{ to: '/privacy', label: 'Privacy Policy' }}>
      <p>These terms govern the use of {APP}, a workplace application operated by {OPERATOR}. By signing in or using a public page of {APP} (such as an onboarding form or a QR verification page) you agree to these terms and to our <Link to="/privacy">Privacy Policy</Link>.</p>

      <h2>1. Who may use {APP}</h2>
      <p>Accounts are created only by {OPERATOR} administrators for its employees, interns, trainers and support staff. Onboarding forms are for people invited by the organisation. You must provide accurate information.</p>

      <h2>2. Your account</h2>
      <ul>
        <li>Activate your account only through the secure link sent to you and choose a strong password. Keep your password private; you are responsible for activity under your account.</li>
        <li>Activation links and temporary passwords are personal, single-use and expire. Do not forward them. Tell your administrator immediately if you suspect misuse.</li>
        <li>We will never ask for your password by phone, e-mail or chat.</li>
      </ul>

      <h2>3. QR identity cards</h2>
      <ul>
        <li>Your ID card and its QR code identify you as a member of the organisation and remain the property of {OPERATOR}. Do not copy, alter or share them to impersonate anyone.</li>
        <li>Report a lost or compromised card; the administrator can re-issue the QR code, which disables the old one. Cards of people who leave the organisation are deactivated.</li>
      </ul>

      <h2>4. Attendance and assessments</h2>
      <ul>
        <li>Mark attendance only for yourself, from the permitted location and time window. Attempts to falsify location, scan for others or manipulate assessments are prohibited and may lead to disciplinary action under the organisation's policies.</li>
      </ul>

      <h2>5. Acceptable use</h2>
      <p>You must not: access data or accounts you are not authorised to use; attempt to bypass security, rate limits or access controls; upload malicious files or unlawful, offensive or infringing content; scrape or overload the service; or use {APP} for any purpose unrelated to the organisation.</p>

      <h2>6. Availability</h2>
      <p>{APP} is provided for the organisation's internal use on free hosting tiers. It may occasionally be slow to start, unavailable for maintenance, or changed without notice. E-mail delivery depends on third-party services. We do not guarantee uninterrupted availability.</p>

      <h2>7. Intellectual property</h2>
      <p>The application, its design, branding (including the AI SAMRAT name and logo) and content are owned by {OPERATOR} or its licensors. You may use them only to work with {APP} as intended.</p>

      <h2>8. Suspension and termination</h2>
      <p>Administrators may deactivate accounts that are no longer needed or that breach these terms. Deactivation disables sign-in and the public QR profile; records are kept as described in the Privacy Policy.</p>

      <h2>9. Disclaimer and liability</h2>
      <p>{APP} is provided "as is". To the extent permitted by law, {OPERATOR} is not liable for indirect or consequential losses arising from use of, or inability to use, the service. Nothing in these terms limits liability that cannot be limited under applicable law.</p>

      <h2>10. Governing law</h2>
      <p>These terms are governed by the laws of India. Disputes are subject to the jurisdiction of the competent courts in India.</p>

      <h2>11. Changes and contact</h2>
      <p>We may update these terms and will revise the "Last updated" date when we do. Questions: <a href={`mailto:${CONTACT}`}>{CONTACT}</a>.</p>
    </Shell>
  )
}
