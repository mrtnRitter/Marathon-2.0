import test from 'node:test'
import assert from 'node:assert/strict'
import * as preset_logic from '../src/lib/presets.ts'
import { apply_preset, apply_preset_update, editable_presets, hidden_setting_keys, module_settings_for_save, preset_name_error, preset_ref, remove_preset, settings_for_save, validate_preset_input } from '../src/lib/presets.ts'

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


const with_legacy_layout = settings => Object.defineProperty(settings, '_layout', {
  enumerable: true,
  get() { throw new Error('Legacy layout must not be read') },
})

test('apply_preset copies preset values and records its revision without reading legacy layout', () => {
  const preset_settings = with_legacy_layout({ profile: 'h264', renditions: [{ id: 'r_1' }] })
  const preset = { id: 'p1', revision: 3, settings: preset_settings }
  assert.deepEqual(apply_preset(with_legacy_layout({ old: true }), preset), {
    profile: 'h264',
    renditions: [{ id: 'r_1' }],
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

test('module preset save keeps only settings declared by the module type', () => {
  const settings = { target: 'x', encoder: 'CPU', renditions: [], _preset: { id: 'p1', revision: 2 }, _layout: {} }
  const module_type = { settings: [{ key: 'renditions' }, { key: 'encoder' }] }
  assert.deepEqual(module_settings_for_save(settings, module_type), { encoder: 'CPU', renditions: [] })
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

test('apply_preset_update drops legacy layout without reading it from any settings', () => {
  const current = with_legacy_layout({ quality: 5, _preset: { id: 'p1', revision: 1 } })
  const old = with_legacy_layout({ quality: 5 })
  const next = with_legacy_layout({ quality: 8 })
  assert.deepEqual(apply_preset_update(current, old, next, ['_layout'], 2), {
    quality: 8,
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
  assert.equal(preset_name_error('  pRoXy ', presets), 'Name bereits vergeben: pRoXy')
  assert.equal(preset_name_error(' cOpY ', presets), null)
  assert.equal(preset_name_error('Unique', presets), null)
})

test('preset name validation ignores module names and excludes the current preset', () => {
  const preset = { id: 'standard-copy', name: 'Copy', module_type_id: 'copy', is_standard: true }
  assert.equal(preset_name_error('Copy', [preset], preset), null)
  assert.equal(preset_name_error('Transcode', [preset], preset), null)
  assert.equal(preset_name_error('Copy', []), null)
  assert.equal(preset_name_error('Transcode', [preset, { id: 'other', name: 'Transcode' }], preset), 'Name bereits vergeben: Transcode')
})

async function render_preset_panel(component_path, export_name, props, state_overrides = {}) {
  const panel = await load_preset_panel(component_path, export_name, props, { state_overrides })
  await panel.render().props.actions.find(action => action.primary).on_click()
  assert.equal(panel.calls.length, 1)
  return panel.calls[0]
}

async function load_preset_panel(component_path, export_name, props, { state_overrides = {}, api_overrides = {} } = {}) {
  const { rolldown } = await import('rolldown')
  const preset_helpers = await import('../src/lib/presets.ts')
  const module_settings = await import('../src/lib/module_settings.ts')
  const setting_rules = await import('../src/lib/preset_setting_rules.ts')
  const { with_timeout } = await import('../src/lib/with_timeout.ts')
  const calls = []
  const state = []
  let state_index = 0
  let cleanup
  const react = {
    useState(initial) {
      const index = state_index++
      if (!(index in state)) state[index] = Object.hasOwn(state_overrides, index) ? state_overrides[index] : typeof initial === 'function' ? initial() : initial
      return [state[index], value => { state[index] = typeof value === 'function' ? value(state[index]) : value }]
    },
    useRef(value) { const index = state_index++; return state[index] ??= { current: value } },
    useLayoutEffect(effect) { cleanup ??= effect() },
  }
  const jsx = (type, element_props) => ({ type, props: element_props })
  const api = {
    ApiError: class ApiError extends Error {},
    create_preset: async body => { calls.push({ method: 'create', body }); return { id: 'saved', revision: 1, ...body } },
    update_preset: async (id, body) => { calls.push({ method: 'update', id, body }); return { id, revision: 2, ...body } },
    get_module_types: () => [], list_presets: () => [], list_profiles: () => [], get_profile_refs: () => ({}),
    ...api_overrides,
  }
  const dependencies = {
    react,
    'react/jsx-runtime': { jsx, jsxs: jsx, Fragment: 'Fragment' },
    '../../data/api': api,
    '../../data/auth': { use_auth_user: () => ({ id: 'admin', role: 'admin' }) },
    '../../data/use_data': { use_data: () => ({ data: [] }) },
    '../../lib/module_settings': module_settings,
    '../../lib/presets': preset_helpers,
    '../../lib/preset_setting_rules': setting_rules,
    '../../lib/with_timeout': { with_timeout },
    '../../lib/path_ref': { to_path_ref: value => ({ path: value }), typed_path_ref: value => value },
    '../../lib/profiles': { module_profile_refs: () => [], profile_hints: () => [], choose_profile: () => ({}), accept_profile_update: () => ({}) },
  }
  const local_require = name => {
    if (Object.hasOwn(dependencies, name)) return dependencies[name]
    if (name.endsWith('.css')) return {}
    if (name.startsWith('../../components/')) {
      const component_name = name.split('/').at(-1)
      return { [component_name]: component_name }
    }
    throw new Error(`Unexpected dependency: ${name}`)
  }
  const entry = new URL(component_path, import.meta.url).pathname
  const build = await rolldown({ input: entry, external: id => id !== entry })
  const output = (await build.generate({ format: 'cjs' })).output[0].code
  await build.close()
  const exports = {}
  new Function('require', 'exports', output)(local_require, exports)
  const find = (element, type) => {
    if (!element || typeof element !== 'object') return null
    if (element.type === type) return element
    for (const child of [element.props?.children].flat(Infinity)) {
      const found = find(child, type)
      if (found) return found
    }
    return null
  }
  const render = () => {
    state_index = 0
    const controls = find(exports[export_name](props), export_name === 'PresetPanel' ? 'SlidePanel' : 'Toolbar')
    assert.ok(controls)
    return controls
  }
  return { render, calls, unmount: () => cleanup?.() }
}

const legacy_transcode_type = {
  id: 'transcode', settings: [
    { key: 'renditions', label: 'Ausgänge', type: 'rows', default: [] },
    { key: 'encoder', label: 'Encoder', type: 'select', default: 'Automatisch', options: ['Automatisch', 'CPU'] },
  ],
}
const legacy_row = { name: 'HD', target: '/archive' }
const legacy_transcode_settings = { target: 'obsolete', renditions: [legacy_row], encoder: 'CPU' }
const legacy_transcode_preset = {
  id: 'legacy', can_edit: true, name: 'Legacy', description: '', module_type_id: 'transcode', revision: 1,
  settings: legacy_transcode_settings, locked_keys: ['encoder', 'target', '_preset', 'renditions'], hidden_keys: ['encoder', '_preset', 'target', 'renditions'],
}

test('legacy preset payload: module panel removes obsolete top-level settings without changing row targets', async () => {
  const call = await render_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: legacy_transcode_type, preset: legacy_transcode_preset, is_admin: true, on_close() {}, on_changed() {},
  })
  assert.equal(call.method, 'update')
  assert.deepEqual(call.body.settings, { renditions: [legacy_row], encoder: 'CPU' })
  assert.deepEqual(call.body.locked_keys, ['_preset', 'renditions', 'encoder'])
  assert.deepEqual(call.body.hidden_keys, ['_preset', 'renditions', 'encoder'])
  const created = await render_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: legacy_transcode_type, preset: null, is_admin: true, on_close() {}, on_changed() {},
  }, { 0: 'New preset' })
  assert.equal(created.method, 'create')
  assert.equal(created.body.base_preset_id, undefined)
  assert.deepEqual(created.body.settings, { renditions: [], encoder: 'Automatisch' })
})

test('legacy preset payload: editor creation and overwrite filter settings and preset lists by schema', async () => {
  const props = {
    module: { name: 'Legacy', settings: legacy_transcode_settings }, module_type: legacy_transcode_type,
    presets: [legacy_transcode_preset], on_saved() {}, on_close() {}, on_saving_change() {},
  }
  const created = await render_preset_panel('../src/features/workflow-editor/SavePresetPanel.tsx', 'SavePresetPanel', props)
  assert.equal(created.method, 'create')
  assert.deepEqual(created.body.settings, { renditions: [legacy_row], encoder: 'CPU' })
  const updated = await render_preset_panel('../src/features/workflow-editor/SavePresetPanel.tsx', 'SavePresetPanel', props, { 2: 'legacy' })
  assert.equal(updated.method, 'update')
  assert.deepEqual(updated.body.settings, { renditions: [legacy_row], encoder: 'CPU' })
  assert.deepEqual(updated.body.locked_keys, ['_preset', 'renditions', 'encoder'])
  assert.deepEqual(updated.body.hidden_keys, ['_preset', 'renditions', 'encoder'])
  for (const id of ['copy', 'move']) {
    const module_type = { id, settings: [{ key: 'target', label: 'Ordner', type: 'text', default: '' }] }
    const copied = await render_preset_panel('../src/features/workflow-editor/SavePresetPanel.tsx', 'SavePresetPanel', {
      ...props, module: { name: 'Copy', settings: { target: '/destination' } }, module_type, presets: [],
    })
    assert.deepEqual(copied.body.settings, { target: '/destination' })
    const existing = { ...legacy_transcode_preset, id, module_type_id: id, locked_keys: ['target'], hidden_keys: ['target'] }
    const overwritten = await render_preset_panel('../src/features/workflow-editor/SavePresetPanel.tsx', 'SavePresetPanel', {
      ...props, module: { name: 'Copy', settings: { target: '/destination' } }, module_type, presets: [existing],
    }, { 2: id })
    assert.deepEqual(overwritten.body.settings, { target: '/destination' })
    assert.deepEqual(overwritten.body.locked_keys, ['target'])
    assert.deepEqual(overwritten.body.hidden_keys, ['target'])
  }
})


test('preset creation uses exactly one visible selected preset of the module, otherwise its visible standard', () => {
  const selected = { id: 'selected', module_type_id: 'test', is_standard: false }
  const standard = { id: 'standard', module_type_id: 'test', is_standard: true }
  const foreign = { id: 'foreign', module_type_id: 'other', is_standard: true }
  const visible = [selected, standard, foreign]
  const basis = preset_logic.preset_creation_basis
  assert.equal(basis('test', ['selected'], visible), selected)
  for (const ids of [[], ['selected', 'standard'], ['foreign'], ['unavailable']]) {
    assert.equal(basis('test', ids, visible), standard)
  }
  assert.equal(basis('test', [], [selected, foreign]), null)
})


test('module panel creates from the selected basis without defaulting hidden values into the payload', async () => {
  const base_preset = { ...legacy_transcode_preset, settings: { encoder: 'CPU' }, hidden_keys: ['renditions'] }
  const created = await render_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: legacy_transcode_type, preset: null, base_preset, is_admin: false, on_close() {}, on_changed() {},
  }, { 0: 'New preset' })
  assert.equal(created.method, 'create')
  assert.equal(created.body.base_preset_id, base_preset.id)
  assert.deepEqual(created.body.settings, { encoder: 'CPU' })
  assert.deepEqual(created.body.locked_keys, ['_preset', 'renditions', 'encoder'])
  assert.deepEqual(created.body.hidden_keys, ['renditions'])
})


async function preset_save_fixture(create = false) {
  const pending = Promise.withResolvers()
  const history = []
  const signals = []
  const request = signal => {
    signals.push(signal)
    history.push('started')
    return pending.promise
  }
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: legacy_transcode_type, preset: create ? null : legacy_transcode_preset, is_admin: true,
    on_changed: () => history.push('changed'), on_close: () => history.push('closed'),
  }, { state_overrides: create ? { 0: 'New preset' } : {}, api_overrides: {
    create_preset: (_body, signal) => request(signal),
    update_preset: (_id, _body, signal) => request(signal),
  } })
  const action = () => panel.render().props.actions.find(action => action.primary)
  return { panel, pending, history, signals, action }
}

