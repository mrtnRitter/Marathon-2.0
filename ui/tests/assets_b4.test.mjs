import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'

const jsx = (type, props) => ({ type, props })
const asset = { id: 'asset-1', name: 'Test-Asset', workflow_id: 'workflow-1', status: 'pending' }
const react = {
  useState: initial => [typeof initial === 'function' ? initial() : initial, () => {}],
  useMemo: compute => compute(),
  useRef: current => ({ current }),
  useLayoutEffect() {},
  useTransition: () => [false, () => {}],
  useDeferredValue: value => value,
}

function load_component(path, dependencies = {}) {
  const name = path.split('/').at(-1).replace('.tsx', '')
  const source = transformSync(path, readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
    .replace(/export function /g, 'function ')
    .replace(/^import ["'][^"']+\.css["'];$/gm, '')
    .replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
      `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  return new Function('require', `${source}\nreturn ${name}`)(dependency => {
    if (dependency === 'react/jsx-runtime') return { jsx, jsxs: jsx }
    const component = dependency.split('/').at(-1)
    return dependencies[component] ?? { [component]: component }
  })
}

function find(node, matches) {
  if (Array.isArray(node)) return node.map(child => find(child, matches)).find(Boolean)
  if (!node?.props) return undefined
  return matches(node) ? node : find(node.props.children, matches)
}

const DataTable = load_component('../src/components/DataTable.tsx', { react })

function assert_asset_open(tree, navigations) {
  const table = find(tree, node => node.type === 'DataTable')
  const row = find(DataTable(table.props), node => node.type === 'tr' && node.props.onDoubleClick)
  const name = find(row, node => node.type === 'button' && node.props.className === 'list-name')
  assert.ok(name, 'Der Assetname ist ein list-name-Knopf')
  assert.equal(name.props.type, 'button')
  assert.equal(name.props.children, asset.name)
  const detail = `/assets/${asset.id}`
  let stopped = false
  const event = { stopPropagation() { stopped = true } }
  name.props.onClick(event)
  assert.equal(stopped, true, 'Der Namensklick darf nicht zur Zeile weiterlaufen')
  assert.deepEqual(navigations, [detail])
  stopped = false
  name.props.onDoubleClick(event)
  assert.equal(stopped, true, 'Der Namensdoppelklick darf nicht zur Zeile weiterlaufen')
  assert.deepEqual(navigations, [detail])
  row.props.onDoubleClick()
  assert.deepEqual(navigations, [detail, detail])
}

test('B4: Globale Assetliste und Workflow-Reiter öffnen das Detail per Name oder Zeile', () => {
  const navigations = []
  const AssetList = load_component('../src/features/assets/AssetList.tsx', {
    react,
    'react-router-dom': { useNavigate: () => id => navigations.push(id) },
    use_data: { use_data: () => ({ data: [asset] }) },
    asset_filter: { filter_assets: assets => assets },
    access: { has_access: () => false },
    format: { format_datetime: () => '', format_relative: () => '' },
    status: { asset_statuses: [asset.status], asset_status_meta: { pending: { label: 'Ausstehend' } } },
  })
  for (const props of [{ workflows: [{ id: asset.workflow_id }] }, { workflow_id: asset.workflow_id }]) {
    navigations.length = 0
    assert_asset_open(AssetList(props), navigations)
  }
})

test('B4: Die Assetliste der Modul-Aktivität öffnet das Detail per Name oder Zeile', () => {
  const navigations = []
  const ModuleActivityPanel = load_component('../src/features/workflow-editor/ModuleActivityPanel.tsx', {
    react: { ...react, useState: initial => react.useState(initial === 'jobs' ? 'assets' : initial) },
    'react-router-dom': { useNavigate: () => id => navigations.push(id) },
    use_data: { use_data: () => ({ data: { jobs: [], assets: [asset], workers: [], logs: [] } }) },
    use_connection: { use_server_connected: () => true },
    activity_rates: { default_activity_windows: { assets: 'start' }, activity_query: () => ({}), activity_window_options: [], rate_cell: () => '–' },
    format: { format_relative: () => '' },
    status: { asset_status_meta: { pending: { label: 'Ausstehend' } } },
  })
  const data = { module: { id: 'module-1', name: 'Modul', counters: { running: 0 } }, module_type: {} }
  assert_asset_open(ModuleActivityPanel({ workflow_id: asset.workflow_id, data }), navigations)
})

const expected_asset_actions = on_hold => [
  ['Nach oben', 'arrow-up'],
  ['Erneut verarbeiten', 'reprocess'],
  on_hold ? ['Freigeben', 'play'] : ['Anhalten', 'pause'],
  ['Abbrechen', 'jobs-cancel-red'],
  ['Entfernen', 'trash'],
]
const action_pairs = actions => actions.map(({ label, icon }) => [label, icon])

test('H2: Beide Assetlisten zeigen Anhalten oder Freigeben direkt vor dem roten Abbrechen-Symbol', () => {
  const AssetList = load_component('../src/features/assets/AssetList.tsx', {
    react,
    'react-router-dom': { useNavigate: () => () => {} },
    use_data: { use_data: () => ({ data: [asset] }) },
    asset_filter: { filter_assets: assets => assets },
    access: { has_access: access => access === 'owner' },
    status: { asset_statuses: [], asset_status_meta: { pending: { label: 'Ausstehend' }, on_hold: { label: 'Angehalten' } } },
  })
  const contexts = [
    { workflows: [{ id: asset.workflow_id, access: 'owner' }] },
    { workflow_id: asset.workflow_id, workflow_access: 'owner' },
  ]
  for (const context of contexts) {
    for (const initial_status of ['pending', 'on_hold']) {
      const toolbar = find(AssetList({ ...context, initial_status }), node => node.type === 'Toolbar')
      assert.deepEqual(action_pairs(toolbar.props.actions), [['Ansehen', 'eye'], ...expected_asset_actions(initial_status === 'on_hold')])
    }
  }
})

function render_asset_detail(status, loading = false, navigations = []) {
  const workflow = { id: asset.workflow_id, name: 'Test-Workflow', access: 'owner' }
  const data = status ? { ...asset, status, reports: [], messages: [] } : undefined
  const AssetDetailPage = load_component('../src/pages/AssetDetailPage.tsx', {
    react,
    'react-router-dom': { Link: 'Link', useParams: () => ({ asset_id: asset.id }), useNavigate: () => target => navigations.push(target) },
    use_data: { use_data: (_, [id]) => id === asset.id ? { data, loading } : { data: data && workflow } },
    access: { has_access: access => access === 'owner' },
    format: { format_datetime: () => '', format_metadata: () => [] },
    status: { asset_status_meta: { pending: {}, on_hold: {} } },
  })
  return find(AssetDetailPage(), node => node.type === 'PageHeader').props
}

test('H2: Das Asset-Detail beginnt mit Zurück und zeigt Abbrechen direkt nach Anhalten oder Freigeben', () => {
  for (const status of ['pending', 'on_hold']) {
    const navigations = []
    const { actions } = render_asset_detail(status, false, navigations)
    assert.deepEqual(action_pairs(actions), [['Zurück', 'arrow-left'], ...expected_asset_actions(status === 'on_hold')])
    actions[0].on_click()
    assert.deepEqual(navigations, [-1])
  }
})

test('H6: Im Asset-Detail fehlt der Pfad geladen, beim Laden und wenn das Asset nicht gefunden wird', () => {
  const states = [
    ['geladen', 'pending', false],
    ['lädt', undefined, true],
    ['nicht gefunden', undefined, false],
  ]
  const headers = states.map(([state, status, loading]) => [state, render_asset_detail(status, loading)])
  assert.deepEqual(headers.filter(([, { breadcrumb }]) => breadcrumb !== undefined).map(([state]) => state), [])
  for (const [state, { actions }] of headers) {
    assert.deepEqual(action_pairs(actions ?? []).slice(0, 1), [['Zurück', 'arrow-left']], state)
  }
})
