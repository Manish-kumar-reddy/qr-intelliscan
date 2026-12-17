import test from 'node:test'
import assert from 'node:assert/strict'
import { cameraAsker } from '../src/lib/cameraAsk.js'

const counting = () => { const q = { n: 0, fn: (f) => { q.n++; return f() } }; return q }
const perm = (state) => () => ({ query: async () => ({ state }) })
const fail = (name) => async () => { throw Object.assign(new Error(name), { name }) }

test('a request that may show the permission question is quiet', async () => {
  const q = counting(); const { ask } = cameraAsker(q.fn, perm('prompt'))
  assert.equal(await ask(async () => 'stream'), 'stream')
  assert.equal(q.n, 1)
})

test('once the browser says the camera is allowed, tries again are not quiet (lost focus still counts)', async () => {
  const q = counting(); const { ask } = cameraAsker(q.fn, perm('granted'))
  for (let i = 0; i < 5; i++) await assert.rejects(ask(fail('NotFoundError')))
  await ask(async () => 'stream')
  assert.equal(q.n, 0)
})

test('the browser says "prompt" again (permission taken back): quiet again', async () => {
  let state = 'granted'; const q = counting(); const { ask } = cameraAsker(q.fn, () => ({ query: async () => ({ state }) }))
  await ask(async () => 1); state = 'prompt'; await ask(async () => 2)
  assert.equal(q.n, 1)
})

test('where the browser cannot tell: quiet until a request got past the question', async () => {
  for (const none of [() => undefined, () => ({ query: async () => { throw new TypeError('camera') } })]) {
    const q = counting(); const { ask, mayAsk } = cameraAsker(q.fn, none)
    await assert.rejects(ask(fail('NotAllowedError')))           // refused: the next try may ask again
    await assert.rejects(ask(fail('NotFoundError')))             // no camera: may come before any question
    assert.equal(await mayAsk(), true)
    await assert.rejects(ask(fail('NotReadableError')))          // allowed, but another app holds the camera
    assert.equal(q.n, 3)
    for (let i = 0; i < 4; i++) await assert.rejects(ask(fail('NotReadableError')))
    await ask(async () => 'stream')
    assert.equal(q.n, 3)
  }
})

test('a success also counts as past the question', async () => {
  const q = counting(); const { ask } = cameraAsker(q.fn, () => undefined)
  await ask(async () => 1); await ask(async () => 2); await ask(async () => 3)
  assert.equal(q.n, 1)
})
