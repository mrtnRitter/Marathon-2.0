import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import {
  added_level,
  build_shares,
  cycle_index,
  share_filter_items,
  share_filter_visible,
  share_levels_for,
  save_share_changes,
  suggest_users,
  visible_share_users,
} from '../src/lib/share_form.ts'
import * as share_form from '../src/lib/share_form.ts'

test('share_impact_line formats the workflow and recipient, including All', () => {
  assert.equal(share_form.share_impact_line({ workflow_id: 'w', workflow_name: 'Dailies', user_id: 'u', display_name: 'Anna' }), '„Dailies“ – Anna')
  assert.equal(share_form.share_impact_line({ workflow_id: 'w', workflow_name: 'Dailies', user_id: null, display_name: 'Alle' }), '„Dailies“ – Alle')
})

const levels = ['view', 'use', 'edit']
const directory = Array.from({ length: 10 }, (_, index) => ({
  id: `user_${index}`,
  email: `person${index}@example.com`,
  display_name: index === 0 ? 'Alice Smith' : `Person ${index}`,
}))

test('share_levels_for offers workflow and preset/profile levels', () => {
  assert.deepEqual(share_levels_for('workflow'), ['view', 'use', 'edit'])
  assert.deepEqual(share_levels_for('preset'), ['use'])
  assert.deepEqual(share_levels_for('profile'), ['use'])
})

test('merge_share_lists combines access across entries and sorts All then by email', () => {
  const lists = [
    { shares: [
      { user_id: 'user_b', email: 'b@example.com', display_name: 'Bee', access: 'use' },
      { user_id: null, email: '', display_name: 'Alle', access: 'use' },
      { user_id: 'user_a', email: 'a@example.com', display_name: 'Aye', access: 'use' },
    ] },
    { shares: [
      { user_id: 'user_b', email: 'b@example.com', display_name: 'Bee', access: 'use' },
      { user_id: 'user_a', email: 'a@example.com', display_name: 'Aye', access: 'use' },
    ] },
    { shares: [
      { user_id: 'user_a', email: 'a@example.com', display_name: 'Aye', access: 'use' },
    ] },
  ]
  assert.deepEqual(share_form.merge_share_lists(lists), [
    { user_id: null, email: '', display_name: 'Alle', access: 'mixed' },
    { user_id: 'user_a', email: 'a@example.com', display_name: 'Aye', access: 'use' },
    { user_id: 'user_b', email: 'b@example.com', display_name: 'Bee', access: 'mixed' },
  ])
})

test('share_delta returns only new or changed choices and removed rows', () => {
  const initial = [
    { user_id: null, email: '', display_name: 'Alle', access: 'use' },
    { user_id: 'unchanged', email: 'a@example.com', display_name: 'A', access: 'use' },
    { user_id: 'changed', email: 'b@example.com', display_name: 'B', access: 'mixed' },
    { user_id: 'removed', email: 'c@example.com', display_name: 'C', access: 'use' },
    { user_id: 'mixed', email: 'd@example.com', display_name: 'D', access: 'mixed' },
  ]
  const edited = [
    { user_id: null, access: 'use' },
    { user_id: 'unchanged', access: 'use' },
    { user_id: 'changed', access: 'use' },
    { user_id: 'mixed', access: 'mixed' },
    { user_id: 'added', access: 'use' },
  ]
  assert.deepEqual(share_form.share_delta(initial, edited), {
    set: [
      { user_id: 'changed', access: 'use' },
      { user_id: 'added', access: 'use' },
    ],
    remove: ['removed'],
  })
  assert.deepEqual(share_form.share_delta(initial, initial), { set: [], remove: [] })
})

test('share_changed detects grant and owner changes but not reverted edits', () => {
  const initial = [
    { user_id: 'user_a', email: 'a@example.com', display_name: 'A', access: 'use' },
  ]
  const unchanged = [{ user_id: 'user_a', access: 'use' }]
  assert.equal(share_form.share_changed(initial, unchanged, false), false)
  assert.equal(share_form.share_changed(initial, [
    ...unchanged,
    { user_id: 'user_b', access: 'use' },
  ], false), true)
  assert.equal(share_form.share_changed([
    { ...initial[0], access: 'mixed' },
  ], unchanged, false), true)
  assert.equal(share_form.share_changed(initial, [], false), true)
  assert.equal(share_form.share_changed(initial, unchanged, true), true)
  assert.equal(share_form.share_changed(initial, unchanged, false), false)
})

test('batch share dialog omits per-entry grant count hints', () => {
  const dialog = readFileSync(new URL('../src/components/ShareDialog.tsx', import.meta.url), 'utf8')
  const styles = readFileSync(new URL('../src/components/ShareDialog.css', import.meta.url), 'utf8')
  const form = readFileSync(new URL('../src/lib/share_form.ts', import.meta.url), 'utf8')
  assert.doesNotMatch(dialog, /mixed_share_label|share-dialog-partial/)
  assert.doesNotMatch(styles, /share-dialog-partial/)
  assert.doesNotMatch(form, /mixed_share_label/)
})

