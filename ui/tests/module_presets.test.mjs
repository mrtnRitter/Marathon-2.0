import assert from 'node:assert/strict'
import test from 'node:test'
import { deletable_entries, group_module_presets, preset_display_name, preset_share_label, share_selection_state } from '../src/lib/module_presets.ts'

const module_types = [
  { id: 'media-z', name: 'Zoo', category: 'Media' },
  { id: 'media-a', name: 'Audio', category: 'Media' },
  { id: 'tools', name: 'Tools', category: 'General' },
]

const presets = [
  { id: 'z', name: 'alpha', module_type_id: 'media-a', is_standard: false },
  { id: 'b', name: 'Beta', module_type_id: 'media-a', is_standard: false },
  { id: 'a', name: 'beta', module_type_id: 'media-a', is_standard: false },
  { id: 'standard', name: 'Standard', module_type_id: 'media-a', is_standard: true },
  { id: 'other', name: 'Default', module_type_id: 'media-z', is_standard: false },
]

test('module presets group by category and sort modules and presets deterministically', () => {
  const groups = group_module_presets(module_types, presets)
  assert.deepEqual(groups.map(group => group.category), ['General', 'Media'])
  assert.deepEqual(groups[1].modules.map(group => group.module_type.id), ['media-a', 'media-z'])
  assert.deepEqual(groups[1].modules[0].presets.map(preset => preset.id), ['standard', 'z', 'a', 'b'])
})

test('preset display names always use the stored name', () => {
  assert.equal(preset_display_name({ name: 'Standard', is_standard: true }, 'Transcode'), 'Standard')
  assert.equal(preset_display_name({ name: 'Proxy', is_standard: false }, 'Transcode'), 'Proxy')
})

test('preset share label distinguishes all, individual users, and no shares', () => {
  assert.equal(preset_share_label([{ user_id: null, access: 'use' }]), 'Alle')
  assert.equal(preset_share_label([{ user_id: 'u1', access: 'use' }, { user_id: 'u2', access: 'use' }]), '2 Nutzer')
  assert.equal(preset_share_label([]), '–')
})


test('only deletable entries are returned for a standard preset alone', () => {
  assert.deepEqual(deletable_entries([{ id: 'standard', can_edit: true, is_standard: true }]), [])
})

test('standard presets are excluded while editable entries remain deletable', () => {
  const entries = [
    { id: 'standard', can_edit: true, is_standard: true },
    { id: 'own', can_edit: true, is_standard: false },
  ]
  assert.deepEqual(deletable_entries(entries).map(entry => entry.id), ['own'])
})

test('sharing follows only the share right of every selected entry', () => {
  assert.deepEqual(share_selection_state([
    { can_edit: true, can_share: true },
    { can_edit: false, can_share: true },
  ]), { enabled: true })
  assert.deepEqual(share_selection_state([]), { enabled: false })
})

test('sharing is disabled when any selected entry cannot be shared', () => {
  assert.deepEqual(share_selection_state([
    { can_edit: true, can_share: true },
    { can_edit: true, can_share: false },
  ]), { enabled: false })
})
