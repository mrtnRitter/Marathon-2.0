import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import * as jsx_runtime from 'react/jsx-runtime'
import { transformWithOxc } from 'vite'
import { workflow_form_changed } from '../src/lib/workflow_form_changes.ts'

const retention_error = 'Die kürzere Asset-Aufbewahrung kann bereits abgeschlossene Einträge endgültig entfernen.'
class TestApiError extends Error {
  constructor(status, detail) { super(detail); this.status = status; this.detail = detail }
}

const workflow = {
  id: 'workflow-1', owner: null, access: 'edit', name: 'Rendern', description: 'Videodateien rendern',
  active: false, pausing: false, paused: false, shared: false, issues: [], version: 1,
  schedule: null, asset_counts: {}, asset_retention: { mode: 'days', days: 30 },
}

async function load_page(bindings) {
  const path = new URL('../src/pages/WorkflowsPage.tsx', import.meta.url)
  const source = readFileSync(path, 'utf8')
  const { code } = await transformWithOxc(source, path.pathname, { jsx: { runtime: 'automatic' } })
  const body = code.replace(/^import "[^"\n]+";\n/gm, '')
    .replace(/^import \{ ([^}]+) \} from "([^"]+)";\n/gm, (_, names, module) => {
      const members = names.split(', ').map(name => name.replace(' as ', ': ')).join(', ')
      return `const { ${members} } = require(${JSON.stringify(module)});\n`
    }).replace(/^export function WorkflowsPage/m, 'function WorkflowsPage')
  return new Function('require', `${body}\nreturn WorkflowsPage`)(module =>
    module === 'react/jsx-runtime' ? jsx_runtime : bindings[module] ?? {})
}

function find_all(node, predicate) {
  if (Array.isArray(node)) return node.flatMap(child => find_all(child, predicate))
  if (!node?.props) return []
  return [...(predicate(node) ? [node] : []), ...find_all(node.props.children, predicate)]
}

async function fixture(update_result = async () => workflow) {
  let cursor = 0
  const state = []
  const calls = []
  const notices = []
  const module_names = {
    '../components/DataTable': 'DataTable', '../components/EditLockNotice': 'EditLockNotice',
    '../components/ConfirmDialog': 'ConfirmDialog', '../components/FormField': 'FormField',
    '../components/AutoTextarea': 'AutoTextarea', '../components/Button': 'Button',
    '../components/PageHeader': 'PageHeader', '../components/SlidePanel': 'SlidePanel',
    '../components/ShareDialog': 'ShareDialog', '../components/StatusBadge': 'StatusBadge',
    '../components/IssueMark': 'IssueMark', '../components/StatusBar': 'StatusBar',
    '../components/StatusTabs': 'StatusTabs', '../features/workflows/ScheduleFields': 'ScheduleFields',
  }
  const api = {
    create_workflow: async input => { calls.push(['create', input]); return workflow },
    update_workflow: async (...args) => { calls.push(['update', ...args]); return update_result(...args) },
    get_workflows: () => [], delete_workflow: async () => {}, duplicate_workflow: async () => workflow,
    workflow_name_taken_detail: 'Ein Workflow mit diesem Namen existiert bereits',
    ApiError: TestApiError,
  }
  const react = {
    useState(initial) {
      const index = cursor++
      if (!(index in state)) state[index] = initial
      return [state[index], value => { state[index] = typeof value === 'function' ? value(state[index]) : value }]
    },
    useEffect() {}, useRef: current => ({ current }), useMemo: compute => compute(),
  }
  const bindings = {
    react,
    '../data/api': api,
    '../data/use_edit_lock': { use_edit_lock: () => ({ state: { status: 'held' }, token: 'lock-token', retry() {} }) },
    '../data/use_data': { use_data: () => ({ data: [workflow], reload() {} }) },
    '../components/Toast': { notify: message => notices.push(message) },
    '../lib/access': { access_label: () => '', has_access: () => true, owner_label: () => '' },
    '../lib/schedule': { schedule_error: () => null, schedule_label: () => '' },
    '../lib/format': { format_datetime: () => '' },
    '../lib/workflows': { name_taken: () => false, set_workflows_active: async () => {}, stop_workflows: async () => {} },
    '../lib/workflow_control': {
      can_pause_workflow: () => false, can_start_workflow: () => false, can_stop_workflow: () => false,
      open_asset_count: () => 0, stop_confirm_text: () => '', stop_panel_title: () => '',
      workflow_cancel_action_icon: 'close', workflow_cancel_action_label: 'Abbrechen',
      workflow_cancel_back_label: 'Zurück', workflow_cancel_confirm_label: () => 'Bestätigen',
    },
    '../lib/workflow_filter': { matches_workflow_filter: () => true, workflow_filter_items: () => [] },
    '../lib/workflow_form_changes': { workflow_form_changed },
    '../theme/status': { workflow_state_meta: () => ({}), asset_statuses: [] },
    'react-router-dom': { useNavigate: () => () => {}, useSearchParams: () => [new URLSearchParams()] },
  }
  const components = Object.fromEntries(Object.entries(module_names).map(([path, name]) => {
    const Component = function () {}
    Object.defineProperty(Component, 'name', { value: name })
    return [path, { [name]: Component }]
  }))
  Object.assign(bindings, components)
  const WorkflowsPage = await load_page(bindings)
  const render = () => { cursor = 0; return WorkflowsPage() }
  const find = (tree, type) => find_all(tree, node => node.type?.name === type)[0]
  const open_new = () => {
    find(render(), 'PageHeader').props.actions.find(action => action.label === 'Neu').on_click()
    return render()
  }
  const open_properties = () => {
    find(render(), 'DataTable').props.on_selection_change([workflow.id])
    find(render(), 'PageHeader').props.actions.find(action => action.label === 'Eigenschaften').on_click()
    return render()
  }
  return { render, find, calls, notices, open_new, open_properties, ApiError: TestApiError }
}

