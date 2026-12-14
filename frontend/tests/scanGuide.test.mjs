import test from 'node:test'
import assert from 'node:assert/strict'
import { choices, guidance, placeLetters } from '../src/lib/scanGuide.js'

const size = { w: 390, h: 844 }
const at = (x, y, s = 30) => [{ x: x - s, y: y - s }, { x: x + s, y: y - s }, { x: x + s, y: y + s }, { x: x - s, y: y + s }]
const code = (letter, x, y, info = {}) => ({ data: letter + x, disp: at(x, y), info: { valid: true, checked: true, letter, question: 1, options: 4, aid: 1, ...info } })
const say = (tracks, more = {}) => guidance({ status: 'live', size, idle: 0, others: tracks.some((t) => t.info.checked && !t.info.valid), checking: tracks.some((t) => !t.info.checked), ...choices(tracks), ...more })

test('only confirmed codes can be chosen, in order of their letters', () => {
  const r = choices([code('C', 10, 10), code('A', 50, 10), code('B', 90, 10, { valid: false }), { data: 'x', disp: at(1, 1), info: {} }])
  assert.deepEqual(r.list.map((t) => t.info.letter), ['A', 'C'])
  assert.equal(r.options, 4)
})
test('codes of two questions are never mixed', () => {
  const q2 = (l, x) => code(l, x, 300, { question: 2 })
  const tie = choices([code('A', 10, 10), q2('A', 60)])
  assert.ok(tie.mixed); assert.equal(tie.list.length, 0)
  const most = choices([code('A', 10, 10), code('B', 60, 10), q2('C', 90)])
  assert.deepEqual(most.list.map((t) => t.info.letter), ['A', 'B']); assert.equal(most.question, 1)
})
test('guidance names the missing direction and never asks to tap when nothing can be chosen', () => {
  assert.match(say([]), /Point the back camera/)
  assert.match(say([], { idle: 9000 }), /No code found yet/)
  assert.match(say([], { dark: true }), /Too dark/)
  assert.match(say([code('A', 60, 400, { valid: false })]), /not part of your assessment/)
  assert.match(say([code('A', 350, 400), code('B', 340, 420)]), /2 of 4 answers in view\. Move the phone a little right/)
  assert.match(say([code('A', 195, 430)]), /Step back/)
  assert.match(say(['A', 'B', 'C', 'D'].map((l, i) => code(l, 60 + i * 90, 420))), /Tap the letter/)
  assert.equal(guidance({ status: 'error', error: 'x' }), 'x')
})
test('2 to 10 letters never overlap and stay on the screen', () => {
  for (let n = 2; n <= 10; n++) {
    const p = placeLetters(Array.from({ length: n }, (_, i) => code(String.fromCharCode(65 + i), 180 + (i % 2) * 20, 380 + i * 6)), size)
    assert.equal(p.length, n)
    for (const a of p) assert.ok(a.x >= 28 && a.x <= size.w - 28 && a.y >= 84 && a.y <= size.h - 200, `${n}: ${a.x},${a.y}`)
    for (const a of p) for (const b of p) if (a !== b) assert.ok(Math.hypot(a.x - b.x, a.y - b.y) > 48, `${n} letters: ${Math.hypot(a.x - b.x, a.y - b.y)}`)
  }
})
