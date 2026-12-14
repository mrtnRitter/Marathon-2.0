import test from 'node:test'
import assert from 'node:assert/strict'
import { apply_preset, apply_preset_update, editable_presets, hidden_setting_keys, preset_name_error, preset_ref, remove_preset, settings_for_save, validate_preset_input } from '../src/lib/presets.ts'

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


test('apply_preset copies all preset values and records its revision', () => {
  const preset = { id: 'p1', revision: 3, settings: { profile: 'h264', renditions: [{ id: 'r_1' }] } }
  assert.deepEqual(apply_preset({ old: true, _layout: { x: 4 } }, preset), {
    profile: 'h264',
    renditions: [{ id: 'r_1' }],
    _layout: { x: 4 },
    _preset: { id: 'p1', revision: 3 },
  })
})

test('remove_preset retains values and settings_for_save omits preset metadata', () => {
  const settings = { quality: 5, _preset: { id: 'p1', revision: 2 }, _layout: { x: 12 } }
  assert.deepEqual(remove_preset(settings), { quality: 5, _layout: { x: 12 } })
  assert.deepEqual(settings_for_save(settings), { quality: 5 })
  assert.deepEqual(preset_ref(settings), { id: 'p1', revision: 2 })
  assert.equal(preset_ref({ _preset: { id: 'p1', revision: '2' } }), null)
})

test('apply_preset_update takes locked and unchanged values but preserves changed free values', () => {
  const settings = {
    locked: 'old',
    unchanged: { nested: [1, { value: true }] },
    changed: { nested: [2] },
    _preset: { id: 'p1', revision: 1 },
  }
  const old_settings = {
    locked: 'old',
    unchanged: { nested: [1, { value: true }] },
    changed: { nested: [1] },
  }
  const new_settings = {
    locked: 'new',
    unchanged: { nested: [3] },
    changed: { nested: [3] },
  }
  assert.deepEqual(apply_preset_update(settings, old_settings, new_settings, ['locked'], 2), {
    locked: 'new',
    unchanged: { nested: [3] },
    changed: { nested: [2] },
    _preset: { id: 'p1', revision: 2 },
  })
})

test('hidden_setting_keys hides only hidden fields from users', () => {
  assert.deepEqual(hidden_setting_keys(['hidden'], false), ['hidden'])
  assert.deepEqual(hidden_setting_keys(['hidden'], true), [])
})


test('editable_presets limits users to their own presets and lets admins edit all', () => {
  const presets = [
    { id: 'mine', owner: { id: 'u1' } },
    { id: 'theirs', owner: { id: 'u2' } },
    { id: 'shared', owner: null },
  ]
  assert.deepEqual(editable_presets(presets, { id: 'u1', is_admin: false }), [presets[0]])
  assert.deepEqual(editable_presets(presets, { id: 'u1', is_admin: true }), presets)
})


test('preset names are unique across active presets regardless of case and surrounding spaces', () => {
  const presets = [
    { id: 'current', name: 'Current', module_type_id: 'one', is_standard: false },
    { id: 'other', name: '  Proxy  ', module_type_id: 'two', is_standard: false },
  ]
  const module_types = [{ id: 'one', name: 'Copy' }, { id: 'two', name: 'Transcode' }]
  assert.equal(preset_name_error('  pRoXy ', presets, module_types), 'Name bereits vergeben: pRoXy')
  assert.equal(preset_name_error(' cOpY ', presets, module_types), 'Name bereits vergeben: cOpY')
  assert.equal(preset_name_error('Unique', presets, module_types), null)
})

test('preset name validation excludes the current preset and its own standard module name', () => {
  const preset = { id: 'standard-copy', name: 'Copy', module_type_id: 'copy', is_standard: true }
  const module_types = [{ id: 'copy', name: 'Copy' }, { id: 'transcode', name: 'Transcode' }]
  assert.equal(preset_name_error('Copy', [preset], module_types, preset), null)
  assert.equal(preset_name_error('Transcode', [preset], module_types, preset), 'Name bereits vergeben: Transcode')
  assert.equal(preset_name_error('Copy', [], module_types), 'Name bereits vergeben: Copy')
})
