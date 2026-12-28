import assert from 'node:assert/strict'
import fs from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'
import * as preset_rules from '../src/lib/presets.ts'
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
      useLayoutEffect(effect, deps = []) {
        const index = state.cursor++
        const previous = state.effects[index]
        if (!previous || deps.some((value, i) => !Object.is(value, previous.deps[i]))) {
          previous?.cleanup?.()
          const cleanup = effect()
          state.effects[index] = { deps, cleanup }
          state.cleanups[index] = cleanup
        }
      },
    }
    if (name === 'react/jsx-runtime') return { Fragment: 'Fragment', jsx: (type, props) => ({ type, props: props ?? {} }), jsxs: (type, props) => ({ type, props: props ?? {} }) }
    if (name.endsWith('/api')) return { ApiError, ...api }
    if (name.endsWith('/with_timeout')) return { with_timeout }
    if (name.endsWith('/profiles')) return profile_rules
    if (name.endsWith('/presets')) return preset_rules
    if (name.endsWith('/use_profile_validation')) return { use_profile_validation: () => ({ status: 'valid', errors: {} }) }
    const key = name.split('/').at(-1)
    return { [key]: key }
  }
  const exports = {}
  new Function('require', 'exports', `${source}\nObject.assign(exports, {ModuleProfileForm, EditModuleProfile})`)(require_mock, exports)
  return exports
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
  const state = { cursor: 0, values: [], cleanups: [], effects: [] }
  const form = load_form(state, { create_profile, update_profile }).ModuleProfileForm
  const props = { kind, module_type_id: 'transcode', read_only: false,
    profiles: [{ id: 'own', kind: 'transcode', name: 'Eigen' }, { id: 'other', kind: 'transcode', name: 'Belegt' }],
    update_target: { id: 'own', name: 'Eigen' }, initial_values: { bitrate: '10' },
    on_cancel() {}, on_saved() {}, on_created() {}, ...overrides }
  const render = () => { state.cursor = 0; return form(props) }
  const button = label => find(render(), node => node.type === 'Button' && node.props.label === label)?.props
  const field = () => find(render(), 'FormField')?.props
  const values = () => find(render(), 'ProfileForm')?.props
  const alert = () => find(render(), node => node.props?.role === 'alert')?.props.children
  return { state, props, render, button, field, values, alert }
}

test('a successful save keeps the loaded form and does not fetch the new revision again', async () => {
  const state = { cursor: 0, values: [], cleanups: [], effects: [] }
  let reference = { id: 'own', revision: 1 }
  const requests = []
  const components = load_form(state, {
    get_profile_revision: async (id, revision) => {
      requests.push({ id, revision })
      return { values: { bitrate: String(revision * 10) } }
    },
  })
  const props = {
    kind, module_type_id: 'transcode', profiles: [{ id: 'own', kind: 'transcode', name: 'Eigen', can_edit: true }],
    update_target: { id: 'own', name: 'Eigen' }, reference_name: 'Eigen', initial_name: 'Eigen',
    read_only: false, direction: null, on_cancel() {},
    on_saved(profile) { reference = { id: profile.id, revision: profile.revision } }, on_created() {},
  }
  const render = () => { state.cursor = 0; return components.EditModuleProfile({ ...props, reference }) }
  try {
    render()
    await ready()
    const first_form = find(render(), node => node.type === components.ModuleProfileForm)
    assert.ok(first_form)
    assert.deepEqual(requests, [{ id: 'own', revision: 1 }])

    first_form.props.on_saved({ id: 'own', name: 'Eigen', revision: 2 })
    render()
    await ready()
    const updated_form = find(render(), node => node.type === components.ModuleProfileForm)
    assert.ok(updated_form, 'the form remains visible after the revision changes')
    assert.equal(updated_form.props.initial_values.bitrate, '10')
    assert.deepEqual(requests, [{ id: 'own', revision: 1 }])
  } finally {
    state.cleanups.forEach(cleanup => cleanup?.())
  }
})

test('R1: the profile name sits above the values and one action follows the name', () => {
  const editor = setup()
  assert.equal(editor.field().spec.label, 'Profilname')
  assert.equal(editor.field().value, 'Eigen')
  assert.equal(editor.button('Profil aktualisieren').disabled, true, 'keine Änderung')
  editor.values().on_change({ bitrate: '20' })
  assert.equal(editor.button('Profil aktualisieren').disabled, false)
  editor.values().on_change({ bitrate: '10' })
  assert.equal(editor.button('Profil aktualisieren').disabled, true, 'zurück zum Ausgangsstand')
  editor.field().on_change('  Eigen  ')
  assert.equal(editor.button('Profil aktualisieren').disabled, true)
  editor.field().on_change('Belegt')
  assert.equal(editor.button('Profil aktualisieren'), undefined)
  assert.equal(editor.field().error, 'Name bereits vergeben: Belegt')
  assert.equal(editor.button('Neues Profil anlegen').disabled, true)
  editor.field().on_change('x'.repeat(101))
  assert.equal(editor.field().error, 'Name ist zu lang (max. 100 Zeichen)')
  assert.equal(editor.button('Neues Profil anlegen').disabled, true)
  editor.field().on_change('Neu')
  assert.equal(editor.field().error, '')
  assert.equal(editor.button('Neues Profil anlegen').disabled, false)
  editor.field().on_change('   ')
  assert.equal(editor.button('Neues Profil anlegen').disabled, true, 'leerer Name')
  for (const label of ['Neues Profil …', 'Anlegen', 'Abbrechen', 'Speichern']) assert.equal(editor.button(label), undefined, label)
})

