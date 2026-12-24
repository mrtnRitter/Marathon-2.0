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
  let controls = panel.render()
  if (props.preset) {
    panel.find(controls, 'textarea', field => field.id === 'module-preset-description').props.onChange({ target: { value: 'Geändert' } })
    controls = panel.render()
  }
  const action = controls.props.actions?.find(item => item.primary) ?? panel.find(controls, 'Button', props => props.label === 'Anlegen')?.props
  assert.ok(action, 'Anlegen fehlt')
  await action.on_click()
  assert.equal(panel.calls.length, 1)
  return panel.calls[0]
}

async function load_preset_panel(component_path, export_name, props, { state_overrides = {}, api_overrides = {}, use_data = () => ({ data: [] }) } = {}) {
  const { rolldown } = await import('rolldown')
  const preset_helpers = await import('../src/lib/presets.ts')
  const module_settings = await import('../src/lib/module_settings.ts')
  const setting_rules = await import('../src/lib/preset_setting_rules.ts')
  const { with_timeout } = await import('../src/lib/with_timeout.ts')
  const profile_rules = await import('../src/lib/profiles.ts')
  const current_profile_refs = await import('../src/lib/current_profile_refs.ts').catch(error => {
    if (error.code !== 'ERR_MODULE_NOT_FOUND' || !error.url?.endsWith('/current_profile_refs.ts')) throw error
    return {}
  })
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
    '../../data/use_data': { use_data },
    '../../lib/module_settings': module_settings,
    '../../lib/presets': preset_helpers,
    '../../lib/preset_setting_rules': setting_rules,
    '../../lib/with_timeout': { with_timeout },
    '../../lib/path_ref': { to_path_ref: value => ({ path: value }), typed_path_ref: value => value },
    '../../lib/profiles': profile_rules,
    '../../lib/current_profile_refs': current_profile_refs,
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
  const find = (element, type, matches = () => true) => {
    if (!element || typeof element !== 'object') return null
    if (element.type === type && matches(element.props)) return element
    for (const child of [element.props?.children].flat(Infinity)) {
      const found = find(child, type, matches)
      if (found) return found
    }
    return null
  }
  const render = () => {
    state_index = 0
    const tree = exports[export_name](props)
    const controls = export_name === 'PresetPanel' ? find(tree, 'SlidePanel') : tree
    assert.ok(controls)
    return controls
  }
  return { render, find, calls, unmount: () => cleanup?.() }
}

function change_panel_description(panel, value = 'Geändert') {
  panel.find(panel.render(), 'textarea', props => props.id === 'module-preset-description').props.onChange({ target: { value } })
}

test('preset panel saves only changed values and rules and keeps H1 footer order', async () => {
  const module_type = { id: 'module', settings: [{ key: 'quality', label: 'Qualität', type: 'text', default: 'hoch' }] }
  const preset = {
    id: 'preset', can_edit: true, name: 'Original', description: 'Kurz', module_type_id: 'module', revision: 1,
    settings: { quality: 'hoch' }, locked_keys: [], hidden_keys: [], base_locked_keys: [], base_hidden_keys: [],
  }
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type, preset, is_admin: true, on_close() {}, on_changed() {},
  })
  const actions = () => panel.render().props.actions
  const save = () => actions().find(action => action.label === 'Speichern')
  assert.deepEqual(actions().map(action => action.label), ['Abbrechen', 'Speichern'])
  assert.equal(save().disabled, true)

  const name = () => panel.find(panel.render(), 'input', props => props.id === 'module-preset-name').props
  name().onChange({ target: { value: 'Anders' } })
  assert.equal(save().disabled, false)
  name().onChange({ target: { value: 'Original' } })
  assert.equal(save().disabled, true)

  const description = () => panel.find(panel.render(), 'textarea', props => props.id === 'module-preset-description').props
  description().onChange({ target: { value: 'Anders' } })
  assert.equal(save().disabled, false)
  description().onChange({ target: { value: 'Kurz' } })
  assert.equal(save().disabled, true)

  const quality = () => panel.find(panel.render(), 'FormField', props => props.spec.key === 'quality').props
  quality().on_change('niedrig')
  assert.equal(save().disabled, false)
  quality().on_change('hoch')
  assert.equal(save().disabled, true)

  const rule = label => panel.find(panel.render(), 'Button', props => props.label === label).props
  rule('Qualität: Frei').on_click()
  assert.equal(save().disabled, false)
  rule('Qualität: Gesperrt').on_click()
  assert.equal(save().disabled, true)
  rule('Qualität: Sichtbar').on_click()
  assert.equal(save().disabled, false)
  rule('Qualität: Ausgeblendet').on_click()
  assert.equal(save().disabled, false)
  rule('Qualität: Gesperrt').on_click()
  assert.equal(save().disabled, true)
})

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

