import assert from 'node:assert/strict'
import test from 'node:test'
import { copy_to_clipboard } from '../src/lib/clipboard.ts'

test('copy_to_clipboard writes the text and returns true', async () => {
  const calls = []
  const clipboard = { writeText: async text => { calls.push(text) } }

  assert.equal(await copy_to_clipboard('https://example.test/callback', clipboard), true)
  assert.deepEqual(calls, ['https://example.test/callback'])
})

test('copy_to_clipboard returns false when the clipboard is unavailable', async () => {
  assert.equal(await copy_to_clipboard('text', undefined), false)
})

test('copy_to_clipboard returns false when writeText rejects', async () => {
  const clipboard = { writeText: async () => { throw new Error('denied') } }

  assert.equal(await copy_to_clipboard('text', clipboard), false)
})

test('copy_to_clipboard returns false when writeText throws synchronously', async () => {
  const clipboard = { writeText: () => { throw new Error('unavailable') } }

  assert.equal(await copy_to_clipboard('text', clipboard), false)
})
