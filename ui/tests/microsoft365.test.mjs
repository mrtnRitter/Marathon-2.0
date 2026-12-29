import assert from 'node:assert/strict'
import test from 'node:test'
import {
  can_connect_microsoft365,
  certificate_text,
  certificate_year_options,
  microsoft365_connect_label,
  microsoft365_status_text,
  certificate_delete_text,
  watch_popup,
} from '../src/lib/microsoft365.ts'

const settings = (overrides = {}) => ({
  tenant_id: 'tenant',
  client_id: 'client',
  certificate: { thumbprint: 'ABC123', expires_at: new Date(2025, 0, 2, 12).toISOString() },
  pending_certificate: null,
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

test('can_connect_microsoft365 requires tenant, client, and an active certificate', () => {
  assert.equal(can_connect_microsoft365(settings()), true)
  assert.equal(can_connect_microsoft365(settings({ tenant_id: '' })), false)
  assert.equal(can_connect_microsoft365(settings({ client_id: '' })), false)
  assert.equal(can_connect_microsoft365(settings({ certificate: null })), false)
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

test('certificate text uses the thumbprint and local expiry date', () => {
  const certificate = { thumbprint: 'ABC123', expires_at: new Date(2025, 0, 2, 12).toISOString() }
  assert.equal(certificate_text(certificate), 'ABC123 · gültig bis 02.01.2025')
})

test('certificate delete text distinguishes active from pending certificates', () => {
  const certificate = { thumbprint: 'ABC123', expires_at: new Date(2025, 0, 2, 12).toISOString() }
  assert.equal(certificate_delete_text(certificate, 'pending'), 'Zertifikat ABC123 löschen? In der App-Registrierung bleibt es eingetragen; dort löschst Du es selbst.')
  assert.equal(certificate_delete_text(certificate, 'active'), 'Zertifikat ABC123 löschen? In der App-Registrierung bleibt es eingetragen; dort löschst Du es selbst. Ohne aktives Zertifikat funktioniert der Mailversand über Microsoft 365 nicht.')
})

test('certificate options and connection state follow certificate presence', () => {
  assert.deepEqual(certificate_year_options, [
    { value: 1, label: '1 Jahr' },
    { value: 2, label: '2 Jahre' },
    { value: 3, label: '3 Jahre' },
  ])
  assert.equal(can_connect_microsoft365(settings({ tenant_id: '', certificate: null })), false)
})