test('build_shares puts All first and preserves the given user order', () => {
  assert.deepEqual(build_shares('use', ['user_b', 'user_a'], { user_a: 'view', user_b: 'edit' }, null), [
    { user_id: null, access: 'use' },
    { user_id: 'user_b', access: 'edit' },
    { user_id: 'user_a', access: 'view' },
  ])
})

test('build_shares omits the owner and users without an access level', () => {
  assert.deepEqual(build_shares('', ['owner', 'private_user', 'shared_user'], {
    owner: 'edit', private_user: undefined, shared_user: 'view',
  }, 'owner'), [{ user_id: 'shared_user', access: 'view' }])
})

test('share_filter_items counts users by access without history', () => {
  assert.deepEqual(share_filter_items(levels, ['a', 'b', 'c', 'owner'], {
    a: 'view', b: 'use', c: 'view', owner: 'edit',
  }, 'owner'), [
    { id: 'all', label: 'Alle', color: 'var(--text-muted)', count: 3 },
    { id: 'view', label: 'Ansicht', color: 'var(--accent)', count: 2 },
    { id: 'use', label: 'Verwendung', color: 'var(--accent)', count: 1 },
    { id: 'edit', label: 'Bearbeitung', color: 'var(--accent)', count: 0 },
  ])
})

test('share_filter_items has no history filter and excludes the owner', () => {
  assert.deepEqual(share_filter_items(['use'], ['owner', 'shared'], {
    owner: 'use', shared: 'edit',
  }, 'owner'), [
    { id: 'all', label: 'Alle', color: 'var(--text-muted)', count: 1 },
    { id: 'use', label: 'Verwendung', color: 'var(--accent)', count: 0 },
  ])
})

test('visible_share_users filters by access and always excludes owner or missing access', () => {
  const order = ['owner', 'a', 'b', 'private']
  const access = { owner: 'view', a: 'view', b: 'use' }
  assert.deepEqual(visible_share_users(order, access, 'all', 'owner'), ['a', 'b'])
  assert.deepEqual(visible_share_users(order, access, 'view', 'owner'), ['a'])
})

test('suggest_users ranks first name, last name, and email prefixes without case sensitivity', () => {
  const ranked_directory = [
    { id: 'volker', display_name: 'Volker Schulze', email: 'schulze@example.com' },
    { id: 'anna', display_name: 'Anna Volkmann', email: 'anna@example.com' },
    { id: 'bernd', display_name: 'Bernd Meier', email: 'vol@example.com' },
  ]
  assert.deepEqual(suggest_users(ranked_directory, 'vol', new Set()).map(user => user.id), ['volker', 'anna', 'bernd'])
  assert.deepEqual(suggest_users(ranked_directory, 'schul', new Set()).map(user => user.id), ['volker'])
  assert.deepEqual(suggest_users(ranked_directory, 'lker', new Set()), [])
  assert.deepEqual(suggest_users(ranked_directory, '  VOL ', new Set()).map(user => user.id), ['volker', 'anna', 'bernd'])
  assert.deepEqual(suggest_users(ranked_directory, 'vol', new Set(), 2).map(user => user.id), ['volker', 'anna'])
  assert.deepEqual(suggest_users([
    { id: 'unnamed', display_name: '  ', email: 'volker@example.com' },
  ], 'vol', new Set()).map(user => user.id), ['unnamed'])
  assert.deepEqual(suggest_users(directory, 'ALICE', new Set()).map(user => user.id), ['user_0'])
})

test('suggest_users excludes existing users and returns no results for blank text', () => {
  assert.deepEqual(suggest_users(directory, 'person', new Set(['user_0', 'user_1']), 2).map(user => user.id), ['user_2', 'user_3'])
  assert.deepEqual(suggest_users(directory, '   ', new Set()), [])
})

test('cycle_index moves forward and backward and wraps around', () => {
  assert.equal(cycle_index(-1, 3, false), 0)
  assert.equal(cycle_index(-1, 3, true), 2)
  assert.equal(cycle_index(2, 3, false), 0)
  assert.equal(cycle_index(0, 3, true), 2)
  assert.equal(cycle_index(1, 3, true), 0)
})

test('cycle_index returns -1 for an empty list', () => {
  assert.equal(cycle_index(-1, 0, false), -1)
  assert.equal(cycle_index(0, 0, true), -1)
})

test('added_level uses the lowest offered level for All', () => {
  assert.equal(added_level('all', levels), 'view')
  assert.equal(added_level('all', ['use']), 'use')
})

