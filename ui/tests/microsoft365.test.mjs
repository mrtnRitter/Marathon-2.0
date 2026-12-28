import assert from 'node:assert/strict'
import test from 'node:test'
import {
  can_connect_microsoft365,
  microsoft365_connect_label,
  microsoft365_status_text,
  watch_popup,
} from '../src/lib/microsoft365.ts'

const settings = (overrides = {}) => ({
  tenant_id: 'tenant',
  client_id: 'client',
  secret_set: true,
  redirect_uri: 'https://example.test/callback',
  account: 'admin@example.test',
  connected: false,
  error: null,
  ...overrides,
})

function fake_timer() {
  let now = 0
  let next_handle = 0
  const intervals = new Map()
  return {
    intervals,
    now: () => now,
    advance: ms => { now += ms },
    set_interval: (fn, ms) => {
      const handle = ++next_handle
      intervals.set(handle, { fn, ms })
      return handle
    },
    clear_interval: handle => intervals.delete(handle),
    tick: () => {
      for (const { fn } of [...intervals.values()]) fn()
    },
  }
}

test('microsoft365_status_text prioritizes errors, then connected status', () => {
  assert.equal(microsoft365_status_text(settings({ error: 'Fehler', connected: true })), 'Fehler')
  assert.equal(microsoft365_status_text(settings({ connected: true })), 'Verbunden als admin@example.test')
  assert.equal(microsoft365_status_text(settings()), 'Nicht verbunden')
})

test('can_connect_microsoft365 requires tenant, client, and saved secret', () => {
  assert.equal(can_connect_microsoft365(settings()), true)
  assert.equal(can_connect_microsoft365(settings({ tenant_id: '' })), false)
  assert.equal(can_connect_microsoft365(settings({ client_id: '' })), false)
  assert.equal(can_connect_microsoft365(settings({ secret_set: false })), false)
})

test('microsoft365_connect_label changes when already connected', () => {
  assert.equal(microsoft365_connect_label(settings()), 'Mit Microsoft 365 verbinden')
  assert.equal(microsoft365_connect_label(settings({ connected: true })), 'Neu verbinden')
})

test('watch_popup calls once when popup closes', () => {
  const timer = fake_timer()
  const popup = { closed: false }
  let calls = 0
  watch_popup(popup, () => calls++, { interval_ms: 10, set_interval: timer.set_interval, clear_interval: timer.clear_interval, now: timer.now })
  popup.closed = true
  timer.tick()
  timer.tick()
  assert.equal(calls, 1)
  assert.equal(timer.intervals.size, 0)
})

test('watch_popup calls when max_ms is reached', () => {
  const timer = fake_timer()
  let calls = 0
  watch_popup({ closed: false }, () => calls++, {
    interval_ms: 10,
    max_ms: 20,
    set_interval: timer.set_interval,
    clear_interval: timer.clear_interval,
    now: timer.now,
  })
  timer.advance(20)
  timer.tick()
  assert.equal(calls, 1)
  assert.equal(timer.intervals.size, 0)
})

test('watch_popup cancellation is idempotent and suppresses callback', () => {
  const timer = fake_timer()
  let calls = 0
  const stop = watch_popup({ closed: true }, () => calls++, {
    set_interval: timer.set_interval,
    clear_interval: timer.clear_interval,
    now: timer.now,
  })
  stop()
  stop()
  timer.tick()
  assert.equal(calls, 0)
  assert.equal(timer.intervals.size, 0)
})

test('watch_popup keeps watching if reading popup.closed throws', () => {
  const timer = fake_timer()
  let calls = 0
  const popup = Object.defineProperty({}, 'closed', { get: () => { throw new Error('cross-origin') } })
  watch_popup(popup, () => calls++, {
    interval_ms: 10,
    set_interval: timer.set_interval,
    clear_interval: timer.clear_interval,
    now: timer.now,
  })
  timer.tick()
  assert.equal(calls, 0)
  assert.equal(timer.intervals.size, 1)
})