const panel_profile_ref = (id, revision) => ({ id, revision })
const panel_profile_row = (id, revision) => ({ profile: panel_profile_ref(id, revision), name: id })
const panel_profile_type = { id: 'transcode', profiles: [{ key: 'video' }], settings: ['free', 'locked', 'hidden', 'inherited_lock', 'inherited_hidden'].map(key => ({
  key, label: key, type: 'rows', default: [], columns: [{ key: 'profile', type: 'profile', profile_kind: 'video' }],
})) }
const panel_profile_preset = { ...legacy_transcode_preset, settings: {
  free: [panel_profile_row('proxy', 1), panel_profile_row('deleted', 2)], locked: [panel_profile_row('proxy', 1)],
  hidden: [panel_profile_row('proxy', 1)], inherited_lock: [panel_profile_row('proxy', 1)], inherited_hidden: [panel_profile_row('proxy', 1)],
}, locked_keys: ['locked', 'hidden', 'inherited_lock', 'inherited_hidden'], hidden_keys: ['hidden', 'inherited_hidden'],
base_locked_keys: ['inherited_lock', 'inherited_hidden'], base_hidden_keys: ['inherited_hidden'] }
const panel_profile_info = {
  proxy: { name: 'Proxy', current_revision: 4, deleted: false },
  deleted: { name: 'Gelöscht', current_revision: 9, deleted: true },
}

function profile_panel_options(api_overrides = {}) {
  return {
    api_overrides,
    use_data: (_loader, deps) => deps.length === 3
      ? { data: { ...panel_profile_info, key: JSON.stringify(['proxy', 'deleted']), refs: panel_profile_info, complete: true }, loading: false }
      : { data: [] },
  }
}

test('module preset panel displays and saves all current profile revisions for admins without hints', async () => {
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: panel_profile_type, preset: panel_profile_preset, is_admin: true, on_close() {}, on_changed() {},
  }, profile_panel_options())
  change_panel_description(panel)
  const controls = panel.render()
  assert.equal(panel.find(controls, 'div', props => props.role === 'status'), null)
  assert.equal(panel.find(controls, 'Button', props => props.label === 'Übernehmen'), null)
  const expected_settings = {
    free: [panel_profile_row('proxy', 4), panel_profile_row('deleted', 2)],
    ...Object.fromEntries(['locked', 'hidden', 'inherited_lock', 'inherited_hidden'].map(key => [key, [panel_profile_row('proxy', 4)]])),
  }
  for (const key of Object.keys(expected_settings)) {
    assert.deepEqual(panel.find(controls, 'RowsField', props => props.setting.key === key).props.value, expected_settings[key])
  }
  await controls.props.actions.find(action => action.primary).on_click()
  assert.deepEqual(panel.calls[0].body.settings, expected_settings)
})

test('non-admin preset edit refreshes own locked and hidden settings, not inherited rules', async () => {
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: panel_profile_type, preset: panel_profile_preset, is_admin: false, on_close() {}, on_changed() {},
  }, profile_panel_options())
  change_panel_description(panel)
  const controls = panel.render()
  await controls.props.actions.find(action => action.primary).on_click()
  assert.deepEqual(panel.calls[0].body.settings, {
    free: [panel_profile_row('proxy', 4), panel_profile_row('deleted', 2)], locked: [panel_profile_row('proxy', 4)],
    hidden: [panel_profile_row('proxy', 4)], inherited_lock: [panel_profile_row('proxy', 1)],
  })
})

