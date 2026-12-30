import assert from 'node:assert/strict'
import test from 'node:test'
import { read_client_hints } from '../src/lib/client_hints.ts'

test('returns null when client hints are unavailable', async () => {
  assert.equal(await read_client_hints(), null)
  assert.equal(await read_client_hints(null), null)
})

test('reads brands, platform, and high-entropy platform version', async () => {
  const hints = await read_client_hints({
    brands: [{ brand: 'Browser', version: '1' }],
    platform: 'TestOS',
    getHighEntropyValues: async requested => {
      assert.deepEqual(requested, ['platformVersion'])
      return { platformVersion: '20.1' }
    },
  })
  assert.deepEqual(hints, { brands: ['Browser'], platform: 'TestOS', platform_version: '20.1' })
})

test('times out when high-entropy hints never resolve', async () => {
  const started = Date.now()
  const hints = await read_client_hints({
    brands: [],
    platform: 'TestOS',
    getHighEntropyValues: () => new Promise(() => {}),
  }, 20)
  assert.deepEqual(hints, { brands: [], platform: 'TestOS', platform_version: '' })
  assert.ok(Date.now() - started < 200)
})

test('uses an empty platform version when high-entropy hints fail or are absent', async () => {
  assert.deepEqual(await read_client_hints({
    brands: [],
    platform: 'TestOS',
    getHighEntropyValues: async () => { throw new Error('unavailable') },
  }), { brands: [], platform: 'TestOS', platform_version: '' })
  assert.deepEqual(await read_client_hints({ brands: [], platform: 'TestOS' }), {
    brands: [], platform: 'TestOS', platform_version: '',
  })
})
