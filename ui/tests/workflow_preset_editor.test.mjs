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
    hidden: false, locked: true,
  })
  assert.deepEqual(preset_setting_display('profile', ['quality'], ['profile'], false), {
    hidden: true, locked: true,
  })
  assert.deepEqual(preset_setting_display('profile', ['quality'], ['profile'], true), {
    hidden: false, locked: true,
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
  ), { profile: 'new', _preset: { id: 'proxy', revision: 4 } })
})


test('adopting preset settings never copies the preset reference as a value', () => {
  assert.deepEqual(apply_preset_update(
    { quality: 1 }, {}, { quality: 2, _preset: { id: 'other', revision: 1 } }, [], 4, ['_preset'],
  ), { quality: 1 })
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

const { default: fs } = await import('node:fs')
const { transformSync } = await import('rolldown/utils')
const { ordered_module_settings, rename_block_for_profile } = await import('../src/lib/module_settings.ts')
const { open_output_after_change } = await import('../src/lib/output_list.ts')
const { to_path_ref } = await import('../src/lib/path_ref.ts')
const { local_paths, path_hint, visible_local_path_settings } = await import('../src/lib/local_hints.ts')
const { with_timeout } = await import('../src/lib/with_timeout.ts')
const preset_setting_rules = await import('../src/lib/preset_setting_rules.ts')
const panel_pages = await import('../src/lib/panel_pages.ts')
const profile_rules = await import('../src/lib/profiles.ts')
const current_profile_refs = await import('../src/lib/current_profile_refs.ts')
const notice_rules = await import('../src/lib/module_notices.ts')

function lock_panel(request, module = { id: 'module', type_id: 'transcode', settings: { quality: 7, _preset: { id: 'missing', revision: 1 } }, preset: null }, role = 'admin') {
  const state = { cursor: 0, values: [], effects: [], layout_effects: [], data_index: 0, requests: [], preset_data: [], profiles: [], changes: 0, notifications: [], notices: [], local_hints: null, local_paths: [] }
  state.local_hints = { detected: null, workers: [], can_edit: false, is_admin: role === 'admin', checks: [], notice_store: { get: () => state.notices, version: () => 0, subscribe: () => () => {} } }
  const path = '../src/features/workflow-editor/ModuleSettingsPanel.tsx'
  let source = transformSync(path, fs.readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
  source = source.replace(/export function /g, 'function ').replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
    `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  class MockApiError extends Error { constructor(status) { super('Preset nicht gefunden'); this.status = status; this.detail = this.message } }
  const api_call = (id, revision, signal) => { state.requests.push({ id, revision, signal }); return request(id, revision, signal) }
  const require_mock = name => {
    if (name === 'react') return {
      useState(initial) { const index = state.cursor++; if (!(index in state.values)) state.values[index] = typeof initial === 'function' ? initial() : initial; return [state.values[index], value => { state.values[index] = typeof value === 'function' ? value(state.values[index]) : value }] },
      useRef(initial) { const index = state.cursor++; return state.values[index] ??= { current: initial } },
      useContext() { return state.local_hints },
      useEffect(effect, deps) { const index = state.cursor++; const previous = state.values[index]; if (!previous || deps.some((value, i) => !Object.is(value, previous.deps[i]))) { state.effects.push(() => { previous?.cleanup?.(); state.values[index] = { deps, cleanup: effect() } }) } },
      useLayoutEffect(effect, deps) {
        const index = state.cursor++
        const previous = state.values[index]
        if (!previous || deps.some((value, i) => !Object.is(value, previous.deps[i]))) state.layout_effects.push(() => {
          previous?.cleanup?.()
          state.values[index] = { deps, cleanup: effect() }
        })
      },
    }
    if (name === 'react/jsx-runtime') return { jsx: (type, props) => ({ type, props: props ?? {} }), jsxs: (type, props) => ({ type, props: props ?? {} }) }
    if (name.endsWith('/api')) return {
      ApiError: MockApiError,
      update_preset: (...args) => state.update_preset(...args),
      create_preset: (...args) => state.create_preset(...args),
      find_preset_revision: api_call,
      async get_preset_revision(id, revision, options) {
        state.requests.push({ id, revision, options })
        const result = await (state.get_preset_revision ?? request)(id, revision, options)
        if (!result) throw new MockApiError(404)
        return result
      },
    }
    if (name.endsWith('/Toast')) return { notify: message => state.notifications.push(message) }
    if (name.endsWith('/auth')) return { use_auth_user: () => ({ role: state.role ?? role }) }
    if (name.endsWith('/use_data')) return { use_data: () => { const index = state.data_index++; return { data: index === 0 ? state.preset_data : index === 1 ? state.profiles : index === 2 ? state.profile_refs ?? {} : index === 3 ? state.all_presets ?? [] : [], error: index === 3 ? state.all_presets_error : undefined, reload() {} } } }
    if (name.endsWith('/module_settings')) return { ordered_module_settings, rename_block_for_profile, setting_errors: () => state.setting_errors ?? {} }
    if (name.endsWith('/profiles')) return profile_rules
    if (name.endsWith('/current_profile_refs')) return current_profile_refs
    if (name.endsWith('/output_list')) return { open_output_after_change }
    if (name.endsWith('/panel_pages')) return panel_pages
    if (name.endsWith('/path_ref')) return { to_path_ref }
    if (name === './ModuleNode') return { LocalHintsContext: 'LocalHintsContext', use_module_notices: (module, module_type) => state.local_hints?.notice_store?.get(module, module_type) ?? null }
    if (name.endsWith('/module_notices')) return notice_rules
    if (name.endsWith('/local_hints')) return {
      local_paths: (_, [type]) => state.local_paths.filter(path => type.settings.some(spec => spec.key === path.key)),
      local_path_hint: path => path.hint,
      visible_local_path_settings,
    }
    if (name.endsWith('/preset_setting_rules')) return {
      ...preset_setting_rules,
      preset_form_setting_errors: (type, settings) => ({
        ...preset_setting_rules.preset_form_setting_errors(type, settings),
        ...(state.setting_errors ?? {}),
      }),
    }
    if (name.endsWith('/presets')) return preset_helpers
    if (name.endsWith('/with_timeout')) return { with_timeout }
    return new Proxy({}, { get: (_, key) => String(key) })
  }
  const exports = {}
  new Function('require', 'exports', `${source}\nObject.assign(exports, { ModuleSettingsForm, preset_lock_load_result: typeof preset_lock_load_result === 'undefined' ? undefined : preset_lock_load_result })`)(require_mock, exports)
  const props = { data: { module, module_type: { ...module_type, settings: [{ key: 'quality', type: 'number' }] } }, on_change(next) { state.changes++; props.data.module = next } }
  const render = (run_effects = true) => { state.cursor = 0; state.data_index = 0; const tree = exports.ModuleSettingsForm(props); state.layout_effects.splice(0).forEach(effect => effect()); if (run_effects) { const effects = state.effects.splice(0); effects.forEach(effect => effect()) } return tree }
  const cleanup = () => state.values.forEach(item => item?.cleanup?.())
  return { state, props, render, cleanup, helpers: exports }
}

function panel_nodes(node, predicate, result = []) {
  if (Array.isArray(node)) { node.forEach(child => panel_nodes(child, predicate, result)); return result }
  if (!node || typeof node !== 'object') return result
  if (predicate(node)) result.push(node)
  Object.values(node.props ?? {}).forEach(value => panel_nodes(value, predicate, result))
  return result
}

const panel_flush = () => new Promise(resolve => setImmediate(resolve))


const make_unavailable_panel = (role, visible_presets) => {
  const module = {
    id: 'unavailable-module', type_id: 'transcode', name: 'Alt', description: 'Alte Beschreibung',
    settings: { quality: 7, _preset: { id: 'revoked', revision: 1 } }, preset: null,
  }
  const panel = lock_panel(async () => ({ locked_keys: [], hidden_keys: [] }), module, role)
  panel.props.sidebar = true
  panel.state.preset_data = visible_presets
  panel.state.all_presets = visible_presets
  panel.state.notices = [{
    kind: 'preset', id: 'revoked', name: 'Alt', current_revision: null, deleted: false, unavailable: true,
  }]
  return panel
}

test('unavailable preset selection excludes it, locks settings and unlocks after choosing a visible preset', async () => {
  for (const role of ['user', 'admin']) {
    const panel = make_unavailable_panel(role, [standard, proxy])
    try {
      panel.render()
      await panel_flush()
      const tree = panel.render()
      const select = panel_nodes(tree, node => node.type === 'select' && node.props.id === 'module-preset')[0]
      const options = panel_nodes(select, node => node.type === 'option')
      const fields = panel_nodes(tree, node => node.type === 'FormField')
      assert.equal(select.props.value, '')
      assert.equal(select.props.disabled, false)
      assert.equal(options[0].props.children, 'Preset wählen')
      assert.equal(options.some(option => option.props.value === 'revoked'), false)
      assert.ok(options.some(option => option.props.value === standard.id))
      assert.equal(fields.length, 1)
      assert.equal(fields[0].props.disabled, true, `${role}: unavailable preset settings stay disabled`)

      select.props.onChange({ target: { value: standard.id } })
      panel.render()
      await panel_flush()
      const selected = panel.render()
      assert.equal(panel.props.data.module.settings._preset.id, standard.id)
      assert.equal(panel_nodes(selected, node => node.type === 'FormField')[0].props.disabled, false)
    } finally {
      panel.cleanup()
    }
  }

  const no_options = make_unavailable_panel('user', [])
  try {
    no_options.render()
    await panel_flush()
    const tree = no_options.render()
    const select = panel_nodes(tree, node => node.type === 'select' && node.props.id === 'module-preset')[0]
    const placeholder = panel_nodes(select, node => node.type === 'option')[0]
    assert.equal(select.props.disabled, true)
    assert.equal(placeholder.props.children, 'Preset wählen')
  } finally {
    no_options.cleanup()
  }
})

test('unavailable preset creation uses the visible standard base and explains when it is missing', async () => {
  const panel = make_unavailable_panel('user', [standard, proxy])
  let create_body
  panel.state.create_preset = async body => {
    create_body = body
    return { id: 'replacement', revision: 1, name: body.name, description: body.description }
  }
  try {
    panel.render()
    await panel_flush()
    const create_button = panel_nodes(panel.render(), node => node.type === 'Button' && node.props.label === 'Neues Preset anlegen')[0]
    assert.equal(create_button.props.disabled, false)
    await create_button.props.on_click()
    assert.equal(create_body.base_preset_id, standard.id)
    assert.deepEqual(create_body.settings, { quality: 7 })
    assert.deepEqual(panel.props.data.module.settings, { quality: 7, _preset: { id: 'replacement', revision: 1 } })
  } finally {
    panel.cleanup()
  }

  const no_standard = make_unavailable_panel('user', [proxy])
  try {
    no_standard.render()
    await panel_flush()
    const create_button = panel_nodes(no_standard.render(), node => node.type === 'Button' && node.props.label === 'Neues Preset anlegen')[0]
    assert.equal(create_button.props.disabled, true)
    assert.equal(create_button.props.title, 'Kein Preset als Basis verfügbar')
  } finally {
    no_standard.cleanup()
  }
})

test('the module settings header has a disabled Verwerfen button without module changes or draft', () => {
  const panel = lock_panel(async () => ({ locked_keys: [], hidden_keys: [] }), {
    id: 'discard-module', type_id: 'transcode', name: 'Transcode', settings: { quality: 5 }, preset: null,
  })
  panel.props.sidebar = true
  const tree = panel.render()
  assert.equal(panel_nodes(tree, node => node.type === 'Button' && node.props.label === 'Schließen').length, 0)
  const discard = panel_nodes(tree, node => node.type === 'Button' && node.props.label === 'Verwerfen')[0]
  assert.equal(discard.props.icon, 'undo')
  assert.equal(discard.props.size, 'md')
  assert.equal(discard.props.icon_only, undefined)
  assert.equal(discard.props.disabled, true)
  panel.cleanup()
})

test('the Verwerfen button invokes on_discard once when module changes are discardable', () => {
  const panel = lock_panel(async () => ({ locked_keys: [], hidden_keys: [] }), {
    id: 'discard-enabled', type_id: 'transcode', name: 'Transcode', settings: { quality: 5 }, preset: null,
  })
  let discarded = 0
  Object.assign(panel.props, { sidebar: true, can_discard: true, on_discard: () => { discarded++ } })
  const tree = panel.render()
  const button = panel_nodes(tree, node => node.type === 'Button' && node.props.label === 'Verwerfen')[0]
  assert.equal(button.props.disabled, false)
  button.props.on_click()
  assert.equal(discarded, 1)
  panel.cleanup()
})

test('a preset-name draft enables Verwerfen and is cleared without discarding the module', () => {
  const module = {
    id: 'draft-module', type_id: 'transcode', name: 'Standard', description: 'Standardbeschreibung',
    settings: { quality: 5, _preset: { id: 'standard', revision: 1 } },
    preset: { id: 'standard', revision: 1, current_revision: 1, locked_keys: [], hidden_keys: [] },
  }
  const panel = lock_panel(async () => ({ locked_keys: [], hidden_keys: [] }), module)
  Object.assign(panel.props, { sidebar: true, can_discard: false })
  panel.state.preset_data = [standard]
  const initial = panel.render()
  const name = panel_nodes(initial, node => node.type === 'input' && node.props.id === 'editor-preset-name')[0]
  name.props.onChange({ target: { value: 'Entwurf' } })
  const drafted = panel.render()
  const discard = panel_nodes(drafted, node => node.type === 'Button' && node.props.label === 'Verwerfen')[0]
  assert.equal(discard.props.disabled, false)
  discard.props.on_click()
  assert.equal(panel.state.values.some(value => value?.key === JSON.stringify(['draft-module', 'standard', 1])), false)
  const cleared = panel_nodes(panel.render(), node => node.type === 'input' && node.props.id === 'editor-preset-name')[0]
  assert.equal(cleared.props.value, 'Standard')
  assert.equal(panel.state.changes, 0)
  panel.cleanup()
})

test('the Verwerfen button stays disabled in read-only mode', () => {
  const panel = lock_panel(async () => ({ locked_keys: [], hidden_keys: [] }), {
    id: 'readonly-discard', type_id: 'transcode', name: 'Transcode', settings: { quality: 5 }, preset: null,
  })
  Object.assign(panel.props, { sidebar: true, read_only: true, can_discard: true, on_discard() { assert.fail('read-only panel must not discard') } })
  const button = panel_nodes(panel.render(), node => node.type === 'Button' && node.props.label === 'Verwerfen')[0]
  assert.equal(button.props.disabled, true)
  panel.cleanup()
})

test('missing preset revision retains the reference and disables preserved settings', async () => {
  const panel = lock_panel(async () => null)
  panel.state.notices = [{ kind: 'preset', id: 'missing', name: '', current_revision: null, deleted: true }]
  panel.render()
  await panel_flush()
  const tree = panel.render()
  assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, true, 'unavailable preset settings stay disabled')
  assert.deepEqual(panel.props.data.module.settings, { quality: 7, _preset: { id: 'missing', revision: 1 } })
  assert.ok(JSON.stringify(tree).includes('Preset wurde gelöscht.'))
  assert.equal(panel_nodes(tree, node => node.props?.role === 'alert').length, 0)
  panel.cleanup()
})

test('lock load result distinguishes not found from network and timeout failures', () => {
  const panel = lock_panel(async () => null)
  const classify = panel.helpers.preset_lock_load_result
  assert.deepEqual(classify(null, false), { locked_keys: [], hidden_keys: [], missing: true })
  assert.deepEqual(classify(null, true), { locked_keys: null, hidden_keys: null, missing: false })
  assert.deepEqual(classify({ locked_keys: ['quality'], hidden_keys: ['profile'] }, false), { locked_keys: ['quality'], hidden_keys: ['profile'], missing: false })
})

test('a new module without graph metadata loads its revision without a deletion hint', async () => {
  const panel = lock_panel(async () => ({ locked_keys: ['quality'], hidden_keys: [] }), { id: 'new-1', type_id: 'transcode', settings: { quality: 7, _preset: { id: 'valid', revision: 1 } } })
  panel.render(); await panel_flush(); const tree = panel.render()
  assert.equal(panel.state.requests.length, 1)
  assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, true)
  assert.equal(JSON.stringify(tree).includes('wurde gelöscht'), false)
  assert.equal(panel.props.data.module.settings._preset.id, 'valid')
  panel.cleanup()
})

test('network errors keep settings disabled without lock messages', async () => {
  const panel = lock_panel(async () => { throw new Error('offline') })
  panel.render(); await panel_flush(); const tree = panel.render()
  const field = panel_nodes(tree, node => node.type === 'FormField')[0]
  assert.equal(field.props.disabled, true)
  assert.equal(field.props.addon, undefined)
  assert.equal(panel_nodes(tree, node => node.props?.role === 'alert').length, 0)
  assert.equal(panel.props.data.module.settings._preset.id, 'missing')
  panel.cleanup()
})

test('a stuck lock request times out, aborts the request, and keeps settings disabled', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const panel = lock_panel(() => new Promise(() => {}))
  panel.render(); await panel_flush()
  assert.equal(panel.state.requests[0].signal.aborted, false)
  mock.timers.tick(15_000); await panel_flush()
  const tree = panel.render()
  assert.equal(panel.state.requests[0].signal.aborted, true)
  assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, true)
  assert.equal(panel_nodes(tree, node => node.props?.role === 'alert').length, 0)
  panel.cleanup()
})

test('changing module and revision aborts the old load and ignores a late result', async () => {
  const late = Promise.withResolvers()
  const panel = lock_panel(id => id === 'missing' ? late.promise : Promise.resolve({ locked_keys: [], hidden_keys: [] }))
  panel.render(); await panel_flush()
  const old_signal = panel.state.requests[0].signal
  panel.props.data.module = { id: 'next', type_id: 'transcode', settings: { quality: 9, _preset: { id: 'next-preset', revision: 2 } }, preset: null }
  panel.render(); await panel_flush(); let tree = panel.render()
  assert.equal(old_signal.aborted, true)
  assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, false)
  late.resolve(null); await panel_flush(); tree = panel.render()
  assert.deepEqual(panel.props.data.module.settings, { quality: 9, _preset: { id: 'next-preset', revision: 2 } })
  assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, false)
  assert.equal(JSON.stringify(tree).includes('wurde gelöscht'), false)
  panel.cleanup()
})

test('locked and hidden settings have no indicators and hidden visibility respects roles', async () => {
  const module = { id: 'graph', type_id: 'transcode', settings: { quality: 7, profile: 'x', _preset: { id: 'p', revision: 1 } }, preset: { id: 'p', revision: 1, current_revision: 1, locked_keys: ['quality'], hidden_keys: ['profile'] } }
  for (const role of ['admin', 'user']) {
    const panel = lock_panel(() => assert.fail('graph metadata must be used'), module, role)
    panel.props.data.module_type.settings.push({ key: 'profile', type: 'text' })
    panel.render(); const tree = panel.render()
    const fields = panel_nodes(tree, node => node.type === 'FormField')
    assert.equal(fields.length, role === 'admin' ? 2 : 1)
    assert.ok(fields.every(field => field.props.disabled && field.props.addon === undefined))
    assert.equal(JSON.stringify(tree).includes('module-preset-setting-status'), false)
    panel.cleanup()
  }
})

test('hidden preset selection respects roles and leaves metadata and update notices visible', () => {
  const module = { ...make_workflow_module('hidden-selector', 'Modul sichtbar', {
    id: 'hidden', name: 'Verwendet', revision: 1, current_revision: 2, locked_keys: [], hidden_keys: ['_preset'],
  }), settings: { quality: 7, _preset: { id: 'hidden', revision: 1 } } }
  for (const role of ['admin', 'user']) {
    const panel = lock_panel(() => assert.fail('graph metadata must be used'), module, role)
    panel.state.notices = [{ kind: 'preset', id: 'hidden', name: 'Verwendet', current_revision: 2, deleted: false }]
    panel.props.sidebar = true
    panel.state.preset_data = [{ ...proxy, id: 'hidden' }]
    panel.render()
    const tree = panel.render()
    const selectors = panel_nodes(tree, node => node.type === 'select' && node.props.id === 'module-preset')
    const labels = panel_nodes(tree, node => node.type === 'label' && node.props.htmlFor === 'module-preset')
    assert.equal(selectors.length, role === 'admin' ? 1 : 0)
    assert.equal(labels.length, role === 'admin' ? 1 : 0)
    if (role === 'admin') assert.equal(selectors[0].props.disabled, true)
    assert.ok(JSON.stringify(tree).includes(module.name))
    assert.equal(panel.props.data.module.description, module.description)
    assert.equal(panel.state.changes, 0)
    assert.equal(panel_nodes(tree, node => node.type === 'span' && [node.props.children].flat().join('') === 'Preset „Verwendet“ wurde geändert.').length, 1)
    assert.equal(panel_nodes(tree, node => node.props?.label === 'Übernehmen').length, 1)
    panel.cleanup()
  }
})

test('a deleted graph preset is checked again and retains its name in the notice', async () => {
  const module = { id: 'deleted', type_id: 'transcode', settings: { quality: 7, _preset: { id: 'gone', revision: 1 } }, preset: { id: 'gone', name: 'Archiv', revision: 1, current_revision: 1, locked_keys: ['quality'], hidden_keys: [], deleted: true } }
  const panel = lock_panel(async () => ({ locked_keys: ['quality'], hidden_keys: [] }), module)
  panel.state.notices = [{ kind: 'preset', id: 'gone', name: 'Archiv', current_revision: null, deleted: true }]
  panel.render(); await panel_flush(); const tree = panel.render()
  assert.equal(panel.state.requests.length, 1)
  assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, true)
  assert.ok(JSON.stringify(tree).includes('Preset „Archiv“ wurde gelöscht.'))
  assert.deepEqual(panel.props.data.module.settings, { quality: 7, _preset: { id: 'gone', revision: 1 } })
  panel.cleanup()
})

test('timeout and late success do not poison the cache for a later module', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const late = Promise.withResolvers()
  let calls = 0
  const panel = lock_panel(() => ++calls === 1 ? late.promise : Promise.resolve({ locked_keys: [], hidden_keys: [] }))
  panel.render(); await panel_flush(); mock.timers.tick(15_000); await panel_flush(); panel.render()
  late.resolve({ locked_keys: ['quality'], hidden_keys: [] }); await panel_flush()
  panel.props.data.module = { ...panel.props.data.module, id: 'next-module' }
  panel.render(); await panel_flush(); const tree = panel.render()
  assert.equal(calls, 2)
  assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, false)
  panel.cleanup()
})

test('revision lookup returns null for 404, notifies on network failure, and forwards abort', async () => {
  const { createServer } = await import('vite')
  const { createElement } = await import('react')
  const { renderToStaticMarkup } = await import('react-dom/server')
  const server = await createServer({ root: new URL('..', import.meta.url).pathname, configFile: false, server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' })
  const original_fetch = globalThis.fetch
  const original_window = globalThis.window
  globalThis.window = { location: { pathname: '/editor', search: '', assign() {} } }
  try {
    const { find_preset_revision } = await server.ssrLoadModule('/src/data/api.ts')
    const { ToastHost } = await server.ssrLoadModule('/src/components/Toast.tsx')
    globalThis.fetch = async () => new Response('{"detail":"Preset nicht gefunden"}', { status: 404 })
    assert.equal(await find_preset_revision('missing', 1), null)
    assert.equal(renderToStaticMarkup(createElement(ToastHost)).includes('Preset nicht gefunden'), false)
    let request_signal
    globalThis.fetch = (_url, options) => { request_signal = options.signal; return new Promise((_, reject) => request_signal.addEventListener('abort', () => reject(new Error('aborted')))) }
    const controller = new AbortController()
    const pending = find_preset_revision('later', 1, controller.signal)
    controller.abort()
    await assert.rejects(pending)
    assert.equal(request_signal.aborted, true)
    assert.equal(renderToStaticMarkup(createElement(ToastHost)).includes('Server nicht erreichbar'), false)
    globalThis.fetch = async () => { throw new Error('offline') }
    await assert.rejects(find_preset_revision('offline', 1))
    assert.equal(renderToStaticMarkup(createElement(ToastHost)).includes('Server nicht erreichbar'), true)
  } finally {
    globalThis.fetch = original_fetch
    globalThis.window = original_window
    await server.close()
  }
})

test('a newer revision clears an earlier missing-preset notice and is fetched again', async () => {
  let calls = 0
  const panel = lock_panel(async (_id, revision) => { calls++; return revision === 1 ? null : { locked_keys: [], hidden_keys: [] } })
  panel.render(); await panel_flush(); panel.render()
  panel.props.data.module = { ...panel.props.data.module, settings: { quality: 7, _preset: { id: 'missing', revision: 2 } } }
  panel.render(); await panel_flush(); const tree = panel.render()
  assert.equal(calls, 2)
  assert.equal(JSON.stringify(tree).includes('wurde gelöscht'), false)
  assert.equal(panel.props.data.module.settings._preset.revision, 2)
  panel.cleanup()
})

test('moving a graph setting from locked to hidden updates its visibility for users', () => {
  const module = { id: 'graph-switch', type_id: 'transcode', settings: { quality: 7, _preset: { id: 'p', revision: 1 } }, preset: { id: 'p', revision: 1, current_revision: 1, locked_keys: ['quality'], hidden_keys: [] } }
  const panel = lock_panel(() => assert.fail('graph metadata must be used'), module, 'user')
  panel.render(); let tree = panel.render()
  assert.equal(panel_nodes(tree, node => node.type === 'FormField').length, 1)
  panel.props.data.module = { ...module, preset: { ...module.preset, locked_keys: [], hidden_keys: ['quality'] } }
  panel.render(); tree = panel.render()
  assert.equal(panel_nodes(tree, node => node.type === 'FormField').length, 0)
  panel.cleanup()
})

test('a revision 404 without graph metadata follows the loaded preset list for both roles', async () => {
  for (const role of ['user', 'admin']) {
    const revision = Promise.withResolvers()
    const panel = lock_panel(() => revision.promise, undefined, role)
    panel.state.notices = []
    const listed = { ...standard, id: 'missing', name: 'Alt' }
    panel.state.preset_data = undefined
    try {
      assert_preset_locks_unknown(panel.render(), role)
      revision.resolve(null)
      await panel_flush()
      assert_preset_locks_unknown(panel.render(), role)

      panel.state.preset_data = [listed]
      panel.state.notices = []
      assert_preset_locks_unknown(panel.render(), role)

      panel.state.preset_data = [standard]
      panel.state.notices = [{ kind: 'preset', id: 'missing', name: '', current_revision: null, deleted: true }]
      const deleted = panel.render()
      const fields = panel_nodes(deleted, node => node.type === 'FormField')
      const selectors = panel_nodes(deleted, node => node.type === 'select' && node.props.id === 'module-preset')
      const labels = panel_nodes(deleted, node => node.type === 'label' && node.props.htmlFor === 'module-preset')
      assert.equal(fields.length, 1)
      assert.equal(fields[0].props.disabled, true)
      assert.equal(selectors.length, 1)
      assert.equal(selectors[0].props.disabled, false)
      assert.equal(selectors[0].props.value, '')
      assert.equal(labels.length, 1)
      assert.ok(JSON.stringify(deleted).includes('Preset wurde gelöscht.'))

      panel.state.preset_data = [listed]
      panel.state.notices = []
      assert_preset_locks_unknown(panel.render(), role)
      assert.equal(panel.state.requests.length, 1, 'list updates must not restart the revision request')
      assert.deepEqual(panel.state.notifications, [])
      assert.equal(panel.state.changes, 0)
    } finally {
      panel.cleanup()
    }
  }
})

test('a revision 404 without a matching graph preset keeps deletion behavior in monitoring', async () => {
  for (const role of ['user', 'admin']) {
    const panel = lock_panel(async () => null, undefined, role)
    panel.state.notices = [{ kind: 'preset', id: 'missing', name: '', current_revision: null, deleted: true }]
    panel.props.on_change = undefined
    panel.state.preset_data = undefined
    try {
      panel.render(); await panel_flush(); const tree = panel.render()
      assert.equal(panel_nodes(tree, node => node.type === 'FormField').length, 1)
      assert.equal(panel_nodes(tree, node => node.type === 'select' && node.props.id === 'module-preset').length, 0)
      assert.ok(JSON.stringify(tree).includes('Preset wurde gelöscht.'))
    } finally {
      panel.cleanup()
    }
  }
})

test('a missing revision is not cached', async () => {
  let calls = 0
  const panel = lock_panel(async () => ++calls === 1 ? null : { locked_keys: [], hidden_keys: [] })
  panel.state.notices = [{ kind: 'preset', id: 'missing', name: '', current_revision: null, deleted: true }]
  panel.render(); await panel_flush(); let tree = panel.render()
  assert.ok(JSON.stringify(tree).includes('Preset wurde gelöscht.'))
  panel.props.data.module = { id: 'another', type_id: 'transcode', settings: { quality: 8, _preset: { id: 'missing', revision: 1 } }, preset: null }
  panel.state.notices = []
  panel.render(); await panel_flush(); tree = panel.render()
  assert.equal(calls, 2)
  assert.equal(JSON.stringify(tree).includes('wurde gelöscht'), false)
  assert.equal(panel.props.data.module.settings._preset.id, 'missing')
  panel.cleanup()
})

test('a late 404 cannot clear a reference after graph metadata changes before effect cleanup', async () => {
  const late = Promise.withResolvers()
  const panel = lock_panel(() => late.promise)
  panel.render(); await panel_flush()
  panel.props.data.module = { ...panel.props.data.module, preset: { id: 'missing', name: 'Aktiv', revision: 1, current_revision: 1, locked_keys: [], hidden_keys: [] } }
  panel.render(false)
  late.resolve(null); await panel_flush()
  panel.render(); const tree = panel.render()
  assert.equal(panel.props.data.module.settings._preset.id, 'missing')
  assert.equal(JSON.stringify(tree).includes('wurde gelöscht'), false)
  assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, false)
  panel.cleanup()
})

test('choosing a new preset after deletion does not retain the old deletion status', async () => {
  const module = { id: 'deleted-switch', type_id: 'transcode', settings: { quality: 7, _preset: { id: 'gone', revision: 1 } }, preset: { id: 'gone', name: 'Alt', revision: 1, current_revision: 1, locked_keys: [], hidden_keys: [], deleted: true } }
  const panel = lock_panel(async () => ({ locked_keys: [], hidden_keys: [] }), module)
  panel.state.notices = [{ kind: 'preset', id: 'gone', name: 'Alt', current_revision: null, deleted: true }]
  panel.state.preset_data = [{ ...standard, id: 'replacement', name: 'Neu' }]
  panel.render(); await panel_flush(); let tree = panel.render()
  assert.ok(JSON.stringify(tree).includes('Preset „Alt“ wurde gelöscht.'))
  panel_nodes(tree, node => node.type === 'select')[0].props.onChange({ target: { value: 'replacement' } })
  panel.render(); await panel_flush(); tree = panel.render()
  assert.equal(panel_nodes(tree, node => node.type === 'select')[0].props.value, 'replacement')
  assert.equal(panel.props.data.module.settings._preset.id, 'replacement')
  assert.equal(JSON.stringify(tree).includes('wurde gelöscht'), false)
  panel.cleanup()
})


test('opening a missing preset leaves the workflow unchanged and disables settings', async () => {
  const panel = lock_panel(async () => null)
  panel.state.notices = [{ kind: 'preset', id: 'missing', name: '', current_revision: null, deleted: true }]
  const original = structuredClone(panel.props.data.module.settings)
  panel.render(); await panel_flush(); const tree = panel.render()
  assert.equal(panel.state.changes, 0, 'opening must not mark the workflow as changed')
  assert.deepEqual(panel.props.data.module.settings, original)
  assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, true)
  assert.equal(panel_nodes(tree, node => node.type === 'select')[0].props.value, '')
  assert.ok(JSON.stringify(tree).includes('Preset wurde gelöscht.'))
  panel.cleanup()
})


test('unknown locks hide all settings for non-admins while admin fields stay disabled', async () => {
  for (const [role, failing] of [['user', false], ['user', true], ['admin', true]]) {
    const panel = lock_panel(() => failing ? Promise.reject(new Error('offline')) : new Promise(() => {}), undefined, role)
    panel.props.data.module.name = 'Modul sichtbar'
    panel.props.data.module.settings.quality = 'geheimer Wert'
    panel.props.data.module_type.settings.push({ key: 'profile', type: 'text' })
    panel.state.local_hints = { detected: null, workers: [], can_edit: false, is_admin: role === 'admin' }
    panel.state.local_paths = [{ key: 'quality', hint: { text: 'Hinweis zum geheimen Wert', action: null } }]
    panel.props.sidebar = true
    const first = panel.render(); await panel_flush(); const tree = panel.render()
    const fields = panel_nodes(tree, node => node.type === 'FormField')
    assert.equal(fields.length, role === 'admin' ? 2 : 0, `${role}: unknown locks must not expose settings`)
    if (role === 'admin') assert.ok(fields.every(field => field.props.disabled))
    assert.equal(JSON.stringify(tree).includes('geheimer Wert'), role === 'admin')
    assert.equal(JSON.stringify(tree).includes('Hinweis zum geheimen Wert'), role === 'admin')
    assert.ok(JSON.stringify(tree).includes('Modul sichtbar'))
    const is_admin = role === 'admin'
    for (const rendered of [first, tree]) {
      const selectors = panel_nodes(rendered, node => node.type === 'select' && node.props.id === 'module-preset')
      const labels = panel_nodes(rendered, node => node.type === 'label' && node.props.htmlFor === 'module-preset')
      assert.equal(selectors.length, is_admin ? 1 : 0)
      assert.equal(labels.length, is_admin ? 1 : 0)
      if (is_admin) assert.equal(selectors[0].props.disabled, true)
    }
    panel.cleanup()
  }
})

test('local path hints respect hidden preset settings for each role', () => {
  const preset = { id: 'path-preset', revision: 1, current_revision: 1, locked_keys: [], hidden_keys: ['hidden_path'] }
  const module = { id: 'paths', type_id: 'transcode', settings: {
    _preset: { id: preset.id, revision: 1 },
    hidden_path: { location: 'local', worker_id: null, path: '/hidden' },
    visible_path: { location: 'local', worker_id: null, path: '/visible' },
  }, preset }
  const paths = [
    { key: 'hidden_path', hint: { text: 'Hinweis zum ausgeblendeten Pfad' } },
    { key: 'visible_path', hint: { text: 'Hinweis zum sichtbaren Pfad' } },
  ]
  for (const role of ['admin', 'user']) {
    const panel = lock_panel(() => assert.fail('graph metadata must be used'), module, role)
    try {
      panel.props.data.module_type.settings = paths.map(({ key }) => ({ key, type: 'path' }))
      panel.state.local_hints = { detected: null, workers: [], checks: [], can_edit: false, is_admin: role === 'admin' }
      panel.state.local_paths = paths
      panel.render()
      const hints = panel_nodes(panel.render(), node => node.props?.className === 'module-settings-local-hint')
        .map(node => node.props.children[0].props.children)
      const expected = role === 'admin' ? paths : [paths[1]]
      assert.deepEqual(hints, expected.map(path => path.hint.text), role)
    } finally { panel.cleanup() }
  }
})

function assert_preset_locks_unknown(tree, role) {
  const is_admin = role === 'admin'
  const selectors = panel_nodes(tree, node => node.type === 'select' && node.props.id === 'module-preset')
  const labels = panel_nodes(tree, node => node.type === 'label' && node.props.htmlFor === 'module-preset')
  const fields = panel_nodes(tree, node => node.type === 'FormField')
  assert.equal(selectors.length, is_admin ? 1 : 0, `${role}: Preset-Auswahl`)
  assert.equal(labels.length, is_admin ? 1 : 0, `${role}: Preset-Label`)
  assert.equal(fields.length, is_admin ? 1 : 0, `${role}: Einstellungen`)
  if (is_admin) {
    assert.equal(selectors[0].props.disabled, true)
    assert.equal(fields[0].props.disabled, true)
  }
  assert.equal(JSON.stringify(tree).includes('wurde gelöscht'), false)
  assert.equal(panel_nodes(tree, node => node.props?.role === 'alert').length, 0)
}

const incomplete_lock_lists = [
  { locked_keys: [] }, { hidden_keys: [] },
  { locked_keys: [], hidden_keys: '_preset' }, { locked_keys: 'quality', hidden_keys: [] },
  { locked_keys: [null], hidden_keys: [] }, { locked_keys: [], hidden_keys: [42] },
  { locked_keys: [''], hidden_keys: [] }, { locked_keys: [], hidden_keys: [''] },
]

test('incomplete graph lock lists fail closed even before the effect updates', () => {
  for (const role of ['user', 'admin']) {
    for (const lists of incomplete_lock_lists) {
      const reference = { id: 'graph-incomplete', revision: 1 }
      const metadata = { ...reference, name: 'Graph', current_revision: 1 }
      const module = { id: 'node', type_id: 'transcode', settings: { quality: 7, _preset: reference },
        preset: { ...metadata, locked_keys: [], hidden_keys: [] } }
      const panel = lock_panel(() => assert.fail('graph metadata must be used'), module, role)
      try {
        panel.render()
        assert.equal(panel_nodes(panel.render(), node => node.type === 'FormField')[0].props.disabled, false)
        panel.props.data.module = { ...module, preset: { ...metadata, ...lists } }
        assert_preset_locks_unknown(panel.render(), role)
        assert_preset_locks_unknown(panel.render(), role)
        assert.deepEqual(panel.state.notifications, [])
      } finally {
        panel.cleanup()
      }
    }
  }
})

test('incomplete revision lock lists never unlock the module', async () => {
  for (const role of ['user', 'admin']) {
    for (const lists of incomplete_lock_lists) {
      const revision = Promise.withResolvers()
      const panel = lock_panel(() => revision.promise, undefined, role)
      try {
        assert_preset_locks_unknown(panel.render(), role)
        revision.resolve(lists)
        await panel_flush()
        assert_preset_locks_unknown(panel.render(), role)
        assert.deepEqual(panel.state.notifications, [])
      } finally {
        panel.cleanup()
      }
    }
  }
})

test('an invalid stored preset reference is not an unset preset', () => {
  for (const role of ['user', 'admin']) {
    for (const reference of [{ id: 'invalid' }, { id: 'invalid', revision: '1' }]) {
      const module = { id: 'node', type_id: 'transcode', settings: { quality: 7, _preset: reference }, preset: null }
      const panel = lock_panel(() => assert.fail('invalid references must not be requested'), module, role)
      try {
        assert_preset_locks_unknown(panel.render(), role)
        assert_preset_locks_unknown(panel.render(), role)
        assert.deepEqual(panel.state.notifications, [])
        panel.props.data.module = { ...module, settings: { quality: 7 } }
        const tree = panel.render()
        assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, false)
        assert.equal(panel_nodes(tree, node => node.type === 'select' && node.props.id === 'module-preset')[0].props.disabled, true)
        assert.ok(JSON.stringify(tree).includes('Preset wählen'))
      } finally {
        panel.cleanup()
      }
    }
  }
})

test('lock timeout notifies once but cleanup cancellation stays silent', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const panel = lock_panel(() => new Promise(() => {}))
  panel.render(); await panel_flush(); mock.timers.tick(15_000); await panel_flush()
  assert.deepEqual(panel.state.notifications, ['Server nicht erreichbar'])
  panel.cleanup(); await panel_flush()
  assert.deepEqual(panel.state.notifications, ['Server nicht erreichbar'])
  const cancelled = lock_panel(() => new Promise(() => {}))
  cancelled.render(); await panel_flush(); cancelled.cleanup(); await panel_flush()
  mock.timers.tick(15_000); await panel_flush()
  assert.deepEqual(cancelled.state.notifications, [])
  const switched = lock_panel(id => id === 'missing' ? new Promise(() => {}) : Promise.resolve({ locked_keys: [], hidden_keys: [] }))
  switched.render(); await panel_flush()
  switched.props.data.module = { id: 'next', type_id: 'transcode', settings: { quality: 1, _preset: { id: 'valid-next', revision: 1 } }, preset: null }
  switched.render(); await panel_flush(); mock.timers.tick(15_000); await panel_flush()
  assert.deepEqual(switched.state.notifications, [])
  switched.cleanup()
})

test('a graph preset with a 404 remains locked and shows its graph deletion', async () => {
  for (const role of ['admin', 'user']) {
    const module = { id: 'in-trash', type_id: 'transcode', settings: { quality: 7, _preset: { id: 'trashed', revision: 1 } }, preset: { id: 'trashed', name: 'Archiv', revision: 1, current_revision: 1, locked_keys: ['quality'], hidden_keys: [], deleted: true } }
    const panel = lock_panel(async () => null, module, role)
    panel.state.notices = [{ kind: 'preset', id: 'trashed', name: 'Archiv', current_revision: null, deleted: true }]
    panel.props.sidebar = true
    panel.render(); await panel_flush(); const tree = panel.render()
    const fields = panel_nodes(tree, node => node.type === 'FormField')
    assert.equal(fields.length, 1)
    assert.equal(fields[0].props.disabled, true, 'unavailable preset settings stay disabled for every role')
    assert.equal(panel.state.requests.length, 1)
    assert.ok(JSON.stringify(tree).includes('Preset „Archiv“ wurde gelöscht.'))
    assert.equal(panel.state.changes, 0)
    panel.cleanup()
  }
})


test('404 for another revision of the graph preset fails closed, but a different graph id is missing', async () => {
  for (const same_id of [true, false]) {
    const module = { id: 'different-revision', type_id: 'transcode', settings: { quality: 7, _preset: { id: 'wanted', revision: 1 } }, preset: { id: same_id ? 'wanted' : 'other', name: 'Graph', revision: 2, current_revision: 2, locked_keys: [], hidden_keys: [], deleted: false } }
    const panel = lock_panel(async () => null, module)
    panel.state.notices = same_id ? [] : [{ kind: 'preset', id: 'wanted', name: '', current_revision: null, deleted: true }]
    panel.render(); await panel_flush(); const tree = panel.render()
    assert.equal(panel_nodes(tree, node => node.type === 'FormField')[0].props.disabled, true)
    assert.equal(JSON.stringify(tree).includes('Preset wurde gelöscht.'), !same_id)
    assert.equal(panel.state.changes, 0)
    panel.cleanup()
  }
})

test('a non-admin profile subpage closes while the locks are unknown', async () => {
  const module = { id: 'profile-module', type_id: 'transcode', name: 'Modul', settings: { outputs: [{ id: 'row', profile: { id: 'p', revision: 1 } }], _preset: { id: 'pending', revision: 1 } }, preset: null }
  const panel = lock_panel(() => new Promise(() => {}), module, 'user')
  panel.props.sidebar = true
  panel.props.data.module_type.settings = [{ key: 'outputs', type: 'rows', layout: 'blocks' }]
  panel.props.data.module_type.profiles = [{ kind: 'transcode' }]
  panel.render(); await panel_flush()
  panel.state.values[2] = { stack: [{ kind: 'module' }, { kind: 'profile', mode: 'edit', setting_key: 'outputs', row_id: 'row', column_key: 'profile', profile_kind: 'transcode' }], direction: null }
  const tree = panel.render()
  const discard = panel_nodes(tree, node => node.type === 'Button' && node.props.label === 'Verwerfen')[0]
  assert.equal(discard.props.disabled, true)
  assert.equal(panel_nodes(tree, node => node.type === 'EditModuleProfile').length, 0)
  assert.ok(JSON.stringify(tree).includes('Modul'))
  panel.cleanup()
})


test('reference with extra properties must fail closed before and after effects', () => {
  for (const role of ['user', 'admin']) {
    const module = { id: 'invalid-extra', type_id: 'transcode', settings: { quality: 7, _preset: { id: 'p', revision: 1, extra: true } }, preset: { id: 'p', revision: 1, current_revision: 1, locked_keys: [], hidden_keys: [] } }
    const panel = lock_panel(() => assert.fail('invalid reference must not be requested'), module, role)
    try {
      assert_preset_locks_unknown(panel.render(), role)
      assert_preset_locks_unknown(panel.render(), role)
    } finally { panel.cleanup() }
  }
})


const adoption_button = tree => panel_nodes(tree, node => node.type === 'Button' && node.props.label === 'Übernehmen')[0]
const adoption_revision = revision => ({ revision, settings: { quality: 6 + revision }, locked_keys: [], hidden_keys: [] })

function preset_adoption_panel(request, lock_lists = {}) {
  const preset = { id: 'adopt', revision: 1, current_revision: 2, name: 'Proxy', locked_keys: [], hidden_keys: [], ...lock_lists }
  const module = { ...make_workflow_module('a', 'Alt', preset), settings: { quality: 7, _preset: { id: preset.id, revision: 1 } } }
  const panel = lock_panel(request, module)
  panel.state.notices = [{ kind: 'preset', id: preset.id, name: preset.name, current_revision: preset.current_revision, deleted: false }]
  return { module, panel }
}

test('adopting a preset changes the draft, clears the warning and notifies once', async () => {
  const { panel, module } = preset_adoption_panel(async (_id, revision) => adoption_revision(revision))
  try {
    const tree = panel.render()
    assert.ok(JSON.stringify(tree).includes('Preset „Proxy“ wurde geändert.'))
    adoption_button(tree).props.on_click()
    await panel_flush()
    assert.deepEqual(panel.props.data.module.settings, { quality: 8, _preset: { id: 'adopt', revision: 2 } })
    assert.equal(panel.state.changes, 1)
    assert.equal(adoption_button(panel.render()), undefined)
    assert.deepEqual(panel.state.notifications, ['Preset „Proxy“ übernommen'])
    panel.props.data.module = module
    assert.ok(adoption_button(panel.render()))
  } finally { panel.cleanup() }
})

test('server notice revision can be adopted without graph preset metadata', async () => {
  const module = { ...make_workflow_module('notice-only', 'Alt'), settings: { quality: 7, _preset: { id: 'server-preset', revision: 1 } }, preset: null }
  const panel = lock_panel(async (_id, revision) => ({ revision, settings: { quality: 6 + revision }, locked_keys: [], hidden_keys: [] }), module)
  panel.state.notices = [{ kind: 'preset', id: 'server-preset', name: 'Server Proxy', current_revision: 7, deleted: false }]
  try {
    const tree = panel.render()
    assert.ok(JSON.stringify(tree).includes('Preset „Server Proxy“ wurde geändert.'))
    adoption_button(tree).props.on_click()
    await panel_flush()
    assert.deepEqual(panel.state.requests.filter(request => request.options).map(request => request.revision), [1, 7])
    assert.deepEqual(panel.props.data.module.settings, { quality: 13, _preset: { id: 'server-preset', revision: 7 } })
    assert.equal(adoption_button(panel.render()), undefined)
    assert.deepEqual(panel.state.notifications, ['Preset „Server Proxy“ übernommen'])
    panel.props.data.module = module
    panel.state.local_hints = null
    assert.equal(adoption_button(panel.render()), undefined, 'without the workflow notice store the panel has no revision hint')
  } finally { panel.cleanup() }
})

test('preset and locked-profile adoption stay separate and preset adoption refreshes only adopted visible profile references', async () => {
  const preset = { id: 'adopt', revision: 1, current_revision: 2, name: 'Proxy', locked_keys: ['outputs'], hidden_keys: ['hidden_outputs'] }
  const module = {
    id: 'profile-adoption', type_id: 'transcode', name: 'Proxy', description: 'Proxy description',
    settings: {
      outputs: [{ profile: { id: 'visible-profile', revision: 1 } }],
      hidden_outputs: [{ profile: { id: 'hidden-profile', revision: 1 } }],
      quality: 5, edited: 9, _preset: { id: 'adopt', revision: 1 },
    }, preset,
  }
  const panel = lock_panel(async (_id, revision) => revision === 1
    ? { revision, settings: { outputs: [{ profile: { id: 'visible-profile', revision: 1 } }], hidden_outputs: [{ profile: { id: 'hidden-profile', revision: 1 } }], quality: 5, edited: 3 }, locked_keys: [], hidden_keys: [] }
    : { revision, settings: { outputs: [{ profile: { id: 'visible-profile', revision: 2 } }], hidden_outputs: [{ profile: { id: 'hidden-profile', revision: 2 } }], quality: 8, edited: 8 }, locked_keys: ['outputs'], hidden_keys: ['hidden_outputs'] }, module)
  panel.props.data.module_type.settings = [
    { key: 'outputs', type: 'rows', columns: [{ key: 'profile', type: 'profile', profile_kind: 'transcode' }] },
    { key: 'hidden_outputs', type: 'rows', columns: [{ key: 'profile', type: 'profile', profile_kind: 'transcode' }] },
    { key: 'quality', type: 'number' }, { key: 'edited', type: 'number' },
  ]
  panel.props.data.module_type.profiles = [{ kind: 'transcode' }]
  panel.state.role = 'user'
  panel.state.profile_refs = {
    'visible-profile': { name: 'Visible', current_revision: 4, deleted: false },
    'hidden-profile': { name: 'Hidden', current_revision: 7, deleted: false },
  }
  panel.state.notices = [
    { kind: 'preset', id: 'adopt', name: 'Proxy', current_revision: 2, deleted: false },
    { kind: 'profile', id: 'visible-profile', name: 'Visible', current_revision: 4, deleted: false },
  ]
  try {
    panel.render()
    let tree = panel.render()
    assert.ok(JSON.stringify(tree).includes('Preset „Proxy“ wurde geändert.'))
    assert.ok(JSON.stringify(tree).includes('Profil „Visible“ wurde geändert.'))
    assert.equal(JSON.stringify(tree).includes('Profil „Hidden“ wurde geändert.'), false)
    let buttons = panel_nodes(tree, node => node.type === 'Button' && node.props.label === 'Übernehmen')
    assert.equal(buttons.length, 2, 'preset and locked profile each have their own acceptance button')
    buttons[1].props.on_click()
    assert.equal(panel.props.data.module.settings.outputs[0].profile.revision, 4)
    assert.equal(panel.props.data.module.settings._preset.revision, 1)
    assert.ok(JSON.stringify(panel.render()).includes('Preset „Proxy“ wurde geändert.'), 'profile acceptance leaves the preset hint')
    assert.deepEqual(panel.state.notifications, ['Profil „Visible“ übernommen'])

    panel.props.data.module = module
    panel.state.notifications = []
    tree = panel.render()
    buttons = panel_nodes(tree, node => node.type === 'Button' && node.props.label === 'Übernehmen')
    assert.equal(buttons.length, 2)
    buttons[0].props.on_click()
    await panel_flush()
    const updated = panel.props.data.module.settings
    assert.deepEqual(updated.outputs, [{ profile: { id: 'visible-profile', revision: 4 } }])
    assert.deepEqual(updated.hidden_outputs, [{ profile: { id: 'hidden-profile', revision: 2 } }])
    assert.equal(updated.quality, 8, 'unchanged setting adopts the new preset value')
    assert.equal(updated.edited, 9, 'user-edited unlocked setting is preserved')
    tree = panel.render()
    assert.equal(JSON.stringify(tree).includes('wurde geändert.'), false)
    assert.deepEqual(panel.state.notifications, ['Preset „Proxy“ übernommen'])
  } finally { panel.cleanup() }
})

test('a locked or hidden preset selector adopts values and preserves its updated reference', async () => {
  for (const key of ['locked_keys', 'hidden_keys']) {
    const { panel, module } = preset_adoption_panel(async (_id, revision) => ({
      ...adoption_revision(revision), ...(revision === 1 ? { [key]: ['_preset'] } : {}),
    }), { [key]: ['_preset'] })
    panel.state.role = 'user'
    panel.state.preset_data = [{ ...proxy, id: 'adopt', name: 'Aktuell', description: 'Neue Beschreibung' }]
    try {
      panel.render()
      adoption_button(panel.render()).props.on_click()
      await panel_flush()
      assert.deepEqual(panel.props.data.module, { ...module, name: 'Aktuell', description: 'Neue Beschreibung', settings: { quality: 8, _preset: { id: 'adopt', revision: 2 } } })
      assert.deepEqual(panel.state.notifications, ['Preset „Aktuell“ übernommen'])
    } finally { panel.cleanup() }
  }
})

test('a stuck adoption times out at 30 seconds, ignores a late answer and allows retry', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const late = Promise.withResolvers()
  let retry = false
  const { panel, module } = preset_adoption_panel(async (_id, revision) => revision === 2 && !retry ? late.promise : adoption_revision(revision))
  try {
    const button = adoption_button(panel.render())
    button.props.on_click()
    button.props.on_click()
    await panel_flush()
    assert.equal(panel.state.requests.length, 2)
    const options = panel.state.requests.find(request => request.revision === 2).options
    mock.timers.tick(29_999)
    await panel_flush()
    assert.equal(adoption_button(panel.render()).props.disabled, true)
    assert.deepEqual(panel.state.notifications, [])
    assert.deepEqual(panel.props.data.module, module)
    mock.timers.tick(1)
    await panel_flush()
    assert.equal(options.deadline_signal.aborted, true)
    assert.deepEqual(panel.state.notifications, ['Übernehmen dauert zu lange. Versuche es erneut.'])
    assert.equal(adoption_button(panel.render()).props.disabled, false)
    assert.deepEqual(panel.props.data.module, module)
    late.resolve({ ...adoption_revision(2), settings: { quality: 99 } })
    await panel_flush()
    assert.equal(panel.state.changes, 0)
    assert.deepEqual(panel.state.notifications, ['Übernehmen dauert zu lange. Versuche es erneut.'])
    retry = true
    adoption_button(panel.render()).props.on_click()
    await panel_flush()
    assert.deepEqual(panel.state.notifications, ['Übernehmen dauert zu lange. Versuche es erneut.', 'Preset „Proxy“ übernommen'])
    assert.equal(panel.props.data.module.settings.quality, 8)
  } finally { panel.cleanup() }
})

test('late preset adoption does not update another module with the same reference', async () => {
  const late = Promise.withResolvers()
  const { panel, module } = preset_adoption_panel(() => late.promise)
  const next = { ...module, id: 'b', settings: { ...module.settings, quality: 9 } }
  try {
    adoption_button(panel.render()).props.on_click()
    await panel_flush()
    const options = panel.state.requests[0].options
    panel.props.data.module = next
    panel.render()
    await panel_flush()
    assert.equal(options?.signal.aborted, true)
    assert.equal(options.deadline_signal.aborted, true)
    assert.equal(adoption_button(panel.render()).props.disabled, false)
    late.resolve(adoption_revision(2))
    await panel_flush()
    assert.equal(panel.state.changes, 0)
    assert.deepEqual(panel.state.notifications, [])
    assert.deepEqual(module.settings, { quality: 7, _preset: { id: 'adopt', revision: 1 } })
    assert.deepEqual(panel.props.data.module.settings, { quality: 9, _preset: { id: 'adopt', revision: 1 } })
  } finally { panel.cleanup() }
})

test('closing module settings silently aborts adoption and ignores a late answer', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const late = Promise.withResolvers()
  const { panel, module } = preset_adoption_panel(() => late.promise)
  adoption_button(panel.render()).props.on_click()
  await panel_flush()
  const options = panel.state.requests[0].options
  panel.cleanup()
  assert.equal(options?.signal.aborted, true)
  assert.equal(options.deadline_signal.aborted, true)
  mock.timers.tick(30_000)
  late.resolve(adoption_revision(2))
  await panel_flush()
  assert.deepEqual(panel.state.notifications, [])
  assert.deepEqual(panel.props.data.module, module)
  assert.equal(panel.state.changes, 0)
})

test('an adoption failure is shown only once even when both revision requests fail', async ({ mock }) => {
  const { createServer } = await import('vite')
  const { createElement } = await import('react')
  const { renderToStaticMarkup } = await import('react-dom/server')
  const server = await createServer({ root: new URL('..', import.meta.url).pathname, configFile: false, server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' })
  const { panel, module } = preset_adoption_panel(() => assert.fail('expected actual revision API'))
  try {
    const { get_preset_revision } = await server.ssrLoadModule('/src/data/api.ts')
    const { ToastHost } = await server.ssrLoadModule('/src/components/Toast.tsx')
    const failed = 'Preset-Stand nicht verfügbar'
    const fetch_mock = mock.method(globalThis, 'fetch', async () => new Response(JSON.stringify({ detail: failed }), { status: 500 }))
    panel.state.get_preset_revision = get_preset_revision
    adoption_button(panel.render()).props.on_click()
    await panel_flush()
    const tree = panel.render()
    assert.equal(fetch_mock.mock.callCount(), 2)
    const errors = panel_nodes(tree, node => node.props?.role === 'alert').map(node => node.props.children)
    assert.deepEqual(errors, [failed])
    assert.deepEqual(panel.state.notifications, [])
    assert.equal(renderToStaticMarkup(createElement(ToastHost)).includes(failed), false)
    const deadline = panel.state.requests[0].options.deadline_signal
    assert.ok(fetch_mock.mock.calls.every(call => call.arguments[1].signal === deadline))
    assert.equal(deadline.aborted, true)
    assert.deepEqual(panel.props.data.module, module)
    assert.equal(adoption_button(tree).props.disabled, false)
  } finally { panel.cleanup(); await server.close() }
})


test('hidden preset selection keeps other settings to their own rules', () => {
  const module = { id: 'hidden-preset', type_id: 'transcode', settings: { quality: 7, _preset: { id: 'h', revision: 1 } }, preset: { id: 'h', revision: 1, current_revision: 1, locked_keys: [], hidden_keys: ['_preset'] } }
  for (const role of ['user', 'admin']) {
    const panel = lock_panel(() => assert.fail('graph metadata must be used'), module, role)
    try {
      panel.render()
      const tree = panel.render()
      const preset_labels = panel_nodes(tree, node => node.type === 'label' && node.props.htmlFor === 'module-preset')
      const preset_selects = panel_nodes(tree, node => node.type === 'select' && node.props.id === 'module-preset')
      assert.equal(preset_labels.length, role === 'admin' ? 1 : 0)
      assert.equal(preset_selects.length, role === 'admin' ? 1 : 0)
      if (role === 'admin') assert.equal(preset_selects[0].props.disabled, true)
      const fields = panel_nodes(tree, node => node.type === 'FormField')
      assert.equal(fields.length, 1)
      assert.equal(fields[0].props.spec.key, 'quality')
      assert.equal(fields[0].props.disabled, false)
    } finally { panel.cleanup() }
  }
})


test('late failed adoption must not show an error on another module', async () => {
  const pending = [Promise.withResolvers(), Promise.withResolvers()]
  let i = 0
  const preset = { id: 'review-late-failure', revision: 1, current_revision: 2, name: 'Alt', locked_keys: [], hidden_keys: [] }
  const module = { id: 'first', type_id: 'transcode', settings: { quality: 7, _preset: { id: preset.id, revision: 1 } }, preset }
  const panel = lock_panel(() => pending[i++].promise, module, 'admin')
  panel.state.notices = [{ kind: 'preset', id: preset.id, name: preset.name, current_revision: 2, deleted: false }]
  try {
    panel.render(); const tree = panel.render()
    panel_nodes(tree, node => node.type === 'Button' && node.props.label === 'Übernehmen')[0].props.on_click()
    await panel_flush()
    panel.props.data.module = { ...module, id: 'second' }
    panel.render()
    pending[0].reject(new Error('Alter Fehler'))
    pending[1].resolve({ revision: 2, settings: {}, locked_keys: [], hidden_keys: [] })
    await panel_flush(); await panel_flush()
    assert.equal(JSON.stringify(panel.render()).includes('Alter Fehler'), false)
  } finally { panel.cleanup() }
})


test('block settings use a read-only static output list in monitoring and remain interactive in editing', () => {
  const rows = [{ id: 'a', name: 'Master' }]
  const module = { id: 'outputs', type_id: 'transcode', settings: { outputs: rows } }
  const panel = lock_panel(() => assert.fail('no preset request expected'), module, 'user')
  try {
    panel.props.data.module_type.settings = [{ key: 'outputs', type: 'rows', layout: 'blocks' }]
    const on_change = panel.props.on_change
    delete panel.props.on_change
    panel.props.read_only = true
    const assert_output_list = tree => {
      assert.equal(panel_nodes(tree, node => node.type === 'RowsField').length, 0)
      const lists = panel_nodes(tree, node => node.type === 'OutputList')
      assert.equal(lists.length, 1)
      assert.deepEqual(lists[0].props.rows, rows)
      return lists[0].props
    }
    const monitor = assert_output_list(panel.render())
    assert.equal(monitor.read_only, true)
    assert.equal(monitor.expandable, false)
    assert.equal(monitor.on_new_profile, undefined)

    Object.assign(panel.props, { sidebar: true, read_only: false, on_change })
    const edit = assert_output_list(panel.render())
    assert.equal(edit.read_only, false)
    assert.notEqual(edit.expandable, false)
    assert.equal(typeof edit.on_new_profile, 'function')
    assert.equal(typeof edit.on_edit_profile, 'function')
    edit.on_open_row_change('a')
    assert.equal(assert_output_list(panel.render()).open_row_id, 'a')
  } finally { panel.cleanup() }
})

function preset_action_panel(role = 'user', { hidden_keys = ['_preset'], name = 'Proxy' } = {}) {
  const preset = { id: 'owned', revision: 1, current_revision: 1, module_type_id: 'transcode', name: 'Proxy', description: 'Unverändert', settings: { quality: 5 }, locked_keys: ['quality'], hidden_keys, can_edit: true, can_derive: true }
  const module = { id: 'first', type_id: 'transcode', name, description: 'Unverändert', settings: { quality: 7, _layout: { x: 5 }, _preset: { id: preset.id, revision: 1 } }, preset }
  const panel = lock_panel(async () => preset, module, role)
  panel.props.sidebar = true
  panel.state.preset_data = [preset]
  panel.render()
  const button = label => panel_nodes(panel.render(), node => node.type === 'Button' && node.props.label === label)[0]?.props
  const update = () => button('Preset aktualisieren')
  const create = () => button('Neues Preset anlegen')
  const field = id => panel_nodes(panel.render(), node => node.props?.id === id)[0]?.props
  const name_field = () => field('editor-preset-name')
  const description_field = () => field('editor-preset-description')
  const alert = text => panel_nodes(panel.render(), node => node.props?.role === 'alert' && node.props.children === text).length
  return { panel, preset, module, update, create, name_field, description_field, alert }
}

test('module settings Verwerfen stays disabled while a preset save is pending', async () => {
  const { panel, update } = preset_action_panel()
  const pending = Promise.withResolvers()
  panel.props.can_discard = true
  panel.props.on_discard = () => assert.fail('a pending preset save must not discard')
  panel.state.update_preset = () => pending.promise
  try {
    const saving = update().on_click()
    await panel_flush()
    assert.equal(panel_nodes(panel.render(), node => node.type === 'Button' && node.props.label === 'Verwerfen')[0].props.disabled, true)
    pending.resolve({ id: 'owned', revision: 2, name: 'Proxy', description: 'Unverändert' })
    await saving
    assert.equal(panel_nodes(panel.render(), node => node.type === 'Button' && node.props.label === 'Verwerfen')[0].props.disabled, false)
  } finally {
    panel.cleanup()
  }
})

test('own preset updates the associated preset and notifies exactly once', async () => {
  const { panel, preset, update, create } = preset_action_panel()
  try {
    const pending = Promise.withResolvers()
    let calls = 0
    panel.state.update_preset = (id, body, signal) => {
      calls++
      assert.equal(id, preset.id)
      assert.ok(signal instanceof AbortSignal)
      assert.deepEqual(body, { name: preset.name, description: preset.description, settings: { quality: 7 }, locked_keys: preset.locked_keys, hidden_keys: preset.hidden_keys })
      return pending.promise
    }
    assert.ok(update(), 'Preset aktualisieren fehlt')
    assert.equal(create(), undefined, 'es gibt nur einen Speichern-Knopf')
    const saving = update().on_click()
    assert.equal(update().disabled, true)
    await panel_flush()
    pending.resolve({ ...preset, revision: 4, description: 'Neu' })
    await saving
    assert.equal(calls, 1)
    assert.deepEqual(panel.props.data.module.settings._preset, { id: preset.id, revision: 4 })
    assert.equal(panel.props.data.module.name, 'Proxy')
    assert.equal(panel.props.data.module.description, 'Neu')
    assert.deepEqual(panel.state.notifications, ['Preset „Proxy“ aktualisiert'])
  } finally { panel.cleanup() }
})

test('R1: one save action updates the preset with the same name and creates one with another name', async () => {
  for (const role of ['user', 'admin']) {
    const { panel, preset, module, update, create, name_field, description_field } = preset_action_panel(role, { hidden_keys: [] })
    try {
      assert.equal(name_field().value, 'Proxy')
      assert.equal(name_field().disabled, false)
      assert.equal(description_field().value, 'Unverändert')
      assert.equal(update().disabled, false, 'geänderte Einstellungen')
      panel.props.data.module = { ...module, settings: { ...module.settings, quality: 5, obsolete: 'alt' } }
      assert.equal(update().disabled, true, 'keine Änderung gegenüber dem Stand des Moduls')
      description_field().onChange({ target: { value: 'Andere Beschreibung' } })
      assert.equal(update().disabled, false, 'geänderte Beschreibung')
      description_field().onChange({ target: { value: 'Unverändert' } })
      assert.equal(update().disabled, true)
      assert.equal(panel.state.changes, 0, 'Name und Beschreibung ändern den Workflow nicht')

      name_field().onChange({ target: { value: '  Proxy 2 ' } })
      assert.equal(update(), undefined)
      assert.equal(create().disabled, false)
      let body
      panel.state.create_preset = async (request, signal) => {
        assert.ok(signal instanceof AbortSignal)
        body = request
        return { id: 'new', revision: 1, name: 'Proxy 2', description: 'Unverändert' }
      }
      await create().on_click()
      assert.deepEqual(body, {
        name: 'Proxy 2', description: 'Unverändert', module_type_id: 'transcode', settings: { quality: 5 }, locked_keys: [], hidden_keys: [],
        ...(role === 'admin' ? {} : { base_preset_id: preset.id }),
      }, role)
      assert.deepEqual(panel.props.data.module.settings._preset, { id: 'new', revision: 1 })
      assert.equal(panel.props.data.module.name, 'Proxy 2')
      assert.equal(panel.props.data.module.description, 'Unverändert')
      assert.deepEqual(panel.state.notifications, [])
      panel.render()
      await panel_flush()
      assert.equal(name_field().value, 'Proxy 2', 'der Entwurf folgt dem neuen Preset')
    } finally { panel.cleanup() }
  }
})

test('R1: without edit rights only another name creates a preset; a locked selection keeps the name', () => {
  const { panel, preset, update, create, name_field } = preset_action_panel('user', { hidden_keys: [] })
  try {
    panel.state.preset_data = [{ ...preset, can_edit: false }]
    assert.equal(update().disabled, true)
    assert.equal(update().title, 'Du darfst dieses Preset nicht ändern. Ändere den Namen, um ein neues anzulegen.')
    name_field().onChange({ target: { value: 'Eigene Kopie' } })
    assert.equal(create().disabled, false)
    assert.equal(create().title, undefined)
  } finally { panel.cleanup() }

  const locked = preset_action_panel('user')
  try {
    locked.panel.state.preset_data = [{ ...locked.preset, can_edit: false }]
    assert.equal(locked.name_field().disabled, true, 'gesperrte Preset-Auswahl sperrt den Presetnamen')
    assert.equal(locked.update().disabled, true)
    assert.equal(locked.update().title, 'Du darfst dieses Preset nicht ändern.')
    assert.equal(locked.create(), undefined)
  } finally { locked.panel.cleanup() }
})

test('R1: new preset names are checked locally and invalid values block saving', async () => {
  const { panel, update, create, name_field } = preset_action_panel('user', { hidden_keys: [] })
  try {
    panel.state.all_presets = [{ id: 'existing', name: 'Vergeben' }]
    panel.state.create_preset = () => assert.fail('no request for invalid names')
    for (const [name, message] of [['  ', 'Name fehlt'], ['x'.repeat(101), 'Name ist zu lang (max. 100 Zeichen)'], [' vErGeBeN ', 'Name bereits vergeben: vErGeBeN']]) {
      name_field().onChange({ target: { value: name } })
      assert.equal(create().disabled, true, name)
      assert.equal(panel_nodes(panel.render(), node => node.props?.id === 'editor-preset-name-error')[0]?.props.children, message)
      await create().on_click()
    }
    name_field().onChange({ target: { value: 'Gültig' } })
    assert.equal(create().disabled, false)
    panel.state.setting_errors = { quality: 'Pflichtfeld' }
    assert.equal(create().disabled, true, 'ungültige Werte')
    name_field().onChange({ target: { value: 'Proxy' } })
    assert.equal(update().disabled, true, 'ungültige Werte')
    panel.state.setting_errors = {}
    panel.state.all_presets = undefined
    panel.state.all_presets_error = 'Ladefehler'
    name_field().onChange({ target: { value: 'Gültig' } })
    assert.equal(create().disabled, false, 'ohne Liste prüft der Server')
    assert.equal(panel_nodes(panel.render(), node => node.props?.children === 'Namensprüfung konnte nicht geladen werden.').length, 1)
  } finally { panel.cleanup() }
})

test('R1: creation keeps the draft on API errors and timeout and ignores late answers', async ({ mock }) => {
  const { panel, module, create, name_field, description_field, alert } = preset_action_panel('user', { hidden_keys: [] })
  try {
    name_field().onChange({ target: { value: 'Neu' } })
    description_field().onChange({ target: { value: 'Entwurf' } })
    panel.state.create_preset = async () => { throw new Error('Name bereits vergeben: Neu') }
    await create().on_click()
    assert.equal(panel_nodes(panel.render(), node => node.props?.id === 'editor-preset-name-error')[0]?.props.children, 'Name bereits vergeben: Neu')
    assert.equal(description_field().value, 'Entwurf')
    name_field().onChange({ target: { value: 'Neu 2' } })
    assert.equal(panel_nodes(panel.render(), node => node.props?.id === 'editor-preset-name-error').length, 0)
    mock.timers.enable({ apis: ['setTimeout'] })
    for (const end of ['timeout', 'switch']) {
      const pending = Promise.withResolvers()
      let request_signal
      panel.state.create_preset = (_body, signal) => { request_signal = signal; return pending.promise }
      const saving = create().on_click()
      await panel_flush()
      assert.equal(create().disabled, true)
      assert.equal(name_field().disabled, true)
      if (end === 'timeout') mock.timers.tick(30_000)
      else {
        panel.props.data.module = { ...module, id: 'second' }
        panel.render()
      }
      await panel_flush()
      assert.equal(request_signal.aborted, true)
      await saving
      assert.equal(alert('Speichern dauert zu lange. Versuche es erneut.'), end === 'timeout' ? 1 : 0)
      pending.resolve({ id: 'late', revision: 1, name: 'Neu 2', description: '' })
      await panel_flush()
      assert.equal(panel.state.changes, 0)
      if (end === 'timeout') assert.equal(description_field().value, 'Entwurf')
    }
  } finally { panel.cleanup() }
})

test('R1: switching the preset takes over its name and description and discards the draft', async () => {
  const { panel, module, preset, name_field, description_field } = preset_action_panel('user', { hidden_keys: [] })
  try {
    const other = { ...preset, id: 'other', name: 'Anderes', description: 'Andere Beschreibung', settings: { quality: 3 } }
    panel.state.preset_data = [preset, other]
    name_field().onChange({ target: { value: 'Entwurf' } })
    const select = panel_nodes(panel.render(), node => node.type === 'select' && node.props.id === 'module-preset')[0].props
    select.onChange({ target: { value: 'other' } })
    panel.render()
    await panel_flush()
    assert.equal(panel.props.data.module.name, 'Anderes')
    assert.equal(panel.props.data.module.description, 'Andere Beschreibung')
    assert.deepEqual(panel.props.data.module.settings, { quality: 3, _preset: { id: 'other', revision: 1 } })
    assert.equal(name_field().value, 'Anderes')
    assert.equal(description_field().value, 'Andere Beschreibung')
    assert.notDeepEqual(panel.props.data.module, module)
  } finally { panel.cleanup() }
})

test('R2/R4: preset, name and description sit above the settings and the header dims the module type', () => {
  const { panel } = preset_action_panel('user', { hidden_keys: [] })
  try {
    const tree = panel.render()
    const fields = panel_nodes(tree, node => node.props?.className === 'module-settings-fields')[0]
    const children = fields.props.children.flat().filter(Boolean)
    const block_index = children.findIndex(child => child.props?.className === 'form-name-block')
    const section_index = children.findIndex(child => child.type === 'FormSection')
    assert.ok(block_index >= 0 && block_index < section_index)
    assert.equal(children[section_index].props.title, 'Einstellungen')
    const block = children[block_index]
    assert.deepEqual(panel_nodes(block, node => ['select', 'input', 'textarea'].includes(node.type)).map(node => node.props.id),
      ['module-preset', 'editor-preset-name', 'editor-preset-description'])
    assert.deepEqual(panel_nodes(block, node => node.type === 'label').map(node => node.props.children), ['Preset', 'Presetname', 'Beschreibung'])
    const type = panel_nodes(tree, node => node.props?.className === 'module-settings-header-type')[0]
    assert.deepEqual([type.props.children].flat(), [' · ', 'Transcode'])
    assert.equal(panel_nodes(tree, node => node.type === 'EditModuleProfile' || node.type === 'SavePresetPanel').length, 0)
  } finally { panel.cleanup() }
})

test('R3/R4: name blocks use the section gap and the module type is dimmed like on the canvas', () => {
  const form_css = fs.readFileSync(new URL('../src/components/FormField.css', import.meta.url), 'utf8')
  const editor_css = fs.readFileSync(new URL('../src/features/workflow-editor/editor.css', import.meta.url), 'utf8')
  const section_gap = form_css.match(/\.form-section \{ margin-bottom: ([^;]+); \}/)?.[1]
  assert.ok(section_gap)
  assert.match(form_css, new RegExp(`\\.form-name-block \\{ margin-bottom: ${section_gap.replace(/[()]/g, '\\$&')}; \\}`))
  assert.match(editor_css, /\.module-settings-header-type \{ font-size: var\(--font-size-xs\); color: var\(--text-dim\); \}/)
  assert.match(editor_css, /\.module-node-type \{ font-size: var\(--font-size-xs\); color: var\(--text-dim\); \}/)
  assert.doesNotMatch(fs.readFileSync(new URL('../src/features/workflow-editor/ModuleSettingsPanel.tsx', import.meta.url), 'utf8'), /SavePresetPanel/)
})

test('preset buttons respect edit mode, visible bases, deletion and known locks', () => {
  const { panel, preset, module, update, create } = preset_action_panel('user', { hidden_keys: [] })
  try {
    panel.state.preset_data = []
    assert.equal(update(), undefined)
    assert.equal(create().disabled, true, 'ohne sichtbares Preset keine Basis')
    panel.state.preset_data = [preset]
    panel.props.data.module = { ...module, preset: { ...preset, deleted: true } }
    assert.equal(update(), undefined)
    assert.equal(create().disabled, true)
    panel.props.data.module = { ...module, preset: { ...preset, hidden_keys: undefined } }
    assert.equal(update().disabled, true, 'unbekannte Sperren')
    panel.props.data.module = { ...module, settings: { quality: 7 }, preset: null }
    assert.equal(update(), undefined)
    assert.equal(create().disabled, true)
    panel.props.data.module = module
    panel.props.read_only = true
    assert.equal(update(), undefined)
    assert.equal(create(), undefined)
    panel.props.read_only = false
    panel.props.data.module_type.settings = []
    assert.equal(update(), undefined)
    assert.equal(create(), undefined)
  } finally { panel.cleanup() }
})

test('preset update unlocks on errors and timeout and ignores replies after switching or closing', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const { panel, module, update, alert } = preset_action_panel()
  try {
    assert.ok(update(), 'Preset aktualisieren fehlt')
    panel.state.update_preset = async () => { throw new Error('Schreibfehler') }
    await update().on_click()
    assert.equal(alert('Schreibfehler'), 1)
    assert.equal(update().disabled, false)
    for (const end of ['timeout', 'switch', 'close']) {
      const pending = Promise.withResolvers()
      let request_signal
      panel.state.update_preset = (_id, _body, signal) => { request_signal = signal; return pending.promise }
      const saving = update().on_click()
      await panel_flush()
      assert.equal(request_signal.aborted, false)
      if (end === 'timeout') {
        mock.timers.tick(29_999)
        assert.equal(update().disabled, true)
        mock.timers.tick(1)
      } else if (end === 'switch') {
        await panel_flush()
    panel.props.data.module = { ...module, id: 'second' }
        panel.render()
      } else panel.cleanup()
      await panel_flush()
      assert.equal(request_signal.aborted, true)
      await saving
      assert.equal(alert('Speichern dauert zu lange. Versuche es erneut.'), end === 'timeout' ? 1 : 0)
      if (end !== 'close') assert.equal(update().disabled, false)
      pending.resolve({ id: 'owned', revision: 4 })
      await panel_flush()
      assert.equal(panel.state.changes, 0)
      assert.deepEqual(panel.state.notifications, [])
    }
  } finally { panel.cleanup() }
})

for (const source of ['graph', 'list']) {
  test(`preset update is blocked when the ${source} revision differs from the module`, async () => {
    const { panel, preset, module, update } = preset_action_panel()
    try {
      if (source === 'graph') panel.props.data.module = { ...module, preset: { ...preset, current_revision: 2 } }
      else panel.state.preset_data = [{ ...preset, revision: 2 }]
      let puts = 0
      panel.state.update_preset = async () => { puts++; return preset }
      const action = update()
      assert.ok(action)
      assert.equal(action.disabled, true)
      await action.on_click()
      assert.equal(puts, 0)
    } finally { panel.cleanup() }
  })
}


function editor_profile_panel(assigned, can_edit) {
  const own = { id: 'p', name: 'Original', revision: 2, kind: 'transcode', can_edit }
  const reference = { id: own.id, revision: 1 }
  const rows = [{ id: 'row', name: assigned ? own.name : '', profile: assigned ? reference : null },
    { id: 'other-row', name: 'Manuell', profile: reference }]
  const module = { id: 'profile-module', type_id: 'transcode', name: 'Modul', settings: { outputs: rows } }
  const panel = lock_panel(() => assert.fail('no preset request'), module, 'user')
  const mask_changes = []
  Object.assign(panel.props, { sidebar: true, on_profile_mask_open_change: value => mask_changes.push(value) })
  panel.props.data.module_type.settings = [{ key: 'outputs', type: 'rows', layout: 'blocks',
    columns: [{ key: 'profile', type: 'profile', profile_kind: 'transcode' }] }]
  panel.props.data.module_type.profiles = [{ kind: 'transcode', fields: [] }]
  panel.state.profiles = [own]
  panel.render()
  const output = panel_nodes(panel.render(), node => node.type === 'OutputList')[0].props
  const open = () => (assigned ? output.on_edit_profile : output.on_new_profile)('row', 'profile', 'transcode')
  const form = () => panel_nodes(panel.render(), node => node.type === 'EditModuleProfile')[0]?.props
  return { panel, form, own, open, mask_changes }
}

test('the editor advances all references on update and reports exactly one notification', () => {
  const { panel, form, own, open, mask_changes } = editor_profile_panel(true, true)
  try {
    open()
    assert.equal(form().update_target.name, own.name)
    assert.equal(mask_changes.at(-1), true)
    const saved = form().on_saved
    saved({ ...own, revision: 3 })
    assert.ok(form(), 'profile editor stays open after saving')
    assert.equal(form().reference.revision, 3)
    assert.deepEqual(panel.props.data.module.settings.outputs.map(row => row.profile.revision), [3, 3])
    assert.deepEqual(panel.state.notifications, ['Profil „Original“ aktualisiert'])
    assert.equal(mask_changes.at(-1), true)
  } finally { panel.cleanup() }
})

test('the editor assigns a new profile only to the selected output and stays in edit mode', () => {
  for (const assigned of [true, false]) {
    const { panel, form, open, mask_changes } = editor_profile_panel(assigned, false)
    try {
      open()
      assert.equal(form().update_target, undefined)
      assert.equal(mask_changes.at(-1), true)
      form().on_created({ id: 'new', name: 'Kopie', revision: 1, kind: 'transcode' })
      assert.ok(form(), 'profile editor stays open after creating a profile')
      assert.deepEqual(form().reference, { id: 'new', revision: 1 })
      assert.equal(form().initial_name, 'Kopie', 'initial name distinguishes mode edit from mode new')
      assert.deepEqual(panel.props.data.module.settings.outputs, [
        { id: 'row', name: 'Kopie', profile: { id: 'new', revision: 1 } },
        { id: 'other-row', name: 'Manuell', profile: { id: 'p', revision: 1 } },
      ])
      assert.deepEqual(panel.state.notifications, [])
      assert.equal(mask_changes.at(-1), true)
    } finally { panel.cleanup() }
  }
})

test('leaving the profile draft with Zurück or unmount clears the header lock and rejects stale saves', () => {
  for (const close of ['back', 'unmount']) {
    const { panel, form, open, own, mask_changes } = editor_profile_panel(true, true)
    try {
      open()
      const draft = form()
      assert.equal(mask_changes.at(-1), true)
      if (close === 'back') { draft.on_cancel(); assert.equal(form(), undefined) }
      else panel.cleanup()
      assert.equal(mask_changes.at(-1), false)
      draft.on_saved({ ...own, revision: 3 })
      assert.equal(panel.state.changes, 0)
      assert.deepEqual(panel.state.notifications, [])
    } finally { panel.cleanup() }
  }
})

function profile_revision_panel() {
  const rows = key => ({ key, type: 'rows', columns: [{ key: 'profile', type: 'profile', profile_kind: 'transcode' }] })
  const ref = id => [{ profile: { id, revision: 1 } }]
  const module = { ...make_workflow_module('profile-stands', 'Transcode', null), settings: { first: ref('p'), second: ref('p'), hidden: ref('q') } }
  const panel = lock_panel(() => assert.fail('unexpected preset request'), module, 'user')
  panel.props.data.module_type = { ...module_type, settings: ['first', 'second', 'hidden'].map(rows) }
  panel.state.profile_refs = { p: { name: 'Proxy', current_revision: 2 }, q: { name: 'Archiv', current_revision: 1, deleted: true } }
  panel.state.notices = [{ kind: 'profile', id: 'p', name: 'Proxy', current_revision: 2, deleted: false }]
  return { panel, module }
}

test('module settings start with one visible warning row per changed or deleted reference', () => {
  const { panel, module } = profile_revision_panel()
  module.settings._preset = { id: 'vis', revision: 1 }
  module.preset = { id: 'vis', name: 'Transcode', revision: 1, current_revision: 2, locked_keys: ['second'], hidden_keys: ['hidden', '_preset'] }
  panel.state.notices = []
  try {
    const pending = panel.render()
    assert.deepEqual(panel_nodes(pending, node => node.type === 'IssueMark').map(mark => mark.props.issues), [])
    panel.state.notices = [
      { kind: 'preset', id: 'vis', name: 'Transcode', current_revision: 2, deleted: false },
      { kind: 'profile', id: 'p', name: 'Proxy', current_revision: 2, deleted: false },
    ]
    for (const read_only of [false, true]) {
      panel.props.read_only = read_only
      const tree = panel.render()
      const fields = panel_nodes(tree, node => node.props?.className === 'module-settings-fields')[0]
      const marks = panel_nodes(fields.props.children[0], node => node.type === 'IssueMark')
      assert.deepEqual(marks.map(mark => mark.props.issues), [['Preset „Transcode“ wurde geändert.'], ['Profil „Proxy“ wurde geändert.']])
      assert.equal(panel_nodes(tree, node => node.props?.label === 'Übernehmen').length, read_only ? 0 : 2)
      assert.ok(!JSON.stringify(tree).includes('Profil „Archiv“ wurde gelöscht.'))
    }
    panel.state.role = 'admin'
    panel.state.notices.push({ kind: 'profile', id: 'q', name: 'Archiv', current_revision: null, deleted: true })
    const admin = panel.render()
    assert.equal(panel_nodes(admin, node => node.type === 'IssueMark' && node.props.issues.includes('Profil „Archiv“ wurde gelöscht.')).length, 1)
  } finally { panel.cleanup() }
})

test('profile adoption clears the same draft warning and restoring saved settings brings it back', () => {
  const { panel, module } = profile_revision_panel()
  const warning = tree => panel_nodes(tree, node => node.props?.issues?.includes('Profil „Proxy“ wurde geändert.'))
  try {
    const tree = panel.render()
    assert.equal(warning(tree).length, 1)
    const [button] = panel_nodes(tree, node => node.props?.label === 'Übernehmen')
    button.props.on_click()
    assert.equal(panel.props.data.module.settings.first[0].profile.revision, 2)
    assert.equal(panel.props.data.module.settings.second[0].profile.revision, 2)
    assert.equal(warning(panel.render()).length, 0)
    assert.deepEqual(panel.state.notifications, ['Profil „Proxy“ übernommen'])
    panel.props.data.module = module
    assert.equal(warning(panel.render()).length, 1)
  } finally { panel.cleanup() }
})

test('module node warning comes from the notice store, clears after adopting, and keeps folder hints', () => {
  const { panel, module } = profile_revision_panel()
  module.settings._preset = { id: 'shared', revision: 1 }
  module.preset = { id: 'shared', name: 'Transcode', revision: 1, current_revision: 2, locked_keys: [], hidden_keys: [] }
  panel.props.data.module_type.settings.push({ key: 'path', type: 'path' })
  module.settings.path = { location: 'local', worker_id: null, path: '/input' }
  const path = '../src/features/workflow-editor/ModuleNode.tsx'
  const source = transformSync(path, fs.readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
    .replace(/export (?:function|const) /g, match => match.slice(7)).replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
      `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  for (const mode of ['edit', 'monitor']) {
    const hints = { detected: null, workers: [], can_edit: mode === 'edit', is_admin: false, profile_refs: panel.state.profile_refs }
    hints.notices = [{ kind: 'preset', id: 'shared', name: 'Transcode', current_revision: 2, deleted: false }]
    hints.notice_store = { get: () => hints.notices, version: () => 0, subscribe: () => () => {} }
    const jsx = (type, props) => ({ type, props })
    const mocks = {
      react: { createContext: () => hints, useContext: context => context, useEffect() {}, useRef: current => ({ current }), useState: initial => [initial()],
        useSyncExternalStore: (_subscribe, get_snapshot) => get_snapshot() },
      'react/jsx-runtime': { jsx, jsxs: jsx },
      '@xyflow/react': { useConnection: () => false, useUpdateNodeInternals: () => () => {}, Position: { Top: 'top', Bottom: 'bottom' } },
      './editor_types': { EditorModeContext: mode },
      '../../lib/local_hints': { local_paths, path_hint, visible_local_path_settings },
      '../../lib/profiles': profile_rules,
      '../../lib/module_notices': notice_rules,
      '../../lib/presets': preset_helpers,
      '../../lib/module_outputs': { module_output_groups: () => [] },
      '../../lib/output_decorations': { layered_output_rows: () => [] },
      '../../lib/module_progress': { load_progress_view: () => null, progress_view_key: () => '' },
      '../../theme/status': { module_counter_meta: new Proxy({}, { get: () => ({}) }) },
    }
    const node = new Function('require', `${source}\nreturn ModuleNode`)(name => mocks[name] ?? { IssueMark: 'IssueMark', Icon: 'Icon' })
    const data = panel.props.data
    const folder_message = path_hint(module.settings.path, null, [], hints).text
    const marks = data => panel_nodes(node({ data }), item => item.type === 'IssueMark')
    assert.deepEqual(marks(data)[0].props.issues, ['Preset „Transcode“ wurde geändert.', folder_message])

    const hidden = { ...data, module: { ...module, preset: { ...module.preset, hidden_keys: ['path'] } } }
    assert.deepEqual(marks(hidden)[0].props.issues, ['Preset „Transcode“ wurde geändert.'])
    const adopted = { ...data, module: { ...module, settings: { ...module.settings, _preset: { id: 'shared', revision: 2 } } } }
    assert.deepEqual(marks(adopted), [], 'adopting the referenced revision removes its warning')

    const missing = { ...data, module: { ...module, preset: null } }
    hints.notices = [{ kind: 'preset', id: 'shared', name: 'Transcode', current_revision: null, deleted: true }]
    assert.deepEqual(marks(missing)[0].props.issues, ['Preset „Transcode“ wurde gelöscht.'])
    hints.is_admin = true
    hints.notices = []
    assert.deepEqual(marks(missing)[0].props.issues, [folder_message])
  }
})


test('an unknown preset selector lock still adopts the new settings', async () => {
  const preset = { id: 'unknown-lock', revision: 1, current_revision: 2, name: 'Proxy', locked_keys: [], hidden_keys: undefined }
  const module = { ...make_workflow_module('a', 'Alt', preset), settings: { quality: 7, _preset: { id: preset.id, revision: 1 } } }
  const panel = lock_panel(async (_id, revision) => ({ ...adoption_revision(revision), hidden_keys: ['_preset'] }), module, 'user')
  panel.state.notices = [{ kind: 'preset', id: preset.id, name: preset.name, current_revision: 2, deleted: false }]
  try {
    panel.render()
    adoption_button(panel.render()).props.on_click()
    await panel_flush()
    assert.deepEqual(panel.props.data.module, { ...module, settings: { quality: 8, _preset: { id: preset.id, revision: 2 } } })
    assert.deepEqual(panel.state.notifications, ['Preset „Proxy“ übernommen'])
  } finally { panel.cleanup() }
})

test('a preset without derive permission disables new preset creation with an explanation', () => {
  const module = {
    ...make_workflow_module('derive-blocked', 'Eingeschränkt'),
    settings: { quality: 1, _preset: { id: 'restricted', revision: 1 } },
  }
  const panel = lock_panel(() => assert.fail('the current preset list must be used'), module, 'user')
  panel.props.sidebar = true
  panel.state.preset_data = [{ id: 'restricted', module_type_id: 'transcode', can_edit: false, can_derive: false }]
  const create = panel_nodes(panel.render(), node => node.type === 'Button' && node.props.label === 'Neues Preset anlegen')[0]

  assert.equal(create.props.disabled, true)
  assert.equal(create.props.title, 'Aus diesem Preset darf kein neues Preset angelegt werden')
  panel.cleanup()
})


test('Verwerfen is the last module-header action after preset update or creation', () => {
  const assert_header_order = (tree, action_label) => {
    const header = panel_nodes(tree, node => node.type === 'header')[0]
    const children = [header.props.children].flat().filter(Boolean)
    const discard_index = children.findIndex(child => child.type === 'Button' && child.props.label === 'Verwerfen')
    assert.equal(discard_index, children.length - 1)
    assert.equal(children[discard_index - 1]?.type, 'Button')
    assert.equal(children[discard_index - 1]?.props.label, action_label)
  }

  const updating = preset_action_panel()
  try {
    assert_header_order(updating.panel.render(), 'Preset aktualisieren')
  } finally {
    updating.panel.cleanup()
  }

  const creating = lock_panel(async () => ({ locked_keys: [], hidden_keys: [] }), {
    id: 'new-preset-header', type_id: 'transcode', name: 'Transcode', settings: { quality: 5 }, preset: null,
  })
  creating.props.sidebar = true
  creating.state.preset_data = []
  creating.state.all_presets = []
  try {
    assert_header_order(creating.render(), 'Neues Preset anlegen')
  } finally {
    creating.cleanup()
  }
})