test('non-admin preset creation keeps basis rule values and refreshes the newly locked setting', async () => {
  const base_preset = { ...panel_profile_preset, locked_keys: ['inherited_lock', 'inherited_hidden'], hidden_keys: ['inherited_hidden'] }
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: panel_profile_type, preset: null, base_preset, is_admin: false, on_close() {}, on_changed() {},
  }, { ...profile_panel_options(), state_overrides: { 0: 'Eigenes Preset' } })
  const lock_button = panel.find(panel.render(), 'Button', props => props.label === 'locked: Frei')
  assert.ok(lock_button)
  lock_button.props.on_click()
  await panel.render().props.actions.find(action => action.primary).on_click()
  assert.equal(panel.calls[0].body.base_preset_id, base_preset.id)
  assert.ok(panel.calls[0].body.locked_keys.includes('locked'))
  assert.deepEqual(panel.calls[0].body.settings, {
    free: [panel_profile_row('proxy', 4), panel_profile_row('deleted', 2)], locked: [panel_profile_row('proxy', 4)],
    hidden: [panel_profile_row('proxy', 4)], inherited_lock: [panel_profile_row('proxy', 1)],
  })
})

test('module preset panel shows profile lookup errors without saving or losing the draft', async () => {
  const lookups = []
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: panel_profile_type, preset: panel_profile_preset, is_admin: true, on_close() {}, on_changed() {},
  }, {
    use_data: (_loader, deps) => ({ data: deps.length === 3 ? undefined : [], loading: false }),
    api_overrides: { async get_profile_refs(ids, options) {
      lookups.push({ ids, options })
      if (lookups.length === 1) throw new Error('Profilstände konnten nicht geladen werden.')
      return panel_profile_info
    } },
  })
  const save = () => panel.render().props.actions.find(action => action.primary).on_click()
  panel.find(panel.render(), 'textarea').props.onChange({ target: { value: 'Entwurf' } })
  await save()
  assert.equal(panel.calls.length, 0)
  assert.equal(panel.find(panel.render(), 'p', props => props.role === 'alert')?.props.children, 'Profilstände konnten nicht geladen werden.')
  assert.equal(panel.find(panel.render(), 'textarea').props.value, 'Entwurf')
  await save()
  assert.equal(panel.calls[0].body.description, 'Entwurf')
  assert.equal(lookups.length, 2)
  assert.deepEqual(lookups.map(request => request.ids), [['proxy', 'deleted'], ['proxy', 'deleted']])
  assert.ok(lookups.every(request => request.options.quiet && request.options.signal instanceof AbortSignal))
  assert.deepEqual(panel.calls[0].body.settings.free, [panel_profile_row('proxy', 4), panel_profile_row('deleted', 2)])
})

test('module preset panel shares a 30 second deadline between profile lookup and save', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const signals = []
  let lookup_deadline
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: panel_profile_type, preset: panel_profile_preset, is_admin: true,
    on_close: () => assert.fail('Panel must stay open'), on_changed: () => assert.fail('Save must not complete'),
  }, {
    use_data: (_loader, deps) => ({ data: deps.length === 3 ? undefined : [], loading: false }),
    api_overrides: {
      async get_profile_refs(_ids, options) {
        signals.push(options.signal)
        lookup_deadline = options.deadline_signal
        await new Promise(resolve => setTimeout(resolve, 20_000))
        return panel_profile_info
      },
      update_preset(_id, body, signal) {
        signals.push(signal)
        assert.deepEqual(body.settings.free, [panel_profile_row('proxy', 4), panel_profile_row('deleted', 2)])
        return new Promise(() => {})
      },
    },
  })
  const action = () => panel.render().props.actions.find(item => item.primary)
  panel.find(panel.render(), 'textarea', props => props.id === 'module-preset-description').props.onChange({ target: { value: 'Geändert' } })
  const saving = action().on_click()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(action().disabled, true)
  assert.equal(signals.length, 1)
  mock.timers.tick(20_000)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(signals[0].aborted, false)
  assert.equal(lookup_deadline, signals[0], 'Do not use the default shorter request deadline')
  assert.deepEqual(signals, [signals[0], signals[0]])
  mock.timers.tick(9_999)
  assert.equal(action().disabled, true)
  assert.equal(signals[0].aborted, false)
  mock.timers.tick(1)
  await saving
  assert.equal(signals[0].aborted, true)
  assert.equal(action().disabled, false)
  assert.equal(panel.find(panel.render(), 'p', props => props.role === 'alert')?.props.children, 'Speichern dauert zu lange. Versuche es erneut.')
})

