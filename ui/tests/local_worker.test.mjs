import assert from 'node:assert/strict'
import test from 'node:test'
import { detect_local_worker, exchange_local_link, list_local_entries, query_loopback_permission } from '../src/data/local_worker.ts'
import {
  denied_message,
  local_bridge_port,
  presence_url,
  token_max_age_ms,
  failed_detection,
  no_client_message,
  token_is_fresh,
  uses_bridge,
} from '../src/lib/local_worker.ts'

test('uses_bridge handles every permission and interaction combination', () => {
  for (const interactive of [false, true]) {
    assert.equal(uses_bridge('granted', interactive), true)
    assert.equal(uses_bridge('denied', interactive), false)
    assert.equal(uses_bridge('prompt', interactive), interactive)
    assert.equal(uses_bridge('unknown', interactive), interactive)
  }
})

test('failed_detection distinguishes interactive permission denial from other failures', () => {
  assert.deepEqual(failed_detection('denied', true), { state: 'denied' })
  assert.deepEqual(failed_detection('prompt', true), { state: 'no_client' })
  assert.deepEqual(failed_detection('unknown', true), { state: 'no_client' })
  assert.deepEqual(failed_detection('granted', true), { state: 'no_client' })
  for (const permission of ['granted', 'denied', 'prompt', 'unknown']) {
    assert.deepEqual(failed_detection(permission, false), { state: 'idle' })
  }
})

test('token_is_fresh changes at the 240-second maximum age boundary', () => {
  assert.equal(token_is_fresh(1_000, 240_999), true)
  assert.equal(token_is_fresh(1_000, 241_000), false)
})

test('local worker constants and messages match the specification exactly', () => {
  assert.equal(local_bridge_port, 47125)
  assert.equal(presence_url, 'http://127.0.0.1:47125/presence')
  assert.equal(token_max_age_ms, 240_000)
  assert.equal(no_client_message, 'Für „Dieser Rechner“ brauchst Du den Marathon-Client. Ist er installiert, starte ihn (Tray-Icon).')
  assert.equal(denied_message, 'Dein Browser erlaubt keinen Zugriff auf diesen Rechner. Erlaube ihn in den Website-Einstellungen des Browsers oder wähle im Tray-Menü des Marathon-Clients „Mit diesem Browser verbinden“.')
})


test('detect_local_worker falls back to the cookie request after a bridge failure', async () => {
  const original_navigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  const original_fetch = Object.getOwnPropertyDescriptor(globalThis, 'fetch')
  const calls = []
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { permissions: { query: async descriptor => {
      assert.equal(descriptor.name, 'loopback-network')
      return { state: 'prompt' }
    } } },
  })
  Object.defineProperty(globalThis, 'fetch', {
    configurable: true,
    value: async (url, options) => {
      calls.push({ url, options })
      assert.ok(options.signal instanceof AbortSignal)
      if (url === presence_url) {
        assert.equal(options.targetAddressSpace, 'loopback')
        assert.equal(options.cache, 'no-store')
        assert.equal(options.credentials, 'omit')
        return new Response(null, { status: 503 })
      }
      return new Response(JSON.stringify({ detail: 'not found' }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      })
    },
  })
  try {
    assert.deepEqual(await detect_local_worker({ interactive: true }), { state: 'no_client' })
    assert.equal(calls.length, 2)
    assert.equal(calls[1].url, '/api/v1/local-worker')
    assert.equal(calls[1].options.credentials, 'same-origin')
    assert.equal(calls[1].options.headers['X-Marathon-Worker-Presence'], undefined)
  } finally {
    if (original_navigator) Object.defineProperty(globalThis, 'navigator', original_navigator)
    else delete globalThis.navigator
    if (original_fetch) Object.defineProperty(globalThis, 'fetch', original_fetch)
    else delete globalThis.fetch
  }
})

