// Live camera between a phone and an authorised trainer (WebRTC). The existing WebSocket only carries the connection
// data; the server decides who may talk to whom (routers/exam.py) and never receives the video.
//
// If no direct connection is possible (some mobile networks, no TURN relay configured) the phone sends one small still
// picture every three seconds through the WebSocket instead. It is passed on in memory and never stored.
//
// Quality (lib/videoQuality.js): the trainer's page asks for a level, the phone checks every three seconds what it and the
// connection can keep up with, sends less when needed and more again later. WebRTC itself reacts faster in between.
import { api } from './api'
import { Adapter, encoding, levelOf, phoneLimit, receiverSample, senderSample, shortSide } from './videoQuality'

const GATHER_MS = 2500
const STILL_MS = 3000
const CHECK_MS = 3000
const STATS_MS = 2000
const RETRY_MS = 30000                             // from still pictures back to live video, then less often
const STILL_MAX = 58000                            // the server accepts 60,000 characters

let servers = null
async function iceServers() {
  if (!servers || Date.now() - servers.at > 3600000) {
    const r = await api('/api/exam/ice', { retry: false }).catch(() => null)
    if (!r) return []
    servers = { at: Date.now(), list: r.ice_servers }
  }
  return servers.list
}
/** Send the connection data once, when all addresses are known (or after 2.5 s), instead of many small messages. */
const gathered = (pc) => new Promise((done) => {
  if (pc.iceGatheringState === 'complete') { done(); return }
  const t = setTimeout(done, GATHER_MS)
  pc.addEventListener('icegatheringstatechange', () => { if (pc.iceGatheringState === 'complete') { clearTimeout(t); done() } })
})

let power = null
/** What this phone should send at most: data saver, slow network, low battery, little memory. */
function limit() {
  if (power === null) { power = {}; navigator.getBattery?.().then((b) => { power = b }).catch(() => {}) }
  const c = navigator.connection || {}
  return phoneLimit({ memory: navigator.deviceMemory, cores: navigator.hardwareConcurrency, saveData: c.saveData, network: c.effectiveType, battery: power.level, charging: power.charging })
}

/** Full HD in software makes a phone hot. If its encoder chip knows only H.264, offer that first; the rest stays possible. */
let codecs
async function chipFirst(pc) {
  if (codecs === undefined) {
    codecs = null
    try {
      const all = RTCRtpSender.getCapabilities('video').codecs
      const ask = (type) => navigator.mediaCapabilities.encodingInfo({ type: 'webrtc', video: { contentType: type, width: 1280, height: 720, bitrate: 2000000, framerate: 30 } })
      const [vp8, h264] = await Promise.all([ask('video/VP8'), ask('video/H264')])
      const is264 = (c) => c.mimeType.toLowerCase() === 'video/h264'
      if (!vp8.powerEfficient && h264.supported && h264.powerEfficient && all.some(is264)) codecs = [...all.filter(is264), ...all.filter((c) => !is264(c))]
    } catch { /* this browser does not tell: its own order is fine */ }
  }
  if (codecs) try { pc.getTransceivers()[0]?.setCodecPreferences(codecs) } catch { /* keep the order of the browser */ }
}

/** Phone side: answers viewers. `stream()` returns the camera stream, or null while there is none. `film(level)` asks the
 *  camera for the size that the best viewer needs, so that it runs in HD only while somebody looks at it in HD. */
export class CameraSender {
  constructor({ aid, send, stream, video, film }) {
    Object.assign(this, { aid, send, stream, video, film, peers: new Map(), stills: new Map() })
    this.timer = setInterval(() => this.check(), CHECK_MS)
  }

  level(pc) { return pc.adapter.push(null, Math.min(pc.want, limit())) }

  /** Every viewer again: after a change of the camera size or of a wish. */
  async retune() {
    const open = [...this.peers.values()].filter((pc) => pc.ready)
    await Promise.all(open.map((pc) => this.tune(pc)))
    this.film?.(Math.max(0, ...open.map((pc) => this.level(pc))))
  }

