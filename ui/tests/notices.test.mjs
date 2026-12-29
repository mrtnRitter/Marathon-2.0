import assert from 'node:assert/strict'
import test from 'node:test'
import { create_notices_store } from '../src/data/notices.ts'

const deferred = () => {
  let resolve
  let reject
  const promise = new Promise((resolve_promise, reject_promise) => {
    resolve = resolve_promise
    reject = reject_promise
  })
  return { promise, resolve, reject }
}

const flush = () => new Promise(resolve => setImmediate(resolve))
const notices = mail_certificate_expires_at => ({ mail_certificate_expires_at })

function fake_timer() {
  const intervals = new Map()
  const cleared = []
  let next_handle = 0
  return {
    intervals,
    cleared,
    set_interval: (fn, ms) => {
      const handle = ++next_handle
      intervals.set(handle, { fn, ms })
      return handle
    },
    clear_interval: handle => {
      cleared.push(handle)
      intervals.delete(handle)
    },
  }
}

test('notices_store loads on first subscribe, refreshes on an interval, and stops after the last unsubscribe', async () => {
  const timer = fake_timer()
  const requests = []
  const store = create_notices_store({
    fetch_notices: () => {
      const request = deferred()
      requests.push(request)
      return request.promise
    },
    set_interval: timer.set_interval,
    clear_interval: timer.clear_interval,
  })
  const unsubscribe = store.subscribe(() => {})
  const unsubscribe_second = store.subscribe(() => {})
  assert.equal(requests.length, 1)
  assert.deepEqual([...timer.intervals.values()].map(interval => interval.ms), [3_600_000])
  const interval = [...timer.intervals.values()][0]
  interval.fn()
  assert.equal(requests.length, 2)
  requests[0].resolve(notices('2027-01-01T00:00:00Z'))
  await flush()
  requests[1].resolve(notices('2027-01-01T00:00:00Z'))
  await flush()
  unsubscribe()
  assert.equal(timer.intervals.size, 1)
  assert.deepEqual(timer.cleared, [])
  unsubscribe_second()
  assert.equal(timer.intervals.size, 0)
  assert.deepEqual(timer.cleared, [1])
})

test('notices_store keeps its last value when a refresh fails', async () => {
  const timer = fake_timer()
  const requests = []
  const store = create_notices_store({
    fetch_notices: () => {
      const request = deferred()
      requests.push(request)
      return request.promise
    },
    set_interval: timer.set_interval,
    clear_interval: timer.clear_interval,
  })
  const unsubscribe = store.subscribe(() => {})
  requests[0].resolve(notices('2027-01-01T00:00:00Z'))
  await flush()
  store.refresh()
  requests[1].reject(new Error('offline'))
  await flush()
  assert.deepEqual(store.get(), notices('2027-01-01T00:00:00Z'))
  unsubscribe()
})

test('notices_store ignores an older response after a newer one was applied', async () => {
  const timer = fake_timer()
  const requests = []
  const store = create_notices_store({
    fetch_notices: () => {
      const request = deferred()
      requests.push(request)
      return request.promise
    },
    set_interval: timer.set_interval,
    clear_interval: timer.clear_interval,
  })
  const unsubscribe = store.subscribe(() => {})
  store.refresh()
  requests[1].resolve(notices('newer'))
  await flush()
  requests[0].resolve(notices('older'))
  await flush()
  assert.deepEqual(store.get(), notices('newer'))
  unsubscribe()
})

test('notices_store lets refresh and intervals run while a previous request hangs', async () => {
  const timer = fake_timer()
  const requests = []
  const store = create_notices_store({
    fetch_notices: () => {
      const request = deferred()
      requests.push(request)
      return request.promise
    },
    set_interval: timer.set_interval,
    clear_interval: timer.clear_interval,
  })
  const unsubscribe = store.subscribe(() => {})
  store.refresh()
  assert.equal(requests.length, 2)
  const interval = [...timer.intervals.values()][0]
  interval.fn()
  assert.equal(requests.length, 3)
  requests[2].resolve(notices('2027-01-01T00:00:00Z'))
  await flush()
  assert.deepEqual(store.get(), notices('2027-01-01T00:00:00Z'))
  unsubscribe()
})

test('notices_store notifies listeners only when the notice value changes', async () => {
  const timer = fake_timer()
  const requests = []
  const store = create_notices_store({
    fetch_notices: () => {
      const request = deferred()
      requests.push(request)
      return request.promise
    },
    set_interval: timer.set_interval,
    clear_interval: timer.clear_interval,
  })
  let calls = 0
  const unsubscribe = store.subscribe(() => calls++)
  requests[0].resolve(notices('same'))
  await flush()
  store.refresh()
  requests[1].resolve(notices('same'))
  await flush()
  assert.equal(calls, 1)
  unsubscribe()
})
