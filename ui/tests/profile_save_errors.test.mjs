import assert from 'node:assert/strict'
import fs from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'
import { with_timeout } from '../src/lib/with_timeout.ts'
import * as preset_rules from '../src/lib/presets.ts'
import * as profile_rules from '../src/lib/profiles.ts'

class ApiError extends Error {
  constructor() { super('Ungültig'); this.detail = 'Ungültig'; this.errors = { bitrate: 'Serverfehler' } }
}

function load_form(path, state, api = {}) {
  let source = transformSync(path, fs.readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
  const names = [...source.matchAll(/export function (\w+)/g)].map(match => match[1])
  source = source.replace(/export function /g, 'function ').replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
    `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  const require_mock = name => {
    if (name === 'react') return {
      useState(initial) {
        const index = state.cursor++
        if (!(index in state.values)) state.values[index] = typeof initial === 'function' ? initial() : initial
        return [state.values[index], value => { state.values[index] = typeof value === 'function' ? value(state.values[index]) : value }]
      },
      useRef(initial) {
        const index = state.cursor++
        return state.values[index] ??= { current: initial }
      },
      useLayoutEffect(effect) { const cleanup = effect(); if (cleanup) (state.cleanups ??= []).push(cleanup) },
    }
    if (name === 'react/jsx-runtime') return {
      Fragment: 'Fragment', jsx: (type, props) => ({ type, props: props ?? {} }), jsxs: (type, props) => ({ type, props: props ?? {} }),
    }
    if (name.endsWith('/api')) return { ApiError, create_profile: async () => { throw new ApiError() }, update_profile: async () => { throw new ApiError() }, ...api }
    if (name.endsWith('/with_timeout')) return { with_timeout }
    if (name.endsWith('/profiles')) return profile_rules
    if (name.endsWith('/presets')) return preset_rules
    if (name.endsWith('/use_profile_validation')) return { use_profile_validation: () => ({ status: 'valid', errors: {} }) }
    const key = name.split('/').at(-1)
    return { [key]: key }
  }
  const exports = {}
  new Function('require', 'exports', `${source}\nObject.assign(exports, {${names.join(',')}})`)(require_mock, exports)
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

test('profile panel saves only changed normalized values and keeps H1 footer order', () => {
  const state = { cursor: 0, values: [] }
  const kind = { kind: 'transcode', fields: [{ key: 'bitrate', type: 'text', label: 'Bitrate' }] }
  const profile = { id: 'p', name: 'Name', kind: 'transcode', values: { bitrate: '10' }, can_edit: true }
  const { ProfilePanel } = load_form('../src/features/profiles/ProfilePanel.tsx', state)
  const props = { module_type: { id: 'transcode', profiles: [kind] }, profile, profiles: [], on_close() {}, on_changed() {} }
  const render = () => { state.cursor = 0; return ProfilePanel(props) }
  const actions = () => find(render(), 'SlidePanel').props.actions
  const name_block = find(render(), node => node.props?.className === 'form-name-block')
  assert.equal(find(name_block, 'FormField').props.spec.label, 'Profilname')
  assert.deepEqual(actions().map(action => action.label), ['Abbrechen', 'Speichern'])
  assert.equal(actions()[1].disabled, true)

  find(render(), 'ProfileForm').props.on_change({ bitrate: '11' })
  assert.equal(actions()[1].disabled, false)
  find(render(), 'ProfileForm').props.on_change({ bitrate: '10' })
  assert.equal(actions()[1].disabled, true)
})

test('changing the name clears field errors from the last save in the modules profile panel', async () => {
  const kind = { kind: 'transcode', fields: [{ key: 'bitrate', type: 'text', label: 'Bitrate' }] }
  const profile = { id: 'p', name: 'Name', kind: 'transcode', values: { bitrate: '10' }, can_edit: true }
  const noop = () => {}
  for (const mode of ['panel-create', 'panel-edit']) {
    const state = { cursor: 0, values: [] }
    const editing = mode.endsWith('edit')
    const { ProfilePanel } = load_form('../src/features/profiles/ProfilePanel.tsx', state)
    const props = { module_type: { id: 'transcode', profiles: [kind] }, profile: editing ? profile : null, profiles: [], on_close: noop, on_changed: noop }
    const render = () => { state.cursor = 0; return ProfilePanel(props) }
    let tree = render()
    find(tree, 'FormField').props.on_change(editing ? 'Geändert' : 'Name'); tree = render()
    const action = find(tree, 'SlidePanel').props.actions.find(item => item.label === (editing ? 'Speichern' : 'Anlegen'))
    assert.equal(action.disabled, false, mode)
    await action.on_click()
    await new Promise(resolve => setImmediate(resolve))
    tree = render()
    assert.equal(find(tree, 'ProfileForm').props.errors.bitrate, 'Serverfehler', mode)
    find(tree, 'FormField').props.on_change('Anderer Name')
    assert.deepEqual(find(render(), 'ProfileForm').props.errors, {}, mode)
  }
})

test('editor name errors stay at the name field, update errors stay above the draft', async () => {
  const state = { cursor: 0, values: [] }
  const duplicate = new ApiError()
  duplicate.detail = 'Name bereits vergeben: Neu'
  duplicate.errors = {}
  const fail = async () => { throw duplicate }
  const { ModuleProfileForm } = load_form('../src/features/workflow-editor/EditModuleProfile.tsx', state, { create_profile: fail, update_profile: fail })
  const kind = { kind: 'transcode', fields: [{ key: 'bitrate', type: 'text', label: 'Bitrate' }] }
  const props = { kind, module_type_id: 'transcode', update_target: { id: 'p', name: 'Eigen' }, profiles: [],
    initial_values: { bitrate: '10' }, on_cancel() {}, on_saved() {}, on_created() {} }
  const render = () => { state.cursor = 0; return ModuleProfileForm(props) }
  const button = label => find(render(), node => node.type === 'Button' && node.props.label === label).props
  find(render(), 'ProfileForm').props.on_change({ bitrate: '20' })
  await button('Profil aktualisieren').on_click()
  assert.equal(find(render(), node => node.props?.role === 'alert').props.children, duplicate.detail)
  assert.equal(find(render(), 'FormField').props.error, '')
  assert.deepEqual(find(render(), 'ProfileForm').props.values, { bitrate: '20' })
  find(render(), 'FormField').props.on_change('Neu')
  await button('Neues Profil anlegen').on_click()
  assert.equal(find(render(), 'FormField').props.error, duplicate.detail)
  assert.equal(find(render(), 'FormField').props.value, 'Neu')
  assert.equal(find(render(), node => node.props?.role === 'alert'), null)
  find(render(), 'FormField').props.on_change('Anderer Name')
  assert.equal(find(render(), 'FormField').props.error, '')
  assert.deepEqual(find(render(), 'ProfileForm').props.values, { bitrate: '20' })
})


test('unmount aborts an in-flight panel save and discards its late result', async () => {
  let signal, finish, changed = 0, closed = 0
  const state = { cursor: 0, values: [] }
  const update_profile = (_id, _draft, request_signal) => {
    signal = request_signal
    return new Promise(resolve => { finish = resolve })
  }
  const { ProfilePanel } = load_form('../src/features/profiles/ProfilePanel.tsx', state, { update_profile })
  const kind = { kind: 'transcode', fields: [] }
  const props = { module_type: { id: 'transcode', profiles: [kind] }, profiles: [],
    profile: { id: 'p', name: 'Name', kind: 'transcode', values: {}, can_edit: true },
    on_changed: () => changed++, on_close: () => closed++ }
  let panel = ProfilePanel(props)
  find(panel, 'FormField').props.on_change('Geändert')
  state.cursor = 0
  panel = ProfilePanel(props)
  const save = find(panel, 'SlidePanel').props.actions.find(action => action.label === 'Speichern').on_click()
  await Promise.resolve()
  for (const cleanup of state.cleanups ?? []) cleanup()
  const was_aborted = signal.aborted
  finish({})
  await save
  assert.equal(was_aborted, true)
  assert.equal(changed, 0)
  assert.equal(closed, 0)
})
