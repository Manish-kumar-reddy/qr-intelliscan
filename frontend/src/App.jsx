import { Suspense, lazy } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { Toaster } from 'sonner'
import { AppProviders, useAuth, useTheme } from './lib/auth'
import { LiveProvider } from './lib/live'
import { ConfirmProvider } from './components/ui/dialog'
import { Spinner } from './components/ui/primitives'
import { BrandLogo } from './components/Brand'
import { EmptyState, Button } from './components/ui/primitives'
import { ShieldX } from 'lucide-react'

const AppShell = lazy(() => import('./components/layout/AppShell').then((m) => ({ default: m.AppShell })))
const Login = lazy(() => import('./pages/Login'))
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Company = lazy(() => import('./pages/Company'))
const Employees = lazy(() => import('./pages/Employees'))
const Attendance = lazy(() => import('./pages/Attendance'))
const Assessments = lazy(() => import('./pages/Assessments'))
const RunAgain = lazy(() => import('./pages/RunAgain'))
const AssessmentEditor = lazy(() => import('./pages/AssessmentEditor'))
const AssessmentDetail = lazy(() => import('./pages/AssessmentDetail'))
const LiveSession = lazy(() => import('./pages/LiveSession'))
const Rescans = lazy(() => import('./pages/Rescans'))
const Exam = lazy(() => import('./pages/Exam'))
const Groups = lazy(() => import('./pages/Groups'))
const Monitor = lazy(() => import('./pages/Monitor'))
const InternAssessment = lazy(() => import('./pages/InternAssessment'))
const ScanAnswer = lazy(() => import('./pages/ScanAnswer'))
const Rooms = lazy(() => import('./pages/Rooms'))
const MyBookings = lazy(() => import('./pages/MyBookings'))
const RoomDetail = lazy(() => import('./pages/RoomDetail'))
const RoomEntry = lazy(() => import('./pages/RoomEntry'))
const TicketView = lazy(() => import('./pages/TicketView'))
const AIAssistant = lazy(() => import('./pages/AIAssistant'))
const Reports = lazy(() => import('./pages/Reports'))
const SettingsPage = lazy(() => import('./pages/Settings'))
const Account = lazy(() => import('./pages/Account'))
const Profile = lazy(() => import('./pages/Profile'))
const InternIdCard = lazy(() => import('./pages/InternIdCard'))
const Interns = lazy(() => import('./pages/Interns'))
const InternAttendance = lazy(() => import('./pages/InternAttendance'))
const AssessmentResults = lazy(() => import('./pages/AssessmentResults'))
const QrTools = lazy(() => import('./pages/QrTools'))
const PublicProfile = lazy(() => import('./pages/public/EmployeeProfile'))
const EmployeeImport = lazy(() => import('./pages/EmployeeImport'))
const OnboardingForm = lazy(() => import('./pages/public/OnboardingForm'))
const Activate = lazy(() => import('./pages/public/Activate'))
const Privacy = lazy(() => import('./pages/public/Legal').then((m) => ({ default: m.Privacy })))
const Terms = lazy(() => import('./pages/public/Legal').then((m) => ({ default: m.Terms })))
const InternProfile = lazy(() => import('./pages/public/InternProfile'))
const ChangeTempPassword = lazy(() => import('./pages/ChangeTempPassword'))
const Help = lazy(() => import('./pages/Help'))
const TicketDetail = lazy(() => import('./pages/TicketDetail'))
const SupportDesk = lazy(() => import('./pages/SupportDesk'))
const SystemHealth = lazy(() => import('./pages/SystemHealth'))
const IncidentDetail = lazy(() => import('./pages/IncidentDetail'))

function FullPageLoader() {
  return <div className="grid min-h-[50vh] place-items-center"><div className="flex flex-col items-center gap-4"><BrandLogo className="h-9 opacity-90" fallbackText={false} /><Spinner /></div></div>
}

/** Requires a signed-in user; preserves the deep link (e.g. a scanned room QR) through login. */
function RequireAuth({ children, roles }) {
  const { user, loading } = useAuth()
  const location = useLocation()
  if (loading) return <FullPageLoader />
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />
  if (user.must_change_password) return <ChangeTempPassword />
  if (roles && !roles.includes(user.role)) return <Forbidden />
  return children
}

function Forbidden() {
  return <EmptyState icon={ShieldX} title="You don't have access to this page" description="Your role does not include this area. Contact an administrator if you need access." action={<Button variant="secondary" onClick={() => (window.location.href = '/')}>Go to overview</Button>} />
}

/** Backward compatibility for QR codes printed by the prototype (/?profile=… and /?room=…). */
function LegacyRedirect({ children }) {
  const p = new URLSearchParams(window.location.search)
  if (window.location.pathname === '/' && p.get('profile')) return <Navigate to={`/e/${p.get('profile')}`} replace />
  if (window.location.pathname === '/' && p.get('room')) return <Navigate to={`/r/${p.get('room')}`} replace />
  return children
}

function RoleSwitch({ map }) {
  const { user } = useAuth()
  const C = map[user.role] || map.default
  return C ? <C /> : <Forbidden />
}

function Themed() {
  const { theme } = useTheme()
  return <Toaster theme={theme} position="top-right" richColors closeButton toastOptions={{ style: { fontFamily: 'inherit' } }} />
}

