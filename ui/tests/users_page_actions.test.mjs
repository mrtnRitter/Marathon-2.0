import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'
import { button_class_name } from '../src/lib/button.ts'
import { compare_users } from '../src/lib/user_names.ts'

const jsx = (type, props) => ({ type, props })
class TestApiError extends Error { constructor(detail) { super(detail); this.detail = detail } }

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

function find_nodes(node, matches, found = []) {
  if (Array.isArray(node)) {
    for (const child of node) find_nodes(child, matches, found)
  } else if (node?.props) {
    if (matches(node)) found.push(node)
    find_nodes(node.props.children, matches, found)
  }
  return found
}

function page_fixture(name, data, bindings = {}) {
  const values = []
  let cursor = 0
  const counters = { reloads: 0 }
  const Page = load_component(`../src/pages/${name}.tsx`, name, {
    react: {
      Fragment: 'Fragment', useMemo: compute => compute(),
      useState(initial) {
        const index = cursor++
        if (!(index in values)) values[index] = initial
        return [values[index], next => { values[index] = typeof next === 'function' ? next(values[index]) : next }]
      },
    },
    auth: { use_auth_user: () => ({ id: bindings.current_user_id ?? 'admin' }) },
    use_data: { use_data: () => ({ data, loading: false, error: null, reload() { counters.reloads++ } }) },
    users: {
      account_label: user => user.protected ? 'Server' : user.display_name.trim() || user.email,
      can_delete_users: records => records.length > 0 && records.every(user => !user.protected && user.id !== 'admin'),
    },
    user_names: { compare_users },
    format: { format_datetime: value => value },
    ...bindings,
  })
  return { render: () => { cursor = 0; return Page() }, counters }
}

const Button = load_component('../src/components/Button.tsx', 'Button', { button: { button_class_name } })
const children = node => node.props.children.flat().filter(child => child?.props)
const toolbar_actions = tree => path_to(tree, node => node.type === 'PageHeader')[0].props.actions
const account = (id, overrides = {}) => ({ id, email: `${id}@example.test`, display_name: id, role: 'user', protected: false, session_count: 0, locked_until: null, last_login_at: null, ...overrides })

function users_page(records = [account('user-1', { session_count: 1, locked_until: '2026-12-22' })], api = {}, current_user_id = 'admin') {
  return page_fixture('UsersPage', records, {
    api: { ApiError: TestApiError, async get_users() { return records }, async delete_user_sessions() {}, async unlock_user() {}, async update_user_role() {}, async delete_user() {}, ...api },
    Toast: { notify() {} },
    current_user_id,
  })
}

function select_all(tree) {
  const checkbox = find_nodes(tree, node => node.type === 'input' && node.props.type === 'checkbox')[0]
  checkbox.props.onChange()
}

function row_for(tree, id) {
  return path_to(tree, node => node.type === 'button' && node.props.className === 'list-name' && node.props.children === id)
    .find(node => node.type === 'tr')
}

function assert_toolbar(tree, expected) {
  const actions = toolbar_actions(tree)
  assert.deepEqual(actions.map(({ label, icon }) => [label, icon]), expected)
  for (const { danger, primary } of actions) {
    assert.ok(!danger, 'Leistenaktion darf nicht als Gefahr markiert sein')
    if (primary && actions[0].label !== 'Einladen') assert.ok(false, 'Nur Einladen darf hervorgehoben sein')
  }
}

function assert_icon_button({ props }, label, icon) {
  assert.deepEqual([props.label, props.icon, props.icon_only, props.size], [label, icon, true, 'sm'])
  const button = Button(props)
  assert.equal(button.props.title, label)
  assert.equal(button.props['aria-label'], label)
}

test('Nutzer-Leiste enthält fünf Aktionen und die Tabelle keine Status- oder Aktionsspalten', () => {
  const { render } = users_page()
  const tree = render()
  const expected = [['Einladen', 'plus'], ['Eigenschaften', 'settings'], ['Sperre aufheben', 'lock-open'], ['Abmelden', 'log-out'], ['Löschen', 'trash']]
  assert_toolbar(tree, expected)
  assert.equal(toolbar_actions(tree)[0].primary, true)
  const headings = find_nodes(tree, node => node.type === 'th').map(node => node.props.children)
  assert.deepEqual(headings.slice(1).map(value => Array.isArray(value) ? value[0] : value), ['Name', 'E-Mail', 'Rolle', 'Letzte Anmeldung', 'Sitzungen'])
  assert.equal(toolbar_actions(tree)[1].disabled, true)
  assert.equal(toolbar_actions(tree)[2].disabled, true)
  assert.equal(toolbar_actions(tree)[3].disabled, true)
  const lock = find_nodes(tree, node => node.type === 'span' && node.props.title === 'Gesperrt bis 2026-12-22')[0]
  assert.equal(find_nodes(lock, node => node.type === 'Icon' && node.props.name === 'lock').length, 1)
})

