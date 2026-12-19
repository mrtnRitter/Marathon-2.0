import assert from 'node:assert/strict'
import test from 'node:test'

const load_timeout = async () => (await import('../src/lib/with_timeout.ts')).with_timeout

test('a request that never answers is aborted exactly at the deadline', async ({ mock }) => {
  const with_timeout = await load_timeout()
  mock.timers.enable({ apis: ['setTimeout'] })
  let signal
  const result = with_timeout(next => { signal = next; return new Promise(() => {}) }, 15_000)
  const checked = assert.rejects(result, { name: 'TimeoutError' })
  await Promise.resolve()
  mock.timers.tick(14_999)
  assert.equal(signal.aborted, false)
  mock.timers.tick(1)
  assert.equal(signal.aborted, true)
  await checked
})

test('a timed out request cannot return a late result even if it ignores abort', async ({ mock }) => {
  const with_timeout = await load_timeout()
  mock.timers.enable({ apis: ['setTimeout'] })
  const late = Promise.withResolvers()
  let signal
  const result = with_timeout(next => { signal = next; return late.promise }, 30_000)
  await Promise.resolve()
  mock.timers.tick(29_999)
  assert.equal(signal.aborted, false)
  mock.timers.tick(1)
  late.resolve({ revision: 2 })
  await assert.rejects(result, { name: 'TimeoutError' })
  assert.equal(signal.aborted, true)
  assert.equal(await with_timeout(async () => ({ revision: 3 }), 30_000).then(profile => profile.revision), 3)
})

test('parent abort releases the wait and ignores a late rejection', async ({ mock }) => {
  const with_timeout = await load_timeout()
  mock.timers.enable({ apis: ['setTimeout'] })
  const parent = new AbortController()
  const late = Promise.withResolvers()
  let signal
  const result = with_timeout(next => { signal = next; return late.promise }, 30_000, parent.signal)
  await Promise.resolve()
  parent.abort()
  await assert.rejects(result, { name: 'AbortError' })
  assert.equal(signal.aborted, true)
  late.reject(new Error('late request failure'))
  await assert.rejects(with_timeout(() => assert.fail('already cancelled'), 30_000, parent.signal), { name: 'AbortError' })
})
