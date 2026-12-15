import assert from 'node:assert/strict'
import test from 'node:test'
import { can_delete, can_start, can_stop_drain, can_stop_now, worker_action_message, worker_display_order, worker_display_status, worker_status_title, worker_stop_confirm_text, worker_toggle_action } from '../src/lib/worker_actions.ts'

const worker = (overrides = {}) => ({
  id: 'worker-1',
  name: 'Worker 1',
  status: 'ready',
  approved: true,
  online: true,
  available: true,
  availability_reason: '',
  running_jobs: 0,
  ...overrides,
})

test('can_start requires approval and stopped or draining status', () => {
  assert.equal(can_start(worker({ status: 'stopped' })), true)
  assert.equal(can_start(worker({ status: 'draining' })), true)
  assert.equal(can_start(worker({ status: 'ready' })), false)
  assert.equal(can_start(worker({ status: 'stopping' })), false)
  assert.equal(can_start(worker({ status: 'stopped', approved: false })), false)
})

test('can_stop_drain is available only for ready workers', () => {
  assert.equal(can_stop_drain(worker({ status: 'ready' })), true)
  for (const status of ['draining', 'stopping', 'stopped']) {
    assert.equal(can_stop_drain(worker({ status })), false)
  }
})

test('can_stop_now is available for ready or draining workers', () => {
  assert.equal(can_stop_now(worker({ status: 'ready' })), true)
  assert.equal(can_stop_now(worker({ status: 'draining' })), true)
  assert.equal(can_stop_now(worker({ status: 'stopping' })), false)
  assert.equal(can_stop_now(worker({ status: 'stopped' })), false)
})

test('can_delete excludes the server worker and workers with running jobs', () => {
  assert.equal(can_delete(worker()), true)
  assert.equal(can_delete(worker({ id: 'server-worker' })), false)
  assert.equal(can_delete(worker({ running_jobs: 1 })), false)
})

test('worker display status applies the required precedence', () => {
  assert.deepEqual(worker_display_order, ['pending_approval', 'offline', 'stopped', 'stopping', 'draining', 'unavailable', 'ready'])
  assert.equal(worker_display_status(worker({ approved: false, online: false })), 'pending_approval')
  assert.equal(worker_display_status(worker({ online: false, status: 'stopped' })), 'offline')
  assert.equal(worker_display_status(worker({ online: true }), false), 'offline')
  assert.equal(worker_display_status(worker({ status: 'ready', available: false })), 'unavailable')
  assert.equal(worker_display_status(worker({ status: 'ready', available: true })), 'ready')
  assert.equal(worker_display_status(worker({ status: 'draining', available: false })), 'draining')
})

test('worker status title explains only unavailable workers', () => {
  assert.equal(worker_status_title(worker({ status: 'ready', available: false, availability_reason: ' Zeitplan ' })), 'Zeitplan')
  assert.equal(worker_status_title(worker({ status: 'ready', available: false, availability_reason: '  ' })), 'nicht verfügbar')
  assert.equal(worker_status_title(worker({ status: 'ready', available: true, availability_reason: 'Grund' })), undefined)
  assert.equal(worker_status_title(worker({ status: 'draining', available: false, availability_reason: 'Grund' })), undefined)
})


test('worker_toggle_action switches ready workers to pause and all others to start', () => {
  assert.equal(worker_toggle_action(worker({ status: 'ready' })), 'pause')
  for (const status of ['draining', 'stopping', 'stopped']) {
    assert.equal(worker_toggle_action(worker({ status })), 'start')
  }
})

test('worker_stop_confirm_text uses singular and plural job wording', () => {
  assert.equal(worker_stop_confirm_text(1), '1 laufender Job wird sofort abgebrochen; das Asset kehrt zum letzten fertigen Ausgang zurück.')
  assert.equal(worker_stop_confirm_text(3), '3 laufende Jobs werden sofort abgebrochen; die Assets kehren zum letzten fertigen Ausgang zurück.')
})

test('worker_action_message uses singular and plural worker wording', () => {
  assert.equal(worker_action_message('start', 1), 'Worker gestartet')
  assert.equal(worker_action_message('start', 2), '2 Worker gestartet')
  assert.equal(worker_action_message('pause', 1), 'Worker nimmt keine neuen Jobs an')
  assert.equal(worker_action_message('pause', 3), '3 Worker nehmen keine neuen Jobs an')
  assert.equal(worker_action_message('stop', 1), 'Jobs werden abgebrochen')
  assert.equal(worker_action_message('stop', 4), 'Jobs werden abgebrochen')
})
