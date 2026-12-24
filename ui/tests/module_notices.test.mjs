import assert from 'node:assert/strict'
import test from 'node:test'

const implementation = await import('../src/lib/module_notices.ts').catch(error => {
  if (error.code !== 'ERR_MODULE_NOT_FOUND' || !error.url?.endsWith('/module_notices.ts')) throw error
  return {}
})
const { create_module_notice_store, notice_hints, notice_key } = implementation
const available = [create_module_notice_store, notice_hints, notice_key].every(value => typeof value === 'function')

if (!available) {
  test('module notices implementation is available', () => assert.equal(available, true))
} else {
  const module_type = {
    id: 'transcode',
    settings: [
      { key: 'profiles', type: 'rows', columns: [{ key: 'profile', type: 'profile' }] },
      { key: 'plain', type: 'text' },
    ],
  }
  const make_module = (id = 'm1', settings = {}) => ({ id, type_id: 'transcode', settings })
  const profile_ref = (id, revision) => ({ id, revision })
  const notice = (kind, id, name, current_revision, deleted = false) => ({ kind, id, name, current_revision, deleted })
  const settle = () => new Promise(resolve => setImmediate(resolve))
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
  const pending_fetch = options => {
    const calls = []
    const fetch_notices = (modules, signal) => new Promise((resolve, reject) => calls.push({ modules, signal, resolve, reject }))
    return { calls, store: create_module_notice_store(fetch_notices, { delay_ms: 0, ...options }) }
  }
  const response_for = (call, notices) => Object.fromEntries(call.modules.map(module => [module.id, notices]))

  test('notice_hints keeps server order, removes accepted references, and names unnamed deleted presets generically', () => {
    const settings = {
      _preset: profile_ref('preset-old', 1),
      profiles: [{ profile: profile_ref('profile-old', 4) }, { profile: profile_ref('profile-old', 1) }],
    }
    const notices = [
      notice('profile', 'profile-old', 'Color', 3),
      notice('preset', 'preset-old', '', null, true),
      notice('profile', 'unused', 'Unused', 9),
      notice('preset', 'preset-current', 'New', 3),
    ]
    assert.deepEqual(notice_hints({ settings }, module_type, notices), [
      { kind: 'profile', id: 'profile-old', name: 'Color', text: 'Profil „Color“ wurde geändert.', accept_revision: 3 },
      { kind: 'preset', id: 'preset-old', name: '', text: 'Preset wurde gelöscht.' },
    ])
    assert.deepEqual(notice_hints({ settings: { _preset: profile_ref('preset-current', 3), profiles: [{ profile: profile_ref('profile-old', 3) }] } }, module_type, notices), [])
    assert.deepEqual(notice_hints({ settings: { _preset: profile_ref('preset-current', 1) } }, module_type, notices), [
      { kind: 'preset', id: 'preset-current', name: 'New', text: 'Preset „New“ wurde geändert.', accept_revision: 3 },
    ])
    assert.deepEqual(notice_hints({ settings: {} }, module_type, null), [])
    assert.deepEqual(notice_hints({ settings: { _preset: profile_ref('deleted', 1) } }, module_type, [notice('preset', 'deleted', 'Legacy', null, true)]), [
      { kind: 'preset', id: 'deleted', name: 'Legacy', text: 'Preset „Legacy“ wurde gelöscht.' },
    ])
    assert.deepEqual(notice_hints({ settings: { profiles: [{ profile: profile_ref('gone', 1) }] } }, module_type, [notice('profile', 'gone', 'Old', null, true)]), [
      { kind: 'profile', id: 'gone', name: 'Old', text: 'Profil „Old“ wurde gelöscht.' },
    ])
  })

  test('notice_key ignores non-reference values and tracks ordered preset and profile references', () => {
    const first = make_module('m1', {
      _preset: profile_ref('preset', 2), plain: 'first',
      profiles: [{ label: 'A', profile: profile_ref('p1', 1) }, { label: 'B', profile: profile_ref('p2', 3) }],
    })
    const changed_plain = make_module('m2', { ...first.settings, plain: 'changed', profiles: first.settings.profiles.map(row => ({ ...row, label: 'other' })) })
    assert.equal(notice_key(first, module_type), notice_key(changed_plain, module_type))
    assert.notEqual(notice_key(first, module_type), notice_key(make_module('m3', { ...first.settings, _preset: profile_ref('preset', 3) }), module_type))
    assert.notEqual(notice_key(first, module_type), notice_key(make_module('m4', { ...first.settings, profiles: [...first.settings.profiles].reverse() }), module_type))
  })

  test('get batches independent modules and uses request ids rather than module ids', async () => {
    const { calls, store } = pending_fetch()
    const first = make_module('actual-1', { _preset: profile_ref('preset-1', 1), plain: 'one' })
    const second = make_module('actual-2', { _preset: profile_ref('preset-2', 1), plain: 'two' })
    let notifications = 0
    store.subscribe(() => { notifications++ })
    assert.equal(store.get(first, module_type), null)
    assert.equal(store.get(second, module_type), null)
    assert.equal(notifications, 0)
    await wait(5)
    assert.equal(calls.length, 1)
    assert.equal(calls[0].modules.length, 2)
    assert.ok(calls[0].modules.every(item => /^n\d+$/.test(item.id)))
    assert.ok(calls[0].modules.every(item => !['actual-1', 'actual-2'].includes(item.id)))
    calls[0].resolve(response_for(calls[0], []))
    await settle()
    assert.deepEqual(store.get(first, module_type), [])
    assert.deepEqual(store.get(second, module_type), [])
    assert.equal(notifications, 1)
    store.dispose()
  })

  test('results cache by reference key, restore immediately after reverting, and provide a last-result fallback', async () => {
    const { calls, store } = pending_fetch()
    const initial = make_module('m1', { _preset: profile_ref('preset', 1), plain: 'initial' })
    const initial_notice = [notice('preset', 'preset', 'Main', 2)]
    store.get(initial, module_type)
    await wait(5)
    calls[0].resolve(response_for(calls[0], initial_notice))
    await settle()
    assert.deepEqual(store.get(initial, module_type), initial_notice)

    const changed = make_module('m1', { _preset: profile_ref('preset', 2), plain: 'changed' })
    assert.deepEqual(store.get(changed, module_type), initial_notice)
    await wait(5)
    assert.equal(calls.length, 2)
    assert.deepEqual(store.get(initial, module_type), initial_notice)
    assert.equal(calls.length, 2)
    const updated_notice = [notice('preset', 'preset', 'Main', 3)]
    calls[1].resolve(response_for(calls[1], updated_notice))
    await settle()
    assert.deepEqual(store.get(changed, module_type), updated_notice)
    store.dispose()
  })

  test('a failed request is not retried for the same key in its generation', async () => {
    const { calls, store } = pending_fetch()
    const module = make_module('m1', { plain: 'failure' })
    store.get(module, module_type)
    await wait(5)
    calls[0].reject(new Error('offline'))
    await settle()
    assert.equal(store.get(module, module_type), null)
    await wait(5)
    assert.equal(calls.length, 1)
    store.dispose()
  })

  test('a response missing its request id fails that key without retrying', async () => {
    const { calls, store } = pending_fetch()
    const module = make_module('m1', { plain: 'missing-id' })
    store.get(module, module_type)
    await wait(5)
    calls[0].resolve({})
    await settle()
    assert.equal(store.get(module, module_type), null)
    await wait(5)
    assert.equal(calls.length, 1)
    store.dispose()
  })

  test('a never-responding request times out without retrying', async () => {
    const { calls, store } = pending_fetch({ timeout_ms: 8 })
    const module = make_module('m1', { plain: 'timeout' })
    store.get(module, module_type)
    await wait(5)
    assert.equal(calls.length, 1)
    await wait(20)
    assert.equal(calls[0].signal.aborted, true)
    store.get(module, module_type)
    await wait(5)
    assert.equal(calls.length, 1)
    store.dispose()
  })

  test('invalidate re-requests active modules and discards late results from the old generation', async () => {
    const { calls, store } = pending_fetch()
    const module = make_module('m1', { _preset: profile_ref('preset', 1) })
    store.get(module, module_type)
    await wait(5)
    const old_version = store.version()
    store.invalidate()
    assert.equal(calls[0].signal.aborted, true)
    await wait(5)
    assert.equal(calls.length, 2)
    const stale = [notice('preset', 'preset', 'Stale', 9)]
    calls[0].resolve(response_for(calls[0], stale))
    await settle()
    assert.equal(store.version(), old_version + 1)
    assert.equal(store.get(module, module_type), null)
    const fresh = [notice('preset', 'preset', 'Fresh', 3)]
    calls[1].resolve(response_for(calls[1], fresh))
    await settle()
    assert.deepEqual(store.get(module, module_type), fresh)
    store.dispose()
  })

  test('dispose aborts in-flight requests and prevents future scheduling', async () => {
    const { calls, store } = pending_fetch()
    const module = make_module('m1', { plain: 'dispose' })
    store.get(module, module_type)
    await wait(5)
    store.dispose()
    assert.equal(calls[0].signal.aborted, true)
    assert.equal(store.get(module, module_type), null)
    await wait(5)
    assert.equal(calls.length, 1)

    const scheduled = pending_fetch({ delay_ms: 20 })
    scheduled.store.get(make_module('m2', { plain: 'scheduled' }), module_type)
    scheduled.store.dispose()
    await wait(25)
    assert.equal(scheduled.calls.length, 0)
  })

  test('batch size limits each notices request', async () => {
    const { calls, store } = pending_fetch({ batch_size: 1 })
    store.get(make_module('m1', { _preset: profile_ref('preset-1', 1), plain: 'one' }), module_type)
    store.get(make_module('m2', { _preset: profile_ref('preset-2', 1), plain: 'two' }), module_type)
    await wait(5)
    assert.equal(calls.length, 2)
    assert.deepEqual(calls.map(call => call.modules.length), [1, 1])
    for (const call of calls) call.resolve(response_for(call, []))
    await settle()
    store.dispose()
  })

  test('get does not clone settings on each read', () => {
    const { store } = pending_fetch({ delay_ms: 100 })
    const original_clone = globalThis.structuredClone
    let clone_count = 0
    globalThis.structuredClone = value => { clone_count++; return original_clone(value) }
    try {
      const module = make_module('m1', { plain: 'render' })
      assert.equal(store.get(module, module_type), null)
      assert.equal(store.get(module, module_type), null)
      assert.equal(clone_count, 0)
    } finally {
      globalThis.structuredClone = original_clone
      store.dispose()
    }
  })

  test('batch size never exceeds 200 modules', async () => {
    const { calls, store } = pending_fetch({ batch_size: 250 })
    for (let index = 0; index < 201; index++) {
      store.get(make_module(`m${index}`, { _preset: profile_ref(`preset-${index}`, 1) }), module_type)
    }
    await wait(5)
    assert.deepEqual(calls.map(call => call.modules.length), [200, 1])
    for (const call of calls) call.resolve(response_for(call, []))
    await settle()
    store.dispose()
  })

  test('a stale reference-key result cannot replace the module fallback', async () => {
    const { calls, store } = pending_fetch()
    const old_module = make_module('m1', { _preset: profile_ref('old', 1) })
    const fallback = [notice('preset', 'old', 'Old', 3)]
    store.get(old_module, module_type)
    await wait(5)
    calls[0].resolve(response_for(calls[0], fallback))
    await settle()

    const first_change = make_module('m1', { _preset: profile_ref('first', 1) })
    assert.deepEqual(store.get(first_change, module_type), fallback)
    await wait(5)
    const latest_change = make_module('m1', { _preset: profile_ref('latest', 1) })
    assert.deepEqual(store.get(latest_change, module_type), fallback)
    await wait(5)
    calls[1].resolve(response_for(calls[1], [notice('preset', 'first', 'Stale', 2)]))
    await settle()
    assert.deepEqual(store.get(latest_change, module_type), fallback)
    calls[2].resolve(response_for(calls[2], [notice('preset', 'latest', 'Latest', 2)]))
    await settle()
    assert.deepEqual(store.get(latest_change, module_type), [notice('preset', 'latest', 'Latest', 2)])
    store.dispose()
  })

  test('invalidate during batching replaces the timer and notifies synchronously', async () => {
    const { calls, store } = pending_fetch({ delay_ms: 20 })
    const module = make_module('m1', { plain: 'waiting' })
    let notifications = 0
    store.get(module, module_type)
    store.subscribe(() => { notifications++ })
    const previous_version = store.version()
    store.invalidate()
    assert.equal(store.version(), previous_version + 1)
    assert.equal(notifications, 1)
    await wait(25)
    assert.equal(calls.length, 1)
    calls[0].resolve(response_for(calls[0], []))
    await settle()
    store.dispose()
  })

  test('late rejection after invalidation is handled and does not affect the new generation', async () => {
    const { calls, store } = pending_fetch()
    const module = make_module('m1', { plain: 'abort' })
    store.get(module, module_type)
    await wait(5)
    store.invalidate()
    await wait(5)
    assert.equal(calls.length, 2)
    calls[0].reject(new Error('late abort rejection'))
    await settle()
    assert.equal(store.get(module, module_type), null)
    calls[1].resolve(response_for(calls[1], []))
    await settle()
    assert.deepEqual(store.get(module, module_type), [])
    store.dispose()
  })


  test('notice keys and hints cover the profile references from module_profile_refs', async () => {
    const { module_profile_refs } = await import('../src/lib/profiles.ts')
    const type = {
      id: 'multi-profile',
      settings: [{
        key: 'profiles', type: 'rows', columns: [
          { key: 'first', type: 'profile' }, { key: 'second', type: 'profile' },
        ],
      }],
    }
    const settings = {
      profiles: [
        { first: profile_ref('p1', 1), second: profile_ref('p2', 2) },
        { first: profile_ref('p1', 4), second: { id: 'invalid', revision: '3' } },
      ],
    }
    const references = module_profile_refs(type, settings)
    assert.deepEqual(references.map(({ id, revision }) => [id, revision]), [['p1', 1], ['p2', 2]])
    assert.deepEqual(notice_hints({ settings }, type, [
      notice('profile', 'p1', 'One', 3), notice('profile', 'p2', 'Two', 3), notice('profile', 'invalid', 'Invalid', 9),
    ]).map(({ id }) => id), ['p1', 'p2'])
    const changed_settings = {
      profiles: [settings.profiles[0], { ...settings.profiles[1], first: profile_ref('p1', 5) }],
    }
    assert.notEqual(
      notice_key(make_module('m1', settings), type),
      notice_key(make_module('m1', changed_settings), type),
    )
  })


  test('notice request timeout cannot exceed 15 seconds', async () => {
    const original_set_timeout = globalThis.setTimeout
    const delays = []
    globalThis.setTimeout = (callback, delay, ...args) => {
      delays.push(delay)
      return original_set_timeout(callback, delay, ...args)
    }
    const { calls, store } = pending_fetch({ timeout_ms: 20_000 })
    try {
      store.get(make_module('m1', { plain: 'timeout-cap' }), module_type)
      await wait(5)
      assert.ok(delays.includes(15_000))
      calls[0].resolve(response_for(calls[0], []))
      await settle()
      store.dispose()
    } finally {
      globalThis.setTimeout = original_set_timeout
      store.dispose()
    }
  })

}
