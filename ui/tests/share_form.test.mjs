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

const levels = ['view', 'use', 'edit']
const directory = Array.from({ length: 10 }, (_, index) => ({
  id: `user_${index}`,
  email: `person${index}@example.com`,
  display_name: index === 0 ? 'Alice Smith' : `Person ${index}`,
}))

test('share_levels_for offers workflow levels and only use for presets', () => {
  assert.deepEqual(share_levels_for('workflow'), ['view', 'use', 'edit'])
  assert.deepEqual(share_levels_for('preset'), ['use'])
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

test('suggest_users matches display names or email without case sensitivity and limits to eight', () => {
  assert.deepEqual(suggest_users(directory, 'PeRsOn', new Set()).map(user => user.id), [
    'user_0', 'user_1', 'user_2', 'user_3', 'user_4', 'user_5', 'user_6', 'user_7',
  ])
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


test('share_dialog_mode follows management rights and blocks only non-admins', () => {
  assert.equal(share_form.share_dialog_mode({ can_manage: true }, false), 'manage')
  assert.equal(share_form.share_dialog_mode({ can_manage: false, can_reshare: true }, false), 'reshare')
  assert.equal(share_form.share_dialog_mode({ can_manage: true, share_blocked: true }, false), 'blocked')
  assert.equal(share_form.share_dialog_mode({ can_manage: true, share_blocked: true }, true), 'manage')
})

test('share_dialog_mode allows recipients to reshare a blocked preset when permitted', () => {
  const response = { can_manage: false, can_reshare: true, share_blocked: true }
  assert.equal(share_form.share_dialog_mode(response, false), 'reshare')
})

test('build_share_body includes explicit false or true and omits an unset switch', () => {
  const shares = [{ user_id: 'user_a', access: 'use' }]
  assert.deepEqual(share_form.build_share_body(shares), { shares })
  assert.deepEqual(share_form.build_share_body(shares, {}), { shares })
  assert.deepEqual(share_form.build_share_body(shares, { can_reshare: false }), { shares, can_reshare: false })
  assert.deepEqual(share_form.build_share_body(shares, { can_reshare: true }), { shares, can_reshare: true })
})

test('build_shares sends only individual use grants in reshare mode', () => {
  assert.deepEqual(build_shares('use', ['owner', 'user_a', 'user_b'], {
    owner: 'use', user_a: 'edit',
  }, 'owner', 'reshare'), [{ user_id: 'user_a', access: 'use' }])
})

test('granted_by_label prefers the display name, then the email', () => {
  const grantor = { id: 'user_a', email: 'a@example.com', display_name: 'Alice' }
  assert.equal(share_form.granted_by_label(grantor), 'weitergegeben von Alice')
  assert.equal(share_form.granted_by_label({ ...grantor, display_name: '' }), 'weitergegeben von a@example.com')
  assert.equal(share_form.granted_by_label(null), '')
  assert.equal(share_form.granted_by_label(undefined), '')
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
  const data = [directory, { owner: null, shares: [], can_manage: true, can_reshare: false }]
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
  render()
  return { state, render, save_action, unmount: () => cells.forEach(cell => cell?.dispose?.()) }
}

const flush_share_panel = () => new Promise(setImmediate)

test('share dialog resets saving after 30 seconds even if the PUT ignores abort', async ({ mock }) => {
  const pending = Promise.withResolvers()
  let signal
  const panel = await share_panel((_type, _id, _shares, options) => { signal = options?.signal; return pending.promise })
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
    pending.resolve({ owner: null, shares: [], can_manage: true })
    await saving
  }
  assert.equal(panel.state.changed, 0)
})

test('closing or unmounting aborts the share PUT and ignores its late answer', async () => {
  for (const stop of [panel => panel.render().on_close(), panel => panel.unmount()]) {
    const pending = Promise.withResolvers()
    let signal, finished = false
    const panel = await share_panel((_type, _id, _shares, options) => { signal = options?.signal; return pending.promise })
    const saving = panel.save_action().on_click().then(() => { finished = true })
    await flush_share_panel()
    try {
      stop(panel)
      await flush_share_panel()
      assert.equal(finished, true)
      assert.equal(signal.aborted, true)
      if (panel.state.closed) assert.equal(panel.save_action().disabled, false)
    } finally {
      pending.resolve({ owner: null, shares: [], can_manage: true })
      await saving
    }
    assert.equal(panel.state.changed, 0)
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
