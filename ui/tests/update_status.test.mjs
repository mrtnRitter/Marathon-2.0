import assert from 'node:assert/strict'
import test from 'node:test'
import { last_update_text, pending_update_text } from '../src/lib/update_status.ts'

test('pending_update_text describes a waiting update', () => {
  assert.equal(pending_update_text({ version: '2.4.0', state: 'waiting', requested_at: '2026-12-03T10:00:00Z' }), 'Update 2.4.0 wartet auf laufende Jobs des Server-Workers')
})

test('pending_update_text describes an installing update', () => {
  assert.equal(pending_update_text({ version: '2.4.0', state: 'installing', requested_at: '2026-12-03T10:00:00Z' }), 'Update 2.4.0 wird installiert – Marathon startet neu')
})

test('pending_update_text returns null without a pending update', () => {
  assert.equal(pending_update_text(null), null)
})

test('last_update_text formats the result time', () => {
  assert.equal(last_update_text({ version: '2.4.0', ok: true, message: 'Update auf 2.4.0 installiert', finished_at: '2026-12-03T10:12:34Z' }, iso => `Zeit ${iso}`), 'Letztes Update: Update auf 2.4.0 installiert (Zeit 2026-12-03T10:12:34Z)')
})

test('last_update_text returns null without a result', () => {
  assert.equal(last_update_text(null, iso => iso), null)
})
