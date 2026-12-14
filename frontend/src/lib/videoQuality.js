// Rules for the picture quality of the live camera. Pure functions and one small class, so they can be tested without a camera.
//
// A "level" is the length of the short side of the picture (a phone held upright films 720 × 1280: level 720). Two things
// decide what is sent: what the trainer asked for, and what this phone and this connection can keep up with.
export const LEVELS = {
  240: { fps: 10, bitrate: 150_000 },
  360: { fps: 15, bitrate: 350_000 },
  480: { fps: 20, bitrate: 800_000 },
  720: { fps: 30, bitrate: 2_000_000 },
  1080: { fps: 30, bitrate: 4_500_000 },
}
const SIDES = Object.keys(LEVELS).map(Number).sort((a, b) => a - b)
const below = (side) => SIDES.filter((s) => s < side).pop() ?? SIDES[0]
const above = (side) => SIDES.find((s) => s > side) ?? SIDES.at(-1)
const FIRST_WAIT = 5                     // good checks (3 s apart) before a better picture is tried again
const LONGEST_WAIT = 40

/** The level for a name from the network. "low" and "high" come from pages that were opened before this version. */
export const levelOf = (name) => (Object.hasOwn(LEVELS, name ?? '') ? Number(name) : name === 'high' ? 480 : 240)

export const CHOICES = [
  { value: 'auto', label: 'Auto' }, { value: '360', label: 'Data Saver: 360p' }, { value: '480', label: 'Standard: 480p' },
  { value: '720', label: 'HD: 720p' }, { value: '1080', label: 'Full HD: 1080p' },
]
/** Level of a small card (`cameras` are connected together) or of the one enlarged picture. */
export function wanted(choice, cameras, enlarged = false) {
  const side = Object.hasOwn(LEVELS, choice) ? Number(choice) : null
  if (enlarged) return side || 1080
  if (!side) return cameras <= 4 ? 480 : 360
  return side <= 480 ? side : cameras <= 2 ? 720 : 480       // Full HD on a small card would only cost battery and data
}

/** What the phone films. Never an aspect ratio of our own: the browser picks a size that the camera really has. */
export function capture(side) {
  const [width, height, fps] = side > 720 ? [1920, 1080, 30] : side > 480 ? [1280, 720, 30] : [640, 480, 20]
  return { width: { ideal: width }, height: { ideal: height }, frameRate: { ideal: fps, max: 30 }, resizeMode: { ideal: 'none' } }
}
/** The size to film in for a level: 480, 720 or 1080. */
export const captureSide = (side) => (side > 720 ? 1080 : side > 480 ? 720 : 480)
export const shortSide = (s) => (s?.width && s?.height ? Math.min(s.width, s.height) : 0)

/** Encoder settings for one viewer. A smaller camera picture is never enlarged, and gets the data rate of its real size. */
export function encoding(level, cameraSide) {
  const real = Math.min(level, cameraSide || 480)
  const l = LEVELS[SIDES.find((s) => s >= real * 0.95) ?? 1080]
  return { maxBitrate: l.bitrate, maxFramerate: LEVELS[level].fps, scaleResolutionDownBy: Math.max(1, (cameraSide || 480) / level) }
}

/** The most this phone should send. Unknown values (iPhones tell little) never limit. */
export function phoneLimit({ memory, cores, saveData, network, battery, charging } = {}) {
  if (saveData || ['slow-2g', '2g'].includes(network)) return 360
  if (network === '3g' || (battery != null && battery <= 0.2 && !charging)) return 480
  if (memory && (memory <= 2 || (memory <= 4 && cores && cores <= 4))) return 720
  return 1080
}

/**
 * Follows one connection: two bad checks in a row lower the level by one step, a good while raises it again. A step up
 * that failed soon makes the next try wait longer, so the picture does not change all the time.
 * sample: { reason, available, loss, fps, sourceFps }, see senderSample().
 */
export class Adapter {
  constructor() { Object.assign(this, { limit: 1080, bad: 0, good: 0, wait: FIRST_WAIT, skip: 2, since: Infinity }) }

