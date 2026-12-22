import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'
import { button_class_name } from '../src/lib/button.ts'
import * as worker_actions from '../src/lib/worker_actions.ts'
import { can_delete, can_start, can_stop_drain, can_stop_now, worker_action_message, worker_display_order, worker_display_status, worker_status_title, worker_stop_confirm_text, worker_toggle_action } from '../src/lib/worker_actions.ts'

const worker = (overrides = {}) => ({
  id: 'worker-1',
  name: 'Worker 1',
  status: 'ready',
  approved: true,
  online: true,
  available: true,
  availability_reason: '',
  running_jobs: 0,
  ...overrides,
})

test('can_start requires approval and stopped or draining status', () => {
  assert.equal(can_start(worker({ status: 'stopped' })), true)
  assert.equal(can_start(worker({ status: 'draining' })), true)
  assert.equal(can_start(worker({ status: 'ready' })), false)
  assert.equal(can_start(worker({ status: 'stopping' })), false)
  assert.equal(can_start(worker({ status: 'stopped', approved: false })), false)
})

test('can_stop_drain is available only for ready workers', () => {
  assert.equal(can_stop_drain(worker({ status: 'ready' })), true)
  for (const status of ['draining', 'stopping', 'stopped']) {
    assert.equal(can_stop_drain(worker({ status })), false)
  }
})

test('can_stop_now is available for ready or draining workers', () => {
  assert.equal(can_stop_now(worker({ status: 'ready' })), true)
  assert.equal(can_stop_now(worker({ status: 'draining' })), true)
  assert.equal(can_stop_now(worker({ status: 'stopping' })), false)
  assert.equal(can_stop_now(worker({ status: 'stopped' })), false)
})

test('can_delete excludes the server worker and workers with running jobs', () => {
  assert.equal(can_delete(worker()), true)
  assert.equal(can_delete(worker({ id: 'server-worker' })), false)
  assert.equal(can_delete(worker({ running_jobs: 1 })), false)
})

test('worker display status applies the required precedence', () => {
  assert.deepEqual(worker_display_order, ['pending_approval', 'offline', 'stopped', 'stopping', 'draining', 'unavailable', 'ready'])
  assert.equal(worker_display_status(worker({ approved: false, online: false })), 'pending_approval')
  assert.equal(worker_display_status(worker({ online: false, status: 'stopped' })), 'offline')
  assert.equal(worker_display_status(worker({ online: true }), false), 'offline')
  assert.equal(worker_display_status(worker({ status: 'ready', available: false })), 'unavailable')
  assert.equal(worker_display_status(worker({ status: 'ready', available: true })), 'ready')
  assert.equal(worker_display_status(worker({ status: 'draining', available: false })), 'draining')
})

test('worker status title explains only unavailable workers', () => {
  assert.equal(worker_status_title(worker({ status: 'ready', available: false, availability_reason: ' Zeitplan ' })), 'Zeitplan')
  assert.equal(worker_status_title(worker({ status: 'ready', available: false, availability_reason: '  ' })), 'nicht verfügbar')
  assert.equal(worker_status_title(worker({ status: 'ready', available: true, availability_reason: 'Grund' })), undefined)
  assert.equal(worker_status_title(worker({ status: 'draining', available: false, availability_reason: 'Grund' })), undefined)
})


test('worker_toggle_action switches ready workers to pause and all others to start', () => {
  assert.equal(worker_toggle_action(worker({ status: 'ready' })), 'pause')
  for (const status of ['draining', 'stopping', 'stopped']) {
    assert.equal(worker_toggle_action(worker({ status })), 'start')
  }
})

test('worker_stop_confirm_text uses singular and plural job wording', () => {
  assert.equal(worker_stop_confirm_text(1), '1 laufender Job wird sofort abgebrochen; das Asset kehrt zum letzten fertigen Ausgang zurück.')
  assert.equal(worker_stop_confirm_text(3), '3 laufende Jobs werden sofort abgebrochen; die Assets kehren zum letzten fertigen Ausgang zurück.')
})