test('added_level uses a selected level when it is offered', () => {
  assert.equal(added_level('edit', levels), 'edit')
  assert.equal(added_level('use', ['use']), 'use')
})

test('added_level falls back to the lowest offered level for an unavailable filter', () => {
  assert.equal(added_level('edit', ['use']), 'use')
})


test('save_share_changes saves owner before shares when the owner changes', async () => {
  const calls = []
  const shares = [{ user_id: 'user_a', access: 'view' }]
  await save_share_changes({
    set_owner: async user_id => { calls.push(['owner', user_id]) },
    set_shares: async value => { calls.push(['shares', value]) },
  }, { change_owner: true, owner_id: 'owner_a', shares })
  assert.deepEqual(calls, [['owner', 'owner_a'], ['shares', shares]])
})

test('save_share_changes saves only shares when the owner is unchanged', async () => {
  const calls = []
  const shares = [{ user_id: null, access: 'use' }]
  await save_share_changes({
    set_owner: async user_id => { calls.push(['owner', user_id]) },
    set_shares: async value => { calls.push(['shares', value]) },
  }, { change_owner: false, owner_id: 'owner_a', shares })
  assert.deepEqual(calls, [['shares', shares]])
})

test('save_share_changes propagates owner errors and skips shares', async () => {
  const calls = []
  const error = new Error('owner failed')
  await assert.rejects(save_share_changes({
    set_owner: async user_id => { calls.push(['owner', user_id]); throw error },
    set_shares: async value => { calls.push(['shares', value]) },
  }, { change_owner: true, owner_id: null, shares: [] }), error)
  assert.deepEqual(calls, [['owner', null]])
})

test('save_share_changes propagates share errors after owner succeeds', async () => {
  const calls = []
  const error = new Error('shares failed')
  await assert.rejects(save_share_changes({
    set_owner: async user_id => { calls.push(['owner', user_id]) },
    set_shares: async value => { calls.push(['shares', value]); throw error },
  }, { change_owner: true, owner_id: 'owner_a', shares: [] }), error)
  assert.deepEqual(calls, [['owner', 'owner_a'], ['shares', []]])
})

test('share filters are visible only with multiple levels', () => {
  assert.equal(share_filter_visible(['use']), false)
  assert.equal(share_filter_visible(['view', 'use', 'edit']), true)
})

test('preset panel contains no unreachable share dialog', () => {
  const panel = readFileSync(new URL('../src/features/presets/PresetPanel.tsx', import.meta.url), 'utf8')
  assert.doesNotMatch(panel, /\b(?:ShareDialog|share_open|set_share_open)\b/)
})


test('share_dialog_mode blocks a blocked preset only for non-admins', () => {
  assert.equal(share_form.share_dialog_mode({}, false), 'manage')
  assert.equal(share_form.share_dialog_mode({ share_blocked: true }, false), 'blocked')
  assert.equal(share_form.share_dialog_mode({ share_blocked: true }, true), 'manage')
})

test('owner_choice returns a common owner and locks entries owned by Server', () => {
  const alice = { id: 'alice', email: 'a@example.com', display_name: 'Alice' }
  const bob = { id: 'bob', email: 'b@example.com', display_name: 'Bob' }
  assert.deepEqual(share_form.owner_choice([alice, { ...alice }]), { owner_id: 'alice', mixed: false, locked: false })
  assert.deepEqual(share_form.owner_choice([alice, bob]), { owner_id: '', mixed: true, locked: false })
  assert.deepEqual(share_form.owner_choice([null]), { owner_id: '', mixed: false, locked: true })
  assert.deepEqual(share_form.owner_choice([alice, null]), { owner_id: '', mixed: true, locked: true })
  assert.deepEqual(share_form.owner_choice([]), { owner_id: '', mixed: false, locked: false })
})

test('share form exposes no reshare or grantor helpers', () => {
  const form = readFileSync(new URL('../src/lib/share_form.ts', import.meta.url), 'utf8')
  assert.doesNotMatch(form, /reshare|granted_by|merged_share_filter_items|filter_merged_shares/)
})

