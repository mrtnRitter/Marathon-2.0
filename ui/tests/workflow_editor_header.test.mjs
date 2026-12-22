import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import * as jsx_runtime from 'react/jsx-runtime'
import { transformSync } from 'rolldown/utils'
import { button_class_name } from '../src/lib/button.ts'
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
const Button = load_component('components/Button.tsx', 'Button', { ...jsx, '../lib/button': { button_class_name } })
const Toolbar = load_component('components/Toolbar.tsx', 'Toolbar', { ...jsx, './Button': { Button } })
const PageHeader = load_component('components/PageHeader.tsx', 'PageHeader', { ...jsx, './Toolbar': { Toolbar } })

function* descendants(node) {
  if (Array.isArray(node)) {
    for (const child of node) yield* descendants(child)
  } else if (node?.props) {
    yield node
    yield* descendants(typeof node.type === 'function' ? node.type(node.props) : node.props.children)
  }
}

function render_page({ active = false, loading = false } = {}) {
  const state = []
  let cursor = 0
  let mounting = true
  let starts = 0
  const api = { get_workflow() {}, get_workflow_graph() {}, get_module_types() {}, get_workers() {}, get_auth_me() {} }
  const WorkflowDetailPage = load_component('pages/WorkflowDetailPage.tsx', 'WorkflowDetailPage', {
    ...jsx,
    react: {
      useState(initial) {
        const index = cursor++
        if (!(index in state)) state[index] = initial
        return [state[index], value => { state[index] = value }]
      },
      useRef: current => ({ current }), useMemo: create => create(), useCallback: fn => fn,
      useEffect: run => { if (mounting) run() },
    },
    'react-router-dom': { useParams: () => ({ workflow_id: 'workflow' }), useLocation: () => ({}), useNavigate: () => {} },
    '../components/Button': { Button },
    '../components/PageHeader': { PageHeader },
    '../data/api': api,
    '../data/use_data': { use_data(load) {
      if (load === api.get_module_types) return { data: [], loading }
      if ([api.get_workers, api.get_auth_me].includes(load)) return {}
      return load.toString().includes('get_workflow_graph') ? { loading } : { data: { id: 'workflow', active, asset_counts: {} }, reload() {} }
    } },
    '../data/local_worker': { detect_local_worker: async () => ({ state: 'no_client' }) },
    '../lib/workflows': { set_workflows_active: async (_, active) => { if (active) starts++ } },
    '../lib/workflow_control': workflow_control,
    '../lib/workflow_view': { active_view() {}, workflow_view_tabs() {} },
    '../lib/access': { has_access: () => true },
    '../theme/status': { asset_statuses: [], workflow_state_meta() {} },
    '../lib/local_hints': { local_paths: () => [], workflow_hint() {}, start_choice: () => ({ kind: 'direct' }) },
    '../features/workflow-editor/WorkflowCanvas': { WorkflowCanvas: 'canvas-stub' },
    '../features/workflow-editor/ModuleNode': { LocalHintsContext: { Provider: 'context-stub' } },
  })
  const render = () => { cursor = 0; return [...descendants(WorkflowDetailPage())] }
  render()
  mounting = false
  const set_dirty = value => render().find(node => node.type === 'canvas-stub').props.on_dirty_change(value)
  const header = () => render().find(node => node.type === 'header')
  const action = label => [...descendants(header())].find(node => node.type === 'button' &&
    [...descendants(node)].some(child => child.type === 'span' && child.props.children === label))
  return { set_dirty, action, header, starts: () => starts }
}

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

test('editor header actions use matching groups and the same md button with visible text', () => {
  const page = render_page()
  const tree = page.header()
  const groups = [...descendants(tree)].filter(node => node.props.className === 'workflow-header-slot')
  assert.ok(groups[1].props.ref, 'save/discard portal mount')
  const buttons = [...descendants(groups[2])].filter(node => node.type === 'button')
  for (const label of ['Starten', 'Abbrechen']) assert.ok(buttons.some(button => [...descendants(button)].some(node => node.type === 'span' && node.props.children === label)), label)
  for (const button of buttons) assert.equal(button.props.className, button_class_name({ size: 'md' }))
  const canvas = read('features/workflow-editor/WorkflowCanvas.tsx')
  for (const label of ['Verwerfen', 'Speichern']) {
    const button = canvas.match(new RegExp(`<Button label="${label}"[^\\n]+`))?.[0]
    assert.ok(button)
    assert.doesNotMatch(button, /\bicon_only\b|\bsize="(?:sm|lg)"/)
  }
})
