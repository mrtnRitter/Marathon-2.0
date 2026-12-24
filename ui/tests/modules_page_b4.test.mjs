import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import * as jsx_runtime from 'react/jsx-runtime'
import { transformSync } from 'rolldown/utils'
import * as module_filters from '../src/lib/module_filters.ts'
import * as module_presets from '../src/lib/module_presets.ts'
import * as preset_logic from '../src/lib/presets.ts'
import { module_profile_refs, profile_share_label } from '../src/lib/profiles.ts'

const module_type = { id: 'test', name: 'Modul', settings: [], profiles: [{ kind: 'test', label: 'Profil' }] }
const preset = { id: 'preset', name: 'Testpreset', module_type_id: module_type.id, is_standard: false, can_edit: true, can_share: true, can_derive: true }
const profile = { id: 'profile', name: 'Testprofil', kind: 'test', shared: null, can_edit: true, can_share: true }
const path = new URL('../src/pages/ModulesPage.tsx', import.meta.url)
const source = transformSync(path.pathname, readFileSync(path, 'utf8'), { jsx: { runtime: 'automatic' } }).code
  .replace(/^import "[^"\n]+";\n/gm, '')
  .replace(/^import \{([^}]+)\} from "([^"]+)";/gm, (_, members, dependency) =>
    `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  .replace('export function ModulesPage', 'function ModulesPage')
const load_page = new Function('require', `${source}\nreturn ModulesPage`)

function setup({ role = 'admin', module_types = [module_type], presets = [preset], profiles = [profile], get_preset_shares } = {}) {
  let cursor = 0
  let unmounted = false
  let late_updates = 0
  const state = []
  const effects = []
  const api = { get_module_types() {}, list_presets() {}, get_preset_shares }
  const reload_counts = { modules: 0, presets: 0, profiles: 0 }
  const use_data = load => ({
    data: load === api.get_module_types ? module_types : load === api.list_presets ? presets : { [module_type.id]: profiles },
    reload() {
      if (load === api.get_module_types) reload_counts.modules++
      else if (load === api.list_presets) reload_counts.presets++
      else reload_counts.profiles++
    },
  })
  const modules = {
    react: {
      useEffect(run, deps) {
        const index = cursor++
        if (!get_preset_shares || (state[index] && deps.every((dep, i) => Object.is(dep, state[index].deps[i])))) return
        effects.push(() => {
          state[index]?.cleanup?.()
          state[index] = { deps, cleanup: run() }
        })
      },
      useRef(current) { const index = cursor++; return state[index] ??= { current } },
      useState(initial) {
        const index = cursor++
        if (!(index in state)) state[index] = initial
        return [state[index], value => {
          if (unmounted) late_updates++
          state[index] = typeof value === 'function' ? value(state[index]) : value
        }]
      },
    },
    'react/jsx-runtime': jsx_runtime,
    '../data/api': api,
    '../data/auth': { use_auth_user: () => ({ id: role, role }) },
    '../data/live': { subscribe_live: () => () => {} },
    '../data/use_data': { use_data },
    '../lib/format': { format_datetime: () => '–' },
    '../lib/module_filters': module_filters,
    '../lib/module_presets': module_presets,
    '../lib/presets': preset_logic,
    '../lib/profiles': { module_profile_refs, profile_share_label },
  }
  const page = load_page(name => modules[name] ?? { [name.split('/').at(-1)]: name.split('/').at(-1) })
  const render = () => {
    cursor = 0
    const tree = page()
    effects.splice(0).forEach(run => run())
    return tree
  }
  render.unmount = () => {
    unmounted = true
    state.forEach(slot => slot?.cleanup?.())
  }
  render.late_updates = () => late_updates
  render.reload_counts = reload_counts
  return render
}

function find(node, matches) {
  if (Array.isArray(node)) return node.map(child => find(child, matches)).find(Boolean)
  if (!node?.props) return undefined
  if (matches(node)) return node
  if (typeof node.type === 'function') return find(node.type(node.props), matches)
  return find(node.props.children, matches)
}

function find_all(node, matches) {
  if (Array.isArray(node)) return node.flatMap(child => find_all(child, matches))
  if (!node?.props) return []
  const found = matches(node) ? [node] : []
  const children = typeof node.type === 'function' ? node.type(node.props) : node.props.children
  return [...found, ...find_all(children, matches)]
}

for (const [kind, entry, panel_type] of [['preset', preset, 'PresetPanel'], ['profile', profile, 'ProfilePanel']]) {
  test(`B4: ${kind} name click and row double-click open the same entry settings`, () => {
    for (const role of ['admin', 'user']) {
      const render = setup({ role })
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
    }
  })
}

test('B4: Doppelklick auf Namen und Auswahl öffnet keine Zeile zusätzlich', () => {
  for (const entry of [preset, profile]) {
    const render = setup()
    const row = find(render(), node => node.type === 'tr' && find(node, child => child.type === 'button' && child.props.children === entry.name))
    const targets = [
      find(row, node => node.type === 'button' && node.props.children === entry.name),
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

test('Module: multiple selection shares together and deletes only editable non-standard entries', () => {
  const own = { ...preset, can_share: true }
  const standard = { ...preset, id: 'standard', name: 'Standard', is_standard: true, can_edit: false, can_share: true }
  const unshareable = { ...preset, id: 'unshareable', name: 'Nicht teilbar', can_share: false }
  const inaccessible = { ...preset, id: 'inaccessible', name: 'Nicht auswählbar', can_edit: false, can_share: false }
  const granted_profile = { ...profile, id: 'granted', name: 'Geteilt', can_edit: false, can_share: true }
  const render = setup({ role: 'user', presets: [own, standard, unshareable, inaccessible], profiles: [granted_profile] })
  const row_for = (tree, entry) => find(tree, node => node.type === 'tr' && find(node, child => child.type === 'button' && child.props.children === entry.name))
  const checkbox_for = (tree, entry, kind) => find(row_for(tree, entry), node => node.props['aria-label'] === `${kind} ${entry.name} auswählen`)
  const actions = () => find(render(), node => node.type === 'PageHeader').props.actions
  const share_action = () => actions().find(action => action.label === 'Teilen')
  const delete_action = () => actions().find(action => action.label === 'Löschen')

  for (const entry of [own, standard, unshareable, inaccessible, granted_profile]) {
    const row = row_for(render(), entry)
    assert.ok(row, entry.name)
    assert.equal(Boolean(find(row, node => node.props.type === 'checkbox')), entry !== inaccessible, entry.name)
    assert.equal(find(row, node => node.props.label === 'Teilen'), undefined, `${entry.name}: kein Zeilen-Teilen`)
  }
  assert.deepEqual(actions().map(action => action.label), ['Neues Preset', 'Neues Profil', 'Teilen', 'Löschen'])
  assert.equal(share_action().disabled, true)
  assert.equal(delete_action().disabled, true)

  checkbox_for(render(), standard, 'Preset').props.onChange({ currentTarget: { checked: true } })
  checkbox_for(render(), own, 'Preset').props.onChange({ currentTarget: { checked: true } })
  assert.equal(share_action().disabled, true, 'gemischte can_edit-Werte sperren Teilen')
  assert.equal(delete_action().disabled, false, 'ein eigenes Preset bleibt löschbar')
  delete_action().on_click()
  assert.equal(find(render(), node => node.type === 'ConfirmDialog')?.props.text,
    'Preset „Testpreset“ in den Papierkorb legen? Workflows behalten ihre Werte.')
  find(render(), node => node.type === 'ConfirmDialog').props.on_cancel()

  checkbox_for(render(), standard, 'Preset').props.onChange({ currentTarget: { checked: false } })
  checkbox_for(render(), own, 'Preset').props.onChange({ currentTarget: { checked: false } })
  checkbox_for(render(), own, 'Preset').props.onChange({ currentTarget: { checked: true } })
  assert.equal(share_action().disabled, false)
  checkbox_for(render(), unshareable, 'Preset').props.onChange({ currentTarget: { checked: true } })
  assert.equal(share_action().disabled, true, 'ein nicht teilbares Element sperrt Teilen')
  checkbox_for(render(), unshareable, 'Preset').props.onChange({ currentTarget: { checked: false } })
  checkbox_for(render(), own, 'Preset').props.onChange({ currentTarget: { checked: false } })
  checkbox_for(render(), standard, 'Preset').props.onChange({ currentTarget: { checked: true } })
  const profile_checkbox = checkbox_for(render(), granted_profile, 'Profil')
  profile_checkbox.props.onChange({ currentTarget: { checked: true } })
  assert.equal(share_action().disabled, false, 'nicht editierbare teilbare Auswahl kann geteilt werden')
  share_action().on_click()
  const dialog = find(render(), node => node.type === 'ShareDialog')
  assert.deepEqual(dialog?.props.objects, [
    { object_type: 'preset', object_id: standard.id },
    { object_type: 'profile', object_id: granted_profile.id },
  ])
  dialog.props.on_changed()
  assert.deepEqual(render.reload_counts, { modules: 0, presets: 1, profiles: 1 })
})

test('Module: new preset is visible but disabled without a basis, and can use a read-only row as its basis', () => {
  const shared = { ...preset, can_edit: false }
  const blocked = { ...shared, id: 'blocked', name: 'Gesperrt', can_derive: false }
  const blocked_render = setup({ role: 'user', presets: [blocked] })
  const render = setup({ role: 'user', presets: [shared] })
  const action = (render) => find(render(), node => node.type === 'PageHeader').props.actions.find(action => action.label === 'Neues Preset')
  const blocked_row = find(blocked_render(), node => node.type === 'tr' && find(node, child => child.type === 'button' && child.props.children === blocked.name))
  blocked_row.props.onClick()
  assert.equal(action(blocked_render).disabled, true)
  assert.equal(action(blocked_render).title, 'Aus diesem Preset darf kein neues Preset angelegt werden')
  assert.equal(action(render)?.disabled, true)
  const render_admin = setup()
  const admin_row = find(render_admin(), node => node.type === 'tr' && find(node, child => child.type === 'button' && child.props.children === preset.name))
  admin_row.props.onClick()
  assert.equal(action(render_admin)?.disabled, false)
  action(render_admin).on_click()
  assert.equal(find(render_admin(), node => node.type === 'PresetPanel')?.props.base_preset, null)
  const row = find(render(), node => node.type === 'tr' && find(node, child => child.type === 'button' && child.props.children === shared.name))
  row.props.onClick()
  assert.equal(action(render).disabled, false)
  action(render).on_click()
  const panel = find(render(), node => node.type === 'PresetPanel')
  assert.equal(panel?.props.preset, null)
  assert.equal(panel.props.base_preset, shared)
})


test('H4: Neues Profil bleibt ohne Profilarten oder gewählten Baustein sichtbar und gesperrt', () => {
  const { profiles, ...without_profiles } = module_type
  for (const role of ['admin', 'user']) {
    for (const module_types of [[without_profiles], [{ ...without_profiles, profiles: [] }], []]) {
      const render = setup({ role, module_types, profiles: [] })
      const tree = render()
      const selected = find(tree, node => node.props.className === 'modules-details')
      assert.equal(selected?.props['aria-label'], module_types[0]?.name)
      const { actions } = find(tree, node => node.type === 'PageHeader').props
      assert.deepEqual(actions.map(action => action.label), ['Neues Preset', 'Neues Profil', 'Teilen', 'Löschen'])
      assert.equal(actions[1].disabled, true)
    }
  }
})

test('H4: Neues Profil ist mit Profilarten aktiv und öffnet das Profilpanel', () => {
  for (const role of ['admin', 'user']) {
    const render = setup({ role })
    const { actions } = find(render(), node => node.type === 'PageHeader').props
    const action = actions.find(action => action.label === 'Neues Profil')
    assert.ok(action)
    assert.ok(!action.disabled)
    assert.equal(action.primary, true)
    assert.equal(action.icon, 'plus')
    action.on_click()
    const panel = find(render(), node => node.type === 'ProfilePanel')
    assert.equal(panel?.props.module_type, module_type)
    assert.equal(panel.props.profile, null)
  }
})

test('H0: Löschen in der Hauptmenüleiste ist keine Gefahr-Aktion', () => {
  const tree = setup()()
  const { actions } = find(tree, node => node.type === 'PageHeader').props
  const action = actions.find(action => action.label === 'Löschen')
  assert.ok(action)
  assert.equal(action.danger, undefined)
})


test('Module: a user sees share details and the sharing count only for their editable presets', async () => {
  const own = { ...preset, owner: { id: 'user' } }
  const foreign = { ...preset, id: 'foreign', name: 'Fremd', owner: { id: 'other' }, can_edit: false }
  const queried = []
  const pending = Promise.withResolvers()
  const render = setup({ role: 'user', presets: [own, foreign], profiles: [], get_preset_shares: id => {
    queried.push(id)
    return pending.promise
  } })
  const share_cell = (tree, entry) => find(tree, node => node.type === 'tr' &&
    find(node, child => child.type === 'button' && child.props.children === entry.name))?.props.children[3].props.children
  const tree = render()
  assert.deepEqual(queried, [own.id])
  assert.equal(share_cell(tree, own), 'Lade')
  assert.equal(share_cell(tree, foreign), '–')
  pending.resolve({ shares: [{ user_id: 'recipient' }] })
  await new Promise(resolve => setImmediate(resolve))
  const updated = render()
  assert.equal(share_cell(updated, own), '1 Nutzer')
  assert.equal(share_cell(updated, foreign), '–')
  const tabs = find(updated, node => node.type === 'StatusTabs')
  assert.equal(tabs.props.items.find(item => item.id === 'shared_by_me').count, 1)
  tabs.props.on_change('shared_by_me')
  const filtered = render()
  assert.equal(share_cell(filtered, own), '1 Nutzer')
  assert.equal(share_cell(filtered, foreign), undefined)
  assert.deepEqual(queried, [own.id])
})


test('Module: unmount aborts every pending share request and ignores late results', async () => {
  for (const fail of [false, true]) {
    const presets = [preset, { ...preset, id: 'second', name: 'Second preset' }]
    const requests = new Map()
    const render = setup({ presets, get_preset_shares: (id, signal) => {
      const pending = Promise.withResolvers()
      requests.set(id, { signal, pending })
      return pending.promise
    } })
    render()
    assert.deepEqual([...requests.keys()], presets.map(entry => entry.id))
    for (const { signal } of requests.values()) {
      assert.ok(signal instanceof AbortSignal)
      assert.equal(signal.aborted, false)
    }
    render.unmount()
    for (const { signal, pending } of requests.values()) {
      assert.equal(signal.aborted, true)
      // Simulate an endpoint that settles after cancellation.
      if (fail) pending.reject(new Error('late failure'))
      else pending.resolve({ shares: [] })
    }
    await new Promise(resolve => setImmediate(resolve))
    assert.equal(render.late_updates(), 0)
  }
})


test('Module: Preset- und Profiltabellen teilen Prozentbreiten und Text-Tooltips', () => {
  const multiple_profile_kinds = { ...module_type, profiles: [{ kind: 'a', label: 'Art A' }, { kind: 'b', label: 'Art B' }] }
  const tables = find_all(setup({
    module_types: [multiple_profile_kinds],
    presets: [{ ...preset, revision: 3, updated_at: '2026-02-03T04:05:06Z' }],
    profiles: [{ ...profile, kind: 'a', revision: 7, updated_at: '2026-03-04T05:06:07Z' }],
  })(), node => node.type === 'table' && node.props.className === 'data-table modules-table')
  const columns = table => find(table, node => node.type === 'colgroup').props.children.filter(Boolean).map(column => column.props.className ?? null)
  const preset_columns = columns(tables[0])
  const profile_columns = columns(tables[1])
  const stylesheet = readFileSync(new URL('../src/pages/ModulesPage.css', import.meta.url), 'utf8')
  const shared_stylesheet = readFileSync(new URL('../src/components/DataTable.css', import.meta.url), 'utf8')
  const column_width = name => {
    const width = stylesheet.match(new RegExp(`\\.${name}\\s*\\{[^}]*?width:\\s*([^;]+);`))
    assert.ok(width, `${name} benötigt eine feste Breite im Stylesheet`)
    return width[1]
  }

  assert.equal(tables.length, 2)
  assert.match(stylesheet, /\.modules-table\s*\{[^}]*table-layout:\s*fixed/)
  assert.match(stylesheet, /\.modules-table\s*\{[^}]*width:\s*calc\(100% - var\(--space-6\)\)/)
  assert.deepEqual(preset_columns, [
    'modules-column-selection', 'modules-column-name', 'modules-column-owner', 'modules-column-share', 'modules-column-revision', 'modules-column-updated',
  ])
  assert.deepEqual(profile_columns, [
    'modules-column-selection', 'modules-column-name-profile', 'modules-column-kind', 'modules-column-owner', 'modules-column-share', 'modules-column-revision', 'modules-column-updated',
  ])
  assert.equal(column_width('modules-column-selection'), 'var(--space-6)')
  assert.equal(column_width('modules-column-name'), '34%')
  assert.equal(column_width('modules-column-name-profile'), '20%')
  assert.equal(column_width('modules-column-kind'), '14%')
  assert.equal(column_width('modules-column-owner'), '18%')
  assert.equal(column_width('modules-column-share'), '14%')
  assert.equal(column_width('modules-column-revision'), '10%')
  assert.equal(column_width('modules-column-updated'), '24%')
  assert.match(stylesheet, /\.modules-table td\s*\{[^}]*text-overflow:\s*ellipsis/)
  assert.match(shared_stylesheet, /\.data-table td\s*\{[^}]*white-space:\s*nowrap/)
  assert.doesNotMatch(stylesheet, /overflow-wrap:\s*anywhere/)
  assert.match(stylesheet, /\.modules-table-name\s*\{[^}]*white-space:\s*nowrap/)
  assert.match(stylesheet, /\.modules-table-name \.list-name\s*\{[^}]*text-overflow:\s*ellipsis/)

  const preset_cells = find_all(tables[0], node => node.type === 'td')
  const profile_cells = find_all(tables[1], node => node.type === 'td')
  assert.equal(preset_cells[1].props.title, preset.name)
  assert.equal(preset_cells[2].props.title, preset_cells[2].props.children)
  assert.equal(preset_cells[3].props.title, preset_cells[3].props.children)
  assert.equal(profile_cells[1].props.title, profile.name)
  assert.equal(profile_cells[2].props.title, 'Art A')
  assert.equal(preset_cells[4].props.title, String(preset_cells[4].props.children))
  assert.equal(preset_cells[5].props.title, preset_cells[5].props.children)
  assert.equal(profile_cells[3].props.title, profile_cells[3].props.children)
  assert.equal(profile_cells[4].props.title, profile_cells[4].props.children)
  assert.equal(profile_cells[5].props.title, String(profile_cells[5].props.children))
  assert.equal(profile_cells[6].props.title, profile_cells[6].props.children)
})