async function share_panel(set_access_shares) {
  const { transformSync } = await import('rolldown/utils')
  const { with_timeout } = await import('../src/lib/with_timeout.ts')
  const path = '../src/components/ShareDialog.tsx'
  const source = transformSync(path, readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
    .replace(/export function /g, 'function ')
    .replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) => `const {${members.replace(/\s+as\s+/g, ": ")}} = require(${JSON.stringify(dependency)});`)
    .replace(/import ["'][^"']+\.css["'];/g, '')
  const state = { changed: 0, closed: 0, notifications: [] }
  const cells = [], effects = []
  let cursor = 0
  const effect = (run, deps) => {
    const index = cursor++, previous = cells[index]
    if (!previous || deps.some((dep, i) => !Object.is(dep, previous.deps[i]))) {
      effects.push(() => { previous?.dispose?.(); cells[index] = { deps, dispose: run() } })
    }
  }
  const react = {
    useState(value) {
      const index = cursor++
      if (!(index in cells)) cells[index] = value
      return [cells[index], next => { cells[index] = typeof next === 'function' ? next(cells[index]) : next }]
    },
    useCallback(callback) { return cells[cursor++] ??= callback },
    useRef(current) { return cells[cursor++] ??= { current } },
    useEffect: effect, useLayoutEffect: effect,
  }
  const jsx = (type, props) => ({ type, props })
  const data = [directory, { owner: null, shares: [] }]
  const modules = {
    react, 'react/jsx-runtime': { jsx, jsxs: jsx },
    '../data/api': { set_access_shares }, '../data/auth': { use_auth_user: () => ({ role: 'admin' }) },
    '../data/use_data': { use_data: () => ({ data, loading: false }) },
    '../lib/access': { share_options: [{ value: 'use', label: 'Verwendung' }] },
    '../lib/share_form': share_form, '../lib/with_timeout': { with_timeout }, './Toast': { notify: text => state.notifications.push(text) },
  }
  const resolve = name => modules[name] ?? { [name.slice(2)]: name.slice(2) }
  const ShareDialog = new Function('require', `${source}\nreturn ShareDialog`)(resolve)
  const props = { object_type: 'preset', object_id: 'preset', on_close: () => state.closed++, on_changed: () => state.changed++ }
  const render = () => {
    cursor = 0
    const panel = ShareDialog(props).type(props)
    effects.splice(0).forEach(run => run())
    return panel.props
  }
  const save_action = () => render().actions.find(action => action.label === 'Speichern')
  const enable_save = () => {
    const props = render()
    const use_all = find_child({ props: { children: props.children } }, node => node.props?.['aria-label'] === 'Verwendung')
    if (!use_all) throw new Error('Freigabe-Auswahl „Verwendung“ nicht gefunden')
    use_all.props.onClick()
  }
  render()
  return { state, render, save_action, enable_save, unmount: () => cells.forEach(cell => cell?.dispose?.()) }
}

const flush_share_panel = () => new Promise(setImmediate)

test('share dialog resets saving after 30 seconds even if the PUT ignores abort', async ({ mock }) => {
  const pending = Promise.withResolvers()
  let signal
  const panel = await share_panel((_type, _id, _shares, options) => { signal = options?.signal; return pending.promise })
  panel.enable_save()
  mock.timers.enable({ apis: ['setTimeout'] })
  const saving = panel.save_action().on_click()
  await flush_share_panel()
  try {
    mock.timers.tick(29_999)
    await flush_share_panel()
    assert.equal(panel.save_action().disabled, true)
    mock.timers.tick(1)
    await flush_share_panel()
    assert.equal(panel.save_action().disabled, false)
    assert.equal(signal.aborted, true)
    assert.equal(signal.reason.name, 'TimeoutError')
    assert.deepEqual(panel.state.notifications, ['Speichern dauert zu lange. Versuche es erneut.'])
  } finally {
    pending.resolve({ owner: null, shares: [] })
    await saving
  }
  assert.equal(panel.state.changed, 0)
})

test('closing or unmounting aborts the share PUT and ignores its late answer', async () => {
  for (const stop of [panel => panel.render().on_close(), panel => panel.unmount()]) {
    const pending = Promise.withResolvers()
    let signal, finished = false
    const panel = await share_panel((_type, _id, _shares, options) => { signal = options?.signal; return pending.promise })
    panel.enable_save()
    const saving = panel.save_action().on_click().then(() => { finished = true })
    await flush_share_panel()
    try {
      stop(panel)
      await flush_share_panel()
      assert.equal(finished, true)
      assert.equal(signal.aborted, true)
      if (panel.state.closed) assert.equal(panel.save_action().disabled, false)
    } finally {
      pending.resolve({ owner: null, shares: [] })
      await saving
    }
    assert.equal(panel.state.changed, 0)
  }
})

