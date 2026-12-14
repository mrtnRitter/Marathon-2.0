import assert from 'node:assert/strict'
import test from 'node:test'
import {
  module_palette_drag_data,
  module_palette_entries,
  module_preset_options,
  new_module_settings,
  parse_module_palette_drag_data,
  preset_setting_display,
  preset_update_body,
  settings_equal_without_layout,
  settings_for_save,
} from '../src/lib/presets.ts'
import { apply_preset_update } from '../src/lib/presets.ts'

const module_type = {
  id: 'transcode',
  name: 'Transcode',
  category: 'Medien',
  icon: 'film',
  description: 'Bausteinbeschreibung',
  settings: [{ key: 'profile', default: 'standard' }, { key: 'quality', default: 5 }],
}
const empty_module_type = { ...module_type, id: 'wait', name: 'Warten', settings: [] }
const standard = {
  id: 'standard', name: 'Standard', description: 'Standardbeschreibung', module_type_id: 'transcode', is_standard: true,
  revision: 1, settings: { profile: 'standard', quality: 5 }, locked_keys: [], hidden_keys: [],
}
const proxy = {
  id: 'proxy', name: 'Proxy', description: 'Proxybeschreibung', module_type_id: 'transcode', is_standard: false,
  revision: 4, settings: { profile: 'proxy', quality: 2 }, locked_keys: ['quality'], hidden_keys: ['profile'],
}

test('palette has one entry per visible variant and only plain entries for modules without settings', () => {
  const entries = module_palette_entries([module_type, empty_module_type], [standard, proxy])
  assert.deepEqual(entries.map(entry => [entry.category, entry.label, entry.module_type.id, entry.preset?.id ?? null]), [
    ['Medien', 'Standard', 'transcode', 'standard'],
    ['Medien', 'Proxy', 'transcode', 'proxy'],
    ['Medien', 'Warten', 'wait', null],
  ])
})

test('module preset options are scoped to the module and offer no preset only to admins', () => {
  const presets = [standard, proxy, { ...proxy, id: 'other', module_type_id: 'other-module' }]
  assert.deepEqual(module_preset_options(presets, module_type, false).map(option => [option.preset?.id, option.label]), [
    ['standard', 'Standard'], ['proxy', 'Proxy'],
  ])
  assert.deepEqual(module_preset_options(presets, module_type, true).map(option => [option.preset?.id ?? null, option.label]), [
    [null, 'Kein Preset'], ['standard', 'Standard'], ['proxy', 'Proxy'],
  ])
})

test('new modules use current preset values and record the preset revision', () => {
  assert.deepEqual(new_module_settings(module_type.settings, proxy), {
    profile: 'proxy', quality: 2, _preset: { id: 'proxy', revision: 4 },
  })
  assert.deepEqual(new_module_settings(module_type.settings, null), { profile: 'standard', quality: 5 })
})

test('locked values remain visible while hidden values are role-specific', () => {
  assert.deepEqual(preset_setting_display('quality', ['quality'], ['profile'], false), {
    hidden: false, locked: true, icon: 'lock', hint: 'Im Preset gesperrt',
  })
  assert.deepEqual(preset_setting_display('profile', ['quality'], ['profile'], false), {
    hidden: true, locked: true, icon: null, hint: null,
  })
  assert.deepEqual(preset_setting_display('profile', ['quality'], ['profile'], true), {
    hidden: false, locked: true, icon: 'eye-off', hint: 'Im Preset ausgeblendet',
  })
})

test('settings comparison ignores canvas layout only', () => {
  assert.equal(settings_equal_without_layout({ quality: 5, _layout: { x: 1 } }, { quality: 5, _layout: { x: 2 } }), true)
  assert.equal(settings_equal_without_layout({ quality: 5, _layout: { x: 1 } }, { quality: 4, _layout: { x: 1 } }), false)
})

test('preset save omits workflow-only metadata', () => {
  assert.deepEqual(settings_for_save({ quality: 2, _preset: { id: 'proxy', revision: 4 }, _layout: { x: 1 } }), { quality: 2 })
})

test('overwriting a preset preserves both target lock lists and sends hidden keys', () => {
  assert.deepEqual(preset_update_body('Proxy', 'Beschreibung', { quality: 3 }, proxy), {
    name: 'Proxy', description: 'Beschreibung', settings: { quality: 3 }, locked_keys: ['quality'], hidden_keys: ['profile'],
  })
})

test('preset updates treat hidden keys as locked', () => {
  assert.deepEqual(apply_preset_update(
    { profile: 'custom', _preset: { id: 'proxy', revision: 3 }, _layout: { x: 1 } },
    { profile: 'old' }, { profile: 'new' }, [], 4, ['profile'],
  ), { profile: 'new', _preset: { id: 'proxy', revision: 4 }, _layout: { x: 1 } })
})


test('palette drag data retains the selected module and preset variant', () => {
  const entry = module_palette_entries([module_type], [proxy])[0]
  assert.deepEqual(parse_module_palette_drag_data(module_palette_drag_data(entry)), {
    module_type_id: 'transcode',
    module_name: 'Proxy',
    module_description: 'Proxybeschreibung',
    preset: { id: 'proxy', module_type_id: 'transcode', revision: 4, settings: proxy.settings },
  })
  assert.equal(parse_module_palette_drag_data('not-json'), null)
  const plain_entry = module_palette_entries([empty_module_type], [])[0]
  assert.deepEqual(parse_module_palette_drag_data(module_palette_drag_data(plain_entry)), {
    module_type_id: 'wait', module_name: 'Warten', module_description: 'Bausteinbeschreibung', preset: null,
  })
  assert.equal(parse_module_palette_drag_data(JSON.stringify({
    module_type_id: 'transcode', module_name: 'Proxy',
    preset: { id: 'foreign', module_type_id: 'other-module', revision: 1, settings: {} },
  })), null)
})
