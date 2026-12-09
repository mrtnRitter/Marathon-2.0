import assert from 'node:assert/strict'
import test from 'node:test'
import { group_module_presets, preset_display_name, preset_share_label } from '../src/lib/module_presets.ts'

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

test('standard preset uses the module name for users', () => {
  assert.equal(preset_display_name({ name: 'Standard', is_standard: true }, 'Transcode'), 'Transcode')
  assert.equal(preset_display_name({ name: 'Proxy', is_standard: false }, 'Transcode'), 'Proxy')
})

test('preset share label distinguishes all, individual users, and no shares', () => {
  assert.equal(preset_share_label([{ user_id: null, access: 'use' }]), 'Alle')
  assert.equal(preset_share_label([{ user_id: 'u1', access: 'use' }, { user_id: 'u2', access: 'use' }]), '2 Nutzer')
  assert.equal(preset_share_label([]), '–')
})
