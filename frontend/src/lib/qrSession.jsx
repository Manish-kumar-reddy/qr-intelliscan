// Monitoring of a QR assessment for as long as it runs, not only while the scanner page is open.
//
// It lives above the pages: moving between the scanner, the confirmation and "my answers" never restarts it, and the
// counts are kept by the server. Without the navigation lock (level "basic") it ends when the person goes elsewhere on
// the website, as before.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useLive } from './live'
import { useProctor } from './proctor'

const Ctx = createContext({ p: null, follow: () => {} })
export const useQrSession = () => useContext(Ctx)

export function QrSessionProvider({ children }) {
  const { lock } = useLive()
  const { pathname } = useLocation()
  const [known, setKnown] = useState(null)             // { id, at }: an assessment the open page belongs to
  const [p, setP] = useState(null)
  const follow = useCallback((id) => setKnown((k) => (id && k?.id === Number(id) ? k : id ? { id: Number(id) } : null)), [])
  const qrPage = pathname === '/scan' || /^\/[aq]\//.test(pathname) || (known && pathname === `/assessments/${known.id}`)
  useEffect(() => { if (known && !qrPage) setKnown(null) }, [known, qrPage])
  const aid = lock?.mode === 'qr' ? lock.id : lock ? null : known?.id || null
  const value = useMemo(() => ({ p: aid ? p : null, follow }), [p, aid, follow])
  return <Ctx.Provider value={value}>{aid && <Session key={aid} aid={aid} onState={setP} />}{children}</Ctx.Provider>
}

/** Nothing to see here: the pages show the state with <QrProctor />. */
function Session({ aid, onState }) {
  const p = useProctor(aid)
  const { subscribe, refresh } = useLive()
  const { join, beat } = p
  const navigate = useNavigate()
  useEffect(() => { join().then((r) => { if (r?.settings?.locked) refresh() }) }, [join, refresh])
  useEffect(() => subscribe((m) => {
    if (m.type !== 'attempt' || m.assessment_id !== Number(aid)) return
    if (m.what === 'readmitted') join().then(() => navigate(`/scan?assessment=${aid}`))
    else beat()
    if (['ended', 'readmitted'].includes(m.what)) refresh()
  }), [subscribe, aid, beat, join, refresh, navigate])
  // Finished, also when the last answer was sent from another tab or phone: ask at once whether the website is open again.
  const over = (p.exam?.attempt && p.exam.attempt.status !== 'in_progress') || !!p.exam?.complete
  useEffect(() => { if (over) refresh() }, [over, refresh])
  useEffect(() => { onState(p) }, [p, onState])
  useEffect(() => () => onState(null), [onState])
  return null
}