test('review: blank lookup errors must be visible and allow retry', async () => {
  let attempts = 0
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: panel_profile_type, preset: panel_profile_preset, is_admin: true, on_close() {}, on_changed() {},
  }, {
    use_data: (_loader, deps) => ({ data: deps.length === 3 ? undefined : [], loading: false }),
    api_overrides: { async get_profile_refs() { if (++attempts === 1) throw new Error(''); return panel_profile_info } },
  })
  const action = () => panel.render().props.actions.find(item => item.primary)
  change_panel_description(panel)
  await action().on_click()
  assert.equal(panel.calls.length, 0)
  assert.equal(panel.find(panel.render(), 'p', props => props.role === 'alert')?.props.children, 'Profilstände konnten nicht geladen werden.')
  assert.equal(action().disabled, false)
  await action().on_click()
  assert.equal(panel.calls.length, 1)
})

test('review: blank save errors must be visible and allow retry', async () => {
  let attempts = 0
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: panel_profile_type, preset: panel_profile_preset, is_admin: true, on_close() {}, on_changed() {},
  }, profile_panel_options({ async update_preset() { if (++attempts === 1) throw new Error(''); return {} } }))
  const action = () => panel.render().props.actions.find(item => item.primary)
  change_panel_description(panel)
  await action().on_click()
  assert.equal(panel.find(panel.render(), 'p', props => props.role === 'alert')?.props.children, 'Speichern fehlgeschlagen. Versuche es erneut.')
  assert.equal(action().disabled, false)
  await action().on_click()
  assert.equal(attempts, 2)
})

test('review: closing during save aborts silently and ignores late failure', async () => {
  let reject_save, signal, closes = 0, changes = 0
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: panel_profile_type, preset: panel_profile_preset, is_admin: true, on_close() { closes++ }, on_changed() { changes++ },
  }, profile_panel_options({ update_preset(_id, _body, value) { signal = value; return new Promise((_, reject) => { reject_save = reject }) } }))
  change_panel_description(panel)
  const saving = panel.render().props.actions.find(item => item.primary).on_click()
  await new Promise(resolve => setImmediate(resolve))
  panel.render().props.actions.find(item => item.label === 'Abbrechen').on_click()
  await saving
  assert.equal(signal.aborted, true)
  reject_save(new Error('late'))
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(closes, 1)
  assert.equal(changes, 0)
  assert.equal(panel.find(panel.render(), 'p', props => props.role === 'alert'), null)
})