test('Rollenauswahl sperrt Server und eigenes Konto; fremde Rolle bleibt frei', () => {
  const records = [account('admin'), account('other'), account('emergency', { protected: true })]
  const tree = users_page(records).render()
  const roles = find_nodes(tree, node => node.type === 'select')
  const own_role = roles.find(node => node.props['aria-label'] === 'Rolle für admin')
  const other_role = roles.find(node => node.props['aria-label'] === 'Rolle für other')
  const server_role = roles.find(node => node.props['aria-label'] === 'Rolle für Server')
  assert.equal(own_role.props.disabled, true)
  assert.equal(own_role.props.title, 'Deine eigene Rolle kann nur ein anderer Admin oder das Konto „Server“ ändern')
  assert.equal(other_role.props.disabled, false)
  assert.equal(other_role.props.title, undefined)
  assert.equal(server_role.props.disabled, true)
  assert.equal(server_role.props.title, undefined)
})

test('Rollenauswahl sperrt während einer laufenden Rollenänderung', async () => {
  let release
  const gate = new Promise(resolve => { release = resolve })
  const { render } = users_page([account('other')], { async update_user_role() { await gate } })
  let tree = render()
  const role = find_nodes(tree, node => node.type === 'select')[0]
  role.props.onChange({ stopPropagation() {}, currentTarget: { value: 'admin' } })
  tree = render()
  assert.equal(find_nodes(tree, node => node.type === 'select')[0].props.disabled, true)
  release()
  await new Promise(resolve => setTimeout(resolve, 0))
})

test('Sperre aufheben wirkt nur auf ausgewählte gesperrte Konten und sperrt die Leiste währenddessen', async () => {
  const calls = []
  let release
  const gate = new Promise(resolve => { release = resolve })
  const records = [account('free'), account('locked', { locked_until: '2026-12-22' }), account('locked-2', { locked_until: '2026-12-23' })]
  const { render } = users_page(records, { async unlock_user(id) { calls.push(id); await gate } })
  let tree = render()
  assert.equal(toolbar_actions(tree)[2].disabled, true)
  row_for(tree, 'free').props.onClick()
  tree = render()
  assert.equal(toolbar_actions(tree)[2].disabled, true)
  row_for(tree, 'locked').props.onClick()
  tree = render()
  assert.equal(toolbar_actions(tree)[2].disabled, false)
  select_all(tree)
  tree = render()
  toolbar_actions(tree)[2].on_click()
  tree = render()
  assert.equal(toolbar_actions(tree)[2].disabled, true)
  assert.equal(toolbar_actions(tree)[3].disabled, true)
  assert.equal(toolbar_actions(tree)[4].disabled, true)
  release()
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.deepEqual(calls, ['locked', 'locked-2'])
  tree = render()
  assert.equal(find_nodes(tree, node => node.type === 'tr' && node.props.className === 'selected').length, records.length)
})

test('Klick auf Namen und Doppelklick auf Zeile öffnen das richtige Konto; Auswahl und Rollenklick öffnen nichts', () => {
  const records = [account('user-1'), account('user-2')]
  const { render } = users_page(records)
  let tree = render()
  const name = path_to(tree, node => node.type === 'button' && node.props.className === 'list-name' && node.props.children === 'user-1')[0]
  let stopped = false
  name.props.onClick({ stopPropagation() { stopped = true } })
  assert.equal(stopped, true)
  tree = render()
  assert.equal(path_to(tree, node => node.type === 'UserPanel')[0].props.user, records[0])
  assert.equal(row_for(tree, 'user-1').props.className, 'selected')

  const second = users_page(records)
  row_for(second.render(), 'user-2').props.onDoubleClick()
  tree = second.render()
  assert.equal(path_to(tree, node => node.type === 'UserPanel')[0].props.user, records[1])
  assert.equal(row_for(tree, 'user-2').props.className, 'selected')

  const interactive = users_page(records)
  tree = interactive.render()
  const check_cell = find_nodes(tree, node => node.type === 'td' && node.props.className === 'data-table-check')[1]
  check_cell.props.onDoubleClick({ stopPropagation() {} })
  const role = find_nodes(tree, node => node.type === 'select')[0]
  role.props.onDoubleClick({ stopPropagation() {} })
  assert.equal(path_to(interactive.render(), node => node.type === 'UserPanel')[0].props.user, null)
})

