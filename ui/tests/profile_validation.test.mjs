import assert from 'node:assert/strict'
import test from 'node:test'
import { create_profile_validator, profile_validation_blocks_save } from '../src/lib/profile_validation.ts'

function setup() {
  let now = 0
  let next_id = 0
  const timers = new Map()
  const calls = []
  const states = []
  const validator = create_profile_validator({
    set_timer: (callback, delay) => {
      const id = ++next_id
      timers.set(id, { at: now + delay, callback })
      return id
    },
    clear_timer: id => timers.delete(id),
    request: (values, signal) => new Promise((resolve, reject) => calls.push({ values, signal, resolve, reject })),
    on_state: state => states.push(state),
  })
  const advance = ms => {
    const until = now + ms
    for (;;) {
      const [next] = [...timers].filter(([, timer]) => timer.at <= until).sort(([, a], [, b]) => a.at - b.at)
      if (!next) break
      const [id, { at, callback }] = next
      timers.delete(id)
      now = at
      callback()
    }
    now = until
  }
  return { ...validator, calls, states, timers, advance }
}

const pending = { status: 'pending', errors: {} }
const unavailable = { status: 'unavailable', errors: {} }

test('debounces rapid schedules and validates only the latest values', async () => {
  const { schedule, advance, calls, states, timers } = setup()
  schedule({ bitrate: 'a' })
  advance(100)
  schedule({ bitrate: 'abc' })
  assert.deepEqual(states, [pending, pending])
  advance(299)
  assert.equal(calls.length, 0)
  advance(1)
  assert.equal(calls.length, 1)
  assert.deepEqual(calls[0].values, { bitrate: 'abc' })
  const errors = { bitrate: 'Ungültige Bitrate' }
  calls[0].resolve(errors)
  await Promise.resolve()
  assert.deepEqual(states.at(-1), { status: 'invalid', errors })
  assert.equal(timers.size, 0)
})

test('ignores a stale result even when the aborted request resolves', async () => {
  const { schedule, advance, calls, states } = setup()
  schedule({ bitrate: 'abc' })
  advance(300)
  schedule({ bitrate: '10' })
  assert.equal(calls[0].signal.aborted, true)
  advance(300)
  calls[1].resolve({})
  await Promise.resolve()
  calls[0].resolve({ bitrate: 'Ungültige Bitrate' })
  await Promise.resolve()
  assert.deepEqual(states, [pending, pending, { status: 'valid', errors: {} }])
})

test('times out a hanging request, aborts it and ignores its later rejection', async () => {
  const { schedule, advance, calls, states, timers } = setup()
  schedule({})
  advance(300)
  advance(4999)
  assert.deepEqual(states, [pending])
  advance(1)
  assert.equal(calls[0].signal.aborted, true)
  assert.equal(timers.size, 0)
  assert.deepEqual(states, [pending, unavailable])
  calls[0].reject(new Error('late rejection'))
  await Promise.resolve()
  assert.deepEqual(states, [pending, unavailable])
})

test('reports a failed request as unavailable and clears its timeout', async () => {
  const { schedule, advance, calls, states, timers } = setup()
  schedule({})
  advance(300)
  calls[0].reject(new Error('request failed'))
  await Promise.resolve()
  assert.deepEqual(states, [pending, unavailable])
  assert.equal(timers.size, 0)
})

test('dispose during debounce cancels the timer and prevents further scheduling', () => {
  const { schedule, advance, dispose, calls, states, timers } = setup()
  schedule({})
  dispose()
  schedule({})
  advance(5300)
  assert.equal(calls.length, 0)
  assert.equal(timers.size, 0)
  assert.deepEqual(states, [pending])
})

test('dispose during a request aborts it without reporting its rejection', async () => {
  const { schedule, advance, dispose, calls, states, timers } = setup()
  schedule({})
  advance(300)
  dispose()
  assert.equal(calls[0].signal.aborted, true)
  assert.equal(timers.size, 0)
  calls[0].reject(new Error('aborted'))
  await Promise.resolve()
  advance(5000)
  assert.deepEqual(states, [pending])
})

test('profile_validation_blocks_save blocks only invalid', () => {
  assert.equal(profile_validation_blocks_save('invalid'), true)
  assert.equal(profile_validation_blocks_save('pending'), false)
  assert.equal(profile_validation_blocks_save('valid'), false)
  assert.equal(profile_validation_blocks_save('unavailable'), false)
})