export default function App() {
  return (
    <AppProviders>
      <ConfirmProvider>
        <BrowserRouter>
          <Themed />
          <Suspense fallback={<FullPageLoader />}>
            <LegacyRedirect>
              <LiveProvider>
              <Routes>
                <Route path="/login" element={<Login />} />
                <Route path="/e/:token" element={<PublicProfile />} />
                <Route path="/s/:token" element={<InternProfile />} />
                <Route path="/f/:token" element={<OnboardingForm />} />
                <Route path="/activate" element={<Activate />} />
                <Route path="/privacy" element={<Privacy />} />
                <Route path="/terms" element={<Terms />} />
                {/* Full page without the menu: nothing to tap by accident during an exam */}
                <Route path="/assessments/:id/exam" element={<RequireAuth roles={['employee', 'intern']}><Exam /></RequireAuth>} />
                <Route element={<RequireAuth><AppShell /></RequireAuth>}>
                  <Route index element={<Dashboard />} />
                  <Route path="company" element={<RequireAuth roles={['admin']}><Company /></RequireAuth>} />
                  <Route path="employees" element={<RequireAuth roles={['admin']}><Employees /></RequireAuth>} />
                  <Route path="employees/import" element={<RequireAuth roles={['admin']}><EmployeeImport /></RequireAuth>} />
                  <Route path="attendance" element={<RequireAuth roles={['admin', 'employee', 'intern']}><Attendance /></RequireAuth>} />
                  <Route path="intern-attendance" element={<RequireAuth roles={['admin', 'trainer']}><InternAttendance /></RequireAuth>} />
                  <Route path="interns" element={<RequireAuth roles={['admin']}><Interns /></RequireAuth>} />
                  <Route path="groups" element={<RequireAuth roles={['admin', 'trainer']}><Groups /></RequireAuth>} />
                  <Route path="results" element={<RequireAuth roles={['intern', 'employee']}><AssessmentResults /></RequireAuth>} />
                  <Route path="assessments" element={<RequireAuth roles={['admin', 'trainer', 'intern', 'employee']}><Assessments /></RequireAuth>} />
                  <Route path="assessments/rescans" element={<RequireAuth roles={['admin', 'trainer']}><Rescans /></RequireAuth>} />
                  <Route path="assessments/new" element={<RequireAuth roles={['admin', 'trainer']}><AssessmentEditor /></RequireAuth>} />
                  <Route path="assessments/:id/edit" element={<RequireAuth roles={['admin', 'trainer']}><AssessmentEditor /></RequireAuth>} />
                  <Route path="assessments/:id/run-again" element={<RequireAuth roles={['admin', 'trainer']}><RunAgain /></RequireAuth>} />
                  <Route path="assessments/:id/live" element={<RequireAuth roles={['admin', 'trainer']}><LiveSession /></RequireAuth>} />
                  <Route path="assessments/:id/monitor" element={<RequireAuth roles={['admin', 'trainer']}><Monitor /></RequireAuth>} />
                  <Route path="assessments/:id" element={<RoleSwitch map={{ intern: InternAssessment, employee: InternAssessment, admin: AssessmentDetail, trainer: AssessmentDetail }} />} />
                  <Route path="scan" element={<RequireAuth roles={['intern', 'employee']}><ScanAnswer /></RequireAuth>} />
                  <Route path="a/:token" element={<RequireAuth roles={['intern', 'employee']}><ScanAnswer /></RequireAuth>} />
                  <Route path="q/:token" element={<RequireAuth roles={['intern', 'employee']}><ScanAnswer /></RequireAuth>} />
                  <Route path="rooms" element={<Rooms />} />
                  <Route path="bookings" element={<RequireAuth roles={['admin', 'trainer']}><MyBookings /></RequireAuth>} />
                  <Route path="rooms/:id" element={<RoomDetail />} />
                  <Route path="r/:token" element={<RoomDetail />} />
                  <Route path="room-entry" element={<RoomEntry />} />
                  <Route path="t/:token" element={<TicketView />} />
                  <Route path="ai" element={<RequireAuth roles={['admin']}><AIAssistant /></RequireAuth>} />
                  <Route path="reports" element={<RequireAuth roles={['admin']}><Reports /></RequireAuth>} />
                  <Route path="settings" element={<RequireAuth roles={['admin']}><SettingsPage /></RequireAuth>} />
                  <Route path="account" element={<Account />} />
                  <Route path="profile" element={<RoleSwitch map={{ intern: InternIdCard, employee: Profile, admin: Profile }} />} />
                  <Route path="qr-tools" element={<QrTools />} />
                  <Route path="help" element={<Help />} />
                  <Route path="help/tickets/:id" element={<TicketDetail />} />
                  <Route path="support" element={<RequireAuth roles={['admin', 'trainer', 'tech_support']}><SupportDesk /></RequireAuth>} />
                  <Route path="system" element={<RequireAuth roles={['admin', 'tech_support']}><SystemHealth /></RequireAuth>} />
                  <Route path="system/incidents/:id" element={<RequireAuth roles={['admin', 'tech_support']}><IncidentDetail /></RequireAuth>} />
                  <Route path="*" element={<EmptyState title="Page not found" description="The page you are looking for doesn't exist." />} />
                </Route>
              </Routes>
              </LiveProvider>
            </LegacyRedirect>
          </Suspense>
        </BrowserRouter>
      </ConfirmProvider>
    </AppProviders>
  )
}