test('Eigenschaften öffnet das ausgewählte Konto und Einladen schließt es zuerst', () => {
  const { render } = users_page([account('user-1')])
  let tree = render()
  assert.equal(toolbar_actions(tree)[1].disabled, true)
  row_for(tree, 'user-1').props.onClick()
  tree = render()
  assert.equal(toolbar_actions(tree)[1].disabled, false)
  toolbar_actions(tree)[1].on_click()
  tree = render()
  assert.equal(path_to(tree, node => node.type === 'UserPanel')[0].props.user.id, 'user-1')
  assert.equal(path_to(tree, node => node.type === 'InvitePanel')[0].props.open, false)
  toolbar_actions(tree)[0].on_click()
  tree = render()
  assert.equal(path_to(tree, node => node.type === 'InvitePanel')[0].props.open, true)
  assert.equal(path_to(tree, node => node.type === 'UserPanel')[0].props.user, null)
})

test('Abmelden verarbeitet nur Konten mit Sitzungen und lädt nach Teilfehler neu', async () => {
  const calls = []
  const records = [account('none'), account('first', { session_count: 2 }), account('second', { session_count: 1 }), account('last', { session_count: 3 })]
  const { render, counters } = users_page(records, { async delete_user_sessions(id) { calls.push(id); if (id === 'second') throw new TestApiError('session failure') } })
  let tree = render()
  select_all(tree)
  tree = render()
  assert.equal(toolbar_actions(tree)[3].disabled, false)
  toolbar_actions(tree)[3].on_click()
  await new Promise(resolve => setTimeout(resolve, 0))
  tree = render()
  assert.deepEqual(calls, ['first', 'second'])
  assert.equal(counters.reloads, 1)
  assert.ok(find_nodes(tree, node => node.props?.className === 'users-error').some(node => node.props.children === 'session failure'))
  assert.equal(find_nodes(tree, node => node.type === 'tr' && node.props.className === 'selected').length, records.length)
})

test('Papierkorb-Leiste und -Zeile haben dieselben Symbole und die Leiste ist neutral', () => {
  const item = { id: 'item-1', type: 'workflow' }
  const tree = page_fixture('TrashPage', [item], { trash: { trash_purge_confirmation: () => '' } }).render()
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
  const tree = page_fixture('TrashPage', [item], { trash: { trash_purge_confirmation: () => '' } }).render()
  const [table] = path_to(tree, node => node.type === 'DataTable')
  const row = table.props.columns.find(column => column.key === 'actions').render(item)
  const action = children(row).find(button => button.props.label === 'Endgültig löschen')
  assert.equal(action.props.variant, 'danger')
  assert.ok(Button(action.props).props.className.split(' ').includes('button-danger-symbol'))
})


function user_panel_fixture(api = {}) {
  const hooks = []
  let cursor = 0
  const panel = load_component('../src/features/users/UserPanel.tsx', 'UserPanel', {
    react: {
      useRef(initial) {
        const index = cursor++
        if (!(index in hooks)) hooks[index] = { current: initial }
        return hooks[index]
      },
      useState(initial) {
        const index = cursor++
        if (!(index in hooks)) hooks[index] = initial
        return [hooks[index], next => { hooks[index] = typeof next === 'function' ? next(hooks[index]) : next }]
      },
      useEffect(effect, dependencies) {
        const index = cursor++
        const previous = hooks[index]
        if (previous && dependencies.every((value, item) => value === previous.dependencies[item])) return
        previous?.cleanup?.()
        hooks[index] = { dependencies, cleanup: effect() }
      },
    },
    api: {
      ApiError: TestApiError,
      async delete_user_session() {},
      async get_user_sessions() { return [] },
      async update_user() {},
      ...api,
    },
    format: { format_datetime: value => value },
    user_names: { name_error: name => name === 'Bad Name' ? 'Ungültiger Name' : '' },
    user_panel: {
      can_save_user: () => false,
      email_locked: user => user.id === 'test-dummy',
      last_active_text: () => 'vor 5 Min aktiv',
      name_locked: user => user.protected || user.id === 'test-dummy',
      panel_title: user => user.display_name || user.email,
      toggle_all: () => [],
      toggle_id: () => [],
      user_changes: () => ({}),
    },
    Button: { Button: 'Button' },
    FormField: { FormSection: 'FormSection' },
    SlidePanel: { SlidePanel: 'SlidePanel' },
  })
  return {
    render(user) {
      cursor = 0
      return panel({ user, on_close() {}, on_saved() {}, on_sessions_changed() {} })
    },
  }
}

