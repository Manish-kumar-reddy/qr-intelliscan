import test from 'node:test'
import assert from 'node:assert/strict'

const store = new Map()
globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)) }
globalThis.window = { addEventListener() {}, removeEventListener() {} }
const { followAssessment, miniWidth, nearestCorner, readMini, setMini, unfollow } = await import('../src/lib/mini.js')

test('default size: about 240 px, smaller on a phone, never above half the window', () => {
  assert.equal(miniWidth(null, 1440, 900), 240)
  assert.equal(miniWidth(null, 390, 800), 168)
  assert.equal(miniWidth(5000, 1440, 900), 640)
  assert.equal(miniWidth(5000, 1000, 900), 500)
  assert.equal(miniWidth(10, 1440, 900), 180)
})

test('snaps to the nearest of the four corners', () => {
  assert.deepEqual([[10, 10], [900, 10], [10, 700], [900, 700]].map(([x, y]) => nearestCorner(x, y, 1000, 800)), ['tl', 'tr', 'bl', 'br'])
})

test('size and corner are remembered per person; a new assessment is visible again', () => {
  followAssessment(1, 7)
  setMini(1, { w: 320, corner: 'tl', hidden: true })
  followAssessment(1, '7')
  assert.deepEqual(readMini(1), { id: 7, hidden: true, w: 320, corner: 'tl' })
  assert.equal(readMini(2).id, null)
  followAssessment(1, 8)
  assert.deepEqual(readMini(1), { id: 8, hidden: false, w: 320, corner: 'tl' })
  unfollow(1, 7)
  assert.equal(readMini(1).id, 8)
  unfollow(1, 8)
  assert.deepEqual(readMini(1), { id: null, hidden: false, w: 320, corner: 'tl' })
  assert.equal(readMini(1), readMini(1))                       // the same object, or React would draw for ever
  store.set('qris-mini-1', '{broken')
  assert.equal(readMini(1).corner, 'br')
})