test('batch_access_shares posts the requested payload and forwards its deadline signal', async ({ mock }) => {
  const { createServer } = await import('vite')
  const server = await createServer({ root: new URL('..', import.meta.url).pathname, configFile: false, server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' })
  try {
    const { batch_access_shares, get_user_directory, post_share_impact, set_access_shares } = await server.ssrLoadModule('/src/data/api.ts')
    const body = {
      objects: [{ object_type: 'preset', object_id: 'preset_a' }, { object_type: 'profile', object_id: 'profile_b' }],
      set: [{ user_id: null, access: 'use' }],
      remove: ['user_c'],
    }
    const result = { objects: [{ owner: null, shares: [] }] }
    const controller = new AbortController()
    let request
    const fetch_mock = mock.method(globalThis, 'fetch', async (url, options) => {
      request = { url, options }
      return new Response(JSON.stringify(result), { headers: { 'Content-Type': 'application/json' } })
    })
    try {
      assert.deepEqual(await batch_access_shares(body, controller.signal), result)
      assert.equal(request.url, '/api/v1/access/shares/batch')
      assert.equal(request.options.method, 'POST')
      assert.deepEqual(JSON.parse(request.options.body), body)
      assert.equal(request.options.signal, controller.signal)
      const impact_body = { ...body, owner_user_id: 'owner_x' }
      const impact_result = { workflow_shares: [{ workflow_id: 'workflow_x', workflow_name: 'Dailies', user_id: 'user_x', display_name: 'Anna' }] }
      fetch_mock.mock.mockImplementation(async (url, options) => {
        request = { url, options }
        return new Response(JSON.stringify(impact_result), { headers: { 'Content-Type': 'application/json' } })
      })
      assert.deepEqual(await post_share_impact(impact_body, controller.signal), impact_result)
      assert.equal(request.url, '/api/v1/access/shares/impact')
      assert.equal(request.options.method, 'POST')
      assert.deepEqual(JSON.parse(request.options.body), impact_body)
      assert.equal(request.options.signal, controller.signal)
      const workflow_shares = [{ user_id: null, access: 'view' }]
      await set_access_shares('workflow', 'workflow_a', workflow_shares, { signal: controller.signal })
      assert.equal(request.url, '/api/v1/access/workflow/workflow_a/shares')
      assert.equal(request.options.method, 'PUT')
      assert.deepEqual(JSON.parse(request.options.body), { shares: workflow_shares })
      await get_user_directory(controller.signal)
      assert.equal(request.url, '/api/v1/users/directory')
      assert.equal(request.options.signal.aborted, false)
      controller.abort()
      assert.equal(request.options.signal.aborted, true)
    } finally {
      fetch_mock.mock.restore()
    }
  } finally {
    await server.close()
  }
})

test('closing the share dialog aborts fetch without a network error notification', async ({ mock }) => {
  const { createServer } = await import('vite')
  const { createElement } = await import('react')
  const { renderToStaticMarkup } = await import('react-dom/server')
  const server = await createServer({ root: new URL('..', import.meta.url).pathname, configFile: false, server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' })
  try {
    const { set_access_shares } = await server.ssrLoadModule('/src/data/api.ts')
    const { ToastHost } = await server.ssrLoadModule('/src/components/Toast.tsx')
    let signal
    const fetch_mock = mock.method(globalThis, 'fetch', (_url, options) => {
      signal = options.signal
      return new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }))
    })
    const panel = await share_panel(set_access_shares)
    try {
      panel.enable_save()
      const saving = panel.save_action().on_click()
      await flush_share_panel()
      panel.render().on_close()
      await saving
      await flush_share_panel()
      assert.equal(signal.aborted, true)
      assert.equal(panel.state.closed, 1)
      assert.deepEqual(panel.state.notifications, [])
      assert.doesNotMatch(renderToStaticMarkup(createElement(ToastHost)), /Server nicht erreichbar/)

      fetch_mock.mock.mockImplementation(async () => { throw new Error('offline') })
      await assert.rejects(set_access_shares('preset', 'preset', []))
      assert.match(renderToStaticMarkup(createElement(ToastHost)), /Server nicht erreichbar/)
    } finally {
      panel.unmount()
      fetch_mock.mock.restore()
    }
  } finally {
    await server.close()
  }
})

test('removing only the All grant preserves individual grants', () => {
  const shares = [
    { user_id: null, email: '', display_name: 'Alle', access: 'use' },
    { user_id: 'user_a', email: 'a@example.com', display_name: 'A', access: 'use' },
  ]
  assert.deepEqual(share_form.remove_merged_share(shares, null), [shares[1]])
})

async function batch_share_panel(api, objects = [{ object_type: 'preset', object_id: 'preset' }]) {
  const { transformSync } = await import('rolldown/utils')
  const { with_timeout } = await import('../src/lib/with_timeout.ts')
  const path = '../src/components/ShareDialog.tsx'
  const source = transformSync(path, readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
    .replace(/export function /g, 'function ')
    .replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) => `const {${members.replace(/\s+as\s+/g, ": ")}} = require(${JSON.stringify(dependency)});`)
    .replace(/import ["'][^"']+\.css["'];/g, '')
  const state = { closed: 0, changed: 0, notifications: [] }
  const cells = [], effects = []
  let cursor = 0
  const react = {
    useState(value) {
      const index = cursor++
      if (!(index in cells)) cells[index] = value
      return [cells[index], next => { cells[index] = typeof next === 'function' ? next(cells[index]) : next }]
    },
    useRef(current) { return cells[cursor++] ??= { current } },
    useEffect(run, deps) {
      const index = cursor++, previous = cells[index]
      if (!previous || deps.some((dep, i) => !Object.is(dep, previous.deps[i]))) {
        effects.push(() => { previous?.dispose?.(); cells[index] = { deps, dispose: run() } })
      }
    },
  }
  const jsx = (type, props) => ({ type, props })
  const modules = {
    react, 'react/jsx-runtime': { jsx, jsxs: jsx },
    '../data/api': api, '../data/auth': { use_auth_user: () => ({ id: 'admin', role: 'admin' }) },
    '../lib/share_form': share_form, '../lib/with_timeout': { with_timeout },
    './Button': { Button: 'Button' }, './Icon': { Icon: 'Icon' },
    './SlidePanel': { SlidePanel: 'SlidePanel' }, './StatusTabs': { StatusTabs: 'StatusTabs' },
    './Toast': { notify: text => state.notifications.push(text) },
  }
  const resolve = name => modules[name] ?? { [name.slice(2)]: name.slice(2) }
  const ShareDialog = new Function('require', `${source}\nreturn ShareDialog`)(resolve)
  const props = {
    objects,
    on_close: () => state.closed++, on_changed: () => state.changed++,
  }
  const render = () => {
    cursor = 0
    const element = ShareDialog(props)
    const panel = element.type(element.props)
    effects.splice(0).forEach(run => run())
    return panel.props
  }
  const unmount = () => cells.forEach(cell => cell?.dispose?.())
  const action = label => render().actions.find(item => item.label === label)
  render()
  return { state, render, action, unmount }
}

