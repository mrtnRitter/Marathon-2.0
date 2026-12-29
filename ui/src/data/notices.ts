import { useSyncExternalStore } from 'react'
import type { Notices } from './types'

type NoticesStoreOptions = {
  fetch_notices: () => Promise<Notices>
  interval_ms?: number
  set_interval?: (fn: () => void, ms: number) => unknown
  clear_interval?: (handle: unknown) => void
}

export function create_notices_store(options: NoticesStoreOptions): {
  get(): Notices | null
  subscribe(listener: () => void): () => void
  refresh(): void
} {
  const listeners = new Set<() => void>()
  const interval_ms = options.interval_ms ?? 3_600_000
  const set_interval = options.set_interval ?? ((fn, ms) => globalThis.setInterval(fn, ms))
  const clear_interval = options.clear_interval ?? (handle => globalThis.clearInterval(handle as number))
  let snapshot: Notices | null = null
  let next_request = 0
  let applied_request = 0
  let interval_handle: unknown
  let has_interval = false

  const refresh = (): void => {
    const request_number = ++next_request
    let request: Promise<Notices>
    try {
      request = options.fetch_notices()
    } catch {
      return
    }
    void Promise.resolve(request).then(notices => {
      if (request_number <= applied_request) return
      applied_request = request_number
      if (snapshot?.mail_certificate_expires_at === notices.mail_certificate_expires_at && snapshot !== null) return
      snapshot = notices
      for (const listener of [...listeners]) {
        try {
          listener()
        } catch {}
      }
    }).catch(() => {})
  }

  const subscribe = (listener: () => void): (() => void) => {
    const is_first_listener = listeners.size === 0
    listeners.add(listener)
    if (is_first_listener) {
      interval_handle = set_interval(refresh, interval_ms)
      has_interval = true
      refresh()
    }
    return () => {
      if (!listeners.delete(listener) || listeners.size > 0 || !has_interval) return
      has_interval = false
      const handle = interval_handle
      interval_handle = undefined
      clear_interval(handle)
    }
  }

  return { get: () => snapshot, subscribe, refresh }
}

const notices_store = create_notices_store({ fetch_notices: async () => (await import('./api')).get_notices() })

export function use_notices(): Notices | null {
  return useSyncExternalStore(notices_store.subscribe, notices_store.get, notices_store.get)
}

export function refresh_notices(): void {
  notices_store.refresh()
}