test('R2: profile name, values and the save action appear in this order', () => {
  const tree = setup().render()
  const header = find(tree, 'header')
  assert.equal(find(header, node => node.type === 'Button')?.props.label, 'Zurück')
  assert.ok(find(header, node => node.type === 'span' && node.props.children === 'Profil bearbeiten'))
  const header_children = [header.props.children].flat().filter(Boolean)
  const save_index = header_children.findIndex(child => child.type === 'Button' && child.props.label === 'Profil aktualisieren')
  assert.deepEqual(header_children.slice(0, save_index).map(child => child.props?.className ?? child.type), [
    'Button', 'module-node-icon', 'module-settings-header-title', 'module-settings-header-spacer',
  ])
  const save_action = header_children[save_index].props
  assert.equal(save_action.label, 'Profil aktualisieren')
  assert.equal(save_action.icon, undefined)
  assert.equal(save_action.size, undefined)
  assert.equal(save_action.disabled, true)
  assert.equal(save_action.variant, 'normal')
  assert.equal(header_children[save_index + 1]?.props.label, 'Verwerfen')
  assert.equal(header_children.at(-1)?.props.label, 'Verwerfen')

  const create_header = find(setup({ update_target: undefined, reference: null, reference_name: undefined, initial_name: '' }).render(), 'header')
  const create_children = [create_header.props.children].flat().filter(Boolean)
  assert.deepEqual(create_children.slice(-2).map(child => child.props.label), ['Neues Profil anlegen', 'Verwerfen'])
  const page = find(tree, node => node.props?.className === 'module-settings-preset-page')
  const children = [page.props.children].flat().filter(Boolean)
  assert.deepEqual(children.map(child => child.props?.className ?? child.type), ['form-name-block', 'ProfileForm'])
})

test('the profile header has no close button and discard starts disabled', () => {
  const editor = setup()
  const header = find(editor.render(), 'header')
  assert.equal(find(header, node => node.type === 'span' && node.props.children === 'Profil bearbeiten') !== null, true)
  assert.equal(find(header, node => node.type === 'Button' && node.props.label === 'Schließen'), null)
  const discard = editor.button('Verwerfen')
  assert.ok(discard)
  assert.equal(discard.icon, 'undo')
  assert.equal(discard.size, 'md')
  assert.equal(discard.icon_only, undefined)
  assert.equal(discard.variant, undefined)
  assert.equal(discard.disabled, true)
  editor.field().on_change('Entwurf')
  assert.equal(editor.button('Verwerfen').disabled, false)
  editor.field().on_change('Eigen')
  editor.values().on_change({ bitrate: '25' })
  assert.equal(editor.button('Verwerfen').disabled, false)
})

test('discard restores name and values, clears errors, and neither cancels nor saves', async () => {
  const calls = { cancelled: 0, saves: 0 }
  const editor = setup({
    create_profile: async () => { calls.saves++; throw new ApiError('Speichern fehlgeschlagen') },
    on_cancel: () => { calls.cancelled++ },
  })
  editor.field().on_change('Entwurf')
  editor.values().on_change({ bitrate: '25' })
  await editor.button('Neues Profil anlegen').on_click()
  assert.equal(editor.alert(), 'Speichern fehlgeschlagen')
  const saves_before_discard = calls.saves
  editor.button('Verwerfen').on_click()
  assert.equal(editor.field().value, 'Eigen')
  assert.deepEqual(editor.values().values, { bitrate: '10' })
  assert.equal(editor.alert(), undefined)
  assert.equal(calls.saves, saves_before_discard)
  assert.equal(calls.cancelled, 0)
})

test('discard is disabled in read-only mode and while saving', async () => {
  const read_only = setup({ read_only: true })
  assert.equal(read_only.button('Verwerfen').disabled, true)

  const deferred = Promise.withResolvers()
  const saving = setup({ update_profile: () => deferred.promise })
  saving.values().on_change({ bitrate: '20' })
  const pending = saving.button('Profil aktualisieren').on_click()
  await Promise.resolve()
  assert.equal(saving.button('Verwerfen').disabled, true)
  deferred.resolve({ id: 'own' })
  await pending
})

test('new profile discard stays disabled until name or values differ from defaults', () => {
  const editor = setup({ update_target: undefined, reference_name: undefined, initial_name: '', initial_values: undefined, reference: null })
  assert.equal(editor.field().value, '')
  assert.deepEqual(editor.values().values, {})
  assert.equal(editor.button('Verwerfen').disabled, true)
  editor.field().on_change('Neu')
  assert.equal(editor.button('Verwerfen').disabled, false)
})