function find_child(node, predicate) {
  if (!node || typeof node !== 'object') return null
  if (Array.isArray(node)) {
    for (const child of node) {
      const found = find_child(child, predicate)
      if (found) return found
    }
    return null
  }
  if (predicate(node)) return node
  const children = node.props?.children
  for (const child of Array.isArray(children) ? children : [children]) {
    const found = find_child(child, predicate)
    if (found) return found
  }
  return null
}

test('batch share dialog closes by aborting every pending load', async () => {
  const never = Promise.withResolvers()
  const signals = []
  const panel = await batch_share_panel({
    get_user_directory: signal => { signals.push(signal); return never.promise },
    get_access_shares: (_type, _id, signal) => { signals.push(signal); return never.promise },
  })
  await flush_share_panel()
  panel.render().on_close()
  await flush_share_panel()
  assert.equal(panel.state.closed, 1)
  assert.equal(signals.length, 2)
  assert.ok(signals.every(signal => signal.aborted))
  never.resolve([])
  panel.unmount()
})

test('batch share save times out after 30 seconds and ignores a late result', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const never = Promise.withResolvers()
  const signals = []
  const panel = await batch_share_panel({
    get_user_directory: async () => directory,
    get_access_shares: async () => ({ owner: null, shares: [] }),
    batch_access_shares: (_body, signal) => { signals.push(signal); return never.promise },
  })
  await flush_share_panel()
  const loaded = panel.render()
  const use_all = find_child({ props: { children: loaded.children } }, node => node.props?.['aria-label'] === 'Verwendung')
  assert.ok(use_all)
  use_all.props.onClick()
  const saving = panel.render().actions.find(action => action.label === 'Speichern').on_click()
  await flush_share_panel()
  mock.timers.tick(30_000)
  await flush_share_panel()
  await saving
  assert.equal(signals.length, 1)
  assert.equal(signals[0].aborted, true)
  assert.deepEqual(panel.state.notifications, ['Speichern dauert zu lange. Versuche es erneut.'])
  assert.equal(panel.state.changed, 0)
  never.resolve({ objects: [] })
  panel.unmount()
})

test('batch share dialog lets admins change the owner of every entry before saving shares', async () => {
  const alice = { id: 'user_1', email: 'person1@example.com', display_name: 'Person 1' }
  const calls = []
  const panel = await batch_share_panel({
    get_user_directory: async () => directory,
    get_access_shares: async () => ({ owner: alice, shares: [] }),
    post_share_impact: async body => { calls.push(['impact', body]); return { workflow_shares: [] } },
    set_access_owner: async (type, id, user_id) => { calls.push(['owner', type, id, user_id]) },
    batch_access_shares: async body => { calls.push(['batch', body]); return { objects: [] } },
  })
  await flush_share_panel()
  const owner = () => find_child({ props: { children: panel.render().children } }, node => node.props?.id === 'share-owner')
  assert.equal(owner().props.value, 'user_1')
  assert.equal(owner().props.disabled, false)
  owner().props.onChange({ target: { value: 'user_2' } })
  await panel.action('Speichern').on_click()
  assert.deepEqual(calls, [
    ['impact', { objects: [{ object_type: 'preset', object_id: 'preset' }], set: [], remove: [], owner_user_id: 'user_2' }],
    ['owner', 'preset', 'preset', 'user_2'],
  ])
  assert.equal(panel.state.changed, 1)
  assert.equal(panel.state.closed, 1)
  panel.unmount()
})

