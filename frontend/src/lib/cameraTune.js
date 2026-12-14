// Asks a camera for continuous focus, exposure and white balance, and for zoom and light, as far as it offers them.
//
// Chrome refuses these values together with a size, and newer versions reset everything that is missing from the last
// request. So they are always sent alone and complete; what is set is remembered per track.
const state = new WeakMap()

export const capabilities = (track) => { try { return track.getCapabilities?.() || {} } catch { return {} } }

/** Pure: the values for this camera. Only what it says it can do. */
export function picture(caps, { zoom, torch } = {}) {
  const c = {}
  for (const k of ['focusMode', 'exposureMode', 'whiteBalanceMode']) if (caps[k]?.includes?.('continuous')) c[k] = 'continuous'
  if (zoom != null && caps.zoom) c.zoom = Math.min(caps.zoom.max, Math.max(caps.zoom.min, zoom))
  if (torch != null && caps.torch) c.torch = torch
  return c
}
/** Never throws unless `strict`: a camera that refuses keeps its own automatic settings. */
export async function tuneCamera(track, change = {}, { strict = false } = {}) {
  if (!track?.applyConstraints) return
  const before = state.get(track)
  const next = { ...before, ...change }
  const c = picture(capabilities(track), next)
  if (!Object.keys(c).length) return
  state.set(track, next)
  try { await track.applyConstraints({ advanced: [c] }) } catch (e) { state.set(track, before || {}); if (strict) throw e }
}