test('detect_local_worker propagates caller cancellation during the bridge request', async () => {
  const original_navigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  const original_fetch = Object.getOwnPropertyDescriptor(globalThis, 'fetch')
  let start_request
  const request_started = new Promise(resolve => { start_request = resolve })
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { permissions: { query: async () => ({ state: 'granted' }) } },
  })
  Object.defineProperty(globalThis, 'fetch', {
    configurable: true,
    value: (_url, options) => {
      start_request(options)
      return new Promise((_resolve, reject) => {
        if (options.signal.aborted) reject(options.signal.reason)
        else options.signal.addEventListener('abort', () => reject(options.signal.reason), { once: true })
      })
    },
  })
  const controller = new AbortController()
  try {
    const pending = detect_local_worker({ interactive: true, signal: controller.signal })
    const options = await request_started
    assert.ok(options.signal instanceof AbortSignal)
    controller.abort()
    await assert.rejects(pending, error => error.name === 'AbortError')
  } finally {
    if (original_navigator) Object.defineProperty(globalThis, 'navigator', original_navigator)
    else delete globalThis.navigator
    if (original_fetch) Object.defineProperty(globalThis, 'fetch', original_fetch)
    else delete globalThis.fetch
  }
})


test('detect_local_worker bounds a stalled bridge request before trying the server', async () => {
  const original_navigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  const original_fetch = Object.getOwnPropertyDescriptor(globalThis, 'fetch')
  const calls = []
  let bridge_timeout_name = null
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { permissions: { query: async () => ({ state: 'prompt' }) } },
  })
  Object.defineProperty(globalThis, 'fetch', {
    configurable: true,
    value: (url, options) => {
      calls.push(url)
      if (url !== presence_url) return Promise.resolve(new Response(null, { status: 404 }))
      return new Promise((_resolve, reject) => {
        const reject_on_abort = () => {
          bridge_timeout_name = options.signal.reason?.name
          reject(options.signal.reason)
        }
        if (options.signal.aborted) reject_on_abort()
        else options.signal.addEventListener('abort', reject_on_abort, { once: true })
      })
    },
  })
  try {
    assert.deepEqual(await detect_local_worker({ interactive: true }), { state: 'no_client' })
    assert.equal(bridge_timeout_name, 'TimeoutError')
    assert.deepEqual(calls, [presence_url, '/api/v1/local-worker'])
  } finally {
    if (original_navigator) Object.defineProperty(globalThis, 'navigator', original_navigator)
    else delete globalThis.navigator
    if (original_fetch) Object.defineProperty(globalThis, 'fetch', original_fetch)
    else delete globalThis.fetch
  }
})

