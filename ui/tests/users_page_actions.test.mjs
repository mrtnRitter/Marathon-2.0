import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'
import { button_class_name } from '../src/lib/button.ts'

const jsx = (type, props) => ({ type, props })

function load_component(path, name, dependencies) {
  const source = transformSync(path, readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
    .replace(/export function /g, 'function ')
    .replace(/^import ["'][^"']+\.css["'];$/gm, '')
    .replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
      `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  return new Function('require', `${source}\nreturn ${name}`)(dependency => {
    if (dependency === 'react/jsx-runtime') return { Fragment: 'Fragment', jsx, jsxs: jsx }
    const key = dependency.split('/').at(-1)
    return dependencies[key] ?? { [key]: key }
  })
}

function path_to(node, matches) {
  if (Array.isArray(node)) return node.map(child => path_to(child, matches)).find(Boolean)
  if (!node?.props) return undefined
  if (matches(node)) return [node]
  const path = path_to(node.props.children, matches)
  return path && [...path, node]
}

function page_fixture(name, data, bindings = {}) {
  const values = []
  let cursor = 0
  const Page = load_component(`../src/pages/${name}.tsx`, name, {
    react: {
      Fragment: 'Fragment', useMemo: compute => compute(),
      useState(initial) {
        const index = cursor++
        if (!(index in values)) values[index] = initial
        return [values[index], next => { values[index] = typeof next === 'function' ? next(values[index]) : next }]
      },
    },
    auth: { use_auth_user: () => ({ id: 'admin' }) },
    use_data: { use_data: () => ({ data, reload() {} }) },
    users: { account_label: record => record.email, can_delete_users: records => records.length > 0 },
    format: { format_datetime: value => value },
    ...bindings,
  })
  return () => { cursor = 0; return Page() }
}

function users_page({ locked = true, api = {} } = {}) {
  const user = { id: 'user-1', email: 'user@example.test', role: 'user', session_count: 1, locked_until: locked ? '2026-12-22' : null }
  return page_fixture('UsersPage', [user], {
    api: { get_user_sessions: async () => [{ id: 'session-1' }], ...api },
    Toast: { notify() {} },
  })
}

function assert_stops_at_row(path, handler, label) {
  let stopped = false
  const event = { target: path[0], stopPropagation() { stopped = true } }
  for (const node of path) {
    if (node.type === 'tr') break
    node.props[handler]?.({ ...event, currentTarget: node })
    if (stopped) break
  }
  assert.ok(stopped, `${label}: ${handler} darf nicht zur Zeile gelangen`)
}

const Button = load_component('../src/components/Button.tsx', 'Button', { button: { button_class_name } })
const children = node => node.props.children.flat().filter(child => child?.props)
const action_path = (tree, label) => path_to(tree, node => node.type === 'Button' && node.props.label === label)

function assert_icon_button({ props }, label, icon) {
  assert.deepEqual([props.label, props.icon, props.icon_only, props.size], [label, icon, true, 'sm'])
  const button = Button(props)
  assert.equal(button.props.title, label)
  assert.equal(button.props['aria-label'], label)
}

test('Nutzer-Zeile zeigt die Symbolaktionen in Reihenfolge und ruft dieselben Handler auf', async () => {
  const calls = []
  const render = users_page({ api: {
    async delete_user_sessions(id) { calls.push(['delete_user_sessions', id]) },
    async unlock_user(id) { calls.push(['unlock_user', id]) },
    async delete_user(id) { calls.push(['delete_user', id]) },
  } })
  const actions = [['Alle abmelden', 'log-out'], ['Sperre aufheben', 'lock-open'], ['Löschen', 'trash']]
  for (const [tree, expected] of [[render(), actions], [users_page({ locked: false })(), [actions[0], actions[2]]]]) {
    const [group] = path_to(tree, node => node.props.className === 'users-actions')
    const buttons = children(group).map(child => path_to(child, node => node.type === 'Button')[0])
    assert.deepEqual(buttons.map(button => button.props.label), expected.map(([label]) => label))
    for (const [label, icon] of expected) {
      const path = action_path(tree, label)
      assert.ok(path.some(node => node.type === 'tr'))
      assert_icon_button(path[0], label, icon)
      assert_stops_at_row(path, 'onClick', label)
      assert_stops_at_row(path, 'onDoubleClick', label)
    }
  }

  const tree = render()
  for (const [label] of actions) action_path(tree, label)[0].props.on_click()
  assert.deepEqual(calls, [['delete_user_sessions', 'user-1'], ['unlock_user', 'user-1']])
  const [panel] = path_to(render(), node => node.type === 'SlidePanel')
  assert.equal(panel.props.open, true)
  const confirm = panel.props.actions.find(action => action.label === 'Löschen')
  assert.equal(confirm.danger, true)
  await confirm.on_click()
  assert.deepEqual(calls.at(-1), ['delete_user', 'user-1'])
})

test('Einzelne Sitzung behält den neutralen Textknopf ohne Zeilenklick', async () => {
  const render = users_page()
  path_to(render(), node => node.type === 'button' && node.props.children === 'Details')[0].props.onClick({ stopPropagation() {} })
  await Promise.resolve()
  const path = action_path(render(), 'Abmelden')
  assert.ok(path?.some(node => node.type === 'tr'))
  const { props } = path[0]
  assert.equal(props.size, 'sm')
  for (const key of ['icon_only', 'icon', 'variant']) assert.ok(!Object.hasOwn(props, key), `Abmelden: unerwartetes ${key}`)
  assert_stops_at_row(path, 'onClick', 'Abmelden')
  assert_stops_at_row(path, 'onDoubleClick', 'Abmelden')
})

function assert_toolbar(tree, expected) {
  const [header] = path_to(tree, node => node.type === 'PageHeader')
  assert.deepEqual(header.props.actions.map(({ label, icon }) => [label, icon]), expected)
  for (const { danger, primary } of header.props.actions) {
    assert.ok(!danger, 'Leistenaktion darf nicht als Gefahr markiert sein')
    assert.ok(!primary, 'Leistenaktion darf nicht hervorgehoben sein')
  }
}

test('Nutzer-Leiste zeigt Abmelden vor neutralem Löschen', () => {
  assert_toolbar(users_page()(), [['Alle abmelden', 'log-out'], ['Löschen', 'trash']])
})

test('Papierkorb-Leiste und -Zeile haben dieselben Symbole und die Leiste ist neutral', () => {
  const item = { id: 'item-1', type: 'workflow' }
  const tree = page_fixture('TrashPage', [item], { trash: { trash_purge_confirmation: () => '' } })()
  const [table] = path_to(tree, node => node.type === 'DataTable')
  const row = table.props.columns.find(column => column.key === 'actions').render(item)
  const expected = [['Wiederherstellen', 'restore'], ['Endgültig löschen', 'trash']]
  const buttons = children(row)
  assert.deepEqual(buttons.map(button => button.props.label), expected.map(([label]) => label))
  const [header] = path_to(tree, node => node.type === 'PageHeader')
  assert.deepEqual([header.props.actions.map(action => action.icon), buttons.map(button => button.props.icon)],
    [expected.map(([, icon]) => icon), expected.map(([, icon]) => icon)])
  for (const [index, [label, icon]] of expected.entries()) assert_icon_button(buttons[index], label, icon)
  assert_toolbar(tree, expected)
  const [panel] = path_to(tree, node => node.type === 'SlidePanel')
  assert.equal(panel.props.actions.find(action => action.label === 'Endgültig löschen').danger, true)
})

test('H0: Endgültig löschen zeigt in der Papierkorbzeile ein rotes Symbol', () => {
  const item = { id: 'item-1', type: 'workflow' }
  const tree = page_fixture('TrashPage', [item], { trash: { trash_purge_confirmation: () => '' } })()
  const [table] = path_to(tree, node => node.type === 'DataTable')
  const row = table.props.columns.find(column => column.key === 'actions').render(item)
  const action = children(row).find(button => button.props.label === 'Endgültig löschen')
  assert.equal(action.props.variant, 'danger')
  assert.ok(Button(action.props).props.className.split(' ').includes('button-danger-symbol'))
})