test('update keeps the current profile name and creation also works without edit permission or a reference', async () => {
  const body = []
  const own = setup({ update_profile: async (id, draft) => { body.push([id, draft]); return { id } } })
  own.values().on_change({ bitrate: '20' })
  await own.button('Profil aktualisieren').on_click()
  assert.deepEqual(body, [['own', { name: 'Eigen', values: { bitrate: '20' } }]])

  let created
  const create_profile = async draft => { created = draft; return { id: 'new' } }
  const foreign = setup({ update_target: undefined, reference_name: 'Eigen', create_profile })
  assert.equal(foreign.button('Profil aktualisieren').disabled, true)
  assert.equal(foreign.button('Profil aktualisieren').title, 'Du darfst dieses Profil nicht ändern. Ändere den Namen, um ein neues anzulegen.')
  foreign.field().on_change('  Neu  ')
  await foreign.button('Neues Profil anlegen').on_click()
  assert.deepEqual(created, { name: 'Neu', values: { bitrate: '10' }, kind: 'transcode', module_type_id: 'transcode' })

  created = undefined
  const unassigned = setup({ update_target: undefined, reference: null, create_profile })
  assert.equal(unassigned.field().value, '')
  assert.equal(unassigned.button('Neues Profil anlegen').disabled, true)
  unassigned.field().on_change('Neu')
  await unassigned.button('Neues Profil anlegen').on_click()
  assert.deepEqual(created, { name: 'Neu', values: { bitrate: '10' }, kind: 'transcode', module_type_id: 'transcode' })
})

test('"Neues Profil" starts with an empty name even for an output with a profile', () => {
  const editor = setup({ reference_name: 'Eigen', initial_name: '' })
  assert.equal(editor.field().value, '')
  assert.equal(editor.button('Neues Profil anlegen').disabled, true)
  editor.field().on_change('Eigen')
  assert.ok(editor.button('Profil aktualisieren'))
})

for (const mode of ['update', 'create']) {
  const is_update = mode === 'update'
  const save_label = is_update ? 'Profil aktualisieren' : 'Neues Profil anlegen'
  const request_key = `${mode}_profile`
  const setup_save = options => {
    const editor = setup(options)
    if (is_update) editor.values().on_change({ bitrate: '20' })
    else editor.field().on_change('Neu')
    return editor
  }

  test(`${mode}: saving locks the action; unmount aborts and ignores late completion`, async () => {
    const deferred = Promise.withResolvers()
    let signal, completed = 0
    const editor = setup_save({ [request_key]: (...args) => { signal = args.at(-1); return deferred.promise },
      on_saved: () => completed++, on_created: () => completed++ })
    const saving = editor.button(save_label).on_click()
    await Promise.resolve()
    assert.equal(editor.button(save_label).disabled, true)
    assert.equal(editor.field().disabled, true)
    editor.state.cleanups.forEach(cleanup => cleanup?.())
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
    assert.equal(is_update ? editor.values().values.bitrate : editor.field().value, is_update ? '20' : 'Neu')
    deferred.resolve({ id: 'own' })
    await ready()
    assert.equal(completed, 0)
  })

  test(`${mode}: Zurück bricht das Speichern sofort ab und ignoriert die verspätete Antwort`, async () => {
    const deferred = Promise.withResolvers()
    let signal, closed = 0, completed = 0
    const editor = setup_save({ [request_key]: (...args) => { signal = args.at(-1); return deferred.promise },
      on_cancel: () => closed++, on_saved: () => completed++, on_created: () => completed++ })
    const saving = editor.button(save_label).on_click()
    await Promise.resolve()
    const back = editor.button('Zurück')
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
}

test('new profile creation requires derive permission from the referenced profile', () => {
  const title = 'Aus diesem Profil darf kein neues Profil angelegt werden'
  const blocked = setup({
    reference: { id: 'restricted', revision: 1 }, update_target: undefined, reference_name: 'Geteilt',
    profiles: [{ id: 'restricted', kind: 'transcode', name: 'Geteilt', can_derive: false }],
  })
  blocked.field().on_change('Neu')
  assert.equal(blocked.button('Neues Profil anlegen').disabled, true)
  assert.equal(blocked.button('Neues Profil anlegen').title, title)

  const missing = setup({ reference: { id: 'missing', revision: 1 }, profiles: [] })
  missing.field().on_change('Neu')
  assert.equal(missing.button('Neues Profil anlegen').disabled, true)
  assert.equal(missing.button('Neues Profil anlegen').title, title)

  const unassigned = setup({ reference: null })
  unassigned.field().on_change('Neu')
  assert.equal(unassigned.button('Neues Profil anlegen').disabled, false)
  assert.equal(unassigned.button('Neues Profil anlegen').title, undefined)
})

test('a read-only profile shows its name and values without a usable save action', () => {
  const editor = setup({ read_only: true })
  assert.equal(editor.field().disabled, true)
  assert.equal(editor.values().read_only, true)
  assert.equal(editor.button('Profil aktualisieren').disabled, true)
})