test('review: stuck profile lookup times out without stale save, retries and closes silently', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  let attempts = 0, closes = 0, changes = 0
  const pending = []
  const panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: panel_profile_type, preset: panel_profile_preset, is_admin: true,
    on_close() { closes++ }, on_changed() { changes++ },
  }, {
    use_data: (_loader, deps) => ({ data: deps.length === 3 ? undefined : [], loading: false }),
    api_overrides: { get_profile_refs(_ids, options) {
      attempts++
      if (attempts === 2) return Promise.resolve(panel_profile_info)
      return new Promise((resolve, reject) => { pending.push({ resolve, reject, signal: options.signal }) })
    } },
  })
  const action = () => panel.render().props.actions.find(item => item.primary)
  change_panel_description(panel)
  const first = action().on_click()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(panel.calls.length, 0)
  mock.timers.tick(29_999)
  assert.equal(action().disabled, true)
  assert.equal(panel.calls.length, 0)
  mock.timers.tick(1)
  await first
  assert.equal(pending[0].signal.aborted, true)
  assert.equal(panel.calls.length, 0)
  assert.equal(action().disabled, false)
  assert.equal(panel.find(panel.render(), 'p', props => props.role === 'alert')?.props.children, 'Speichern dauert zu lange. Versuche es erneut.')
  pending[0].resolve({ proxy: { current_revision: 88, deleted: false } })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(panel.calls.length, 0)
  await action().on_click()
  assert.equal(panel.calls.length, 1)
  assert.equal(panel.calls[0].body.settings.free[0].profile.revision, 4)
  assert.equal(changes, 1)

  const closing_panel = await load_preset_panel('../src/features/presets/PresetPanel.tsx', 'PresetPanel', {
    module_type: panel_profile_type, preset: panel_profile_preset, is_admin: true,
    on_close() { closes++ }, on_changed() { changes++ },
  }, {
    use_data: (_loader, deps) => ({ data: deps.length === 3 ? undefined : [], loading: false }),
    api_overrides: { get_profile_refs(_ids, options) {
      return new Promise((resolve, reject) => { pending.push({ resolve, reject, signal: options.signal }) })
    } },
  })
  change_panel_description(closing_panel)
  const closing = closing_panel.render().props.actions.find(item => item.primary).on_click()
  await new Promise(resolve => setImmediate(resolve))
  closing_panel.render().props.actions.find(item => item.label === 'Abbrechen').on_click()
  await closing
  assert.equal(pending[1].signal.aborted, true)
  pending[1].reject(new Error('late'))
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(closing_panel.calls.length, 0)
  assert.equal(changes, 1)
  assert.equal(closes, 2)
  assert.equal(closing_panel.find(closing_panel.render(), 'p', props => props.role === 'alert'), null)
})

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