function property_panel(tree) {
  return find_all(tree, node => node.type?.name === 'SlidePanel' && node.props.title === 'Workflow-Eigenschaften')[0]
}

function retention_inputs(tree) {
  return find_all(tree, node => node.type === 'input' && node.props.name === 'asset-retention-mode')
}

function select_mode(tree, mode) {
  const input = retention_inputs(tree).find(node => node.props.value === mode)
  assert.ok(input, `Modus ${mode} ist vorhanden`)
  input.props.onChange({ target: { value: mode } })
}

test('Workflow-Typen und Eigenschaften bieten alle Aufbewahrungsmodi und validieren Tage', async () => {
  const types = readFileSync(new URL('../src/data/types.ts', import.meta.url), 'utf8')
  assert.match(types, /asset_retention:\s*AssetRetention/)
  assert.match(types, /confirm_asset_retention_shortening\?:\s*boolean/)
  const fresh = await fixture()
  let fresh_tree = fresh.open_new()
  assert.equal(retention_inputs(fresh_tree).find(input => input.props.value === 'default')?.props.checked, true)
  find_all(fresh_tree, node => node.type?.name === 'FormField' && node.props.spec.key === 'name')[0].props.on_change('Neuer Workflow')
  fresh_tree = fresh.render()
  find_all(fresh_tree, node => node.type?.name === 'SlidePanel' && node.props.title === 'Neuer Workflow')[0].props.actions.find(action => action.label === 'Speichern').on_click()
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(fresh.calls[0][1].asset_retention, { mode: 'default', days: null })

  const page = await fixture()
  let tree = page.open_properties()
  const retention = retention_inputs(tree)
  assert.deepEqual(retention.map(input => input.props.value), ['default', 'days', 'unlimited'])
  assert.equal(retention.find(input => input.props.value === 'days')?.props.checked, true)
  assert.equal(property_panel(tree).props.actions.find(action => action.label === 'Speichern').disabled, true)
  const labels = find_all(tree, node => node.type === 'label').map(node => Array.isArray(node.props.children) ? node.props.children.join('') : node.props.children)
  assert.ok(labels.some(label => label.includes('3 Monate (Standard)')))
  assert.ok(labels.some(label => label.includes('Benutzerdefiniert')))
  assert.ok(labels.some(label => label.includes('Unbegrenzt')))
  assert.equal(find_all(tree, node => node.type === 'input' && node.props.id === 'field-asset-retention-days').length, 1)
  select_mode(tree, 'default')
  tree = page.render()
  assert.equal(find_all(tree, node => node.type === 'input' && node.props.id === 'field-asset-retention-days').length, 0)
  select_mode(tree, 'days')
  tree = page.render()
  const days = find_all(tree, node => node.type === 'input' && node.props.id === 'field-asset-retention-days')[0]
  assert.equal(days.props.min, 1)
  assert.equal(days.props.max, 36500)
  for (const value of ['0', '1.5', '36501']) {
    days.props.onChange({ target: { value } })
    tree = page.render()
    assert.equal(property_panel(tree).props.actions.find(action => action.label === 'Speichern').disabled, true)
  }
  days.props.onChange({ target: { value: '1' } })
  tree = page.render()
  assert.equal(property_panel(tree).props.actions.find(action => action.label === 'Speichern').disabled, false)
  days.props.onChange({ target: { value: '36500' } })
  tree = page.render()
  assert.equal(property_panel(tree).props.actions.find(action => action.label === 'Speichern').disabled, false)
  select_mode(tree, 'unlimited')
  tree = page.render()
  assert.equal(find_all(tree, node => node.type === 'input' && node.props.id === 'field-asset-retention-days').length, 0)
})

