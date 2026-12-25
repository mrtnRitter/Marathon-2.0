import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import * as jsx_runtime from 'react/jsx-runtime'
import { transformSync } from 'rolldown/utils'
import * as module_filters from '../src/lib/module_filters.ts'
import * as module_presets from '../src/lib/module_presets.ts'
import * as module_tables from '../src/lib/module_tables.ts'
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
    '../lib/module_tables': module_tables,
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
  assert.equal(share_action().disabled, false, 'teilbare Einträge werden unabhängig von can_edit gemeinsam geteilt')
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

test('R5: Klick und Doppelklick auf eine Zeile wählen seitenweit genau diese Zeile', () => {
  const second = { ...preset, id: 'second', name: 'Zweites Preset' }
  const inaccessible = { ...preset, id: 'inaccessible', name: 'Nicht auswählbar', can_edit: false, can_share: false }
  const render = setup({ role: 'user', presets: [preset, second, inaccessible], profiles: [profile] })
  const row_for = (tree, entry) => find(tree, node => node.type === 'tr' && find(node, child => child.type === 'button' && child.props.children === entry.name))
  const checkbox_for = (entry, kind) => find(row_for(render(), entry), node => node.props['aria-label'] === `${kind} ${entry.name} auswählen`)
  const selected_names = () => {
    const tree = render()
    return [preset, second, inaccessible, profile].filter(entry => row_for(tree, entry).props.className === 'selected').map(entry => entry.name)
  }

  checkbox_for(preset, 'Preset').props.onChange({ currentTarget: { checked: true } })
  checkbox_for(second, 'Preset').props.onChange({ currentTarget: { checked: true } })
  checkbox_for(profile, 'Profil').props.onChange({ currentTarget: { checked: true } })
  assert.deepEqual(selected_names(), [preset.name, second.name, profile.name], 'Checkboxen erweitern die Auswahl')

  row_for(render(), second).props.onClick()
  assert.deepEqual(selected_names(), [second.name])

  checkbox_for(preset, 'Preset').props.onChange({ currentTarget: { checked: true } })
  row_for(render(), profile).props.onClick()
  assert.deepEqual(selected_names(), [profile.name])

  row_for(render(), preset).props.onDoubleClick()
  assert.deepEqual(selected_names(), [preset.name])
  assert.equal(find(render(), node => node.type === 'PresetPanel')?.props.preset, preset)
  find(render(), node => node.type === 'PresetPanel').props.on_close()

  checkbox_for(profile, 'Profil').props.onChange({ currentTarget: { checked: true } })
  row_for(render(), inaccessible).props.onClick()
  assert.deepEqual(selected_names(), [], 'nicht auswählbare Zeile leert die Auswahl')

  row_for(render(), profile).props.onDoubleClick()
  assert.deepEqual(selected_names(), [profile.name])
  assert.equal(find(render(), node => node.type === 'ProfilePanel')?.props.profile, profile)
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



test('Module: Preset- und Profiltabellen teilen Spaltenbreiten nach dem längsten Inhalt', () => {
  const table_widths = options => find_all(setup(options)(), node => node.type === 'table').map(table =>
    find(table, node => node.type === 'colgroup').props.children.flat().filter(Boolean).map(column => column.props.style?.width ?? null))
  const short_tables = table_widths({ presets: [{ ...preset, revision: 1 }], profiles: [{ ...profile, revision: 2 }] })
  const long_tables = table_widths({ presets: [{ ...preset, revision: 1 }], profiles: [{ ...profile, revision: 1234567890123 }] })

  for (const [preset_widths, profile_widths] of [short_tables, long_tables]) {
    assert.deepEqual(profile_widths, preset_widths)
    assert.deepEqual(preset_widths.slice(0, 2), [null, null])
    assert.equal(preset_widths.length, 6)
    assert.ok(preset_widths.slice(2).reduce((sum, width) => sum + parseFloat(width), 0) < 100)
  }
  assert.ok(parseFloat(long_tables[0][4]) > parseFloat(short_tables[0][4]))

  // Headers set the minimum: 'Name' 4, 'Besitzer' 8, 'Freigabe' 8, 'Stand' 5; the date sets 16; plus padding per column.
  const padding = 24 / (0.6 * 12)
  assert.deepEqual(module_tables.module_column_widths([['Ab', 'Server', 'Alle', '1', '24.12.2026 10:00']]),
    [8, 8, 5, 16].map(length => `${(100 * (length + padding) / (41 + 5 * padding)).toFixed(2)}%`))

  const stylesheet = readFileSync(new URL('../src/pages/ModulesPage.css', import.meta.url), 'utf8')
  assert.doesNotMatch(stylesheet, /\.list-name|table-layout|modules-column/)
  const name_cell = find(setup()(), node => node.type === 'td' && node.props.children?.props?.className === 'list-name')
  assert.equal(name_cell.props.className, undefined)
})

test('F78: Klick auf einen Namen wählt nur diese Zeile seitenweit und öffnet sie', () => {
  const other_preset = { ...preset, id: 'other-preset', name: 'Anderes Preset' }
  const other_profile = { ...profile, id: 'other-profile', name: 'Anderes Profil' }
  const entries = [
    { kind: 'preset', entry: preset, panel_type: 'PresetPanel' },
    { kind: 'profile', entry: profile, panel_type: 'ProfilePanel' },
  ]

  for (const { kind, entry, panel_type } of entries) {
    const render = setup({ presets: [preset, other_preset], profiles: [profile, other_profile] })
    const row_for = (tree, item) => find(tree, node => node.type === 'tr' &&
      find(node, child => child.type === 'button' && child.props.children === item.name))
    const selected_names = tree => find_all(tree, node => node.type === 'tr' && node.props.className === 'selected')
      .map(row => find(row, child => child.type === 'button')?.props.children)
    const initial = render()
    row_for(initial, other_preset).props.onClick()
    const with_preset = render()
    find(row_for(with_preset, other_profile), node => node.props.type === 'checkbox')
      .props.onChange({ currentTarget: { checked: true } })
    assert.deepEqual(selected_names(render()), [other_preset.name, other_profile.name])

    const row = row_for(render(), entry)
    const name = find(row, node => node.type === 'button' && node.props.children === entry.name)
    let stopped = false
    name.props.onClick({ stopPropagation() { stopped = true } })
    const updated = render()
    assert.equal(stopped, true)
    assert.deepEqual(selected_names(updated), [entry.name])
    const panel = find(updated, node => node.type === panel_type)
    assert.equal(panel?.props[kind], entry)
    assert.equal(panel?.props.module_type, module_type)
  }
})

test('F78: Klick auf einen nicht auswählbaren Namen leert die seitenweite Auswahl', () => {
  const other_preset = { ...preset, id: 'other-preset', name: 'Anderes Preset' }
  const other_profile = { ...profile, id: 'other-profile', name: 'Anderes Profil' }
  const inaccessible_preset = { ...preset, id: 'inaccessible-preset', name: 'Gesperrtes Preset', can_edit: false, can_share: false }
  const inaccessible_profile = { ...profile, id: 'inaccessible-profile', name: 'Gesperrtes Profil', can_edit: false, can_share: false }

  for (const { kind, entry, panel_type } of [
    { kind: 'preset', entry: inaccessible_preset, panel_type: 'PresetPanel' },
    { kind: 'profile', entry: inaccessible_profile, panel_type: 'ProfilePanel' },
  ]) {
    const render = setup({ presets: [other_preset, inaccessible_preset], profiles: [other_profile, inaccessible_profile] })
    const row_for = (tree, item) => find(tree, node => node.type === 'tr' &&
      find(node, child => child.type === 'button' && child.props.children === item.name))
    const selected_names = tree => find_all(tree, node => node.type === 'tr' && node.props.className === 'selected')
      .map(row => find(row, child => child.type === 'button')?.props.children)
    row_for(render(), other_preset).props.onClick()
    find(row_for(render(), other_profile), node => node.props.type === 'checkbox')
      .props.onChange({ currentTarget: { checked: true } })
    assert.deepEqual(selected_names(render()), [other_preset.name, other_profile.name])

    const name = find(row_for(render(), entry), node => node.type === 'button' && node.props.children === entry.name)
    name.props.onClick({ stopPropagation() {} })
    const updated = render()
    assert.deepEqual(selected_names(updated), [])
    const panel = find(updated, node => node.type === panel_type)
    assert.equal(panel?.props[kind], entry)
  }
})
