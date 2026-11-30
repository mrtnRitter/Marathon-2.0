import test from 'node:test'
import assert from 'node:assert/strict'
import { validate_preset_input } from '../src/lib/presets.ts'
import { has_access } from '../src/lib/access.ts'

test('preset name is required after trimming', () => {
  assert.deepEqual(validate_preset_input('', ''), { name: 'Name fehlt' })
  assert.deepEqual(validate_preset_input('   ', ''), { name: 'Name fehlt' })
})

test('preset name allows 100 characters and rejects 101', () => {
  assert.deepEqual(validate_preset_input('a'.repeat(100), ''), {})
  assert.deepEqual(validate_preset_input('a'.repeat(101), ''), { name: 'Name ist zu lang (max. 100 Zeichen)' })
  assert.deepEqual(validate_preset_input('a'.repeat(101), 'b'.repeat(2001)), { name: 'Name ist zu lang (max. 100 Zeichen)' })
})

test('preset description allows 2000 characters and rejects 2001', () => {
  assert.deepEqual(validate_preset_input('Name', 'a'.repeat(2000)), {})
  assert.deepEqual(validate_preset_input('Name', 'a'.repeat(2001)), { description: 'Beschreibung ist zu lang (max. 2000 Zeichen)' })
})

test('valid preset input has no errors', () => {
  assert.deepEqual(validate_preset_input('Name', 'Beschreibung'), {})
})

test('preset sharing requires owner access', () => {
  for (const access of ['view', 'use', 'edit']) assert.equal(has_access(access, 'owner'), false)
  assert.equal(has_access('owner', 'owner'), true)
})