test('Abbrechen der gezielten Löschbestätigung bewahrt Entwurf und Panelzustand', async () => {
  const page = await fixture(async () => { throw new page.ApiError(409, retention_error) })
  let tree = page.open_properties()
  select_mode(tree, 'default')
  tree = page.render()
  const panel = property_panel(tree)
  panel.props.actions.find(action => action.label === 'Speichern').on_click()
  await new Promise(resolve => setImmediate(resolve))
  tree = page.render()
  const confirmation = page.find(tree, 'ConfirmDialog')
  assert.ok(confirmation)
  confirmation.props.on_cancel()
  tree = page.render()
  assert.equal(page.find(tree, 'ConfirmDialog'), undefined)
  assert.equal(property_panel(tree).props.open, true)
  assert.equal(retention_inputs(tree).find(input => input.props.value === 'default').props.checked, true)
  assert.equal(page.calls.length, 1)
  assert.equal(page.calls[0][2].confirm_asset_retention_shortening, undefined)
  assert.equal(find_all(tree, node => node.type?.name === 'FormField' && node.props.spec.key === 'name')[0].props.value, 'Rendern')
})

test('Bestätigen sendet den ursprünglichen Entwurf genau einmal und andere 409 zeigen keinen Dialog', async () => {
  const page = await fixture(async (...args) => {
    if (page.calls.length === 1) throw new page.ApiError(409, retention_error)
    return workflow
  })
  let tree = page.open_properties()
  select_mode(tree, 'default')
  tree = page.render()
  property_panel(tree).props.actions.find(action => action.label === 'Speichern').on_click()
  await new Promise(resolve => setImmediate(resolve))
  tree = page.render()
  const confirmation = page.find(tree, 'ConfirmDialog')
  assert.ok(confirmation)
  find_all(tree, node => node.type?.name === 'FormField' && node.props.spec.key === 'name')[0].props.on_change('Bearbeiteter Zwischenstand')
  tree = page.render()
  const current_confirmation = page.find(tree, 'ConfirmDialog')
  current_confirmation.props.on_confirm()
  current_confirmation.props.on_confirm()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(page.calls.length, 2)
  assert.equal(page.calls[0][2].asset_retention.mode, 'default')
  assert.equal(page.calls[0][2].confirm_asset_retention_shortening, undefined)
  assert.equal(page.calls[1][2].asset_retention.mode, 'default')
  assert.equal(page.calls[1][2].confirm_asset_retention_shortening, true)
  assert.equal(page.calls[1][2].name, 'Rendern')

  const other = await fixture(async () => { throw new other.ApiError(409, 'Anderer Konflikt') })
  tree = other.open_properties()
  select_mode(tree, 'default')
  property_panel(other.render()).props.actions.find(action => action.label === 'Speichern').on_click()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(other.find(other.render(), 'ConfirmDialog'), undefined)
})