  async check() {
    if (this.checking) return
    this.checking = true
    try {
      const most = limit()
      let changed = false
      for (const pc of this.peers.values()) {
        if (!pc.ready || pc.connectionState !== 'connected') continue
        const before = pc.level
        const s = senderSample(await pc.getStats().catch(() => null))
        if (pc.adapter.push(s, Math.min(pc.want, most)) !== before) changed = true
      }
      if (changed) await this.retune()
    } finally { this.checking = false }
  }

  async tune(pc) {
    const s = pc.getSenders().find((x) => x.track)
    pc.level = this.level(pc)
    if (!s) return
    const p = s.getParameters()
    p.encodings = p.encodings?.length ? p.encodings : [{}]
    Object.assign(p.encodings[0], encoding(pc.level, shortSide(s.track.getSettings()) || shortSide({ width: this.video()?.videoWidth, height: this.video()?.videoHeight })))
    await s.setParameters(p).catch(() => {})
  }

  async on(m) {
    if (m.type !== 'rtc' || m.assessment_id !== this.aid) return
    const pc = this.peers.get(m.viewer)
    if (m.op === 'view') {
      pc?.close()
      const track = this.stream()?.getVideoTracks()[0]
      if (!track) return
      const n = new RTCPeerConnection({ iceServers: await iceServers() })
      Object.assign(n, { want: levelOf(m.quality), adapter: new Adapter() })
      this.peers.set(m.viewer, n)
      n.addTrack(track, this.stream())
      await chipFirst(n)
      await n.setLocalDescription(await n.createOffer())
      await gathered(n)
      if (this.peers.get(m.viewer) !== n) return
      this.reply(m.viewer, 'offer', { sdp: n.localDescription.sdp })
      n.onconnectionstatechange = () => { if (['failed', 'closed'].includes(n.connectionState) && this.peers.get(m.viewer) === n) { n.close(); this.peers.delete(m.viewer); this.retune() } }
    } else if (m.op === 'answer' && pc) {
      await pc.setRemoteDescription({ type: 'answer', sdp: m.sdp }).catch(() => {})
      pc.ready = true
      await this.retune()
    } else if (m.op === 'quality' && pc) { pc.want = levelOf(m.quality); await this.retune() }
    else if (m.op === 'still') this.still(m.viewer, m.on, levelOf(m.quality) >= 720 ? 640 : 320)
    else if (m.op === 'bye') this.drop(m.viewer)
  }

  reply(viewer, op, extra) { return this.send({ type: 'rtc', assessment_id: this.aid, op, viewer, ...extra }) }

  still(viewer, on, long = 320) {
    clearInterval(this.stills.get(viewer))
    this.stills.delete(viewer)
    if (!on) return
    const shot = () => {
      const v = this.video()
      if (!this.stream() || !v?.videoWidth) return
      const c = document.createElement('canvas')
      const k = Math.min(1, long / Math.max(v.videoWidth, v.videoHeight))
      c.width = Math.round(v.videoWidth * k); c.height = Math.round(v.videoHeight * k)
      c.getContext('2d').drawImage(v, 0, 0, c.width, c.height)
      let jpeg = null
      for (const q of [0.6, 0.4, 0.2]) if (!jpeg || jpeg.length > STILL_MAX) jpeg = c.toDataURL('image/jpeg', q)
      this.reply(viewer, 'frame', { jpeg })
    }
    shot()
    this.stills.set(viewer, setInterval(shot, STILL_MS))
  }

  /** The camera was started again: continue with the new picture without a new connection. */
  async replaceTrack() {
    const track = this.stream()?.getVideoTracks()[0] || null
    await Promise.all([...this.peers.values()].map((pc) => pc.getSenders()[0]?.replaceTrack(track).catch(() => {})))
    await this.retune()
  }

  drop(viewer) { this.still(viewer, false); this.peers.get(viewer)?.close(); if (this.peers.delete(viewer)) this.retune() }
  stop() { clearInterval(this.timer); this.film = null; [...this.peers.keys(), ...this.stills.keys()].forEach((v) => this.drop(v)) }
}