test('legacy preset payload: editor only creates and filters settings by schema', async () => {
  const props = {
    module: { name: 'Legacy', settings: { ...legacy_transcode_settings, _preset: { id: 'legacy', revision: 1 }, _layout: { x: 5 } } }, module_type: legacy_transcode_type,
    on_saved() {}, on_close() {}, on_saving_change() {},
  }
  const path = '../src/features/workflow-editor/SavePresetPanel.tsx'
  const created = await render_preset_panel(path, 'SavePresetPanel', props)
  assert.equal(created.method, 'create')
  assert.equal(created.body.base_preset_id, undefined)
  assert.deepEqual(created.body.settings, { renditions: [legacy_row], encoder: 'CPU' })
  assert.deepEqual(created.body.locked_keys, [])
  assert.deepEqual(created.body.hidden_keys, [])
  for (const id of ['copy', 'move']) {
    const module_type = { id, settings: [{ key: 'target', label: 'Ordner', type: 'text', default: '' }] }
    const copied = await render_preset_panel(path, 'SavePresetPanel', {
      ...props, module: { name: 'Copy', settings: { target: '/destination' } }, module_type, base_preset_id: 'visible-base',
    })
    assert.equal(copied.method, 'create')
    assert.equal(copied.body.base_preset_id, 'visible-base')
    assert.deepEqual(copied.body.settings, { target: '/destination' })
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
  if (!create) change_panel_description(panel)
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


test('editor creation retains its draft on API error and timeout and releases on cancellation', async ({ mock }) => {
  const signals = []
  const busy = []
  const saved = []
  let closed = 0
  let request = async () => { throw new Error('Name bereits vergeben: Neu') }
  const panel = await load_preset_panel('../src/features/workflow-editor/SavePresetPanel.tsx', 'SavePresetPanel', {
    module: { id: 'module', name: 'Neu', settings: legacy_transcode_settings }, module_type: legacy_transcode_type,
    on_saved: item => saved.push(item), on_close: () => closed++, on_saving_change: value => busy.push(value),
  }, { api_overrides: { create_preset: (_body, signal) => { signals.push(signal); return request() } } })
  const control = (type, prop, value) => panel.find(panel.render(), type, props => props[prop] === value)?.props
  const create = () => control('Button', 'label', 'Anlegen')
  assert.ok(create(), 'Anlegen fehlt')
  control('textarea', 'id', 'preset-save-description').onChange({ target: { value: 'Entwurf' } })
  await create().on_click()
  assert.equal(control('div', 'id', 'preset-save-name-error').children, 'Name bereits vergeben: Neu')
  assert.equal(control('textarea', 'id', 'preset-save-description').value, 'Entwurf')
  assert.equal(panel.find(panel.render(), 'select'), null)
  mock.timers.enable({ apis: ['setTimeout'] })
  for (const end of ['timeout', 'cancel', 'unmount']) {
    const pending = Promise.withResolvers()
    request = () => pending.promise
    const saving = create().on_click()
    await Promise.resolve()
    const signal = signals.at(-1)
    assert.ok(signal instanceof AbortSignal)
    assert.equal(create().disabled, true)
    if (end === 'timeout') mock.timers.tick(30_000)
    else if (end === 'cancel') control('Button', 'label', 'Abbrechen').on_click()
    else panel.unmount()
    assert.equal(signal.aborted, true)
    await saving
    const error = control('div', 'role', 'alert')?.children
    assert.equal(error, end === 'timeout' ? 'Speichern dauert zu lange. Versuche es erneut.' : undefined)
    assert.equal(busy.at(-1), false)
    assert.equal(closed, end === 'timeout' ? 0 : 1)
    assert.equal(control('textarea', 'id', 'preset-save-description').value, 'Entwurf')
    pending.resolve({ id: 'late', revision: 1 })
    await Promise.resolve()
    assert.deepEqual(saved, [])
  }
})

test('editor creation lets the server check names when the list has not loaded or fails', async () => {
  for (const error of [null, 'Ladefehler']) {
    const props = {
      module: { id: 'module', name: 'Neu', settings: legacy_transcode_settings }, module_type: legacy_transcode_type,
      base_preset_id: 'visible-base', on_saved() {}, on_close() {}, on_saving_change() {},
    }
    const panel = await load_preset_panel('../src/features/workflow-editor/SavePresetPanel.tsx', 'SavePresetPanel', props, {
      use_data: () => ({ data: undefined, error }),
    })
    const tree = panel.render()
    const note = panel.find(tree, 'div', props => props.children === 'Namensprüfung konnte nicht geladen werden.')
    assert.equal(Boolean(note), Boolean(error))
    const action = panel.find(tree, 'Button', props => props.label === 'Anlegen').props
    assert.equal(action.disabled, false)
    await action.on_click()
    assert.equal(panel.calls.length, 1)
    assert.equal(panel.calls[0].method, 'create')
    assert.equal(panel.calls[0].body.base_preset_id, 'visible-base')
  }
})

test('editor creation disables Anlegen for empty, invalid and locally conflicting names', async () => {
  const panel = await load_preset_panel('../src/features/workflow-editor/SavePresetPanel.tsx', 'SavePresetPanel', {
    module: { id: 'module', name: 'Neu', settings: legacy_transcode_settings }, module_type: legacy_transcode_type,
    on_saved() {}, on_close() {}, on_saving_change() {},
  }, { use_data: () => ({ data: [{ id: 'existing', name: 'Vergeben' }] }) })
  const control = (type, prop, value) => panel.find(panel.render(), type, props => props[prop] === value).props
  for (const name of ['  ', 'x'.repeat(101), ' vErGeBeN ']) {
    control('input', 'id', 'preset-save-name').onChange({ target: { value: name } })
    assert.equal(control('Button', 'label', 'Anlegen').disabled, true, name)
  }
  assert.equal(panel.calls.length, 0)
  control('input', 'id', 'preset-save-name').onChange({ target: { value: 'Gültig' } })
  assert.equal(control('Button', 'label', 'Anlegen').disabled, false)
})
