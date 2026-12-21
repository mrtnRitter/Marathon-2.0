import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'

const path = '../src/pages/UsersPage.tsx'
const jsx = (type, props) => ({ type, props })
const source = transformSync(path, readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
  .replace(/export function /g, 'function ')
  .replace(/^import ["'][^"']+\.css["'];$/gm, '')
  .replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
    `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)

function path_to(node, matches) {
  if (Array.isArray(node)) return node.map(child => path_to(child, matches)).find(Boolean)
  if (!node?.props) return undefined
  if (matches(node)) return [node]
  const path = path_to(node.props.children, matches)
  return path && [...path, node]
}

function users_page() {
  const user = { id: 'user-1', email: 'user@example.test', role: 'user', session_count: 1, locked_until: '2026-12-22' }
  const values = []
  let cursor = 0
  const dependencies = {
    react: {
      Fragment: 'Fragment', useMemo: compute => compute(),
      useState(initial) {
        const index = cursor++
        if (!(index in values)) values[index] = initial
        return [values[index], next => { values[index] = typeof next === 'function' ? next(values[index]) : next }]
      },
    },
    'react/jsx-runtime': { Fragment: 'Fragment', jsx, jsxs: jsx },
    api: { get_user_sessions: async () => [{ id: 'session-1' }] },
    auth: { use_auth_user: () => ({ id: 'admin' }) },
    use_data: { use_data: () => ({ data: [user] }) },
    users: { account_label: record => record.email, can_delete_users: () => false },
    format: { format_datetime: value => value },
  }
  const UsersPage = new Function('require', `${source}\nreturn UsersPage`)(dependency => {
    const key = dependency === 'react/jsx-runtime' ? dependency : dependency.split('/').at(-1)
    return dependencies[key] ?? { [key]: key }
  })
  return () => { cursor = 0; return UsersPage() }
}

function assert_stops_at_row(path, handler, label) {
  let stopped = false
  const event = { stopPropagation() { stopped = true } }
  for (const { type, props } of path) {
    if (type === 'tr') break
    props[handler]?.(event)
    if (stopped) break
  }
  assert.ok(stopped, `${label}: ${handler} darf nicht zur Zeile gelangen`)
}

test('Neutrale Textknöpfe stoppen beide Klickereignisse vor der Zeile', async () => {
  const render = users_page()
  path_to(render(), node => node.type === 'button' && node.props.children === 'Details')[0].props.onClick({ stopPropagation() {} })
  await Promise.resolve()
  const tree = render()
  for (const label of ['Alle abmelden', 'Sperre aufheben', 'Löschen', 'Abmelden']) {
    const path = path_to(tree, node => node.type === 'Button' && node.props.label === label)
    assert.ok(path?.some(node => node.type === 'tr'), `${label}: Zeilenaktion fehlt`)
    const { props } = path[0]
    assert.equal(props.size, 'sm')
    for (const key of ['icon_only', 'icon', 'variant']) assert.ok(!Object.hasOwn(props, key), `${label}: unerwartetes ${key}`)
    assert_stops_at_row(path, 'onClick', label)
    assert_stops_at_row(path, 'onDoubleClick', label)
  }
})


test('Papierkorb-Zeilen behalten Wiederherstellen- und Löschsymbol', () => {
  const trash = readFileSync(new URL('../src/pages/TrashPage.tsx', import.meta.url), 'utf8')
  assert.match(trash, /<Button label="Wiederherstellen" icon="restore" icon_only size="sm"/)
  assert.match(trash, /<Button label="Endgültig löschen" icon="delete-forever" icon_only size="sm"/)
})
