// Live camera between a phone and an authorised trainer (WebRTC). The existing WebSocket only carries the connection
// data; the server decides who may talk to whom (routers/exam.py) and never receives the video.
//
// If no direct connection is possible (some mobile networks, no TURN relay configured) the phone sends one small still
// picture every three seconds through the WebSocket instead. It is passed on in memory and never stored.
import { api } from './api'

const GATHER_MS = 2500
const STILL_MS = 3000
const QUALITY = { low: { bitrate: 150000, fps: 10, height: 240 }, high: { bitrate: 600000, fps: 15, height: 480 } }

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

/** Phone side: answers viewers. `stream()` returns the camera stream, or null while there is none. */
export class CameraSender {
  constructor({ aid, send, stream, video }) { Object.assign(this, { aid, send, stream, video, peers: new Map(), stills: new Map() }) }

  async tune(pc, quality) {
    const s = pc.getSenders().find((x) => x.track)
    const q = QUALITY[quality] || QUALITY.low
    if (!s) return
    const h = s.track.getSettings().height || 480
    const p = s.getParameters()
    p.encodings = p.encodings?.length ? p.encodings : [{}]
    Object.assign(p.encodings[0], { maxBitrate: q.bitrate, maxFramerate: q.fps, scaleResolutionDownBy: Math.max(1, h / q.height) })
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
      this.peers.set(m.viewer, n)
      n.addTrack(track, this.stream())
      await n.setLocalDescription(await n.createOffer())
      await gathered(n)
      if (this.peers.get(m.viewer) !== n) return
      this.reply(m.viewer, 'offer', { sdp: n.localDescription.sdp })
      n.quality = m.quality
      n.onconnectionstatechange = () => { if (['failed', 'closed'].includes(n.connectionState) && this.peers.get(m.viewer) === n) { n.close(); this.peers.delete(m.viewer) } }
    } else if (m.op === 'answer' && pc) {
      await pc.setRemoteDescription({ type: 'answer', sdp: m.sdp }).catch(() => {})
      await this.tune(pc, pc.quality)
    } else if (m.op === 'quality' && pc) await this.tune(pc, m.quality)
    else if (m.op === 'still') this.still(m.viewer, m.on)
    else if (m.op === 'bye') this.drop(m.viewer)
  }

  reply(viewer, op, extra) { return this.send({ type: 'rtc', assessment_id: this.aid, op, viewer, ...extra }) }

  still(viewer, on) {
    clearInterval(this.stills.get(viewer))
    this.stills.delete(viewer)
    if (!on) return
    const shot = () => {
      const v = this.video()
      if (!this.stream() || !v?.videoWidth) return
      const c = document.createElement('canvas')
      c.width = 320; c.height = Math.round((320 * v.videoHeight) / v.videoWidth)
      if (c.height > 320) { c.height = 320; c.width = Math.round((320 * v.videoWidth) / v.videoHeight) }
      c.getContext('2d').drawImage(v, 0, 0, c.width, c.height)
      this.reply(viewer, 'frame', { jpeg: c.toDataURL('image/jpeg', 0.5) })
    }
    shot()
    this.stills.set(viewer, setInterval(shot, STILL_MS))
  }

  /** The camera was started again: continue with the new picture without a new connection. */
  async replaceTrack() {
    const track = this.stream()?.getVideoTracks()[0] || null
    await Promise.all([...this.peers.values()].map((pc) => pc.getSenders()[0]?.replaceTrack(track).catch(() => {})))
  }

  drop(viewer) { this.still(viewer, false); this.peers.get(viewer)?.close(); this.peers.delete(viewer) }
  stop() { [...this.peers.keys(), ...this.stills.keys()].forEach((v) => this.drop(v)) }
}

/** Trainer side: one person's camera. onChange({ mode: connecting | live | still | offline | busy, stream, jpeg, relay }). */
export class CameraViewer {
  constructor({ aid, uid, send, onChange, quality = 'low' }) { Object.assign(this, { aid, uid, send, onChange, quality }); this.start() }

  msg(op, extra) { return this.send({ type: 'rtc', assessment_id: this.aid, user_id: this.uid, op, ...extra }) }

  start() {
    this.end(false)
    this.set({ mode: 'connecting', stream: null, jpeg: null })
    this.msg('view', { quality: this.quality })
    this.giveUp = setTimeout(() => this.toStills(), 12000)
  }

  set(x) { this.state = { ...this.state, ...x }; this.onChange(this.state) }

  toStills() {
    if (this.closed || this.state.mode === 'live') return
    this.pc?.close()
    this.pc = null
    this.set({ stream: null })
    this.msg('still', { on: true })
  }

  async on(m) {
    if (this.closed || m.assessment_id !== this.aid || m.user_id !== this.uid) return
    if (m.type === 'camera') { if (m.on) this.start(); else { this.end(false); this.set({ mode: 'offline', stream: null, jpeg: null }) } return }
    if (m.type !== 'rtc') return
    if (m.op === 'offline' || m.op === 'busy') { clearTimeout(this.giveUp); this.set({ mode: m.op, stream: null }) }
    else if (m.op === 'frame') this.set({ mode: 'still', jpeg: m.jpeg })
    else if (m.op === 'offer') {
      this.pc?.close()
      const pc = this.pc = new RTCPeerConnection({ iceServers: await iceServers() })
      pc.ontrack = (e) => { this.incoming = e.streams[0] || new MediaStream([e.track]) }
      pc.onconnectionstatechange = () => {
        if (this.pc !== pc) return
        if (pc.connectionState === 'connected') { clearTimeout(this.giveUp); this.msg('still', { on: false }); this.set({ mode: 'live', stream: this.incoming, jpeg: null }) }
        if (pc.connectionState === 'failed') { this.state = { ...this.state, mode: 'connecting' }; this.toStills() }
        if (pc.connectionState === 'disconnected') this.set({ mode: 'connecting' })
      }
      try {
        await pc.setRemoteDescription({ type: 'offer', sdp: m.sdp })
        await pc.setLocalDescription(await pc.createAnswer())
        await gathered(pc)
        if (this.pc === pc) this.msg('answer', { sdp: pc.localDescription.sdp })
      } catch { this.toStills() }
    }
  }

  setQuality(q) { if (q !== this.quality) { this.quality = q; this.msg('quality', { quality: q }) } }
  end(tell = true) { clearTimeout(this.giveUp); this.pc?.close(); this.pc = null; if (tell) this.msg('bye') }
  close() { this.closed = true; this.end() }
}
