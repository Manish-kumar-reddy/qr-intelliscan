// node --test tests/   (no browser, no camera)
import test from 'node:test'
import assert from 'node:assert/strict'
import { FaceRules, distinct, parts } from '../src/lib/faceRules.js'

const CFG = { multi_face: true, no_face: true, multi_face_s: 4, no_face_s: 10 }
const OK = { light: 120, contrast: 50 }
/** seq: [[faces, seconds, picture?], ...], one sample a second. Returns "time:op:kind". */
function run(seq, cfg = CFG) {
  const r = new FaceRules(cfg); const out = []; let t = 0
  for (const [faces, seconds, pic] of seq) for (let i = 0; i < seconds; i += 1) { r.push(t * 1000, { faces, ...OK, ...pic }).forEach((x) => out.push(x.op === 'open' ? `${t}:open:${x.kind}:${x.start / 1000}${x.detail.faces ? `:${x.detail.faces}` : ''}${x.detail.low_light ? ':dark' : ''}` : `${t}:close:${x.kind}`)); t += 1 }
  return out
}

test('one person: nothing', () => assert.deepEqual(run([[1, 600]]), []))
test('a second face for 3 seconds is ignored', () => assert.deepEqual(run([[1, 10], [2, 3], [1, 30]]), []))
test('a second face for longer is one incident, from its beginning', () => assert.deepEqual(run([[1, 10], [2, 60], [1, 10]]), ['14:open:multi_face:10:2', '72:close:multi_face']))
test('a missed frame does not split or restart it', () => assert.deepEqual(run([[1, 5], [2, 3], [1, 1], [2, 20], [1, 1], [2, 10], [1, 10]]), ['9:open:multi_face:5:2', '42:close:multi_face']))
test('more faces later update the same incident', () => assert.deepEqual(run([[2, 8], [3, 5], [1, 5]]), ['4:open:multi_face:0:2', '8:open:multi_face:0:3', '15:close:multi_face']))
test('flickering between one and two never reports', () => assert.deepEqual(run(Array.from({ length: 30 }, (_, i) => [i % 4 === 0 ? 2 : 1, 1])), []))
test('no face for 9 s: nothing; for longer: one incident', () => {
  assert.deepEqual(run([[1, 5], [0, 10], [1, 20]]), [])
  assert.deepEqual(run([[1, 5], [0, 30], [1, 10]]), ['15:open:no_face:5', '37:close:no_face'])
})
test('black picture is a covered camera, not "no face"', () => assert.deepEqual(run([[1, 5], [0, 20, { light: 3, contrast: 2 }], [1, 10]]), ['10:open:camera_obstructed:5:dark', '27:close:camera_obstructed']))
test('poor light with a face is fine; without one it is marked', () => {
  assert.deepEqual(run([[1, 60, { light: 20, contrast: 15 }]]), [])
  assert.deepEqual(run([[0, 12, { light: 20, contrast: 15 }]]), ['10:open:no_face:0:dark'])
})
test('without the detector only a covered camera is noticed', () => assert.deepEqual(run([[null, 30], [null, 8, { light: 2, contrast: 1 }]]), ['35:open:camera_obstructed:30:dark']))
test('switched off means off', () => assert.deepEqual(run([[2, 30], [0, 30]], { ...CFG, multi_face: false, no_face: false }), []))
test('reset closes what is open', () => {
  const r = new FaceRules(CFG)
  for (let t = 0; t < 6; t += 1) r.push(t * 1000, { faces: 2, ...OK })
  assert.deepEqual(r.reset(), [{ op: 'close', kind: 'multi_face' }])
  assert.deepEqual(r.push(7000, { faces: 2, ...OK }), [])
})

test('the same face seen in two parts of the picture is one face', () => {
  assert.equal(distinct([{ x: 100, y: 50, w: 80, h: 80 }, { x: 104, y: 54, w: 70, h: 74 }]), 1)
  assert.equal(distinct([{ x: 100, y: 50, w: 80, h: 80 }, { x: 300, y: 60, w: 50, h: 50 }]), 2)
  assert.equal(distinct([{ x: 0, y: 0, w: 80, h: 80 }, { x: 70, y: 0, w: 80, h: 80 }]), 2)   // two heads close together
  assert.equal(distinct([]), 0)
})

test('the extra parts stay inside the picture', () => {
  for (const [w, h] of [[640, 480], [480, 640], [1280, 720], [320, 320]]) for (const [x, y, s] of parts(w, h)) assert.ok(x >= 0 && y >= 0 && s > 0 && x + s <= w && y + s <= h, `${w}x${h}: ${x},${y},${s}`)
})
