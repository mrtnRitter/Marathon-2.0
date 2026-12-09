import assert from 'node:assert/strict'
import test from 'node:test'
import {
  normalize_preset_setting_lists,
  preset_setting_flags,
  update_preset_setting,
} from '../src/lib/preset_setting_rules.ts'

test('hiding a setting closes its lock', () => {
  assert.deepEqual(update_preset_setting(['first'], [], [], 'first', 'eye', true), {
    locked_keys: ['first'],
    hidden_keys: ['first'],
  })
})

test('a hidden setting cannot be unlocked', () => {
  assert.deepEqual(update_preset_setting(['first'], ['first'], ['first'], 'first', 'lock', false), {
    locked_keys: ['first'],
    hidden_keys: ['first'],
  })
})

test('standard presets have no lock or eye controls', () => {
  assert.deepEqual(preset_setting_flags('first', ['first'], ['first'], true), {
    show_controls: false,
    locked: false,
    hidden: false,
  })
  assert.deepEqual(normalize_preset_setting_lists(['first'], ['first'], ['first'], true), {
    locked_keys: [],
    hidden_keys: [],
  })
})

test('locked and hidden lists follow module setting order', () => {
  assert.deepEqual(normalize_preset_setting_lists(
    ['first', 'second', 'third'], ['third', 'first'], ['second'],
  ), { locked_keys: ['first', 'second', 'third'], hidden_keys: ['second'] })
})
