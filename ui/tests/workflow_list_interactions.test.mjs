import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { transformWithOxc } from 'vite'
import * as jsx_runtime from 'react/jsx-runtime'
import { has_access } from '../src/lib/access.ts'
import { can_pause_workflow, can_start_workflow, can_stop_workflow, workflow_cancel_action_icon, workflow_cancel_action_label } from '../src/lib/workflow_control.ts'

async function load_component(path, bindings) {
  const source = readFileSync(new URL(`../src/${path}`, import.meta.url), 'utf8')
  const { code } = await transformWithOxc(source, path, { jsx: { runtime: 'automatic' } })
  const body = code.replace(/^import "[^"]+";\n/gm, '').replace(/^import \{ ([^}]+) \} from "([^"]+)";\n/gm, (_, names, module) => {
    const imports = names.split(', ').map(name => name.replace(' as ', ': ')).join(', ')
    return `const { ${imports} } = ${module === 'react/jsx-runtime' ? 'jsx_runtime' : 'bindings'};\n`
  }).replace(/^export function /gm, 'function ')
  const name = path.split('/').at(-1).replace('.tsx', '')
  return new Function('bindings', 'jsx_runtime', `${body}\nreturn ${name};`)(bindings, jsx_runtime)
}

function find_element(element, predicate) {
  if (Array.isArray(element)) return element.map(child => find_element(child, predicate)).find(Boolean)
  if (!element?.props) return undefined
  return predicate(element) ? element : find_element(element.props.children, predicate)
}

function dispatch(handler, ...path) {
  let stopped = false
  const event = { stopPropagation: () => { stopped = true } }
  for (const element of path) {
    element.props[handler]?.(event)
    if (stopped) break
  }
}

async function fixture() {
  const rows = [
    { id: 'selected', name: 'Erster', access: 'edit', asset_counts: {} },
    { id: 'clicked', name: 'Zweiter', access: 'edit', asset_counts: {} },
    { id: 'read', name: 'Lesbar', access: 'view', asset_counts: {} },
  ]
  const destinations = [], states = new Map()
  let state
  const noop = () => {}
  let state_index = 0
  const bindings = new Proxy({
    useState: initial => {
      const index = state_index++
      const values = state
      if (!(index in values)) values[index] = initial
      return [values[index], value => { values[index] = value }]
    },
    useEffect: noop,
    useRef: current => ({ current }),
    useMemo: compute => compute(),
    useDeferredValue: value => value,
    useTransition: () => [false, noop],
    useNavigate: () => path => destinations.push(path),
    useSearchParams: () => [new URLSearchParams()],
    use_server_connected: () => true,
    use_data: source => ({ data: source === 'get_dashboard' ? { workflows: rows, totals: {}, workers: [] } : rows, reload: noop }),
    use_edit_lock: () => ({ state: { status: 'held' }, token: 'test' }),
    has_access,
    matches_workflow_filter: () => true,
    workflow_filter_items: () => [],
    can_pause_workflow,
    can_start_workflow,
    can_stop_workflow,
    workflow_state_meta: noop,
    owner_label: noop,
    access_label: noop,
    asset_statuses: [],
    name_taken: () => false,
    schedule_error: () => null,
    stop_panel_title: () => 'Abbrechen',
    stop_confirm_text: noop,
    open_asset_count: () => 0,
    workflow_cancel_confirm_label: () => 'Bestätigen',
    workflow_cancel_action_icon,
    workflow_cancel_action_label,
  }, { get: (values, name) => values[name] ?? name })
  const render = (component, props) => {
    if (!states.has(component)) states.set(component, [])
    state = states.get(component)
    state_index = 0
    return component(props)
  }
  return { rows, destinations, bindings, render }
}

async function workflow_list() {
  const { rows, destinations, bindings, render } = await fixture()
  const WorkflowsPage = await load_component('pages/WorkflowsPage.tsx', bindings)
  const DataTable = await load_component('components/DataTable.tsx', bindings)
  const page = () => render(WorkflowsPage)
  const table_props = tree => find_element(tree, element => element.type === 'DataTable').props
  const properties_name = tree => find_element(tree, element => element.type === 'SlidePanel' && element.props.open && element.props.title === 'Workflow-Eigenschaften')
  const table_row = name => find_element(render(DataTable, table_props(page())), element => element.type === 'tr' &&
    find_element(element.props.children, child => child.props.children === name))
  return { rows, destinations, page, table_props, properties_name, table_row }
}

test('H0–H4 Workflow-Liste: Hauptmenü behält Reihenfolge und sperrt unpassende Aktionen', async () => {
  const { rows: [first, second, read_only], page, table_props } = await workflow_list()
  Object.assign(first, { access: 'owner', active: true })
  const actions = () => find_element(page(), element => element.type === 'PageHeader').props.actions
  const select = (...rows) => table_props(page()).on_selection_change(rows.map(row => row.id))
  const label_icons = () => actions().map(({ label, icon }) => [label, icon])
  const disabled_labels = () => actions().filter(action => action.disabled).map(action => action.label)
  const expected = [
    ['Neu', 'plus'], ['Öffnen', 'external-link'], ['Eigenschaften', 'settings'], ['Duplizieren', 'copy'],
    ['Teilen', 'users'], ['Starten', 'play'], ['Abbrechen', 'jobs-cancel-red'], ['Löschen', 'trash'],
  ]
  assert.deepEqual(label_icons(), expected)
  assert.deepEqual(disabled_labels(), expected.slice(1).map(([label]) => label))
  assert.deepEqual(actions().filter(action => action.primary).map(action => action.label), ['Neu'])
  assert.ok(!actions().find(action => action.label === 'Löschen').danger)

  select(first)
  const active_expected = expected.with(5, ['Pause', 'pause'])
  assert.deepEqual(label_icons(), active_expected)
  assert.deepEqual(disabled_labels(), [])

  select(second)
  assert.deepEqual(label_icons(), expected)
  assert.deepEqual(disabled_labels(), ['Teilen', 'Abbrechen', 'Löschen'])

  select(read_only)
  assert.deepEqual(label_icons(), expected)
  assert.deepEqual(disabled_labels(), ['Eigenschaften', 'Duplizieren', 'Teilen', 'Starten', 'Abbrechen', 'Löschen'])
})

test('B4 Workflow-Liste: Name öffnet die Eigenschaften der angeklickten statt der ausgewählten Zeile', async () => {
  const { rows, destinations, page, table_props, properties_name, table_row } = await workflow_list()
  table_props(page()).on_selection_change([rows[0].id])
  const row = table_row(rows[1].name)
  const name = find_element(row, element => element.type === 'button' && element.props.className === 'list-name')
  assert.ok(name, 'Bearbeitbarer Name ist ein nativer list-name-Knopf')
  dispatch('onClick', name, row)
  assert.deepEqual(table_props(page()).selected, [rows[0].id])
  assert.equal(find_element(properties_name(page()), element => element.type === 'FormField').props.value, rows[1].name)
  assert.deepEqual(destinations, [])
  const header = find_element(page(), element => element.type === 'PageHeader')
  header.props.actions.find(action => action.label === 'Eigenschaften').on_click()
  assert.equal(find_element(properties_name(page()), element => element.type === 'FormField').props.value, rows[0].name)
})

test('B4 Workflow-Liste: Name ohne Bearbeitungsrecht bleibt Text', async () => {
  const { rows, page, properties_name, table_row } = await workflow_list()
  const row = table_row(rows[2].name)
  assert.ok(find_element(row, element => element.type === 'strong' && element.props.children === rows[2].name))
  assert.equal(find_element(row, element => element.props.className === 'list-name'), undefined)
  assert.equal(properties_name(page()), undefined)
})

test('B4 Workflow-Liste: Doppelklick auf die Zeile öffnet den Workflow der Zeile', async () => {
  const { rows, destinations, table_row } = await workflow_list()
  dispatch('onDoubleClick', table_row(rows[1].name))
  assert.deepEqual(destinations, ['/workflows/clicked/modules'])
})

test('B4 Dashboard: Nur der Zeilendoppelklick öffnet den Workflow, nicht die Aktionen', async () => {
  const { rows, destinations, bindings, render } = await fixture()
  const DashboardPage = await load_component('pages/DashboardPage.tsx', bindings)
  const card = find_element(render(DashboardPage), element => element.type.name === 'WorkflowRow')
  const row = render(card.type, card.props)
  const name = find_element(row, element => element.type === 'strong' && element.props.children === rows[0].name)
  assert.ok(name)
  assert.equal(find_element(row, element => element.props.className === 'list-name'), undefined)
  dispatch('onClick', name, row)
  assert.deepEqual(destinations, [])
  const actions = find_element(row, element => element.props.className === 'dashboard-row-actions')
  const assets = find_element(actions, element => element.props.label === 'Assets')
  dispatch('onDoubleClick', assets, actions, row)
  assert.deepEqual(destinations, [])
  dispatch('onDoubleClick', row)
  assert.deepEqual(destinations, ['/workflows/selected/modules'])
})


test('H0: Abbruchbestätigung zeigt ein kontrastreiches X auf rotem Grund', async () => {
  const { page } = await workflow_list()
  const workflow_panel = find_element(page(), element => element.type === 'SlidePanel' && element.props.actions?.some(action => action.danger))
  const { bindings, render } = await fixture()
  const DashboardPage = await load_component('pages/DashboardPage.tsx', bindings)
  const card = find_element(render(DashboardPage), element => element.type.name === 'WorkflowRow')
  const dashboard_panel = find_element(render(card.type, card.props), element => element.type === 'SlidePanel')
  for (const panel of [workflow_panel, dashboard_panel]) {
    assert.equal(panel.props.actions.find(action => action.danger).icon, 'close')
  }
  const icons = readFileSync(new URL('../src/components/Icon.tsx', import.meta.url), 'utf8')
  assert.match(icons, /close: X/)
  assert.match(icons, /'jobs-cancel-red': X/)
})

test('B4: Doppelklick auf die Auswahl öffnet keinen Workflow', async () => {
  const { rows, destinations, table_row } = await workflow_list()
  const row = table_row(rows[1].name)
  const cell = find_element(row, element => element.type === 'td' && element.props.className === 'data-table-check')
  assert.ok(cell)
  dispatch('onDoubleClick', cell, row)
  assert.deepEqual(destinations, [])
  dispatch('onDoubleClick', row)
  assert.deepEqual(destinations, ['/workflows/clicked/modules'])
})


test('H0: Abbruchbestätigung im Workflow-Detail nutzt das weiße X', () => {
  const source = readFileSync(new URL('../src/pages/WorkflowDetailPage.tsx', import.meta.url), 'utf8')
  assert.match(source, /label: workflow_cancel_confirm_label\(1\), icon: 'close', danger: true/)
})