test('batch share dialog previews revocations and keeps the draft when returning', async () => {
  const owner = { id: 'user_0', email: 'person0@example.com', display_name: 'Person 0' }
  const impact_entry = { workflow_id: 'workflow', workflow_name: 'Dailies', user_id: 'user_1', display_name: 'Anna' }
  const calls = []
  const pending_impact = Promise.withResolvers()
  const refreshed_impact = Promise.withResolvers()
  let impact_requests = 0
  const panel = await batch_share_panel({
    get_user_directory: async () => directory,
    get_access_shares: async () => ({ owner, shares: [{ user_id: 'user_1', email: 'person1@example.com', display_name: 'Anna', access: 'use' }] }),
    post_share_impact: async body => {
      calls.push(['impact', body])
      impact_requests++
      return impact_requests === 1 ? pending_impact.promise : refreshed_impact.promise
    },
    batch_access_shares: async body => { calls.push(['batch', body]); return { objects: [] } },
  })
  await flush_share_panel()
  const remove = find_child({ props: { children: panel.render().children } }, node => node.props?.label === 'Freigabe entfernen')
  assert.ok(remove)
  remove.props.on_click()
  const previewing = panel.action('Speichern').on_click()
  await flush_share_panel()
  assert.equal(panel.action('Speichern').disabled, true)
  await panel.action('Speichern').on_click()
  assert.equal(calls.length, 1)
  pending_impact.resolve({ workflow_shares: [impact_entry] })
  await previewing
  assert.equal(panel.render().title, 'Freigaben entziehen?')
  assert.deepEqual(panel.render().actions.map(action => action.label), ['Zurück', 'Entziehen'])
  assert.equal(panel.action('Entziehen').danger, true)
  assert.equal(find_child({ props: { children: panel.render().children } }, node => node.type === 'p').props.children,
    'Diese Workflow-Freigaben entfallen, weil die Empfänger ein Preset oder Profil darin nicht mehr verwenden dürfen:')
  assert.equal(find_child({ props: { children: panel.render().children } }, node => node.type === 'li').props.children,
    '„Dailies“ – Anna')
  assert.deepEqual(calls, [['impact', { objects: [{ object_type: 'preset', object_id: 'preset' }], set: [], remove: ['user_1'] }]])
  await panel.action('Zurück').on_click()
  const all_use = find_child({ props: { children: panel.render().children } }, node => node.props?.['aria-label'] === 'Verwendung')
  all_use.props.onClick()
  const refreshed_preview = panel.action('Speichern').on_click()
  await flush_share_panel()
  assert.deepEqual(calls[1], ['impact', {
    objects: [{ object_type: 'preset', object_id: 'preset' }],
    set: [{ user_id: null, access: 'use' }], remove: ['user_1'],
  }])
  assert.equal(calls.length, 2)
  assert.equal(calls.filter(call => call[0] === 'batch').length, 0)
  refreshed_impact.resolve({ workflow_shares: [impact_entry] })
  await refreshed_preview
  assert.equal(panel.render().title, 'Freigaben entziehen?')
  const withdraw_action = panel.action('Entziehen')
  const withdraw = withdraw_action.on_click()
  assert.equal(panel.action('Entziehen').disabled, true)
  const duplicate_withdraw = withdraw_action.on_click()
  await Promise.all([withdraw, duplicate_withdraw])
  assert.deepEqual(calls[2], ['batch', {
    objects: [{ object_type: 'preset', object_id: 'preset' }],
    set: [{ user_id: null, access: 'use' }], remove: ['user_1'],
  }])
  assert.equal(calls.filter(call => call[0] === 'batch').length, 1)
  assert.equal(panel.state.changed, 1)
  assert.equal(panel.state.closed, 1)
  panel.unmount()
})

test('batch share dialog reports impact preview errors and does not save', async () => {
  const owner = { id: 'user_0', email: 'person0@example.com', display_name: 'Person 0' }
  let saves = 0
  const panel = await batch_share_panel({
    get_user_directory: async () => directory,
    get_access_shares: async () => ({ owner, shares: [{ user_id: 'user_1', email: 'person1@example.com', display_name: 'Anna', access: 'use' }] }),
    post_share_impact: async () => { throw new Error('Freigabeprüfung fehlgeschlagen') },
    batch_access_shares: async () => { saves++; return { objects: [] } },
  })
  await flush_share_panel()
  find_child({ props: { children: panel.render().children } }, node => node.props?.label === 'Freigabe entfernen').props.on_click()
  await panel.action('Speichern').on_click()
  assert.equal(saves, 0)
  assert.equal(panel.state.changed, 0)
  assert.equal(panel.state.closed, 0)
  assert.equal(panel.action('Speichern').disabled, false)
  assert.deepEqual(panel.state.notifications, ['Freigabeprüfung fehlgeschlagen'])
  panel.unmount()
})