test('worker_action_message uses singular and plural worker wording', () => {
  assert.equal(worker_action_message('start', 1), 'Worker gestartet')
  assert.equal(worker_action_message('start', 2), '2 Worker gestartet')
  assert.equal(worker_action_message('pause', 1), 'Worker nimmt keine neuen Jobs an')
  assert.equal(worker_action_message('pause', 3), '3 Worker nehmen keine neuen Jobs an')
  assert.equal(worker_action_message('stop', 1), 'Jobs werden abgebrochen')
  assert.equal(worker_action_message('stop', 4), 'Jobs werden abgebrochen')
})


const jsx = (type, props) => ({ type, props })

function load_component(path, dependencies) {
  const name = path.split('/').at(-1).replace('.tsx', '')
  const source = transformSync(path, readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
    .replace(/export function /g, 'function ')
    .replace(/^import ["'][^"']+\.css["'];$/gm, '')
    .replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
      `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  const require_mock = dependency => {
    if (dependency === 'react/jsx-runtime') return { jsx, jsxs: jsx }
    const component = dependency.split('/').at(-1)
    return dependencies[component] ?? { [component]: component }
  }
  return new Function('require', `${source}\nreturn ${name}`)(require_mock)
}

function find(node, matches) {
  if (Array.isArray(node)) return node.map(child => find(child, matches)).find(Boolean)
  if (!node?.props) return undefined
  return matches(node) ? node : find(node.props.children, matches)
}

function worker_page(role = 'admin') {
  const workers = [worker({ name: 'Erster Worker', skills: [], capabilities: [] }), worker({ id: 'worker-2', name: 'Zweiter Worker', skills: [], capabilities: [] })]
  const values = []
  let cursor = 0
  const react = {
    useState(initial) {
      const index = cursor++
      if (!(index in values)) values[index] = initial
      return [values[index], value => { values[index] = value }]
    },
    useEffect() {},
    useMemo: compute => compute(),
    useCallback: callback => callback,
  }
  const api = { get_client_info() {} }
  const WorkersPage = load_component('../src/pages/WorkersPage.tsx', {
    react, api, worker_actions,
    auth: { use_auth_user: () => ({ role }) },
    use_connection: { use_server_connected: () => true },
    use_data: { use_data: request => ({ data: request === api.get_client_info ? null : [workers, []] }) },
    status: { worker_display_meta: {} },
    skills: { shown_skills: skills => skills },
    worker_path_mappings: { platform_label: () => '', uses_path_mappings: () => false },
  })
  const render = () => { cursor = 0; return WorkersPage() }
  return { render, workers }
}

const table_in = tree => find(tree, node => node.type === 'DataTable').props
const panel_in = tree => find(tree, node => node.type === 'SlidePanel' && node.props.open)
const toolbar_in = tree => find(tree, node => node.type === 'PageHeader').props.actions

function header_buttons(tree) {
  const PageHeader = load_component('../src/components/PageHeader.tsx', {})
  const header = find(tree, node => node.type === 'PageHeader')
  const tools = find(PageHeader(header.props), node => node.props.className === 'page-header-tools')
  return tools.props.children.filter(Boolean).flatMap(node => {
    if (node.type === 'Toolbar') return node.props.actions
    assert.equal(node.type, 'Button')
    assert.equal(node.props.variant ?? 'normal', 'normal')
    return [node.props]
  }).map(({ label, icon }) => [label, icon])
}

test('H1–H3: Admins sehen die Worker-Hauptaktionen in der festgelegten Reihenfolge', () => {
  const { render, workers } = worker_page()
  const expected = [
    ['Client herunterladen', 'download'],
    ['Starten', 'play'],
    ['Jobs abbrechen', 'jobs-cancel-red'],
    ['Bearbeiten', 'pencil'],
    ['Version ausrollen', 'rocket'],
    ['Zulassen', 'check'],
    ['Entfernen', 'trash'],
  ]
  assert.deepEqual(header_buttons(render()), expected)
  table_in(render()).on_selection_change([workers[0].id])
  expected[1] = ['Keine neuen Jobs', 'jobs-drain']
  assert.deepEqual(header_buttons(render()), expected)
})

test('H4: Nutzer sehen in der Worker-Hauptleiste nur den normalen Client-Download', () => {
  const { render } = worker_page('user')
  assert.deepEqual(header_buttons(render()), [['Client herunterladen', 'download']])
})

test('B4: Der Namensknopf öffnet das Bearbeitungspanel ohne Zeilenauswahl', () => {
  const { render, workers } = worker_page()
  table_in(render()).on_selection_change([workers[0].id])
  const name = table_in(render()).columns.find(column => column.key === 'name').render(workers[1])
  assert.equal(name.type, 'button')
  assert.equal(name.props.className, 'list-name')
  let bubbles = true
  name.props.onClick({ stopPropagation() { bubbles = false } })
  if (bubbles) table_in(render()).on_selection_change([workers[1].id])
  assert.deepEqual(table_in(render()).selected, [workers[0].id])
  assert.equal(panel_in(render()).props.title, workers[1].name)
})

test('B4: Der Zeilen-Doppelklick öffnet dasselbe Panel wie Bearbeiten', () => {
  const { render, workers } = worker_page()
  const table = table_in(render())
  const DataTable = load_component('../src/components/DataTable.tsx', {
    react: {
      useState: initial => [initial, () => {}], useMemo: compute => compute(),
      useDeferredValue: value => value, useTransition: () => [false, () => {}],
    },
  })
  const row = find(DataTable({ ...table, columns: [] }), node => node.type === 'tr' && node.props.onDoubleClick)
  row.props.onClick()
  row.props.onDoubleClick()
  const by_row = panel_in(render()).props
  assert.equal(by_row.title, workers[0].name)
  by_row.on_close()
  toolbar_in(render()).find(action => action.label === 'Bearbeiten').on_click()
  const by_toolbar = panel_in(render()).props
  assert.equal(by_toolbar.title, by_row.title)
  assert.deepEqual(by_toolbar.actions.map(action => action.label), by_row.actions.map(action => action.label))
})

test('E46: Die Bestätigung Entfernen ist rot gefüllt und nicht orange', () => {
  const { render, workers } = worker_page()
  table_in(render()).on_selection_change([workers[0].id])
  toolbar_in(render()).find(action => action.label === 'Entfernen').on_click()
  const panel = panel_in(render())
  assert.equal(panel.props.title, 'Worker entfernen')
  const SlidePanel = load_component('../src/components/SlidePanel.tsx', { react: { useEffect() {} } })
  const Toolbar = load_component('../src/components/Toolbar.tsx', { Button: { Button: 'BaseButton' } })
  const Button = load_component('../src/components/Button.tsx', { button: { button_class_name } })
  const toolbar = find(SlidePanel(panel.props), node => node.type === 'Toolbar')
  const action = find(Toolbar(toolbar.props), node => node.props?.action?.label === 'Entfernen')
  const button = Button(action.type(action.props).props)
  assert.deepEqual(button.props.className.split(' '), ['button', 'danger'])
})

test('B4: Doppelklick auf die Auswahl öffnet kein Worker-Panel', () => {
  const { render } = worker_page()
  const DataTable = load_component('../src/components/DataTable.tsx', {
    react: {
      useState: initial => [initial, () => {}], useMemo: compute => compute(),
      useDeferredValue: value => value, useTransition: () => [false, () => {}],
    },
  })
  const row = find(DataTable({ ...table_in(render()), columns: [] }), node => node.type === 'tr' && node.props.onDoubleClick)
  const cell = find(row, node => node.type === 'td' && node.props.className === 'data-table-check')
  let stopped = false
  const event = { stopPropagation() { stopped = true } }
  cell.props.onDoubleClick?.(event)
  if (!stopped) row.props.onDoubleClick(event)
  assert.equal(panel_in(render()), undefined)
  row.props.onDoubleClick()
  assert.ok(panel_in(render()))
})
