import test from 'node:test'
import assert from 'node:assert/strict'
import { oneAtATime, newer } from '../src/lib/flight.js'
import { lettersKey } from '../src/lib/singleQr.js'

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
test('a burst of reloads becomes at most two requests, one at a time', async () => {
  let running = 0, most = 0, calls = 0
  const load = oneAtATime(async () => { calls++; running++; most = Math.max(most, running); await sleep(20); running--; return calls })
  const all = Array.from({ length: 500 }, () => load())
  assert.equal(load({ idle: true }), all[0])                        // a timer while one runs adds nothing
  const r = await Promise.all(all)
  assert.equal(calls, 2); assert.equal(most, 1); assert.equal(r.at(-1), 2)
  await load(); assert.equal(calls, 3)
})
test('a failed request does not block the next ones', async () => {
  let n = 0
  const load = oneAtATime(async () => { n++; if (n === 1) throw new Error('offline'); return n })
  const a = load(), b = load()
  await assert.rejects(a); assert.equal(await b, 2)
})
test('an older answer never replaces a newer one', () => {
  const a = { server_now: '2026-12-15T10:00:01.000Z', x: 1 }, b = { server_now: '2026-12-15T10:00:00.500Z', x: 2 }
  assert.equal(newer(a, b), a); assert.equal(newer(b, a), a); assert.equal(newer(null, b), b); assert.equal(newer(a, { x: 3 }).x, 3)
})
test('letters whose time is over are known again only with a new time', () => {
  const g = { question: { id: 7 }, timing: { closes_at: 'T1' } }
  assert.equal(lettersKey(g), lettersKey({ ...g })); assert.notEqual(lettersKey(g), lettersKey({ ...g, timing: { closes_at: 'T2' } }))
  assert.notEqual(lettersKey(g), lettersKey({ ...g, rescan: { id: 3 } })); assert.equal(lettersKey(null), null)
})
