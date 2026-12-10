import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { api, tokenStore } from './api'
import { setTimezone } from './utils'

const AuthCtx = createContext(null)
const ConfigCtx = createContext(null)
const ThemeCtx = createContext(null)

export function AppProviders({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(!!tokenStore.get())
  const [config, setConfig] = useState(null)
  const [theme, setTheme] = useState(() => (document.documentElement.classList.contains('dark') ? 'dark' : 'light'))

  useEffect(() => {
    api('/api/public/config').then((c) => { setTimezone(c.timezone); setConfig(c) }).catch(() => setConfig({}))
  }, [])

  const refresh = useCallback(async () => {
    if (!tokenStore.get()) { setUser(null); setLoading(false); return null }
    try {
      const me = await api('/api/auth/me')
      setUser(me)
      return me
    } catch {
      setUser(null)
      return null
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])
  useEffect(() => {
    const onUnauthorized = () => setUser(null)
    const onPasswordChange = () => setUser((u) => (u ? { ...u, must_change_password: true } : u))
    window.addEventListener('qris:unauthorized', onUnauthorized)
    window.addEventListener('qris:password-change', onPasswordChange)
    return () => { window.removeEventListener('qris:unauthorized', onUnauthorized); window.removeEventListener('qris:password-change', onPasswordChange) }
  }, [])

  const login = useCallback(async (username, password) => {
    const r = await api('/api/auth/login', { method: 'POST', body: { username, password } })
    tokenStore.set(r.access_token)
    setUser(r.user)
    return r.user
  }, [])

  const logout = useCallback(() => { tokenStore.clear(); setUser(null) }, [])

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark')
    localStorage.setItem('qris-theme', theme)
  }, [theme])

  const auth = useMemo(() => ({ user, loading, login, logout, refresh }), [user, loading, login, logout, refresh])
  const themeValue = useMemo(() => ({ theme, toggle: () => setTheme((t) => (t === 'dark' ? 'light' : 'dark')) }), [theme])

  return (
    <ConfigCtx.Provider value={config}>
      <ThemeCtx.Provider value={themeValue}>
        <AuthCtx.Provider value={auth}>{children}</AuthCtx.Provider>
      </ThemeCtx.Provider>
    </ConfigCtx.Provider>
  )
}

export const useAuth = () => useContext(AuthCtx)
export const useConfig = () => useContext(ConfigCtx) || {}
export const useTheme = () => useContext(ThemeCtx)
