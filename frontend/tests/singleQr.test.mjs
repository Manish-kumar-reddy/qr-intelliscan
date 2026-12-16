import test from 'node:test'
import assert from 'node:assert/strict'
import { noCode, revealed, screenFor, stillOpen, trainerPaced, waits } from '../src/lib/singleQr.js'
import { fitFont } from '../src/lib/fitFont.js'
import { classify, refine } from '../src/lib/qrLabel.js'
import { guidance, choices } from '../src/lib/scanGuide.js'

const s = (x = {}) => ({ state: 'active', timed: true, answered: 0, total: 3, current: { id: 7, answered: false }, rescan: null, ...x })
test('the scanner opens only when there is a question to answer', () => {
  assert.equal(screenFor(null, null), 'scan')
  assert.equal(screenFor(null, '4'), 'loading')
  assert.equal(screenFor(s(), '4'), 'scan')
  assert.equal(screenFor(s({ current: { id: 7, answered: true }, answered: 1 }), '4'), 'wait')
  assert.equal(screenFor(s({ current: null }), '4'), 'wait')
  assert.equal(screenFor(s({ timed: false, current: null }), '4'), 'scan')
  assert.equal(screenFor(s({ state: 'scheduled' }), '4'), 'before')
  assert.equal(screenFor(s({ state: 'ended' }), '4'), 'ended')
  assert.equal(screenFor(s({ answered: 3 }), '4'), 'finished')
  assert.equal(screenFor(s({ answered: 3, rescan: { question: 1 } }), '4'), 'scan')
})
test('letters of an earlier question are left when the next one runs', () => {
  const q = { question: { id: 7 } }
  assert.ok(stillOpen(q, s())); assert.ok(stillOpen(q, null))
  assert.ok(!stillOpen(q, s({ current: { id: 8, answered: false } })))
  assert.ok(!stillOpen(q, s({ current: null }))); assert.ok(!stillOpen(q, s({ state: 'ended' })))
  assert.ok(stillOpen({ ...q, rescan: { id: 1 } }, s({ current: null })))
  assert.ok(stillOpen(q, s({ timed: false, current: null })))
})
test('question codes are recognised and described', () => {
  const c = classify('https://host.example/q/AbC_123-xyz')
  assert.equal(c.kind, 'question'); assert.ok(c.app)
  assert.equal(refine(c, { type: 'question', valid: true }, 'answer').label, 'Open Question')
  const g = (x) => guidance({ status: 'live', size: { w: 1, h: 1 }, idle: 0, single: true, ...choices([]), ...x })
  assert.equal(g({}), 'Point the back camera at the QR code on the big screen.')
  assert.equal(g({ found: 3 }), 'Question 3 found.')
  assert.equal(g({ others: true, refused: 'This code has expired.' }), 'This code has expired.')
  assert.match(g({ others: true }), /large QR code/)
})
test('the largest font that fits', () => {
  assert.equal(fitFont((p) => p <= 31, 14, 54), 31); assert.equal(fitFont(() => true, 14, 54), 54); assert.equal(fitFont(() => false, 14, 54), 14)
})
test('projector assessment: never the scanner, letters only while a question runs', () => {
  const p = (x) => s({ presentation: 'projector', ...x })
  assert.equal(screenFor(p({ current: { id: 7, answered: false, phase: 'running' }, answer: { id: 7 } }), '4'), 'answer')
  assert.equal(screenFor(p({ current: { id: 7, answered: false, phase: 'running' }, answer: null }), '4'), 'wait')
  assert.equal(screenFor(p({ current: { id: 7, answered: false, phase: 'ended' } }), '4'), 'wait')
  assert.equal(screenFor(p({ current: null }), '4'), 'wait')
  assert.equal(screenFor(p({ state: 'ended' }), '4'), 'ended')
  assert.equal(screenFor(s({ current: { id: 7, answered: false, phase: 'running' } }), '4'), 'scan')          // unchanged for the others
})
test('board question and board letters: no scanner; waiting before the reveal, answers or letters after it', () => {
  const b = (x) => s({ presentation: 'board_question', ...x })
  const l = (x) => s({ presentation: 'board_letters', ...x })
  const run = { id: 7, answered: false, phase: 'running' }
  assert.equal(screenFor(b({ current: run, answer: { id: 7 } }), '4'), 'answer')
  assert.equal(screenFor(b({ current: run, answer: null }), '4'), 'wait')
  assert.equal(screenFor(b({ current: null }), '4'), 'wait')
  assert.equal(screenFor(l({ current: { id: 7, answered: false, phase: 'scanning', ready: false } }), '4'), 'ready')
  assert.equal(screenFor(l({ current: { id: 7, answered: false, phase: 'scanning', ready: true } }), '4'), 'ready')
  assert.equal(screenFor(l({ current: run, answer: { id: 7 } }), '4'), 'answer')
  assert.equal(screenFor(l({ current: { ...run, answered: true }, answered: 1 }), '4'), 'wait')
  assert.equal(screenFor(s({ presentation: 'scan_first', current: { id: 7, answered: false, phase: 'scanning' } }), '4'), 'scan')   // unchanged
  const r = revealed(b({ answer: { id: 7, number: 1, total: 3, letters: ['A', 'B'], choices: [{ letter: 'A', text: 'x' }, { letter: 'B', text: 'y' }], answer_pass: 'p' } }))
  assert.deepEqual(r.choices.map((c) => c.letter), ['A', 'B'])
  assert.equal(revealed(l({ answer: { id: 7, letters: ['B', 'A'], answer_pass: 'p' } })).choices, null)
  assert.ok(noCode('board_question') && noCode('board_letters') && noCode('projector') && !noCode('scan_first') && !noCode('standard'))
  assert.ok(waits('board_letters') && waits('scan_first') && !waits('board_question') && !waits('projector'))
  assert.ok(trainerPaced('board_question') && !trainerPaced('standard') && !trainerPaced(null))
})
