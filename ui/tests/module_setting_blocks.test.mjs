import assert from 'node:assert/strict'
import test from 'node:test'
import * as rules from '../src/lib/module_settings.ts'

const setting = {
  key: 'renditions', label: 'Ausgänge', type: 'rows', layout: 'blocks', row_id: true, required: true, default: [],
  columns: [
    { key: 'name', label: 'Name', type: 'text', required: true },
    { key: 'profile', label: 'Profil', type: 'profile', profile_kind: 'transcode', required: true },
    { key: 'target', label: 'Ordner', type: 'path', pattern: true, required: true },
    { key: 'name_pattern', label: 'Dateiname', type: 'text', pattern: true, required: true, default: '{name}_{ausgang}' },
  ],
}

test('moving output blocks keeps their identifiers and stops at the list boundaries', () => {
  const first = { id: 'first', name: 'Proxy' }
  const second = { id: 'second', name: 'Master' }
  const rows = [first, second]
  const moved = rules.move_block_row(rows, 1, -1)
  assert.equal(moved[0], second)
  assert.equal(moved[1], first)
  assert.deepEqual(rows, [first, second])
  assert.deepEqual(rules.move_block_row(moved, 0, 1), rows)
  assert.equal(rules.move_block_row(rows, 0, -1), rows)
  assert.equal(rules.move_block_row(rows, 1, 1), rows)
})

test('selecting a profile fills a blank or inherited name without changing a custom name or row ID', () => {
  const profile = { id: 'new-profile', name: 'Master', revision: 1 }
  const reference = { id: profile.id, revision: 1 }
  const row = { id: 'output', profile: { id: 'previous', revision: 3 }, target: '/deliveries' }
  for (const [name, expected] of [['', 'Master'], ['  ', 'Master'], ['Proxy', 'Master'], ['Vorschau', 'Vorschau']]) {
    const original = { ...row, name }
    assert.deepEqual(rules.rename_block_for_profile(original, { ...original, profile: reference }, profile, 'Proxy'),
      { ...row, name: expected, profile: reference })
    assert.equal(original.name, name)
  }
  const original = { ...row, name: 'Proxy' }
  assert.deepEqual(rules.rename_block_for_profile(original, { ...original, profile: null }, null, 'Proxy'),
    { ...original, profile: null })
})

test('a new output block has a fresh identifier and the catalog filename default', () => {
  const row = rules.new_block_row(setting, 'output-a')
  assert.deepEqual(row, { id: 'output-a', name: '', profile: null, target: '', name_pattern: '{name}_{ausgang}' })
  assert.notEqual(rules.new_block_row(setting, 'output-b').id, row.id)
})

test('workflow validation finds empty required output cells, including the path in a PathRef', () => {
  const row = { id: 'output', name: 'Proxy', profile: { id: 'p1', revision: 1 },
    target: { location: 'local', worker_id: 'worker', path: '' }, name_pattern: '{name}_{ausgang}' }
  const column = setting.columns[2]
  assert.equal(rules.required_block_cell_missing(column, row.target), true)
  assert.equal(rules.required_block_cell_missing(column, { ...row.target, path: '/exports/{name}' }), false)
  assert.equal(rules.required_block_cell_missing(column, '/exports/{name}'), false)
  assert.equal(rules.required_block_cell_missing(setting.columns[1], null), true)
  assert.equal(rules.required_block_cell_missing(setting.columns[1], row.profile), false)
  assert.deepEqual(rules.setting_errors({ settings: [setting] }, { renditions: [row] }), {})
  assert.deepEqual(rules.setting_errors({ settings: [setting] }, { renditions: [row] }, null, true), { renditions: 'Ausgang 1: Ordner fehlt' })
  assert.deepEqual(rules.setting_errors({ settings: [setting] }, { renditions: [] }, null, true), { renditions: '1 bis 8 Ausgänge' })
})


test('cancelling profile creation releases the wait and discards a late result or error', async () => {
  for (const settle of ['resolve', 'reject']) {
    const controller = new AbortController()
    const deferred = Promise.withResolvers()
    const pending = rules.run_block_profile_request(() => deferred.promise, controller.signal)
    controller.abort()
    assert.equal(await pending, null)
    deferred[settle](new Error('late'))
  }
  const controller = new AbortController()
  const pending = rules.run_block_profile_request(() => new Promise(() => {}), controller.signal)
  controller.abort()
  assert.equal(await pending, null)
})

