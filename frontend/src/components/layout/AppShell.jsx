import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import {
  CalendarClock,
  Bot, Building2, CalendarCheck, ChevronsLeft, ChevronsRight, ClipboardList, DoorOpen, FileBarChart, IdCard,
  GraduationCap, Headset, HeartPulse, LayoutDashboard, LifeBuoy, LogOut, Menu, Moon, QrCode, ScanLine, Settings, Sun, Trophy,
  UserCheck, UserCog, Users, X, DoorClosed, Lock, Layers,
} from 'lucide-react'
import { useLive } from '../../lib/live'
import { useAuth, useConfig, useTheme } from '../../lib/auth'
import { cn, roleLabel } from '../../lib/utils'
import { Avatar, Badge, Button } from '../ui/primitives'
import { useConfirm } from '../ui/dialog'
import { BrandIcon, Wordmark } from '../Brand'
import { UniversalScan } from './UniversalScan'
import { ErrorBoundary } from '../ErrorBoundary'
import { NotificationBell } from '../support'
import { FloatingAssessment } from '../FloatingAssessment'

const HELP = { to: '/help', label: 'Help & Support', icon: LifeBuoy }
const DESK = { to: '/support', label: 'Support Desk', icon: Headset }
const HEALTH = { to: '/system', label: 'System Health', icon: HeartPulse }
const GROUPS = { to: '/groups', label: 'Groups & Batches', icon: Layers }
const ENTRY = { to: '/room-entry', label: 'Room Entry', icon: DoorClosed }

