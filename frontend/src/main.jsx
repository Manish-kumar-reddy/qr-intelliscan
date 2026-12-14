import { StrictMode, Suspense, lazy } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { ErrorBoundary } from './components/ErrorBoundary'
import { WakeNotice } from './components/WakeNotice'
import { IS_PROJECTOR, wakeServer } from './lib/api'
import { installGlobalErrorHandlers } from './lib/monitor'
import './index.css'

// The projector window stands alone: no sign-in, no menu, no notifications, no private connection.
const Projector = lazy(() => import('./pages/Projector'))
if (!IS_PROJECTOR) installGlobalErrorHandlers()
wakeServer()
// Temporary test panel for phones. Left out of every build without VITE_DIAGNOSTICS=true.
if (import.meta.env.VITE_DIAGNOSTICS === 'true') import('./lib/diagnostics')

createRoot(document.getElementById('root')).render(<StrictMode><ErrorBoundary fullPage public={IS_PROJECTOR}>{IS_PROJECTOR ? <Suspense fallback={null}><Projector /></Suspense> : <><App /><WakeNotice /></>}</ErrorBoundary></StrictMode>)
