import assert from 'node:assert/strict'
import fs from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'
import * as profile_rules from '../src/lib/profiles.ts'
import { with_timeout } from '../src/lib/with_timeout.ts'

function load_form(state, api) {
  const path = '../src/features/workflow-editor/EditModuleProfile.tsx'
  let source = transformSync(path, fs.readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
  source = source.replace(/export function /g, 'function ').replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
    `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  const require_mock = name => {
    if (name === 'react') return {
      useState(initial) {
        const index = state.cursor++
        if (!(index in state.values)) state.values[index] = typeof initial === 'function' ? initial() : initial
        return [state.values[index], value => { state.values[index] = typeof value === 'function' ? value(state.values[index]) : value }]
      },
      useRef(initial) { const index = state.cursor++; return state.values[index] ??= { current: initial } },
      useLayoutEffect(effect) { if (!state.cleanups.length) state.cleanups.push(effect()) },
    }
    if (name === 'react/jsx-runtime') return { Fragment: 'Fragment', jsx: (type, props) => ({ type, props: props ?? {} }), jsxs: (type, props) => ({ type, props: props ?? {} }) }
    if (name.endsWith('/api')) return { ApiError, ...api }
    if (name.endsWith('/with_timeout')) return { with_timeout }
    if (name.endsWith('/profiles')) return profile_rules
    if (name.endsWith('/use_profile_validation')) return { use_profile_validation: () => ({ status: 'valid', errors: {} }) }
    const key = name.split('/').at(-1)
    return { [key]: key }
  }
  const exports = {}
  new Function('require', 'exports', `${source}\nObject.assign(exports, {ModuleProfileForm})`)(require_mock, exports)
  return exports.ModuleProfileForm
}

function find(node, type) {
  if (!node || typeof node !== 'object') return null
  if (typeof type === 'function' ? type(node) : node.type === type) return node
  const children = node.props?.children
  for (const child of Array.isArray(children) ? children : [children]) {
    const found = find(child, type)
    if (found) return found
  }
  return null
}

class ApiError extends Error {
  constructor(detail, errors = {}) { super(detail); this.detail = detail; this.errors = errors }
}

const ready = () => new Promise(resolve => setImmediate(resolve))
const kind = { kind: 'transcode', fields: [{ key: 'bitrate', type: 'text', label: 'Bitrate' }] }

function setup({ create_profile = () => assert.fail('unexpected creation'), update_profile = () => assert.fail('unexpected update'), ...overrides } = {}) {
  const state = { cursor: 0, values: [], cleanups: [] }
  const form = load_form(state, { create_profile, update_profile })
  const props = { kind, module_type_id: 'transcode', read_only: false,
    profiles: [{ id: 'own', kind: 'transcode', name: 'Eigen' }, { id: 'other', kind: 'transcode', name: 'Belegt' }],
    update_target: { id: 'own', name: 'Eigen' }, initial_values: { bitrate: '10' },
    on_cancel() {}, on_saved() {}, on_created() {}, ...overrides }
  const render = () => { state.cursor = 0; return form(props) }
  const button = label => find(render(), node => node.type === 'Button' && node.props.label === label)?.props
  const field = () => find(render(), 'FormField')?.props
  const values = () => find(render(), 'ProfileForm')?.props
  const alert = () => find(render(), node => node.props?.role === 'alert')?.props.children
  const open_name = () => button('Neues Profil …').on_click()
  return { state, render, button, field, values, alert, open_name }
}

test('the editor draft has no name field and the name mask checks duplicates and preserves values on cancel', () => {
  const editor = setup()
  assert.equal(editor.field(), undefined)
  assert.ok(editor.button('Profil aktualisieren'))
  assert.equal(editor.button('Speichern'), undefined)
  assert.equal(editor.button('Abbrechen'), undefined)
  editor.values().on_change({ bitrate: '20' })
  editor.open_name()
  assert.equal(editor.values(), undefined)
  assert.equal(editor.field().spec.label, 'Name')
  editor.field().on_change('  Eigen  ')
  assert.equal(editor.field().error, 'Name bereits vergeben: Eigen')
  assert.equal(editor.button('Anlegen').disabled, true)
  editor.button('Abbrechen').on_click()
  assert.equal(editor.field(), undefined)
  assert.deepEqual(editor.values().values, { bitrate: '20' })
})

test('update keeps the current profile name and creation also works without edit permission or a reference', async () => {
  const body = []
  const own = setup({ update_profile: async (id, draft) => { body.push([id, draft]); return { id } } })
  own.values().on_change({ bitrate: '20' })
  await own.button('Profil aktualisieren').on_click()
  assert.deepEqual(body, [['own', { name: 'Eigen', values: { bitrate: '20' } }]])
  for (const mode of ['foreign', 'unassigned']) {
    let created
    const editor = setup({ update_target: undefined, create_profile: async draft => { created = draft; return { id: 'new' } } })
    assert.equal(editor.button('Profil aktualisieren'), undefined, mode)
    editor.open_name()
    editor.field().on_change('  Neu  ')
    await editor.button('Anlegen').on_click()
    assert.deepEqual(created, { name: 'Neu', values: { bitrate: '10' }, kind: 'transcode', module_type_id: 'transcode' }, mode)
  }
})

for (const mode of ['update', 'create']) {
  const is_update = mode === 'update'
  const save_label = is_update ? 'Profil aktualisieren' : 'Anlegen'
  const request_key = `${mode}_profile`
  const setup_save = options => {
    const editor = setup(options)
    if (!is_update) { editor.open_name(); editor.field().on_change('Neu') }
    return editor
  }

  test(`${mode}: saving locks the actions; unmount aborts and ignores late completion`, async () => {
    const deferred = Promise.withResolvers()
    let signal, completed = 0
    const editor = setup_save({ [request_key]: (...args) => { signal = args.at(-1); return deferred.promise },
      on_saved: () => completed++, on_created: () => completed++ })
    const saving = editor.button(save_label).on_click()
    await Promise.resolve()
    for (const label of is_update ? [save_label, 'Neues Profil …'] : [save_label]) {
      assert.equal(editor.button(label).disabled, true, label)
    }
    const cancel_disabled = !is_update && editor.button('Abbrechen').disabled
    editor.state.cleanups.forEach(cleanup => cleanup?.())
    assert.notEqual(cancel_disabled, true)
    await saving
    assert.equal(signal.aborted, true)
    assert.equal(editor.alert(), undefined)
    deferred.resolve({ id: 'own', revision: 2 })
    await ready()
    assert.equal(completed, 0)
  })

  test(`${mode}: timeout at 30 seconds ends the wait, leaves the draft and ignores late success`, async ({ mock }) => {
    mock.timers.enable({ apis: ['setTimeout'] })
    const deferred = Promise.withResolvers()
    let signal, completed = 0
    const editor = setup_save({ [request_key]: (...args) => { signal = args.at(-1); return deferred.promise },
      on_saved: () => completed++, on_created: () => completed++ })
    const saving = editor.button(save_label).on_click()
    await Promise.resolve()
    mock.timers.tick(29_999)
    assert.equal(editor.button(save_label).disabled, true)
    mock.timers.tick(1)
    await saving
    assert.equal(signal.aborted, true)
    assert.equal(editor.alert(), 'Speichern dauert zu lange. Versuche es erneut.')
    assert.equal(editor.button(save_label).disabled, false)
    assert.equal(is_update ? editor.values().values.bitrate : editor.field().value, is_update ? '10' : 'Neu')
    deferred.resolve({ id: 'own' })
    await ready()
    assert.equal(completed, 0)
  })
}

test('Zurück bricht ein laufendes Update sofort ab und ignoriert die verspätete Antwort', async () => {
  const deferred = Promise.withResolvers()
  let signal, closed = 0, completed = 0
  const editor = setup({ update_profile: (...args) => { signal = args.at(-1); return deferred.promise },
    on_cancel: () => closed++, on_saved: () => completed++ })
  const saving = editor.button('Profil aktualisieren').on_click()
  await Promise.resolve()
  const back = editor.button('Zurück')
  if (back.disabled) editor.state.cleanups.forEach(cleanup => cleanup?.())
  assert.notEqual(back.disabled, true)
  back.on_click()
  await saving
  assert.equal(signal.aborted, true)
  assert.equal(closed, 1)
  assert.equal(editor.alert(), undefined)
  deferred.resolve({ id: 'own', name: 'Eigen', revision: 2 })
  await ready()
  assert.equal(completed, 0)
})


test('Abbrechen bricht laufendes Anlegen still ab, erhält den Werteentwurf und verwirft die verspätete Antwort', async t => {
  const deferred = Promise.withResolvers()
  let signal, created = 0
  const editor = setup({ create_profile: (_draft, request_signal) => { signal = request_signal; return deferred.promise },
    on_created: () => created++ })
  t.after(() => editor.state.cleanups.forEach(cleanup => cleanup?.()))
  editor.values().on_change({ bitrate: '20' })
  editor.open_name()
  editor.field().on_change('Neu')
  const saving = editor.button('Anlegen').on_click()
  await Promise.resolve()
  assert.equal(editor.button('Anlegen').disabled, true)
  const cancel = editor.button('Abbrechen')
  assert.notEqual(cancel.disabled, true)
  cancel.on_click()
  assert.equal(signal.aborted, true)
  assert.equal(editor.field(), undefined)
  assert.equal(editor.button('Neues Profil …').disabled, false)
  assert.deepEqual(editor.values().values, { bitrate: '20' })
  assert.equal(editor.alert(), undefined)
  await saving
  deferred.resolve({ id: 'new', name: 'Neu', revision: 1 })
  await ready()
  assert.equal(created, 0)
  assert.equal(editor.alert(), undefined)
  assert.deepEqual(editor.values().values, { bitrate: '20' })
})

test('profile actions sit below the values and name masks in the required order', () => {
  const editor = setup()
  const values_tree = editor.render()
  const header = find(values_tree, 'header')
  const values_page = find(values_tree, node => node.props?.className === 'module-settings-preset-page')
  const values_save = find(values_page, node => node.props?.className === 'module-settings-preset-save')
  const values_toolbar = find(values_save, node => node.props?.className === 'toolbar')
  const value_buttons = values_toolbar.props.children
  assert.equal(find(header, node => node.type === 'Button')?.props.label, 'Zurück')
  assert.deepEqual(value_buttons.map(button => button.props.label), ['Profil aktualisieren', 'Neues Profil …'])
  for (const button of value_buttons) {
    assert.equal(button.props.icon, undefined)
    assert.equal(button.props.size, undefined)
  }

  editor.open_name()
  const name_tree = editor.render()
  const name_header = find(name_tree, 'header')
  const name_page = find(name_tree, node => node.props?.className === 'module-settings-preset-page')
  const name_toolbar = find(find(name_page, node => node.props?.className === 'module-settings-preset-save'),
    node => node.props?.className === 'toolbar')
  const name_buttons = name_toolbar.props.children
  assert.ok(find(name_header, node => node.type === 'span' && node.props.children === 'Neues Profil'))
  assert.deepEqual(name_buttons.map(button => button.props.label), ['Abbrechen', 'Anlegen'])
  assert.deepEqual(name_buttons.map(button => button.props.icon), ['close', 'plus'])
  assert.equal(name_buttons[1].props.variant, 'primary')
  assert.equal(find(name_tree, node => node.props?.className === 'rows-field-profile-actions'), null)
})


test('new profile creation requires derive permission from the referenced profile', () => {
  const blocked = setup({
    reference: { id: 'restricted', revision: 1 },
    profiles: [{ id: 'restricted', kind: 'transcode', name: 'Geteilt', can_derive: false }],
  })
  const button = blocked.button('Neues Profil …')
  assert.equal(button.disabled, true)
  assert.equal(button.title, 'Aus diesem Profil darf kein neues Profil angelegt werden')

  const missing = setup({ reference: { id: 'missing', revision: 1 }, profiles: [] })
  assert.equal(missing.button('Neues Profil …').disabled, true)
  assert.equal(missing.button('Neues Profil …').title, 'Aus diesem Profil darf kein neues Profil angelegt werden')

  const unassigned = setup({ reference: null })
  assert.equal(unassigned.button('Neues Profil …').disabled, false)
  assert.equal(unassigned.button('Neues Profil …').title, undefined)
})