test('preset panel aborts the request and ignores a late answer after closing or unmounting', async () => {
  for (const create of [false, true]) {
    for (const unmount of [false, true]) {
      const { panel, pending, history, signals, action } = await preset_save_fixture(create)
      let completed = false
      const saving = action().on_click().then(() => { completed = true })
      await Promise.resolve()
      assert.equal(action().disabled, true)
      assert.equal(signals.length, 1)
      assert.ok(signals[0] instanceof AbortSignal)
      assert.equal(signals[0].aborted, false)
      if (unmount) panel.unmount()
      else panel.render().props.on_close()
      assert.equal(signals[0].aborted, true)
      const expected = unmount ? ['started'] : ['started', 'closed']
      assert.deepEqual(history, expected)
      if (!unmount) assert.equal(action().disabled, false)
      await new Promise(resolve => setImmediate(resolve))
      assert.equal(completed, true)
      pending.resolve({ id: 'legacy', revision: 2 })
      await saving
      assert.deepEqual(history, expected)
    }
  }
})

test('preset panel aborts at 30 seconds even if the request does not settle', async t => {
  const { panel, pending, history, signals, action } = await preset_save_fixture()
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let completed = false
  const saving = action().on_click().then(() => { completed = true })
  await Promise.resolve()
  assert.equal(signals.length, 1)
  assert.ok(signals[0] instanceof AbortSignal)
  t.mock.timers.tick(29_999)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(action().disabled, true)
  assert.equal(signals[0].aborted, false)
  t.mock.timers.tick(1)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(signals[0].aborted, true)
  assert.equal(completed, true)
  assert.equal(action().disabled, false)
  const alert = panel.render().props.children.find(child => child?.props?.role === 'alert')
  assert.equal(alert?.props.children, 'Speichern dauert zu lange. Versuche es erneut.')
  pending.resolve({ id: 'legacy', revision: 2 })
  await saving
  assert.deepEqual(history, ['started'])
})