const panel_user = (id, display_name, email) => ({
  id, display_name, email, role: 'user', protected: false,
  created_at: '2026-12-01T00:00:00Z', last_login_at: null, session_count: 0, locked_until: null,
})

test('Live-Neuladen ersetzt keine offenen Konto-Eingaben', () => {
  const fixture = user_panel_fixture()
  const first = panel_user('account-1', 'Ada Lovelace', 'ada@example.test')
  fixture.render(first)
  let tree = fixture.render(first)
  const name_input = find_nodes(tree, node => node.type === 'input' && node.props.id === 'user-panel-name')[0]
  const email_input = find_nodes(tree, node => node.type === 'input' && node.props.id === 'user-panel-email')[0]
  name_input.props.onChange({ target: { value: 'Draft Name' } })
  email_input.props.onChange({ target: { value: 'draft@example.test' } })

  tree = fixture.render(panel_user('account-1', 'Server Name', 'server@example.test'))
  assert.equal(find_nodes(tree, node => node.type === 'input' && node.props.id === 'user-panel-name')[0].props.value, 'Draft Name')
  assert.equal(find_nodes(tree, node => node.type === 'input' && node.props.id === 'user-panel-email')[0].props.value, 'draft@example.test')
})

test('verspätete Sitzungen eines vorherigen Kontos erscheinen nicht im offenen Panel', async () => {
  let release_old_sessions
  const fixture = user_panel_fixture({
    get_user_sessions(id) {
      if (id === 'account-1') return new Promise(resolve => { release_old_sessions = resolve })
      return Promise.resolve([{ id: 'new-session', device: 'Neuer Browser', user_agent: 'New UA', created_at: '2026-12-01T00:00:00Z', last_seen_at: '2026-12-01T00:00:00Z', expires_at: '2027-01-01T00:00:00Z', current: false }])
    },
  })
  const first = panel_user('account-1', 'Ada Lovelace', 'ada@example.test')
  const second = panel_user('account-2', 'Grace Hopper', 'grace@example.test')
  fixture.render(first)
  fixture.render(first)
  fixture.render(second)
  await new Promise(resolve => setTimeout(resolve, 0))
  let tree = fixture.render(second)
  assert.ok(find_nodes(tree, node => node.type === 'div' && Array.isArray(node.props.children) && node.props.children[0] === 'Neuer Browser').length)

  release_old_sessions([{ id: 'old-session', device: 'Alter Browser', user_agent: 'Old UA', created_at: '2026-11-01T00:00:00Z', last_seen_at: '2026-11-01T00:00:00Z', expires_at: '2026-12-01T00:00:00Z', current: false }])
  await new Promise(resolve => setTimeout(resolve, 0))
  tree = fixture.render(second)
  assert.equal(find_nodes(tree, node => node.type === 'div' && Array.isArray(node.props.children) && node.props.children[0] === 'Alter Browser').length, 0)
  assert.equal(find_nodes(tree, node => node.type === 'div' && Array.isArray(node.props.children) && node.props.children[0] === 'Neuer Browser').length, 1)
})

