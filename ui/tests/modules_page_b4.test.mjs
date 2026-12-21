import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import * as jsx_runtime from 'react/jsx-runtime'
import { transformSync } from 'rolldown/utils'
import * as module_filters from '../src/lib/module_filters.ts'
import * as module_presets from '../src/lib/module_presets.ts'
import { profile_share_label } from '../src/lib/profiles.ts'

const module_type = { id: 'test', name: 'Modul', settings: [], profiles: [{ kind: 'test', label: 'Profil' }] }
const preset = { id: 'preset', name: 'Testpreset', module_type_id: module_type.id, is_standard: false }
const profile = { id: 'profile', name: 'Testprofil', kind: 'test', shared: null }
const path = new URL('../src/pages/ModulesPage.tsx', import.meta.url)
const source = transformSync(path.pathname, readFileSync(path, 'utf8'), { jsx: { runtime: 'automatic' } }).code
  .replace(/^import "[^"\n]+";\n/gm, '')
  .replace(/^import \{([^}]+)\} from "([^"]+)";/gm, (_, members, dependency) =>
    `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  .replace('export function ModulesPage', 'function ModulesPage')
const load_page = new Function('require', `${source}\nreturn ModulesPage`)

function setup() {
  let cursor = 0
  const state = []
  const api = { get_module_types() {}, list_presets() {} }
  const use_data = load => ({ data: load === api.get_module_types ? [module_type] : load === api.list_presets ? [preset] : { [module_type.id]: [profile] } })
  const modules = {
    react: {
      useEffect() {}, useRef: current => ({ current }),
      useState(initial) {
        const index = cursor++
        if (!(index in state)) state[index] = initial
        return [state[index], value => { state[index] = value }]
      },
    },
    'react/jsx-runtime': jsx_runtime,
    '../data/api': api,
    '../data/auth': { use_auth_user: () => ({ id: 'admin', role: 'admin' }) },
    '../data/use_data': { use_data },
    '../lib/format': { format_datetime: () => '–' },
    '../lib/module_filters': module_filters,
    '../lib/module_presets': module_presets,
    '../lib/profiles': { profile_share_label },
  }
  const page = load_page(name => modules[name] ?? { [name.split('/').at(-1)]: name.split('/').at(-1) })
  return () => { cursor = 0; return page() }
}

function find(node, matches) {
  if (Array.isArray(node)) return node.map(child => find(child, matches)).find(Boolean)
  if (!node?.props) return undefined
  if (matches(node)) return node
  if (typeof node.type === 'function') return find(node.type(node.props), matches)
  return find(node.props.children, matches)
}

for (const [kind, entry, panel_type] of [['preset', preset, 'PresetPanel'], ['profile', profile, 'ProfilePanel']]) {
  test(`B4: ${kind} name click and row double-click open the same entry settings`, () => {
    const render = setup()
    const is_name = node => node.type === 'button' && node.props.children === entry.name
    const row_for = tree => find(tree, node => node.type === 'tr' && find(node, is_name))
    const panel_for = tree => find(tree, node => node.type === panel_type)

    const row = row_for(render())
    const name = find(row, is_name)
    assert.equal(name.props.className, 'list-name')
    let stopped = false
    name.props.onClick({ stopPropagation() { stopped = true } })
    assert.equal(stopped, true)
    const opened = panel_for(render())
    assert.equal(opened.props[kind], entry)
    assert.equal(opened.props.module_type, module_type)
    opened.props.on_close()
    assert.equal(panel_for(render()), undefined)

    row_for(render()).props.onDoubleClick()
    const reopened = panel_for(render())
    assert.equal(reopened.props[kind], opened.props[kind])
    assert.equal(reopened.props.module_type, opened.props.module_type)
  })
}

test('B4: Doppelklick auf Modulnamen, Teilen und Auswahl öffnet keine Zeile zusätzlich', () => {
  for (const entry of [preset, profile]) {
    const render = setup()
    const row = find(render(), node => node.type === 'tr' && find(node, child => child.type === 'button' && child.props.children === entry.name))
    const targets = [
      find(row, node => node.type === 'button' && node.props.children === entry.name),
      find(row, node => node.type === 'span' && find(node, child => child.props?.label === 'Teilen')),
      find(row, node => node.type === 'td' && node.props.className === 'data-table-check'),
    ]
    for (const target of targets) {
      assert.ok(target)
      let stopped = false
      const event = { stopPropagation() { stopped = true } }
      target.props.onDoubleClick?.(event)
      if (!stopped) row.props.onDoubleClick(event)
      assert.equal(stopped, true, `${entry.name}: Doppelklick muss vor der Zeile gestoppt werden`)
    }
  }
})
