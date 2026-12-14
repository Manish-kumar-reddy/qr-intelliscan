import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { ErrorBoundary } from './components/ErrorBoundary'
import { WakeNotice } from './components/WakeNotice'
import { wakeServer } from './lib/api'
import { installGlobalErrorHandlers } from './lib/monitor'
import './index.css'

installGlobalErrorHandlers()
wakeServer()
// Temporary test panel for phones. Left out of every build without VITE_DIAGNOSTICS=true.
if (import.meta.env.VITE_DIAGNOSTICS === 'true') import('./lib/diagnostics')

createRoot(document.getElementById('root')).render(<StrictMode><ErrorBoundary fullPage><App /><WakeNotice /></ErrorBoundary></StrictMode>)