/** Trainer side: one person's camera. onChange({ mode: connecting | live | still | offline | busy, stream, jpeg, stats }).
 *  stats: what this browser really received (size, pictures per second, data rate, loss, delay), never what was asked for. */
export class CameraViewer {
  constructor({ aid, uid, send, onChange, quality = 'low' }) { Object.assign(this, { aid, uid, send, onChange, quality }); this.start() }

  msg(op, extra) { return this.send({ type: 'rtc', assessment_id: this.aid, user_id: this.uid, op, ...extra }) }

  start(quiet = false) {                              // quiet: the still pictures stay visible while live video is tried again
    this.end(false)
    if (!quiet) { this.tries = 0; this.set({ mode: 'connecting', stream: null, jpeg: null, stats: null }) }
    this.msg('view', { quality: this.quality })
    this.giveUp = setTimeout(() => this.toStills(), 12000)
  }

  set(x) { this.state = { ...this.state, ...x }; this.onChange(this.state) }

  toStills() {
    if (this.closed || this.state.mode === 'live') return
    this.pc?.close()
    this.pc = null
    this.set({ stream: null, stats: null })
    this.msg('still', { on: true, quality: this.quality })
    clearTimeout(this.retry)
    this.retry = setTimeout(() => this.start(true), RETRY_MS * 2 ** Math.min(3, this.tries || 0))
    this.tries = (this.tries || 0) + 1
  }

  /** Read every two seconds while live. */
  async measure() {
    const pc = this.pc
    if (!pc || this.state.mode !== 'live') return
    const s = receiverSample(await pc.getStats().catch(() => null), this.raw)
    if (!s || this.closed || this.pc !== pc) return
    this.raw = s.raw
    delete s.raw
    this.set({ stats: s })
  }

  async on(m) {
    if (this.closed || m.assessment_id !== this.aid || m.user_id !== this.uid) return
    if (m.type === 'camera') { if (m.on) this.start(); else { this.end(false); this.set({ mode: 'offline', stream: null, jpeg: null }) } return }
    if (m.type !== 'rtc') return
    if (m.op === 'offline' || m.op === 'busy') { clearTimeout(this.giveUp); clearTimeout(this.retry); this.set({ mode: m.op, stream: null, stats: null }) }
    else if (m.op === 'frame') { if (this.state.mode !== 'live') this.set({ mode: 'still', jpeg: m.jpeg }) }      // one may still be on its way
    else if (m.op === 'offer') {
      this.pc?.close()
      const pc = this.pc = new RTCPeerConnection({ iceServers: await iceServers() })
      pc.ontrack = (e) => { this.incoming = e.streams[0] || new MediaStream([e.track]) }
      pc.onconnectionstatechange = () => {
        if (this.pc !== pc) return
        if (pc.connectionState === 'connected') { clearTimeout(this.giveUp); this.msg('still', { on: false }); this.tries = 0; this.set({ mode: 'live', stream: this.incoming, jpeg: null }); clearInterval(this.timer); this.raw = null; this.timer = setInterval(() => this.measure(), STATS_MS) }
        if (pc.connectionState === 'failed') { this.state = { ...this.state, mode: 'connecting' }; this.toStills() }
        if (pc.connectionState === 'disconnected') this.set({ mode: 'connecting', stats: null })
      }
      try {
        await pc.setRemoteDescription({ type: 'offer', sdp: m.sdp })
        await pc.setLocalDescription(await pc.createAnswer())
        await gathered(pc)
        if (this.pc === pc) this.msg('answer', { sdp: pc.localDescription.sdp })
      } catch { this.toStills() }
    }
  }

  setQuality(q) {
    if (q === this.quality) return
    this.quality = q
    if (this.state.mode === 'still') this.msg('still', { on: true, quality: q })
    this.msg('quality', { quality: q })
  }

  end(tell = true) { clearTimeout(this.giveUp); clearTimeout(this.retry); clearInterval(this.timer); this.pc?.close(); this.pc = null; if (tell) this.msg('bye') }
  close() { this.closed = true; this.end() }
}
