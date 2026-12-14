import test from 'node:test'
import assert from 'node:assert/strict'
import { Adapter, capture, captureSide, connection, encoding, levelOf, phoneLimit, receiverSample, senderSample, sizeName, wanted } from '../src/lib/videoQuality.js'
import { canFilmMore, Escalation, FarSearch, rear, tiles } from '../src/lib/farSearch.js'
import { picture, tuneCamera } from '../src/lib/cameraTune.js'

const fine = { reason: 'none', loss: 0, fps: 30, sourceFps: 30, available: 9e6 }
const run = (a, s, n, want = 1080) => { let l; for (let i = 0; i < n; i++) l = a.push(s, want); return l }

test('cards stay small, the enlarged picture gets up to Full HD', () => {
  assert.equal(wanted('auto', 3), 480); assert.equal(wanted('auto', 9), 360); assert.equal(wanted('auto', 1, true), 1080)
  assert.equal(wanted('1080', 9), 480); assert.equal(wanted('1080', 2), 720)
  assert.equal(wanted('360', 1), 360); assert.equal(wanted('360', 1, true), 360)      // Data Saver also counts for the large picture
  assert.equal(wanted('nonsense', 2), 480)
})
test('names from the network: new levels, names of older pages, nonsense', () => {
  assert.deepEqual(['1080', '360', 'high', 'low', undefined, 'constructor', '4320'].map(levelOf), [1080, 360, 480, 240, 240, 240, 240])
})
test('a small camera picture is never enlarged and gets the data rate of its real size', () => {
  const e = encoding(1080, 480)
  assert.equal(e.scaleResolutionDownBy, 1); assert.equal(e.maxBitrate, 800_000)
  assert.deepEqual(encoding(1080, 1080), { maxBitrate: 4_500_000, maxFramerate: 30, scaleResolutionDownBy: 1 })
  assert.equal(encoding(360, 1080).scaleResolutionDownBy, 3)
})
test('the phone films in HD only for HD', () => {
  assert.deepEqual([0, 240, 480, 720, 1080].map(captureSide), [480, 480, 480, 720, 1080])
  assert.equal(capture(1080).width.ideal, 1920); assert.equal(capture(480).frameRate.ideal, 20)
  assert.ok(!('aspectRatio' in capture(720)) && !('exact' in capture(1080).width))
})
test('limits of the phone; unknown values never limit', () => {
  assert.equal(phoneLimit({}), 1080); assert.equal(phoneLimit({ memory: 8, cores: 8, network: '4g', battery: 0.9 }), 1080)
  assert.equal(phoneLimit({ memory: 2, cores: 8 }), 720); assert.equal(phoneLimit({ network: '3g' }), 480)
  assert.equal(phoneLimit({ battery: 0.1, charging: false }), 480); assert.equal(phoneLimit({ battery: 0.1, charging: true }), 1080)
  assert.equal(phoneLimit({ saveData: true }), 360)
})
test('a poor network lowers the level step by step and it comes back', () => {
  const a = new Adapter()
  const poor = { ...fine, reason: 'bandwidth', available: 300_000 }
  assert.equal(run(a, fine, 3), 1080)
  assert.equal(run(a, poor, 1), 1080); assert.equal(run(a, poor, 1), 720)            // one bad check is not enough
  assert.equal(run(a, poor, 20), 360)                                              // 300 kbit/s is enough for 360, not for more
  assert.equal(run(a, { ...poor, available: 90_000 }, 4), 240)
  assert.equal(run(a, fine, 5), 360)
  // measured in Chrome after the network recovered: the estimate stays at 1.5 times the allowed rate and the reason stays
  assert.equal(run(a, { ...fine, reason: 'bandwidth', available: 545_000 }, 5), 480); assert.equal(run(a, fine, 10), 1080)
})
test('a failed step up makes the next try wait longer', () => {
  const a = new Adapter()
  const lossy = { ...fine, loss: 0.2 }
  run(a, lossy, 2); run(a, fine, 5); assert.equal(a.limit, 1080)
  run(a, lossy, 2); assert.equal(a.limit, 720)
  assert.equal(run(a, fine, 5), 720); assert.equal(run(a, fine, 5), 1080)
})
test('a difficult picture is not a poor network; a slow phone is noticed', () => {
  const a = new Adapter()
  assert.equal(run(a, { ...fine, reason: 'bandwidth', available: 9e6 }, 20), 1080)
  assert.equal(run(a, { ...fine, fps: 9 }, 2), 720)
  assert.equal(run(new Adapter(), { ...fine, reason: 'cpu' }, 4), 720)
  assert.equal(run(new Adapter(), { ...fine, fps: 12, sourceFps: 12 }, 20), 1080)     // a dark room: the camera itself is slow
  assert.equal(run(new Adapter(), null, 20), 1080)
})
test('only measured numbers are shown', () => {
  const at = (timestamp, framesDecoded, packetsLost = 0) => [{ type: 'inbound-rtp', kind: 'video', timestamp, framesDecoded, packetsLost, packetsReceived: framesDecoded * 3, bytesReceived: framesDecoded * 1000, frameWidth: 480, frameHeight: 640 }, { type: 'candidate-pair', nominated: true, currentRoundTripTime: 0.05 }]
  const one = receiverSample(at(0, 0)); assert.equal(one.fps, null); assert.equal(connection(one), null)
  const two = receiverSample(at(2000, 40), one.raw)
  assert.equal(two.fps, 20); assert.equal(two.kbps, 160); assert.equal(two.rtt, 50); assert.equal(connection(two), 'good')
  assert.equal(connection(receiverSample(at(4000, 80, 60), two.raw)), 'poor')
  assert.equal(receiverSample([]), null); assert.equal(senderSample([]), null)
  assert.equal(sizeName({ width: 480, height: 640 }), '480p'); assert.equal(sizeName({ width: 1000, height: 1900 }), 'HD (1000p)'); assert.equal(sizeName({ width: 1080, height: 1920 }), 'Full HD (1080p)')
})
test('focus, exposure and white balance only where the camera offers them, always sent together', async () => {
  assert.deepEqual(picture({}, { zoom: 2, torch: true }), {})
  const caps = { focusMode: ['manual', 'continuous'], exposureMode: ['manual'], whiteBalanceMode: ['continuous'], zoom: { min: 1, max: 4 }, torch: true }
  const got = []
  const track = { getCapabilities: () => caps, applyConstraints: async (c) => { if (c.advanced[0].torch) throw new Error('no'); got.push(c.advanced[0]) } }
  await tuneCamera(track, { zoom: 9 })
  assert.deepEqual(got.pop(), { focusMode: 'continuous', whiteBalanceMode: 'continuous', zoom: 4 })
  await assert.rejects(tuneCamera(track, { torch: true }, { strict: true }))
  await tuneCamera(track)                                                          // the refused light is forgotten, the zoom is not
  assert.deepEqual(got.pop(), { focusMode: 'continuous', whiteBalanceMode: 'continuous', zoom: 4 })
  await tuneCamera(null); await tuneCamera({})
})
test('parts cover the whole picture, the middle first', () => {
  for (const [w, h] of [[887, 1920], [1774, 3840], [3840, 2160], [1300, 1300]]) {
    const t = tiles(w, h, 1280)
    assert.equal(t[0].x, (w - t[0].w) / 2)
    for (let x = 5; x < w; x += 60) for (let y = 5; y < h; y += 60) assert.ok(t.some((r) => x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h), `${x},${y} of ${w}x${h}`)
    assert.ok(t.every((r) => r.x >= 0 && r.y >= 0 && r.x + r.w <= w + 0.01 && r.y + r.h <= h + 0.01))
  }
})
test('whole picture and parts alternate, and a far code is followed', () => {
  const s = new FarSearch()
  assert.equal(s.next(900, 1200, 1280, 1280, 0), null); assert.equal(s.next(900, 1200, 1280, 1280, 0), null)       // small camera: no parts
  const f = new FarSearch()
  const parts = Array.from({ length: 40 }, (_, i) => f.next(1774, 3840, 1280, 1280, i * 100))
  assert.equal(parts.filter((x) => !x).length, 20)
  assert.equal(new Set(parts.filter(Boolean).map((r) => `${r.x},${r.y}`)).size, tiles(1774, 3840, 1280).length)
  const part = { x: 0, y: 0, w: 1280, h: 1280 }
  f.saw(part, [{ corners: [{ x: 1200, y: 1200 }, { x: 1240, y: 1240 }] }], 40, 4000)
  assert.deepEqual(f.hit, { x: 494, y: 580, w: 1280, h: 1280 })
})
test('a slow phone searches less and rests longer', () => {
  const f = new FarSearch()
  for (let i = 0; i < 20; i++) f.saw(null, [], 700, 0)
  assert.ok(f.slow); assert.ok(f.rest(110) >= 340 && f.rest(110) <= 600)
  assert.equal(Array.from({ length: 30 }, (_, i) => f.next(1080, 1920, 1280, 1280, 1e5 + i * 1000)).filter(Boolean).length, 10)
})
test('4K only where possible, not for long, never again on a slow phone; zoom steps only until the person zooms', () => {
  assert.ok(canFilmMore({ width: { max: 4000 } }, 8)); assert.ok(canFilmMore({ width: { max: 4000 } })); assert.ok(!canFilmMore({ width: { max: 4000 } }, 2)); assert.ok(!canFilmMore({ width: { max: 1920 } }, 8)); assert.ok(!canFilmMore({}))
  assert.equal(rear(true).width.ideal, 3840)
  const e = new Escalation({ more: true, now: 0 })
  assert.equal(e.push({ now: 1000, idle: 1000, farIdle: 1000 }), null)
  assert.deepEqual(e.push({ now: 3000, idle: 3000, farIdle: 3000 }), { high: true })
  assert.equal(e.push({ now: 9000, idle: 9000, farIdle: 9000 }), null)
  assert.deepEqual(e.push({ now: 24000, idle: 24000, farIdle: 24000 }), { high: false })
  assert.equal(e.push({ now: 30000, idle: 30000, farIdle: 30000 }), null)
  assert.deepEqual(e.push({ now: 45000, idle: 45000, farIdle: 45000 }), { high: true })
  assert.deepEqual(e.push({ now: 46000, idle: 9, farIdle: 9, slow: true }), { high: false })
  assert.equal(e.push({ now: 99000, idle: 9e4, farIdle: 9e4 }), null)
  const z = new Escalation({ zoom: { min: 0.6, max: 2.5 }, now: 0 })
  assert.deepEqual(z.push({ now: 5000, idle: 5000, farIdle: 5000 }), { zoom: 2 }); assert.equal(z.push({ now: 6000, idle: 6000, farIdle: 6000 }), null)
  assert.deepEqual(z.push({ now: 8000, idle: 8000, farIdle: 8000 }), { zoom: 1 })
  z.zoom = null; assert.equal(z.push({ now: 20000, idle: 20000, farIdle: 20000 }), null)
})