test('profile creation forwards an active API error and returns a successful result', async () => {
  const { signal } = new AbortController()
  const failure = new Error('Profilfeld ungültig')
  await assert.rejects(rules.run_block_profile_request(async () => { throw failure }, signal), error => error === failure)
  const profile = { id: 'new', revision: 1 }
  assert.equal(await rules.run_block_profile_request(async () => profile, signal), profile)
})


test('profile creation times out after 15 seconds even if the request ignores abort and settles late or never', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  for (const settle of ['never', 'resolve', 'reject']) {
    const controller = new AbortController()
    const deferred = Promise.withResolvers()
    let request_signal
    const pending = rules.run_block_profile_request(signal => {
      request_signal = signal
      return deferred.promise
    }, controller.signal)
    const checked = assert.rejects(pending, /Zeitlimit beim Anlegen des Profils erreicht/)
    let finished = false
    void checked.then(() => { finished = true })
    mock.timers.tick(14_999)
    await new Promise(resolve => setImmediate(resolve))
    assert.equal(finished, false)
    mock.timers.tick(1)
    await new Promise(resolve => setImmediate(resolve))
    assert.equal(finished, true)
    assert.equal(request_signal.aborted, true)
    assert.equal(controller.signal.aborted, false)
    if (settle !== 'never') deferred[settle]({ id: 'late', revision: 1 })
    await checked
  }
})


test('a late unauthorized profile response cannot redirect after cancellation', async () => {
  const { createServer } = await import('vite')
  const server = await createServer({ root: new URL('..', import.meta.url).pathname, configFile: false,
    server: { middlewareMode: true, hmr: false }, appType: 'custom', logLevel: 'silent' })
  const original_fetch = globalThis.fetch
  const original_window = globalThis.window
  try {
    const { create_profile } = await server.ssrLoadModule('/src/data/api.ts')
    const deferred = Promise.withResolvers()
    const redirects = []
    globalThis.window = { location: { pathname: '/editor', search: '', assign: url => redirects.push(url) } }
    globalThis.fetch = () => deferred.promise
    const controller = new AbortController()
    const pending = rules.run_block_profile_request(signal => create_profile({ module_type_id: 'transcode', kind: 'transcode', name: 'X', values: {} }, signal), controller.signal)
    controller.abort()
    assert.equal(await pending, null)
    deferred.resolve({ status: 401, ok: false, statusText: 'Unauthorized', json: async () => ({ detail: 'Unauthorized' }) })
    await new Promise(resolve => setImmediate(resolve))
    await new Promise(resolve => setImmediate(resolve))
    assert.deepEqual(redirects, [])
  } finally {
    globalThis.fetch = original_fetch
    globalThis.window = original_window
    await server.close()
  }
})

test('invalid output patterns mark the matching fields and therefore the row', () => {
  const valid = { name: 'Proxy', profile: { id: 'p1', revision: 1 },
    target: { location: 'local', worker_id: null, path: '/exports/{{literal}}/{name}' }, name_pattern: '{name}_{custom}' }
  assert.deepEqual(rules.output_row_errors(setting, valid, 0), { fields: {}, row: undefined })
  const invalid = { ...valid, target: { ...valid.target, path: '/exports/{name' }, name_pattern: 'Proxy/{ausgang}' }
  const errors = rules.output_row_errors(setting, invalid, 0)
  assert.match(errors.fields.target, /Muster: ungültige Klammer/)
  assert.equal(errors.fields.name_pattern, 'Ungültiges Zeichen: /')
})

test('output feedback combines required fields, path checks and only the matching row error', () => {
  const row = { name: '', profile: { id: 'p1', revision: 1 }, target: '/exports', name_pattern: '{name}' }
  const path_error = (index, key, path) => index === 1 && key === 'target' && path === '/exports' ? 'Ordner nicht erreichbar' : undefined
  assert.deepEqual(rules.output_row_errors(setting, row, 1, 'Ausgang 2: Kennung ungültig', path_error), {
    fields: { name: 'Name fehlt', target: 'Ordner nicht erreichbar' }, row: 'Kennung ungültig',
  })
  assert.deepEqual(rules.output_row_errors(setting, row, 0, 'Ausgang 1: Name fehlt', path_error), {
    fields: { name: 'Name fehlt' }, row: undefined,
  })
  assert.equal(rules.output_row_errors(setting, row, 0, 'Ausgang 10: Kennung ungültig', path_error).row, undefined)
})
