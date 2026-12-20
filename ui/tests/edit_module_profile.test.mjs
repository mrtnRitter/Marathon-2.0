import assert from 'node:assert/strict'
import fs from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'
import * as profile_rules from '../src/lib/profiles.ts'
import { run_block_profile_request } from '../src/lib/module_settings.ts'
import { with_timeout } from '../src/lib/with_timeout.ts'

function load_form(state, create_profile) {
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
    if (name === 'react/jsx-runtime') return { jsx: (type, props) => ({ type, props: props ?? {} }), jsxs: (type, props) => ({ type, props: props ?? {} }) }
    if (name.endsWith('/api')) return { ApiError: class extends Error {}, create_profile }
    if (name.endsWith('/with_timeout')) return { with_timeout }
    if (name.endsWith('/module_settings')) return { run_block_profile_request }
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
  if (node.type === type) return node
  const children = node.props?.children
  for (const child of Array.isArray(children) ? children : [children]) {
    const found = find(child, type)
    if (found) return found
  }
  return null
}

function setup(overrides = {}) {
  const state = { cursor: 0, values: [], cleanups: [] }
  const form = load_form(state, overrides.create_profile ?? (() => assert.fail('unexpected creation')))
  const props = { kind: { kind: 'transcode', fields: [] }, module_type_id: 'transcode',
    profiles: [{ id: 'own', kind: 'transcode', name: 'Eigen' }, { id: 'other', kind: 'transcode', name: 'Belegt' }],
    profile_id: 'own', initial: { name: 'Eigen', values: {} }, on_cancel() {}, on_saved() {}, on_saved_as() {}, on_save() {}, ...overrides }
  const render = () => { state.cursor = 0; return form(props) }
  return { state, render }
}

test('duplicate edit name is shown and save-as rejects the original name', () => {
  const { render } = setup()
  let tree = render()
  assert.equal(find(tree, 'FormField').props.error, '')
  find(tree, 'Toolbar').props.actions.find(action => action.label === 'Als neues Profil speichern').on_click()
  assert.equal(find(render(), 'FormField').props.error, 'Name bereits vergeben: Eigen')
  find(render(), 'FormField').props.on_change('  Belegt  ')
  tree = render()
  assert.equal(find(tree, 'FormField').props.error, 'Name bereits vergeben: Belegt')
  assert.equal(find(tree, 'Toolbar').props.actions.find(action => action.label === 'Speichern').disabled, true)
})

test('saving locks all profile actions and unmount ignores a late completion', async () => {
  const deferred = Promise.withResolvers()
  let signal, completed = 0
  const saving_changes = []
  const { state, render } = setup({ on_save: (_draft, value) => { signal = value; return deferred.promise },
    on_saved: () => completed++, on_saving_change: saving => saving_changes.push(saving) })
  find(render(), 'Toolbar').props.actions.find(action => action.label === 'Speichern').on_click()
  assert.ok(find(render(), 'Toolbar').props.actions.every(action => action.disabled))
  state.cleanups.forEach(cleanup => cleanup?.())
  assert.equal(signal.aborted, true)
  assert.deepEqual(saving_changes, [true, false])
  deferred.resolve({ id: 'own', revision: 2 })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(completed, 0)
  assert.deepEqual(saving_changes, [true, false])
})


test('saving reports true until the profile request finishes, then false', async () => {
  const deferred = Promise.withResolvers()
  const saving_changes = []
  const { render } = setup({ on_save: () => deferred.promise, on_saving_change: saving => saving_changes.push(saving) })
  find(render(), 'Toolbar').props.actions.find(action => action.label === 'Speichern').on_click()
  render()
  assert.deepEqual(saving_changes, [true])
  deferred.resolve({ id: 'own', revision: 2 })
  await new Promise(resolve => setImmediate(resolve))
  render()
  assert.deepEqual(saving_changes, [true, false])
})
