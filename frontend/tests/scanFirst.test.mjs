import test from 'node:test'
import assert from 'node:assert/strict'
import jsQR from 'jsqr'
import { revealed, screenFor, stillOpen } from '../src/lib/singleQr.js'
import { onCorners, qrPath } from '../src/lib/qrPath.js'

const s = (cur, x = {}) => ({ state: 'active', timed: true, presentation: 'scan_first', answered: 0, total: 3, current: cur && { id: 7, answered: false, ...cur }, rescan: null, answer: null, ...x })
const answer = { id: 7, number: 2, total: 3, letters: ['A', 'B'], answer_pass: 'p', timing: { closes_at: 1 }, already_answered: null, rescan: null }

test('scan first: every state of a question has its own screen', () => {
  assert.equal(screenFor(s(null), '4'), 'wait')
  assert.equal(screenFor(s({ phase: 'scanning', ready: false }), '4'), 'scan')
  assert.equal(screenFor(s({ phase: 'scanning', ready: true }), '4'), 'ready')
  assert.equal(screenFor(s({ phase: 'running', ready: true }, { answer }), '4'), 'answer')
  assert.equal(screenFor(s({ phase: 'running', ready: false }), '4'), 'missed')
  assert.equal(screenFor(s({ phase: 'running', ready: true, answered: true }), '4'), 'wait')
  assert.equal(screenFor(s({ phase: 'running', ready: false }, { rescan: { question: 1, answer } }), '4'), 'answer')
  assert.equal(screenFor(s({ phase: 'running' }, { state: 'ended' }), '4'), 'ended')
})

test('scan first: the letters come only from the server, after the reveal', () => {
  assert.equal(revealed(s({ phase: 'scanning', ready: true })), null)
  const q = revealed(s({ phase: 'running', ready: true }, { answer }))
  assert.deepEqual([q.question.number, q.letters, q.answer_pass], [2, ['A', 'B'], 'p'])
  assert.equal(stillOpen(q, s({ phase: 'running' })), true)
  assert.equal(stillOpen(q, s(null)), false)
  assert.equal(stillOpen(q, s({ phase: 'running', id: 8 })), false)
})

/** Draw the path (rectangles "Mx yhWv1h-Wz") into pixels. */
function raster({ n, d }, k = 6) {
  const px = new Uint8ClampedArray(n * k * n * k * 4).fill(255)
  for (const [, x, y, w] of d.matchAll(/M(\d+) (\d+)h(\d+)v1h-\d+z/g)) {
    for (let j = y * k; j < (Number(y) + 1) * k; j++) for (let i = x * k; i < (Number(x) + Number(w)) * k; i++) { const o = (j * n * k + i) * 4; px[o] = px[o + 1] = px[o + 2] = 0 }
  }
  return [px, n * k, n * k]
}
test('QR-Only: the drawing has exactly the content of the confirmed code', () => {
  for (const text of ['https://example.org/q/AbCdEf0123456789_-xyz', 'https://example.org/a/0123456789abcdef', 'x'.repeat(300)]) assert.equal(jsQR(...raster(qrPath(text)))?.data, text)
  assert.equal(qrPath('x'.repeat(5000)), null)              // cannot be encoded: no drawing, no error
})

test('QR-Only: the drawing lies on the corners of the code', () => {
  const q = { n: 25, quiet: 2 }
  const m = onCorners([{ x: 100, y: 50 }, { x: 310, y: 50 }, { x: 310, y: 260 }, { x: 100, y: 260 }], q).match(/-?[\d.]+/g).map(Number)
  const at = (x, y) => [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]].map(Math.round)
  assert.deepEqual(at(2, 2), [100, 50])
  assert.deepEqual(at(23, 23), [310, 260])
})