  /** Returns the level to send now, at most `want`. */
  push(s, want) {
    const level = Math.min(this.limit, want)
    this.since += 1
    if (!s) return level
    // "bandwidth" alone also appears for a difficult picture at the full data rate; only a small estimate is a poor network.
    const starts = this.skip > 0
    if (starts) this.skip -= 1
    const line = !starts && s.reason === 'bandwidth' && (s.available == null || s.available < LEVELS[level].bitrate * 0.7)
    const slow = !starts && (s.reason === 'cpu' || (s.sourceFps >= 10 && s.fps != null && s.fps < Math.min(s.sourceFps, LEVELS[level].fps) * 0.5) || (level > 480 && s.sourceFps > 0 && s.sourceFps < 8))
    if (line || slow || s.loss > 0.08) {
      this.good = 0
      this.bad += 1
      if (this.bad >= 2 && level > SIDES[0]) {
        this.limit = below(level)
        this.wait = this.since <= 10 ? Math.min(LONGEST_WAIT, this.wait * 2) : FIRST_WAIT
        this.bad = 0
        this.skip = 1
      }
    } else {
      // The browser never estimates more than about 1.5 times the rate it may use now, so room for the next level is not
      // visible from here: clear headroom counts as good. A line that is just enough gets a try only now and then.
      const tight = s.reason === 'bandwidth' && s.available < LEVELS[level].bitrate * 1.25
      this.bad = 0
      this.good += tight ? 0.125 : 1
      if (this.good >= this.wait && this.limit < want) { this.limit = above(this.limit); this.good = 0; this.since = 0; this.skip = 2 }
      else if (this.good >= this.wait) this.limit = 1080          // nothing holds it back any more
    }
    return Math.min(this.limit, want)
  }
}

const each = (report, f) => report?.forEach?.(f)
/** The numbers the phone needs, from RTCPeerConnection.getStats(). */
export function senderSample(report) {
  const out = {}
  each(report, (r) => {
    if (r.type === 'outbound-rtp' && r.kind === 'video') { out.reason = r.qualityLimitationReason; out.fps = r.framesPerSecond }
    else if (r.type === 'media-source' && r.kind === 'video') out.sourceFps = r.framesPerSecond
    else if (r.type === 'remote-inbound-rtp' && r.kind === 'video') out.loss = r.fractionLost
    else if (r.type === 'candidate-pair' && r.nominated && r.availableOutgoingBitrate) out.available = r.availableOutgoingBitrate
  })
  return out.reason || out.fps != null || out.loss != null ? out : null
}

/** What the trainer's browser really received since the last look. */
export function receiverSample(report, last) {
  let v = null; let rtt = null
  each(report, (r) => {
    if (r.type === 'inbound-rtp' && r.kind === 'video') v = r
    else if (r.type === 'candidate-pair' && r.nominated && r.currentRoundTripTime != null) rtt = r.currentRoundTripTime * 1000
  })
  if (!v) return null
  const raw = { at: v.timestamp, bytes: v.bytesReceived || 0, lost: v.packetsLost || 0, got: v.packetsReceived || 0, frames: v.framesDecoded || 0 }
  const s = last ? (raw.at - last.at) / 1000 : 0
  const lost = last ? Math.max(0, raw.lost - last.lost) : 0
  const got = last ? Math.max(0, raw.got - last.got) : 0
  return { raw, width: v.frameWidth || 0, height: v.frameHeight || 0, rtt: rtt == null ? null : Math.round(rtt), loss: lost + got ? lost / (lost + got) : 0,
    fps: s > 0.2 ? Math.round((raw.frames - last.frames) / s) : null, kbps: s > 0.2 ? Math.round(((raw.bytes - last.bytes) * 8) / s / 1000) : null }
}
/** good | fair | poor, or null while nothing was measured. */
export function connection(s) {
  if (!s || s.fps == null) return null
  if (s.fps < 3 || s.loss > 0.08 || s.rtt > 600) return 'poor'
  return s.fps < 8 || s.loss > 0.03 || s.rtt > 300 ? 'fair' : 'good'
}
/** The name of the size that arrived, e.g. "480p"; "Full HD" and "HD" only when the picture really has that many lines. */
export function sizeName(s) {
  const side = shortSide(s)
  return !side ? '' : side >= 1080 ? `Full HD (${side}p)` : side >= 720 ? `HD (${side}p)` : `${side}p`
}
