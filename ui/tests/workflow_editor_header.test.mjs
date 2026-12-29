import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { discard_module, module_baseline, module_discard_changed } from '../src/features/workflow-editor/module_discard.ts'
import * as jsx_runtime from 'react/jsx-runtime'
import { transformSync } from 'rolldown/utils'
import { button_class_name } from '../src/lib/button.ts'
import { graph_changed } from '../src/features/workflow-editor/graph_changes.ts'
import * as workflow_control from '../src/lib/workflow_control.ts'

const read = path => readFileSync(new URL(`../src/${path}`, import.meta.url), 'utf8')

function load_component(path, name, modules) {
  const source = transformSync(path, read(path), { jsx: { runtime: 'automatic' } }).code
    .replace(/^import "[^"\n]+";\n/gm, '')
    .replace(/^import \{([^}]+)\} from "([^"]+)";/gm, (_, members, dependency) =>
      `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
    .replace(/^export function /gm, 'function ')
  return new Function('require', `${source}\nreturn ${name}`)(id => modules[id] ?? {})
}

const jsx = { 'react/jsx-runtime': jsx_runtime }
const Button = load_component('components/Button.tsx', 'Button', {
  ...jsx, '../lib/button': { button_class_name }, './Icon': { Icon: 'icon-stub' },
})
const ActionButton = load_component('components/Toolbar.tsx', 'Button', { ...jsx, './Button': { Button } })
const Toolbar = load_component('components/Toolbar.tsx', 'Toolbar', { ...jsx, './Button': { Button } })
const Tabs = load_component('components/Tabs.tsx', 'Tabs', jsx)
const PageHeader = load_component('components/PageHeader.tsx', 'PageHeader', { ...jsx, './Toolbar': { Toolbar } })

function* descendants(node) {
  if (Array.isArray(node)) {
    for (const child of node) yield* descendants(child)
  } else if (node?.props) {
    yield node
    yield* descendants(typeof node.type === 'function' ? node.type(node.props) : node.props.children)
  }
}

function render_page({ active = false, loading = false, missing = false, tab = 'modules', mode = 'monitor' } = {}) {
  const state = []
  let cursor = 0
  let mounting = true
  let memo_cursor = 0
  const memo_values = []
  const effect_cleanups = []
  let starts = 0
  let navigations = 0
  const notice_stats = { invalidations: 0, disposals: 0, unsubscribes: 0, tables: null, callback: null, fetchers: [], calls: [] }
  const api = { get_workflow() {}, get_workflow_graph() {}, get_module_types() {}, get_workers() {}, get_auth_me() {}, async post_workflow_notices(...args) { notice_stats.calls.push(args); return {} } }
  const WorkflowDetailPage = load_component('pages/WorkflowDetailPage.tsx', 'WorkflowDetailPage', {
    ...jsx,
    react: {
      useState(initial) {
        const index = cursor++
        if (!(index in state)) state[index] = initial
        return [state[index], value => { state[index] = value }]
      },
      useRef: current => ({ current }),
      useMemo(create, deps) {
        const index = memo_cursor++
        const previous = memo_values[index]
        if (!previous || deps.some((value, position) => !Object.is(value, previous.deps[position]))) memo_values[index] = { deps, value: create() }
        return memo_values[index].value
      },
      useCallback: fn => fn,
      useEffect: run => { if (mounting) { const cleanup = run(); if (typeof cleanup === 'function') effect_cleanups.push(cleanup) } },
    },
    'react-router-dom': { useParams: () => ({ workflow_id: 'workflow', tab }), useLocation: () => ({ state: { mode } }), useNavigate: () => () => { navigations++ } },
    '../components/Button': { Button },
    '../components/PageHeader': { PageHeader },
    '../components/Tabs': { Tabs },
    '../data/api': api,
    '../data/live': { subscribe_live(tables, callback) { notice_stats.tables = tables; notice_stats.callback = callback; return () => { notice_stats.unsubscribes++ } } },
    '../lib/module_notices': { create_module_notice_store(fetcher) {
      notice_stats.fetchers.push(fetcher)
      return { get: () => null, version: () => 0, subscribe: () => () => {}, invalidate() { notice_stats.invalidations++ }, dispose() { notice_stats.disposals++ } }
    } },
    '../data/use_data': { use_data(load) {
      if (load === api.get_module_types) return { data: [], loading }
      if ([api.get_workers, api.get_auth_me].includes(load)) return {}
      if (load.toString().includes('get_workflow_graph') || missing) return { loading }
      return { data: { id: 'workflow', name: 'Testworkflow', active, asset_counts: {} }, reload() {} }
    } },
    '../data/local_worker': { detect_local_worker: async () => ({ state: 'no_client' }) },
    '../lib/workflows': { set_workflows_active: async (_, active) => { if (active) starts++ } },
    '../lib/workflow_control': workflow_control,
    '../lib/workflow_view': { active_view() {}, editor_view(tab, mode) { return tab === 'assets' ? { visible: false, mode: 'monitor' } : { visible: true, mode } }, workflow_view_tabs: () => [{ id: 'assets', label: 'Assets' }] },
    '../lib/access': { has_access: () => true },
    '../theme/status': { asset_statuses: [], workflow_state_meta() {} },
    '../lib/local_hints': { local_paths: () => [], workflow_hint() {}, start_choice: () => ({ kind: 'direct' }) },
    '../features/workflow-editor/WorkflowCanvas': { WorkflowCanvas: 'canvas-stub' },
    '../features/workflow-editor/ModuleNode': { LocalHintsContext: { Provider: 'context-stub' } },
  })
  const render = () => { cursor = 0; memo_cursor = 0; return [...descendants(WorkflowDetailPage())] }
  render()
  mounting = false
  const set_dirty = value => render().find(node => node.type === 'canvas-stub').props.on_dirty_change(value)
  const set_mask_open = value => render().find(node => node.type === 'canvas-stub').props.on_profile_mask_open_change(value)
  const set_settings_open = value => render().find(node => node.type === 'canvas-stub').props.on_settings_open_change(value)
  const header = () => render().find(node => node.type === 'header')
  const header_wrapper = () => render().find(node => node.props.children?.type === PageHeader)
  const action = label => [...descendants(header())].find(node => node.type === 'button' &&
    [...descendants(node)].some(child => child.type === 'span' && child.props.children === label))
  return { set_dirty, set_mask_open, set_settings_open, action, header, header_wrapper, starts: () => starts, navigations: () => navigations,
    emit_live: () => notice_stats.callback?.(), cleanup: () => effect_cleanups.splice(0).forEach(cleanup => cleanup()), notice_stats }
}

test('H1 start prompt puts cancel left and every start action in the footer', () => {
  const source = read('pages/WorkflowDetailPage.tsx')
  const title_index = source.indexOf('title="Auf welchem Rechner starten?"')
  const actions_index = source.indexOf('actions={[', title_index)
  const actions_end = source.indexOf(']}>', actions_index)
  const body_end = source.indexOf('</SlidePanel>', actions_end)
  const actions = source.slice(actions_index, actions_end)
  const panel = source.slice(title_index, body_end)
  assert.ok(title_index >= 0 && actions_index > title_index && actions_end > actions_index && body_end > actions_end)
  const cancel_index = actions.indexOf("{ label: 'Abbrechen'")
  const here_index = actions.indexOf('start_prompt?.here')
  const bound_index = actions.indexOf('start_prompt?.bound')
  assert.ok(cancel_index >= 0 && here_index > cancel_index && bound_index > here_index)
  assert.doesNotMatch(panel, /<Button label={start_prompt\.here\.label}/)
})

function render_editor({ mode = 'edit', can_edit = true, actions_slot = {}, nodes = [], graph, initial_edges = [], module_types = [],
  module_outputs_fn = () => [], prune_connections_fn = connections => connections } = {}) {
  const state = []
  let cursor = 0
  let node_state = null
  let edge_state = null
  const set_node_state = value => { node_state = typeof value === 'function' ? value(node_state) : value }
  const set_edge_state = value => { edge_state = typeof value === 'function' ? value(edge_state) : value }
  const portals = new Map()
  const noop = () => {}
  const Provider = 'context-stub'
  const Editor = load_component('features/workflow-editor/WorkflowCanvas.tsx', 'Editor', {
    ...jsx,
    react: {
      memo: component => component,
      useState(initial) {
        const index = cursor++
        if (!(index in state)) state[index] = typeof initial === 'function' ? initial() : initial
        return [state[index], value => { state[index] = typeof value === 'function' ? value(state[index]) : value }]
      },
      useRef: current => ({ current }), useMemo: create => create(), useCallback: fn => fn,
      useContext: () => null, useSyncExternalStore: (_subscribe, get_snapshot) => get_snapshot(),
      useEffect: noop, useLayoutEffect: noop,
    },
    'react-dom': { createPortal: (content, slot) => { portals.set(slot, content); return null } },
    '@xyflow/react': {
      ReactFlow: 'flow-stub', BackgroundVariant: {}, SelectionMode: {},
      useNodesState: initial_nodes => {
        if (node_state === null) node_state = initial_nodes
        const apply_node_changes = changes => set_node_state(current => current.map(node => {
          const change = changes.find(item => item.id === node.id && item.type === 'position' && item.position)
          return change ? { ...node, position: change.position } : node
        }))
        return [node_state, set_node_state, apply_node_changes]
      }, useEdgesState: edges => { if (edge_state === null) edge_state = edges; return [edge_state, set_edge_state, noop] },
      useUpdateNodeInternals: () => noop, useReactFlow: () => ({}),
      useStoreApi: () => ({ getState: () => ({}) }), useStore: () => null,
    },
    './ModuleNode': { ModuleNode: 'module-stub', LocalHintsContext: {} },
    './ModuleSettingsPanel': { ModuleSettingsPanel: 'settings-stub' },
    './module_discard': { discard_module, module_baseline, module_discard_changed, update_inserted_baseline: () => {} },
    '../../lib/module_notices': { notice_hints: () => [] },
    '../../lib/module_settings': { has_setting_errors: () => false },
    '../../lib/module_outputs': { module_outputs: module_outputs_fn, prune_connections: prune_connections_fn },
    '../../lib/canvas_placement': {
      centered_viewport: () => ({}), centering_target_id: () => null,
      create_centering_scheduler: () => ({ set_target: noop, dispose: noop }),
      insert_position: () => ({ x: 0, y: 0 }), visible_area: () => ({ width: 0, height: 0 }),
    },
    '../../components/Toolbar': { Button: ActionButton },
    '../../lib/current_profile_refs': { create_palette_profile_updates: () => ({}) },
    '../../lib/presets': {},
    './editor_types': { EditorActionsContext: { Provider }, EditorModeContext: { Provider } },
    './graph_mapping': {
      to_nodes: () => nodes, to_edges: () => initial_edges, locked_ids: () => new Set(),
      to_graph_input: (base_version, graph_nodes, graph_edges) => ({
        base_version,
        modules: graph_nodes.map(node => ({
          id: node.data.module.id, type_id: node.data.module.type_id, name: node.data.module.name,
          description: node.data.module.description, position: node.position, settings: node.data.module.settings,
          locked: node.data.module.locked,
        })),
        connections: graph_edges.map(edge => ({ source_module_id: edge.source,
          source_output_id: edge.sourceHandle ?? '', target_module_id: edge.target })),
      }),
      lock_edges: edges => edges, view_nodes: nodes => nodes,
    },
    './connections': { edge_view: (_editing, edge) => edge, reconnectable_edge_ids: () => new Set() },
    './graph_changes': { graph_changed },
    './selection': { ignore_select_changes: () => false },
  })
  const render = (status, lock_token = status === 'held' ? 'test-token' : null) => {
    cursor = 0
    portals.clear()
    return Editor({ graph: graph ?? { workflow_id: 'workflow', version: 1, modules: nodes.map(node => node.data?.module).filter(Boolean), connections: [] }, module_types, mode, can_edit,
      lock_state: { status }, lock_token, header_slots: { actions: actions_slot } })
  }
  const make_dirty = () => {
    const flow = [...descendants(render('held'))].find(node => node.type === 'flow-stub')
    flow.props.onNodesChange([{ type: 'position', id: 'module', position: { x: 12, y: 20 } }])
  }
  return { render, make_dirty, actions: () => portals.get(actions_slot), settings_panel: () => [...descendants(render('held'))].find(node => node.type === 'settings-stub'), node_state: () => node_state, edge_state: () => edge_state }
}

const buttons = tree => [...descendants(tree)].filter(node => node.type === 'button')
const button_label = button => [...descendants(button)].find(node => node.type === 'span')?.props.children
const button_icon = button => [...descendants(button)].find(node => node.type === 'icon-stub')?.props.name

const ready = () => new Promise(resolve => setImmediate(resolve))

test('E34: dirty disables Starten and gives the reason, but not Pause', async () => {
  const page = render_page()
  const running = render_page({ active: true })
  await ready()
  page.set_dirty(true)
  const start = page.action('Starten')
  assert.equal(start.props.disabled, true)
  assert.equal(start.props.title, 'Erst speichern oder verwerfen')
  await start.props.onClick()
  assert.equal(page.starts(), 0)
  running.set_dirty(true)
  assert.equal(running.action('Pause').props.disabled, false)
  assert.equal(running.action('Pause').props.title, undefined)
})

test('E34: after clearing dirty, Starten uses the previous availability rules', async () => {
  const page = render_page()
  const loading = render_page({ loading: true })
  assert.equal(page.action('Starten').props.disabled, true)
  await ready()
  page.set_dirty(true)
  page.set_dirty(false)
  const start = page.action('Starten')
  assert.equal(start.props.disabled, false)
  assert.equal(start.props.title, undefined)
  assert.equal(loading.action('Starten').props.disabled, true)
  await start.props.onClick()
  assert.equal(page.starts(), 1)
})

test('H1: editor actions show text and symbols in order, with Save highlighted', () => {
  for (const active of [false, true]) {
    const page = render_page({ active, mode: 'edit' })
    const groups = [...descendants(page.header())].filter(node => node.props.className === 'workflow-header-slot')
    const editor = render_editor({ actions_slot: groups[1].props.ref })
    assert.ok(groups[1].props.ref, 'save/discard portal mount')
    editor.render('held')
    const actions = groups.flatMap(group => buttons(group === groups[1] ? editor.actions() : group))
    assert.deepEqual(actions.map(button_label), ['Speichern', 'Verwerfen', active ? 'Pause' : 'Starten', 'Abbrechen'])
    assert.deepEqual(actions.map(button_icon), ['save', 'undo', active ? 'pause' : 'play', 'jobs-cancel-red'])
    assert.equal(actions[0].props.className, button_class_name({ variant: 'primary', size: 'md' }))
    for (const button of actions.slice(1)) assert.equal(button.props.className, button_class_name({ size: 'md' }))
  }
})

test('H4: Save and Discard stay visible but disabled without an edit lock', () => {
  const editor = render_editor({ nodes: [{ id: 'module', position: { x: 0, y: 20 }, data: { module: {
    id: 'module', type_id: 'copy', name: 'Module', description: '', position: { x: 0, y: 20 }, settings: {}, locked: false,
  } } }] })
  const assert_disabled = (expected, state) => {
    const actions = buttons(editor.actions())
    assert.equal(actions.length, 2, state)
    for (const action of actions) assert.equal(action.props.disabled, expected, `${state}: ${button_label(action)}`)
  }
  for (const status of ['idle', 'acquiring', 'denied']) {
    editor.render(status)
    assert_disabled(true, status)
  }
  editor.render('held')
  assert_disabled(true, 'clean with lock')
  editor.make_dirty()
  editor.render('held')
  assert_disabled(false, 'dirty with lock')
  editor.render('lost')
  assert_disabled(true, 'dirty after lock loss')
  editor.render('held', null)
  assert_disabled(true, 'dirty without lock token')
})


test('E80: open module settings disable only the workflow actions and keep tabs usable', async () => {
  for (const active of [false, true]) {
    const page = render_page({ active, mode: 'edit' })
    await ready()
    page.set_settings_open(true)
    const action_labels = active ? ['Pause', 'Abbrechen'] : ['Starten', 'Abbrechen']
    for (const label of action_labels) {
      const action = page.action(label)
      assert.equal(action.props.disabled, true, label)
      assert.equal(action.props.title, 'Erst Moduleinstellungen schließen', label)
    }
    const tab = [...descendants(page.header())].find(node => node.props.role === 'tab')
    assert.notEqual(tab.props.disabled, true)
    tab.props.onClick()
    assert.equal(page.navigations(), 1)
  }
})


test('E80: open module settings disable Save and Discard with the required tooltip', () => {
  const selected_node = {
    id: 'module', selected: true,
    data: { module: { id: 'module', locked: false, settings: {} }, module_type: { settings: [] } },
  }
  const editor = render_editor({ nodes: [selected_node] })
  editor.make_dirty()
  editor.render('held')
  const actions = buttons(editor.actions())
  assert.deepEqual(actions.map(button_label), ['Speichern', 'Verwerfen'])
  for (const action of actions) {
    assert.equal(action.props.disabled, true, button_label(action))
    assert.equal(action.props.title, 'Erst Moduleinstellungen schließen', button_label(action))
  }
})

test('E81: clicking the free canvas closes read-only settings and clears the inspected module', () => {
  const locked_node = {
    id: 'locked', selected: false,
    data: { module: { id: 'locked', locked: true, settings: {} }, module_type: { settings: [] } },
  }
  const editor = render_editor({ nodes: [locked_node] })
  const flow = [...descendants(editor.render('held'))].find(node => node.type === 'flow-stub')
  flow.props.onNodeClick({}, locked_node)
  const panel = editor.settings_panel()
  assert.equal(panel.props.read_only, true)
  flow.props.onPaneClick()
  assert.equal(editor.settings_panel(), undefined)
  assert.deepEqual(editor.node_state().map(node => node.selected), [false])
})

test('discard preserves module connections when its restored settings keep the same outputs', () => {
  const baseline = { id: 'source', type_id: 'transcode', name: 'Saved', description: 'Saved description',
    position: { x: 10, y: 20 }, settings: { output: 'success', quality: 1 }, locked: false }
  const current = { ...baseline, name: 'Draft', settings: { output: 'success', quality: 2 } }
  const node = { id: current.id, selected: true, position: current.position,
    data: { module: current, module_type: { id: 'transcode', settings: [] } } }
  const edge = { id: 'source-success-target', source: 'source', sourceHandle: 'success', target: 'target', targetHandle: 'in' }
  const editor = render_editor({
    nodes: [node], graph: { workflow_id: 'workflow', version: 1, modules: [baseline], connections: [] }, initial_edges: [edge],
    module_outputs_fn: (_type, settings) => [{ id: settings.output }],
    prune_connections_fn: (connections, module_id, output_ids) => connections.filter(connection =>
      connection.source_module_id !== module_id || output_ids.includes(connection.source_output_id)),
  })
  const panel = editor.settings_panel()
  assert.equal(panel.props.can_discard, true)
  panel.props.on_discard()
  assert.deepEqual(editor.edge_state(), [edge])
  assert.deepEqual(editor.node_state()[0].data.module.settings, baseline.settings)
})

test('clicking the free canvas closes editable module settings in edit mode', () => {
  const node = { id: 'editable', selected: true,
    data: { module: { id: 'editable', locked: false, settings: {} }, module_type: { settings: [] } } }
  const editor = render_editor({ nodes: [node] })
  const flow = [...descendants(editor.render('held'))].find(item => item.type === 'flow-stub')
  assert.ok(editor.settings_panel())
  flow.props.onPaneClick()
  assert.equal(editor.settings_panel(), undefined)
  assert.deepEqual(editor.node_state().map(item => item.selected), [false])
})

test('H4: Save and Discard are absent without edit permission or outside Edit', () => {
  for (const options of [{ can_edit: false }, { mode: 'monitor' }]) {
    const editor = render_editor(options)
    editor.render('held')
    assert.deepEqual(buttons(editor.actions()), [])
  }
})

test('F23: the workflow header has no breadcrumb in any view or load state', () => {
  for (const options of [{ mode: 'edit' }, {}, { tab: 'assets' }, { missing: true, loading: true }, { missing: true }]) {
    const nodes = [...descendants(render_page(options).header())]
    assert.ok(nodes.some(node => node.type === 'h1'))
    assert.ok(!nodes.some(node => node.props.className === 'page-header-breadcrumb'))
  }
})

test('F13: the whole workflow header, including tabs and the action portal, is inert and dimmed until the mask closes', async () => {
  const page = render_page()
  await ready()
  page.set_mask_open(true)
  const wrapper = page.header_wrapper()
  assert.equal(wrapper.props.inert, true, 'native inert excludes descendants from pointer and keyboard interaction')
  assert.equal(wrapper.props['aria-disabled'], true, 'uses the existing global disabled opacity')
  const nodes = [...descendants(wrapper)]
  assert.ok(nodes.some(node => node.props.role === 'tab' && node.props.children.includes('Assets')))
  assert.ok(nodes.some(node => node.type === 'button' && [...descendants(node)].some(child => child.props.children === 'Starten')))
  assert.equal(nodes.filter(node => node.props.className === 'workflow-header-slot').length, 3)
  const canvas = read('features/workflow-editor/WorkflowCanvas.tsx')
  const panel = read('features/workflow-editor/ModuleSettingsPanel.tsx')
  const forwards_mask = /on_profile_mask_open_change=\{on_profile_mask_open_change\}/
  assert.match(canvas.match(/<MemoizedEditor [^\n]+/)[0], forwards_mask)
  const panel_calls = canvas.match(/<ModuleSettingsPanel [^\n]+/g)
  assert.equal(panel_calls.length, 2)
  for (const call of panel_calls) assert.match(call, forwards_mask)
  assert.match(panel.match(/<ModuleSettingsForm [^\n]+/)[0], forwards_mask)
  assert.match(panel, /const profile_mask_open = sidebar && page_valid && page\.kind !== 'module'/)
  assert.equal(page.starts(), 0)
  assert.equal(page.navigations(), 0)
  page.set_mask_open(false)
  assert.notEqual(page.header_wrapper().props.inert, true)
  assert.notEqual(page.header_wrapper().props['aria-disabled'], true)
  await page.action('Starten').props.onClick()
  const tab = [...descendants(page.header())].find(node => node.props.role === 'tab')
  tab.props.onClick()
  assert.equal(page.starts(), 1)
  assert.equal(page.navigations(), 1)
})


test('workflow detail invalidates notices on live events and disposes the store on unmount', async () => {
  const page = render_page()
  const stats = page.notice_stats
  assert.deepEqual(stats.tables, ['presets', 'profiles', 'object_shares'])
  const modules = [{ id: 'module', type_id: 'transcode', settings: {} }]
  const controller = new AbortController()
  await stats.fetchers[0](modules, controller.signal)
  assert.deepEqual(stats.calls, [['workflow', modules, { quiet: true, signal: controller.signal }]])

  page.emit_live()
  assert.equal(stats.invalidations, 1)
  page.cleanup()
  assert.equal(stats.unsubscribes, 1)
  assert.equal(stats.disposals, 1)
})