test('list_local_entries refreshes a rejected local token once and preserves server errors', async () => {
  const original_navigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  const original_fetch = Object.getOwnPropertyDescriptor(globalThis, 'fetch')
  const calls = []
  const local_worker = { worker_id: 'local-worker', worker_name: 'Rechner 1', online: true, status: 'ready', approved: true }
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { permissions: { query: async () => ({ state: 'granted' }) } },
  })
  Object.defineProperty(globalThis, 'fetch', {
    configurable: true,
    value: async (url, options) => {
      calls.push({ url, options })
      if (url === presence_url) {
        const token = calls.filter(call => call.url === presence_url).length === 1 ? 'first-token' : 'second-token'
        return new Response(JSON.stringify({ worker_id: 'local-worker', presence_token: token }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      if (url === '/api/v1/local-worker') {
        return new Response(JSON.stringify(local_worker), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      const params = new URL(url, 'http://localhost').searchParams
      assert.equal(params.get('path'), 'D:\Ingest')
      assert.equal(params.get('include_files'), 'false')
      if (params.get('worker_id') === 'remote-worker') {
        assert.equal(options.headers['X-Marathon-Worker-Presence'], undefined)
        return new Response(JSON.stringify({ detail: 'Kein Zugriff auf diesen Rechner' }), {
          status: 403,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      if (options.headers['X-Marathon-Worker-Presence'] === 'first-token') {
        return new Response(JSON.stringify({ detail: 'Token abgelaufen' }), {
          status: 403,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      assert.equal(options.headers['X-Marathon-Worker-Presence'], 'second-token')
      return new Response(JSON.stringify({
        path: 'D:\Ingest', parent: null, entries: [], total_count: 0, truncated: false, worker_id: 'local-worker',
      }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    },
  })
  try {
    assert.deepEqual(await detect_local_worker({ interactive: true }), { state: 'found', worker: local_worker })
    const listing = await list_local_entries('local-worker', 'D:\Ingest', false)
    assert.equal(listing.worker_id, 'local-worker')
    assert.equal(listing.path, 'D:\Ingest')
    assert.equal(calls.filter(call => call.url === presence_url).length, 2)
    await assert.rejects(list_local_entries('remote-worker', 'D:\Ingest', false), error =>
      error.name === 'LocalWorkerError' && error.status === 403 && error.detail === 'Kein Zugriff auf diesen Rechner')
  } finally {
    if (original_navigator) Object.defineProperty(globalThis, 'navigator', original_navigator)
    else delete globalThis.navigator
    if (original_fetch) Object.defineProperty(globalThis, 'fetch', original_fetch)
    else delete globalThis.fetch
  }
})


test('query_loopback_permission returns unknown when permission lookup is unavailable', async () => {
  const original_navigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  const names = []
  try {
    Object.defineProperty(globalThis, 'navigator', {
      configurable: true,
      value: { permissions: { query: async descriptor => {
        names.push(descriptor.name)
        throw new Error('unsupported permission')
      } } },
    })
    assert.equal(await query_loopback_permission(), 'unknown')
    Object.defineProperty(globalThis, 'navigator', { configurable: true, value: {} })
    assert.equal(await query_loopback_permission(), 'unknown')
    assert.deepEqual(names, ['loopback-network'])
  } finally {
    if (original_navigator) Object.defineProperty(globalThis, 'navigator', original_navigator)
    else delete globalThis.navigator
  }
})

test('detect_local_worker propagates cancellation during a pending permission lookup', async () => {
  const original_navigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { permissions: { query: () => new Promise(() => {}) } },
  })
  const controller = new AbortController()
  const reason = new DOMException('caller cancelled', 'AbortError')
  try {
    const pending = detect_local_worker({ interactive: false, signal: controller.signal })
    controller.abort(reason)
    const outcome = await Promise.race([
      pending.then(() => null, error => error),
      new Promise(resolve => setTimeout(() => resolve('still waiting'), 100)),
    ])
    assert.equal(outcome, reason)
  } finally {
    if (original_navigator) Object.defineProperty(globalThis, 'navigator', original_navigator)
    else delete globalThis.navigator
  }
})

test('query_loopback_permission treats a stalled lookup as unknown after its timeout', async () => {
  const original_navigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: { permissions: { query: () => new Promise(() => {}) } },
  })
  try {
    const outcome = await Promise.race([
      query_loopback_permission(),
      new Promise(resolve => setTimeout(() => resolve('still waiting'), 4_000)),
    ])
    assert.equal(outcome, 'unknown')
  } finally {
    if (original_navigator) Object.defineProperty(globalThis, 'navigator', original_navigator)
    else delete globalThis.navigator
  }
})

test('exchange_local_link posts only the link token and returns its worker', async () => {
  const original_fetch = Object.getOwnPropertyDescriptor(globalThis, 'fetch')
  let call
  Object.defineProperty(globalThis, 'fetch', {
    configurable: true,
    value: async (url, options) => {
      call = { url, options }
      return new Response(JSON.stringify({ worker_id: 'local-worker', worker_name: 'Rechner 1' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    },
  })
  try {
    assert.deepEqual(await exchange_local_link('one-time-token'), { worker_id: 'local-worker', worker_name: 'Rechner 1' })
    assert.equal(call.url, '/api/v1/local-worker/exchange')
    assert.equal(call.options.method, 'POST')
    assert.deepEqual(JSON.parse(call.options.body), { token: 'one-time-token' })
    assert.equal(call.options.credentials, 'same-origin')
    assert.equal(call.options.headers['X-Marathon-Worker-Presence'], undefined)
    assert.ok(call.options.signal instanceof AbortSignal)
  } finally {
    if (original_fetch) Object.defineProperty(globalThis, 'fetch', original_fetch)
    else delete globalThis.fetch
  }
})