export const NAV = {
  admin: [
    { section: 'Workspace' },
    { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
    { to: '/company', label: 'Company', icon: Building2 },
    { to: '/employees', label: 'Employees', icon: Users },
    { to: '/interns', label: 'Interns', icon: GraduationCap },
    { to: '/attendance', label: 'Attendance', icon: CalendarCheck },
    { to: '/intern-attendance', label: 'Intern Attendance', icon: UserCheck },
    { to: '/assessments', label: 'Assessments', icon: ClipboardList },
    GROUPS,
    { to: '/rooms', label: 'Meeting Rooms', icon: DoorOpen },
    { to: '/bookings', label: 'My Bookings', icon: CalendarClock },
    ENTRY,
    { section: 'Intelligence' },
    { to: '/ai', label: 'AI Assistant', icon: Bot },
    { to: '/reports', label: 'Reports', icon: FileBarChart },
    { to: '/qr-tools', label: 'QR Tools', icon: QrCode },
    { section: 'System' },
    { to: '/settings', label: 'Settings', icon: Settings },
    { section: 'Support' },
    HELP, DESK, HEALTH,
  ],
  employee: [
    { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
    { to: '/attendance', label: 'Attendance', icon: CalendarCheck },
    { to: '/profile', label: 'My ID Card', icon: IdCard },
    { to: '/assessments', label: 'Assessments', icon: ClipboardList },
    { to: '/results', label: 'Assessment Results', icon: Trophy },
    { to: '/rooms', label: 'Meeting Rooms', icon: DoorOpen },
    { to: '/qr-tools', label: 'QR Tools', icon: QrCode },
    { to: '/account', label: 'Account', icon: UserCog },
    { section: 'Support' },
    HELP,
  ],
  trainer: [
    { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
    { to: '/assessments', label: 'Assessments', icon: ClipboardList },
    GROUPS,
    { to: '/intern-attendance', label: 'Intern Attendance', icon: UserCheck },
    { to: '/rooms', label: 'Meeting Rooms', icon: DoorOpen },
    { to: '/bookings', label: 'My Bookings', icon: CalendarClock },
    ENTRY,
    { to: '/qr-tools', label: 'QR Tools', icon: QrCode },
    { to: '/account', label: 'Account', icon: UserCog },
    { section: 'Support' },
    HELP, DESK,
  ],
  intern: [
    { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
    { to: '/attendance', label: 'Attendance', icon: CalendarCheck },
    { to: '/profile', label: 'My ID Card', icon: IdCard },
    { to: '/assessments', label: 'Assessments', icon: ClipboardList },
    { to: '/results', label: 'Assessment Results', icon: Trophy },
    { to: '/qr-tools', label: 'QR Tools', icon: QrCode },
    { to: '/account', label: 'Account', icon: UserCog },
    { section: 'Support' },
    HELP,
  ],
  tech_support: [
    { section: 'Technical Support' },
    HEALTH,
    { ...DESK, label: 'Technical Tickets' },
    { to: '/account', label: 'Account', icon: UserCog },
    { section: 'Support' },
    HELP,
  ],
}

function withEntry(items) {
  const i = items.findIndex((x) => x.to === '/rooms')
  return i < 0 ? [...items, ENTRY] : [...items.slice(0, i + 1), ENTRY, ...items.slice(i + 1)]
}

function NavItems({ items, collapsed, onNavigate }) {
  return (
    <nav className="space-y-0.5">
      {items.map((it, i) => it.section ? (
        !collapsed ? <p key={i} className="px-3 pb-1.5 pt-4 text-[11px] font-medium uppercase tracking-wider text-faint first:pt-1">{it.section}</p> : <div key={i} className="my-2 h-px bg-line first:hidden" />
      ) : (
        <NavLink key={it.to} to={it.to} end={it.end} onClick={onNavigate} title={collapsed ? it.label : undefined}
          className={({ isActive }) => cn('group relative flex h-9 items-center gap-3 rounded-lg px-3 text-[13.5px] font-medium transition-colors',
            isActive ? 'text-fg' : 'text-muted hover:bg-subtle hover:text-fg', collapsed && 'justify-center px-0')}>
          {({ isActive }) => (
            <>
              {isActive && <motion.span layoutId="nav-active" className="absolute inset-0 rounded-lg bg-surface shadow-card ring-1 ring-line dark:bg-subtle" transition={{ type: 'spring', bounce: 0.15, duration: 0.4 }} />}
              <it.icon className={cn('relative size-[17px] shrink-0', isActive && 'text-brand-600 dark:text-brand-400')} strokeWidth={isActive ? 2.2 : 1.9} />
              {!collapsed && <span className="relative truncate">{it.label}</span>}
            </>
          )}
        </NavLink>
      ))}
    </nav>
  )
}

function UserMenu({ collapsed }) {
  const { user, logout } = useAuth()
  const confirm = useConfirm()
  const navigate = useNavigate()
  const signOut = async () => {
    if (await confirm({ title: 'Sign out?', description: 'You will need to sign in again to access QR IntelliScan.', confirmLabel: 'Sign out' })) {
      logout()
      navigate('/login')
    }
  }
  return (
    <div className={cn('flex items-center gap-2.5 rounded-xl border border-line bg-surface p-2', collapsed && 'flex-col border-0 bg-transparent p-0')}>
      <Avatar name={user.full_name} src={user.employee?.photo_url} size={32} />
      {!collapsed && (
        <div className="min-w-0 flex-1 leading-tight">
          <p className="truncate text-[13px] font-semibold">{user.full_name}</p>
          <p className="truncate text-[11.5px] text-muted">{roleLabel[user.role]}</p>
        </div>
      )}
      <Button variant="ghost" size="icon-sm" onClick={signOut} title="Log out" aria-label="Log out"><LogOut className="size-4" /></Button>
    </div>
  )
}

/** Assessments running for this person: the way back in after closing or leaving the page that opened by itself. */
function RunningNow() {
  const { active } = useLive()
  const navigate = useNavigate()
  const { pathname, search } = useLocation()
  const items = active.filter((a) => a.path !== pathname + search && pathname !== `/assessments/${a.id}` && !['/scan', '/', '/assessments'].includes(pathname))      // those pages have a Join button themselves
  if (!items.length) return null
  return (
    <div className="mb-4 space-y-2" data-testid="running-now">
      {items.map((a) => (
        <div key={a.id} className="flex items-center gap-3 rounded-xl border border-brand-200 bg-brand-50/70 px-4 py-2.5 dark:border-brand-400/20 dark:bg-brand-500/10">
          <span className="size-2 shrink-0 animate-pulse rounded-full bg-rose-500" />
          <p className="min-w-0 flex-1 truncate text-[13.5px] font-medium">“{a.title}” is live now</p>
          <Button size="sm" onClick={() => navigate(a.path)}>{a.joined ? 'Continue' : 'Join Assessment'}</Button>
        </div>
      ))}
    </div>
  )
}

/** During an assessment with the navigation lock: the assessment and nothing else. */
function LockedShell({ lock, inside }) {
  const location = useLocation()
  return (
    <div className="min-h-dvh" data-testid="locked-shell">
      <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-line bg-canvas/90 px-4 backdrop-blur-md">
        <BrandIcon className="size-8" />
        <p className="min-w-0 flex-1 truncate text-[14px] font-semibold">{lock.title}</p>
        <Badge tone="brand"><Lock className="size-3" />Assessment</Badge>
      </header>
      <main className="mx-auto w-full max-w-[1100px] px-4 py-6">
        {inside && <ErrorBoundary resetKey={location.pathname}><Outlet /></ErrorBoundary>}
      </main>
    </div>
  )
}

export function AppShell() {
  const { lock, inside } = useLive()
  return lock ? <LockedShell lock={lock} inside={inside} /> : <FullShell />
}

function FullShell() {
  const { user } = useAuth()
  const config = useConfig()
  const { theme, toggle } = useTheme()
  const location = useLocation()
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('qris-sidebar') === '1')
  const [mobileOpen, setMobileOpen] = useState(false)
  const [scanOpen, setScanOpen] = useState(false)
  const mainRef = useRef(null)
  // Employees / support staff an administrator assigned as room operators also get the Room Entry console.
  const base = NAV[user.role] || []
  const items = user.room_operator && !base.includes(ENTRY) ? withEntry(base) : base

  useEffect(() => { localStorage.setItem('qris-sidebar', collapsed ? '1' : '0') }, [collapsed])
  useEffect(() => { setMobileOpen(false); mainRef.current?.scrollTo?.(0, 0); window.scrollTo(0, 0) }, [location.pathname])
  // Remember the last non-help page so the support assistant knows where the user had the problem.
  useEffect(() => { if (!location.pathname.startsWith('/help')) sessionStorage.setItem('qris-last-page', location.pathname) }, [location.pathname])
  // "Minimize Assessment" goes back to the page before the live assessment.
  useEffect(() => { if (!/^\/assessments\/\d+\/live$/.test(location.pathname)) sessionStorage.setItem('qris-before-live', location.pathname + location.search) }, [location.pathname, location.search])

  const current = items.find((i) => i.to && (i.end ? location.pathname === i.to : location.pathname.startsWith(i.to)))

  return (
    <div className="min-h-dvh">
      {/* Desktop sidebar */}
      <aside className={cn('fixed inset-y-0 left-0 z-30 hidden flex-col border-r border-line bg-canvas transition-[width] duration-300 lg:flex', collapsed ? 'w-[72px]' : 'w-[248px]')}>
        <div className={cn('flex h-16 items-center px-4', collapsed && 'justify-center px-0')}>
          {collapsed ? <BrandIcon className="size-9" /> : <Wordmark />}
        </div>
        <div className="scrollbar-thin flex-1 overflow-y-auto px-3 pb-3">
          <NavItems items={items} collapsed={collapsed} />
        </div>
        <div className="space-y-2 p-3">
          <UserMenu collapsed={collapsed} />
          <button onClick={() => setCollapsed((c) => !c)} className="flex w-full items-center justify-center gap-2 rounded-lg py-1.5 text-xs text-faint hover:bg-subtle hover:text-fg">
            {collapsed ? <ChevronsRight className="size-4" /> : <><ChevronsLeft className="size-4" />Collapse</>}
          </button>
        </div>
      </aside>

      {/* Mobile drawer */}
      <AnimatePresence>
        {mobileOpen && (
          <div className="fixed inset-0 z-40 lg:hidden">
            <motion.div className="absolute inset-0 bg-navy-950/40" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setMobileOpen(false)} />
            <motion.aside className="absolute inset-y-0 left-0 flex w-[280px] flex-col border-r border-line bg-canvas" initial={{ x: -280 }} animate={{ x: 0 }} exit={{ x: -280 }} transition={{ type: 'spring', bounce: 0, duration: 0.3 }}>
              <div className="flex h-16 items-center justify-between px-4"><Wordmark /><Button variant="ghost" size="icon-sm" onClick={() => setMobileOpen(false)}><X className="size-4" /></Button></div>
              <div className="flex-1 overflow-y-auto px-3"><NavItems items={items} /></div>
              <div className="p-3"><UserMenu /></div>
            </motion.aside>
          </div>
        )}
      </AnimatePresence>

      <div className={cn('transition-[padding] duration-300', collapsed ? 'lg:pl-[72px]' : 'lg:pl-[248px]')}>
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-line bg-canvas/80 px-4 backdrop-blur-md sm:px-6 lg:h-16">
          <Button variant="ghost" size="icon-sm" className="lg:hidden" onClick={() => setMobileOpen(true)} aria-label="Open menu"><Menu className="size-5" /></Button>
          <div className="flex min-w-0 items-center gap-2 text-[13px]">
            <span className="hidden text-muted sm:inline">{config.company_name || 'Workspace'}</span>
            <span className="hidden text-faint sm:inline">/</span>
            <span className="truncate font-medium">{current?.label || 'QR IntelliScan'}</span>
          </div>
          <div className="ml-auto flex items-center gap-1.5">
            {config.environment && config.environment !== 'production' && <Badge tone="amber" className="hidden md:inline-flex">Development</Badge>}
            <Button variant="secondary" size="sm" icon={ScanLine} onClick={() => setScanOpen(true)}><span className="hidden sm:inline">Scan QR</span></Button>
            <NotificationBell />
            <Button variant="ghost" size="icon-sm" onClick={toggle} aria-label="Toggle theme" title="Toggle theme">
              {theme === 'dark' ? <Sun className="size-4" /> : <Moon className="size-4" />}
            </Button>
          </div>
        </header>
        <main ref={mainRef} className="mx-auto w-full max-w-[1400px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
          <motion.div key={location.pathname} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25, ease: 'easeOut' }}>
            <RunningNow />
            <ErrorBoundary resetKey={location.pathname}><Outlet /></ErrorBoundary>
          </motion.div>
        </main>
      </div>
      <FloatingAssessment left={collapsed ? 72 : 248} />
      <UniversalScan open={scanOpen} onClose={() => setScanOpen(false)} />
    </div>
  )
}
