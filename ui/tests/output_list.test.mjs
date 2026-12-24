import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { transformSync } from 'rolldown/utils'
import { open_output_after_change, output_profile_text, toggle_output } from '../src/lib/output_list.ts'

const reference = { id: 'p', revision: 1 }

test('toggle_output opens, switches and closes the single open output', () => {
  assert.equal(toggle_output(null, 'a'), 'a')
  assert.equal(toggle_output('a', 'b'), 'b')
  assert.equal(toggle_output('b', 'b'), null)
})

test('open_output_after_change tracks the row by id after a move or removal', () => {
  assert.equal(open_output_after_change('a', [{ id: 'b' }, { id: 'a' }]), 'a')
  assert.equal(open_output_after_change('a', [{ id: 'b' }, null, 'a', {}, { id: 1 }]), null)
  assert.equal(open_output_after_change(null, [{ id: 'a' }]), null)
})

test('output_profile_text resolves names and distinguishes missing and unknown profiles', () => {
  const refs = { p: { name: 'Referenzname' } }
  const profiles = [{ id: 'other', name: 'Anderes Profil' }, { id: 'p', revision: 2, name: 'Profilname' }]
  assert.deepEqual(output_profile_text(null, profiles, refs), { text: 'Kein Profil', dim: true })
  assert.deepEqual(output_profile_text(reference, profiles, refs), { text: 'Profilname', dim: false })
  assert.deepEqual(output_profile_text(reference, undefined, refs), { text: 'Referenzname', dim: false })
  assert.deepEqual(output_profile_text(reference, [profiles[0]], {}), { text: 'Profil unbekannt', dim: true })
})


const editor_css = readFileSync(new URL('../src/features/workflow-editor/editor.css', import.meta.url), 'utf8')

test('the output name stays unadorned on hover and focus and keeps its hover color', () => {
  const hover = editor_css.match(/\.module-output-toggle:hover:not\(:disabled\) \.module-output-name\s*\{([^}]+)\}/)?.[1] ?? ''
  assert.match(hover, /text-decoration:\s*none;/)
  assert.match(hover, /color:\s*var\(--text-strong\);/)
  assert.match(editor_css, /\.module-output-toggle:focus \.module-output-name\s*\{[^}]*text-decoration:\s*none;/)
})

test('the output separator spaces the name and profile by one space-2 token', () => {
  const separator = editor_css.match(/\.module-output-separator\s*\{([^}]+)\}/)?.[1] ?? ''
  const profile = editor_css.match(/\.module-output-profile\s*\{([^}]+)\}/)?.[1] ?? ''
  assert.match(separator, /margin-inline:\s*var\(--space-2\);/)
  assert.doesNotMatch(profile, /margin-inline-start\s*:/)
})


test('a non-expandable output has a static summary even with an open row id', () => {
  const path = '../src/features/workflow-editor/OutputList.tsx'
  const source = transformSync(path, readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
    .replace('export function OutputList', 'function OutputList')
    .replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
      `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  const jsx = (type, props) => ({ type, props })
  const require_mock = name => {
    if (name === 'react') return {
      useRef: current => ({ current }), useState: value => [value], useEffect() {}, useLayoutEffect() {},
    }
    if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx, Fragment: 'Fragment' }
    if (name.endsWith('/module_settings')) return { output_row_errors: () => ({ fields: {} }) }
    if (name.endsWith('/output_list')) return { output_profile_text, toggle_output }
    if (name.endsWith('/output_path')) return { pinned_container: () => null, output_path_label: () => '' }
    if (name.endsWith('/profiles')) return { column_profile_kind: () => 'encoder', profile_options: () => [] }
    return new Proxy({}, { get: (_, key) => String(key) })
  }
  const OutputList = new Function('require', `${source}\nreturn OutputList`)(require_mock)
  const props = {
    setting: { columns: [{ key: 'profile', type: 'profile' }] }, rows: [{ id: 'a', name: 'Master', profile: reference }],
    read_only: true, refs: { p: { name: 'Archivprofil' } }, on_open_row_change: () => assert.fail('static output opened'),
  }
  for (const open_row_id of [null, 'a']) {
    const list = OutputList({ ...props, open_row_id, expandable: false })
    const [ul] = list.props.children
    const [row] = ul.props.children
    const [head, detail] = row.props.children
    const [summary] = head.props.children
    assert.equal(summary.type, 'div')
    summary.props.onClick?.()
    for (const key of ['Enter', ' ']) summary.props.onKeyDown?.({ key })
    for (const key of ['onClick', 'onKeyDown', 'tabIndex', 'role', 'aria-expanded']) assert.equal(summary.props[key], undefined, key)
    const markup = JSON.stringify(row)
    assert.doesNotMatch(markup, /module-output-toggle|module-output-open|chevron-(right|down)/)
    assert.match(markup, /Master/)
    assert.match(markup, /Archivprofil/)
    assert.equal(Boolean(detail), false)
  }
  const changes = []
  const [ul] = OutputList({ ...props, open_row_id: null, on_open_row_change: id => changes.push(id) }).props.children
  const [head] = ul.props.children[0].props.children
  const [toggle] = head.props.children
  assert.equal(toggle.type, 'button')
  toggle.props.onClick()
  assert.deepEqual(changes, ['a'])
})