test('gesperrter Kontoname zeigt weder Fehlertext noch aria-invalid', () => {
  const fixture = user_panel_fixture()
  const locked_user = { ...panel_user('emergency', 'Bad Name', 'server@example.test'), protected: true }
  fixture.render(locked_user)
  const tree = fixture.render(locked_user)
  const name_input = find_nodes(tree, node => node.type === 'input' && node.props.id === 'user-panel-name')[0]
  assert.equal(name_input.props.disabled, true)
  assert.equal(name_input.props['aria-invalid'], undefined)
  assert.equal(find_nodes(tree, node => node.props?.className === 'form-field-error').length, 0)
  assert.equal(find_nodes(tree, node => node.type === 'input' && node.props.id === 'user-panel-email')[0].props.disabled, false)

  fixture.render(panel_user('test-dummy', 'Test Dummy', 'dummy@example.test'))
  const dummy_tree = fixture.render(panel_user('test-dummy', 'Test Dummy', 'dummy@example.test'))
  assert.equal(find_nodes(dummy_tree, node => node.type === 'input' && node.props.id === 'user-panel-name')[0].props.disabled, true)
  assert.equal(find_nodes(dummy_tree, node => node.type === 'input' && node.props.id === 'user-panel-email')[0].props.disabled, true)
})

test('Verbindungstabelle zeigt Aktivität in der Gerätezelle ohne Anmeldespalte', async () => {
  const session = {
    id: 'session-1', device: 'Langer Gerätetext', user_agent: 'Test user agent',
    created_at: '2026-12-01T00:00:00Z', last_seen_at: '2026-12-30T00:00:00Z',
    expires_at: '2027-01-01T00:00:00Z', current: true,
  }
  const fixture = user_panel_fixture({ async get_user_sessions() { return [session] } })
  fixture.render(panel_user('account-1', 'Ada Lovelace', 'ada@example.test'))
  await new Promise(resolve => setTimeout(resolve, 0))
  const tree = fixture.render(panel_user('account-1', 'Ada Lovelace', 'ada@example.test'))
  const headings = find_nodes(tree, node => node.type === 'th')
  assert.equal(headings.length, 2)
  assert.equal(headings[1].props.children, 'Gerät')
  const device_cell = find_nodes(tree, node => node.type === 'td' && node.props.className === 'user-panel-session-device')[0]
  assert.equal(device_cell.props.title, 'Test user agent')
  assert.ok(find_nodes(device_cell, node => node.type === 'div' && Array.isArray(node.props.children)
    && node.props.children.includes(' (diese Sitzung)')).length)
  assert.ok(find_nodes(device_cell, node => node.props?.className === 'user-panel-session-activity'
    && node.props.children === 'vor 5 Min aktiv').length)
  assert.equal(find_nodes(tree, node => node.type === 'th' && node.props.children === 'Angemeldet').length, 0)
})

test('Namenssortierung hält Konten ohne Namen unten und ordnet Namen mit E-Mail als Tie-Breaker', () => {
  const records = [
    account('berta', { display_name: 'Berta Beispiel', email: 'berta@example.com' }),
    account('anna-b', { display_name: 'anna muster', email: 'anna.b@example.com' }),
    account('anna-a', { display_name: 'anna muster', email: 'anna.a@example.com' }),
    account('server', { display_name: 'Server Account', email: 'server@example.com', protected: true }),
    account('unnamed', { display_name: '  ', email: 'aaa@example.com' }),
  ]
  const { render } = users_page(records)
  const ordered_rows = tree => {
    const body = find_nodes(tree, node => node.type === 'tbody')[0]
    return find_nodes(body, node => node.type === 'tr').map(row => {
      const name = find_nodes(row, node => node.type === 'button' && node.props.className === 'list-name')[0].props.children
      const cells = row.props.children.flat()
      return [name, cells[2].props.children]
    })
  }
  let tree = render()
  const name_header = find_nodes(tree, node => node.type === 'th')[1]
  name_header.props.onClick()
  tree = render()
  assert.deepEqual(ordered_rows(tree), [
    ['anna muster', 'anna.a@example.com'],
    ['anna muster', 'anna.b@example.com'],
    ['Berta Beispiel', 'berta@example.com'],
    ['Server', 'server@example.com'],
    ['aaa@example.com', 'aaa@example.com'],
  ])
  find_nodes(tree, node => node.type === 'th')[1].props.onClick()
  tree = render()
  assert.deepEqual(ordered_rows(tree), [
    ['Server', 'server@example.com'],
    ['Berta Beispiel', 'berta@example.com'],
    ['anna muster', 'anna.b@example.com'],
    ['anna muster', 'anna.a@example.com'],
    ['aaa@example.com', 'aaa@example.com'],
  ])
})