test('batch share dialog skips impact preview for workflow objects', async () => {
  const owner = { id: 'user_0', email: 'person0@example.com', display_name: 'Person 0' }
  const calls = []
  const panel = await batch_share_panel({
    get_user_directory: async () => directory,
    get_access_shares: async () => ({ owner, shares: [{ user_id: 'user_1', email: 'person1@example.com', display_name: 'Anna', access: 'use' }] }),
    post_share_impact: async body => { calls.push(['impact', body]); return { workflow_shares: [] } },
    batch_access_shares: async body => { calls.push(['batch', body]); return { objects: [] } },
  }, [{ object_type: 'workflow', object_id: 'workflow' }])
  await flush_share_panel()
  find_child({ props: { children: panel.render().children } }, node => node.props?.label === 'Freigabe entfernen').props.on_click()
  await panel.action('Speichern').on_click()
  assert.deepEqual(calls, [['batch', { objects: [{ object_type: 'workflow', object_id: 'workflow' }], set: [], remove: ['user_1'] }]])
  assert.equal(panel.state.changed, 1)
  assert.equal(panel.state.closed, 1)
  panel.unmount()
})

test('batch share impact preview times out and ignores a late result', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const owner = { id: 'user_0', email: 'person0@example.com', display_name: 'Person 0' }
  const pending = Promise.withResolvers()
  let signal
  let saves = 0
  const panel = await batch_share_panel({
    get_user_directory: async () => directory,
    get_access_shares: async () => ({ owner, shares: [{ user_id: 'user_1', email: 'person1@example.com', display_name: 'Anna', access: 'use' }] }),
    post_share_impact: (_body, next_signal) => { signal = next_signal; return pending.promise },
    batch_access_shares: async () => { saves++; return { objects: [] } },
  })
  await flush_share_panel()
  find_child({ props: { children: panel.render().children } }, node => node.props?.label === 'Freigabe entfernen').props.on_click()
  const previewing = panel.action('Speichern').on_click()
  await flush_share_panel()
  mock.timers.tick(29_999)
  await flush_share_panel()
  assert.equal(signal.aborted, false)
  mock.timers.tick(1)
  await previewing
  assert.equal(signal.aborted, true)
  assert.equal(saves, 0)
  assert.deepEqual(panel.state.notifications, ['Speichern dauert zu lange. Versuche es erneut.'])
  pending.resolve({ workflow_shares: [] })
  await flush_share_panel()
  assert.equal(saves, 0)
  panel.unmount()
})

test('closing the batch share dialog ignores a delayed impact preview without saving or switching pages', async () => {
  const owner = { id: 'user_0', email: 'person0@example.com', display_name: 'Person 0' }
  const pending = Promise.withResolvers()
  const impact_entry = { workflow_id: 'workflow', workflow_name: 'Dailies', user_id: null, display_name: 'Alle' }
  let signal
  let saves = 0
  const panel = await batch_share_panel({
    get_user_directory: async () => directory,
    get_access_shares: async () => ({ owner, shares: [{ user_id: 'user_1', email: 'person1@example.com', display_name: 'Anna', access: 'use' }] }),
    post_share_impact: (_body, next_signal) => { signal = next_signal; return pending.promise },
    batch_access_shares: async () => { saves++; return { objects: [] } },
  })
  await flush_share_panel()
  find_child({ props: { children: panel.render().children } }, node => node.props?.label === 'Freigabe entfernen').props.on_click()
  const previewing = panel.action('Speichern').on_click()
  await flush_share_panel()
  panel.render().on_close()
  await previewing
  assert.equal(signal.aborted, true)
  assert.equal(saves, 0)
  assert.equal(panel.state.closed, 1)
  assert.deepEqual(panel.state.notifications, [])
  pending.resolve({ workflow_shares: [impact_entry] })
  await flush_share_panel()
  assert.equal(panel.render().title.props.children[0].props.children, 'Teilen')
  assert.equal(panel.action('Entziehen'), undefined)
  assert.equal(saves, 0)
  panel.unmount()
})

test('batch share dialog keeps the owner of entries owned by Server', async () => {
  const panel = await batch_share_panel({
    get_user_directory: async () => directory,
    get_access_shares: async () => ({ owner: null, shares: [] }),
  })
  await flush_share_panel()
  const loaded = panel.render()
  const field = find_child({ props: { children: loaded.children } }, node => node.props?.className === 'form-field share-dialog-owner')
  const owner = find_child({ props: { children: loaded.children } }, node => node.props?.id === 'share-owner')
  assert.equal(field.props.title, 'Dieser Besitzer kann nicht geändert werden')
  assert.equal(owner.props.disabled, true)
  panel.unmount()
})
