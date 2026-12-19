import assert from 'node:assert/strict'
import fs from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'
import * as profile_rules from '../src/lib/profiles.ts'

class ApiError extends Error {
  constructor() { super('Ungültig'); this.detail = 'Ungültig'; this.errors = { bitrate: 'Serverfehler' } }
}

function load_form(path, state) {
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
      useLayoutEffect() {},
    }
    if (name === 'react/jsx-runtime') return {
      Fragment: 'Fragment', jsx: (type, props) => ({ type, props: props ?? {} }), jsxs: (type, props) => ({ type, props: props ?? {} }),
    }
    if (name.endsWith('/api')) return { ApiError, create_profile: async () => { throw new ApiError() }, update_profile: async () => { throw new ApiError() } }
    if (name.endsWith('/profiles')) return profile_rules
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
  if (node.type === type) return node
  const children = node.props?.children
  for (const child of Array.isArray(children) ? children : [children]) {
    const found = find(child, type)
    if (found) return found
  }
  return null
}

test('changing the name clears field errors from the last save in every profile form', async () => {
  const kind = { kind: 'transcode', fields: [{ key: 'bitrate', type: 'text', label: 'Bitrate' }] }
  const profile = { id: 'p', name: 'Name', kind: 'transcode', values: { bitrate: '10' }, can_edit: true }
  const noop = () => {}
  for (const mode of ['panel-create', 'panel-edit', 'editor-new', 'editor-edit']) {
    const state = { cursor: 0, values: [] }
    const panel = mode.startsWith('panel')
    const editing = mode.endsWith('edit')
    const forms = load_form(panel ? '../src/features/profiles/ProfilePanel.tsx' : '../src/features/workflow-editor/EditModuleProfile.tsx', state)
    const form = panel ? forms.ProfilePanel : forms.ModuleProfileForm
    const props = panel ? { module_type: { id: 'transcode', profiles: [kind] }, profile: editing ? profile : null, profiles: [], on_close: noop, on_changed: noop }
      : { kind, module_type_id: 'transcode', profiles: [], profile_id: editing ? 'p' : undefined,
        initial: { name: 'Name', values: { bitrate: '10' } }, on_cancel: noop, on_saved: noop, on_save: async () => { throw new ApiError() } }
    const render = () => { state.cursor = 0; return form(props) }
    let tree = render()
    if (panel && !editing) { find(tree, 'FormField').props.on_change('Name'); tree = render() }
    const action = find(tree, panel ? 'SlidePanel' : 'Toolbar').props.actions.find(item => item.label === (editing ? 'Speichern' : 'Anlegen'))
    assert.equal(action.disabled, false, mode)
    await action.on_click()
    await new Promise(resolve => setImmediate(resolve))
    tree = render()
    assert.equal(find(tree, 'ProfileForm').props.errors.bitrate, 'Serverfehler', mode)
    find(tree, 'FormField').props.on_change('Anderer Name')
    assert.deepEqual(find(render(), 'ProfileForm').props.errors, {}, mode)
  }
})
