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

test('module preset options are scoped to the module for every user', () => {
  const presets = [standard, proxy, { ...proxy, id: 'other', module_type_id: 'other-module' }]
  assert.deepEqual(module_preset_options(presets, module_type).map(option => [option.preset.id, option.label]), [
    ['standard', 'Standard'], ['proxy', 'Proxy'],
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


const preset_helpers = await import('../src/lib/presets.ts')

const make_workflow_module = (id, name, preset = null) => ({
  id, type_id: 'transcode', name, description: `${name} description`, position: { x: 1, y: 2 },
  settings: { quality: 1 }, locked: false,
  counters: { waiting: 0, running: 0, done: 0, failed: 0, discovered: 0, new: 0 },
  preset,
})

test('changed preset names include only non-deleted newer revisions in module order', () => {
  const modules = [
    make_workflow_module('one', 'Erstes', { id: 'p1', name: 'Preset 1', revision: 1, current_revision: 2, locked_keys: [] }),
    make_workflow_module('same', 'Unverändert', { id: 'p2', name: 'Preset 2', revision: 3, current_revision: 3, locked_keys: [] }),
    make_workflow_module('deleted', 'Gelöscht', { id: 'p3', name: 'Preset 3', revision: 1, current_revision: 4, locked_keys: [], deleted: true }),
    make_workflow_module('last', 'Drittes', { id: 'p4', name: 'Preset 4', revision: 2, current_revision: 5, locked_keys: [] }),
  ]
  assert.equal(typeof preset_helpers.changed_preset_module_names, 'function')
  assert.deepEqual(preset_helpers.changed_preset_module_names(modules), ['Erstes', 'Drittes'])
})

test('preset info merge changes only matching modules preset metadata', () => {
  const local_modules = [
    make_workflow_module('one', 'Lokaler Name', { id: 'old', name: 'Alt', revision: 1, current_revision: 1, locked_keys: [] }),
    make_workflow_module('two', 'Lokaler zweiter Name', { id: 'old2', name: 'Alt 2', revision: 2, current_revision: 2, locked_keys: [] }),
    make_workflow_module('local-only', 'Unberührt'),
  ]
  const fetched_modules = [
    make_workflow_module('one', 'Servername', { id: 'new', name: 'Neu', revision: 1, current_revision: 3, locked_keys: ['quality'] }),
    make_workflow_module('two', 'Servername 2'),
    make_workflow_module('server-only', 'Nicht hinzufügen'),
  ]
  const merged = typeof preset_helpers.merge_preset_info === 'function'
    ? preset_helpers.merge_preset_info(local_modules, fetched_modules)
    : null
  assert.equal(typeof preset_helpers.merge_preset_info, 'function')
  assert.deepEqual(merged, [
    { ...local_modules[0], preset: fetched_modules[0].preset },
    { ...local_modules[1], preset: fetched_modules[1].preset },
    local_modules[2],
  ])
})


const graph_mapping_helpers = await import('../src/features/workflow-editor/graph_mapping.ts')

test('carry_node_selection preserves selection by module id across graph replacement', () => {
  const previous_nodes = [
    { id: 'kept-selected', selected: true, data: { label: 'old' } },
    { id: 'kept-clear', selected: false, data: { label: 'old' } },
    { id: 'removed', selected: true, data: { label: 'old' } },
  ]
  const next_nodes = [
    { id: 'kept-selected', selected: false, data: { label: 'new' } },
    { id: 'kept-clear', selected: true, data: { label: 'new' } },
    { id: 'new', selected: true, data: { label: 'new' } },
  ]
  assert.equal(typeof graph_mapping_helpers.carry_node_selection, 'function')
  assert.deepEqual(graph_mapping_helpers.carry_node_selection(previous_nodes, next_nodes), [
    { ...next_nodes[0], selected: true },
    { ...next_nodes[1], selected: false },
    next_nodes[2],
  ])
})
