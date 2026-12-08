import type { EntryListing } from './types'
// @ts-expect-error Node's native test runner requires the explicit TypeScript extension.
import { failed_detection, presence_url, token_is_fresh, uses_bridge } from '../lib/local_worker.ts'
import type { LocalDetection, LocalWorker, LoopbackPermission } from '../lib/local_worker'

const api_timeout_ms = 15_000
const bridge_timeout_ms = 3_000
const permission_timeout_ms = 3_000
const presence_header = 'X-Marathon-Worker-Presence'

type PresenceCredential = { token: string; worker_id: string; fetched_at_ms: number }
type LocalWorkerResponse = { status: number; worker: LocalWorker | null }

let presence_credential: PresenceCredential | null = null

export class LocalWorkerError extends Error {
  readonly status: number
  readonly detail: string

  constructor(status: number, detail: string) {
    super(detail)
    this.name = 'LocalWorkerError'
    this.status = status
    this.detail = detail
  }
}

function is_abort_error(error: unknown): boolean {
  return typeof error === 'object' && error !== null && 'name' in error && error.name === 'AbortError'
}

function rethrow_abort(error: unknown, signal?: AbortSignal): void {
  if (signal?.aborted) throw signal.reason ?? error
  if (is_abort_error(error)) throw error
}

function is_timeout_error(error: unknown): boolean {
  return typeof error === 'object' && error !== null && 'name' in error && error.name === 'TimeoutError'
}

function assert_not_aborted(signal?: AbortSignal): void {
  if (signal?.aborted) throw signal.reason ?? new DOMException('Aborted', 'AbortError')
}

function request_signal(signal: AbortSignal | undefined, timeout_ms: number): AbortSignal {
  const timeout_signal = AbortSignal.timeout(timeout_ms)
  return signal ? AbortSignal.any([signal, timeout_signal]) : timeout_signal
}

async function response_json(response: Response, signal?: AbortSignal): Promise<unknown | null> {
  try {
    return await response.json() as unknown
  } catch (error) {
    rethrow_abort(error, signal)
    if (is_timeout_error(error)) throw new LocalWorkerError(0, 'Server nicht erreichbar')
    return null
  }
}

function is_local_worker(value: unknown): value is LocalWorker {
  if (typeof value !== 'object' || value === null) return false
  const worker = value as Partial<LocalWorker>
  return typeof worker.worker_id === 'string'
    && typeof worker.worker_name === 'string'
    && typeof worker.online === 'boolean'
    && typeof worker.status === 'string'
    && typeof worker.approved === 'boolean'
}

function cached_credential(now_ms = Date.now()): PresenceCredential | null {
  if (presence_credential && !token_is_fresh(presence_credential.fetched_at_ms, now_ms)) {
    presence_credential = null
  }
  return presence_credential
}

export function get_local_presence_headers(): Record<string, string> | undefined {
  const credential = cached_credential()
  return credential ? { [presence_header]: credential.token } : undefined
}

async function fetch_bridge_credential(signal?: AbortSignal): Promise<PresenceCredential | null> {
  assert_not_aborted(signal)
  let response: Response
  try {
    response = await fetch(presence_url, {
      targetAddressSpace: 'loopback',
      cache: 'no-store',
      credentials: 'omit',
      signal: request_signal(signal, bridge_timeout_ms),
    } as RequestInit & { targetAddressSpace: 'loopback' })
  } catch (error) {
    rethrow_abort(error, signal)
    return null
  }
  assert_not_aborted(signal)
  if (response.status !== 200) return null
  let result: { worker_id?: unknown; presence_token?: unknown } | null
  try {
    result = await response_json(response, signal) as { worker_id?: unknown; presence_token?: unknown } | null
  } catch (error) {
    rethrow_abort(error, signal)
    return null
  }
  if (typeof result?.worker_id !== 'string' || typeof result.presence_token !== 'string') return null
  const credential = { token: result.presence_token, worker_id: result.worker_id, fetched_at_ms: Date.now() }
  presence_credential = credential
  return credential
}

async function get_bridge_credential(signal?: AbortSignal, refresh = false): Promise<PresenceCredential | null> {
  assert_not_aborted(signal)
  const cached = cached_credential()
  if (!refresh && cached) return cached
  if (refresh) presence_credential = null
  return fetch_bridge_credential(signal)
}

function discard_credential(credential: PresenceCredential): void {
  if (presence_credential?.token === credential.token && presence_credential.worker_id === credential.worker_id) {
    presence_credential = null
  }
}

async function api_fetch(
  path: string,
  options: { method?: 'GET' | 'POST'; body?: unknown; headers?: Record<string, string>; signal?: AbortSignal },
): Promise<Response> {
  const { method = 'GET', body, headers: extra_headers, signal } = options
  const headers: Record<string, string> = { Accept: 'application/json', ...extra_headers }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  assert_not_aborted(signal)
  try {
    const response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'same-origin',
      signal: request_signal(signal, api_timeout_ms),
    })
    assert_not_aborted(signal)
    return response
  } catch (error) {
    rethrow_abort(error, signal)
    throw new LocalWorkerError(0, 'Server nicht erreichbar')
  }
}

async function response_error(response: Response, signal?: AbortSignal): Promise<LocalWorkerError> {
  const fallback = response.statusText || 'Anfrage fehlgeschlagen'
  const result = await response_json(response, signal) as { detail?: unknown } | null
  return new LocalWorkerError(response.status, typeof result?.detail === 'string' ? result.detail : fallback)
}

async function detect_with_token(token: string | null, signal?: AbortSignal): Promise<LocalWorkerResponse> {
  const headers = token ? { [presence_header]: token } : undefined
  try {
    const response = await api_fetch('/api/v1/local-worker', { headers, signal })
    if (response.status !== 200) return { status: response.status, worker: null }
    const result = await response_json(response, signal)
    return { status: response.status, worker: is_local_worker(result) ? result : null }
  } catch (error) {
    rethrow_abort(error, signal)
    return { status: 0, worker: null }
  }
}

export async function query_loopback_permission(signal?: AbortSignal): Promise<LoopbackPermission> {
  assert_not_aborted(signal)
  if (typeof navigator === 'undefined' || !navigator.permissions) return 'unknown'

  let timeout_handle: ReturnType<typeof setTimeout> | undefined
  let abort_handler: (() => void) | undefined
  try {
    const lookup = Promise.resolve()
      .then(() => navigator.permissions.query({ name: 'loopback-network' } as any))
      .then(result => result.state === 'granted' || result.state === 'denied' || result.state === 'prompt'
        ? result.state
        : 'unknown')
    const timeout = new Promise<LoopbackPermission>(resolve => {
      timeout_handle = setTimeout(() => resolve('unknown'), permission_timeout_ms)
    })
    const abort = signal ? new Promise<never>((_resolve, reject) => {
      abort_handler = () => reject(signal.reason ?? new DOMException('Aborted', 'AbortError'))
      signal.addEventListener('abort', abort_handler, { once: true })
      if (signal.aborted) abort_handler()
    }) : null
    const pending = abort
      ? Promise.race([lookup, timeout, abort])
      : Promise.race([lookup, timeout])
    const permission = await pending
    assert_not_aborted(signal)
    return permission
  } catch (error) {
    if (signal?.aborted) throw signal.reason ?? error
    return 'unknown'
  } finally {
    if (timeout_handle !== undefined) clearTimeout(timeout_handle)
    if (signal && abort_handler) signal.removeEventListener('abort', abort_handler)
  }
}

export async function detect_local_worker(options: { interactive: boolean; signal?: AbortSignal }): Promise<LocalDetection> {
  const { interactive, signal } = options
  assert_not_aborted(signal)
  const permission = await query_loopback_permission(signal)

  if (uses_bridge(permission, interactive)) {
    let credential: PresenceCredential | null = null
    try {
      credential = await get_bridge_credential(signal)
    } catch (error) {
      rethrow_abort(error, signal)
    }

    if (credential) {
      let result = await detect_with_token(credential.token, signal)
      if (result.worker) return { state: 'found', worker: result.worker }
      if (result.status === 404) {
        discard_credential(credential)
        try {
          credential = await get_bridge_credential(signal, true)
        } catch (error) {
          rethrow_abort(error, signal)
        }
        if (credential) {
          result = await detect_with_token(credential.token, signal)
          if (result.worker) return { state: 'found', worker: result.worker }
          if (result.status === 404) discard_credential(credential)
        }
      }
    }
  }

  assert_not_aborted(signal)
  const fallback = await detect_with_token(null, signal)
  if (fallback.worker) return { state: 'found', worker: fallback.worker }
  const permission_after = await query_loopback_permission(signal)
  return failed_detection(permission_after, interactive)
}

async function request_entries(worker_id: string, path: string, include_files: boolean, token: string | null, signal?: AbortSignal): Promise<Response> {
  const params = new URLSearchParams({ worker_id, path, include_files: String(include_files) })
  const headers = token ? { [presence_header]: token } : undefined
  return api_fetch(`/api/v1/local-worker/entries?${params}`, { headers, signal })
}

export async function list_local_entries(
  worker_id: string,
  path: string,
  include_files = true,
  signal?: AbortSignal,
): Promise<EntryListing & { worker_id: string }> {
  assert_not_aborted(signal)
  let credential = cached_credential()
  if (credential?.worker_id !== worker_id) credential = null
  let response = await request_entries(worker_id, path, include_files, credential?.token ?? null, signal)

  if (response.status === 403 && credential) {
    discard_credential(credential)
    if (await query_loopback_permission(signal) === 'granted') {
      const refreshed = await get_bridge_credential(signal, true)
      if (refreshed?.worker_id === worker_id) {
        response = await request_entries(worker_id, path, include_files, refreshed.token, signal)
      }
    }
  }

  if (!response.ok) throw await response_error(response, signal)
  const result = await response_json(response, signal)
  if (typeof result !== 'object' || result === null) {
    throw new LocalWorkerError(response.status, response.statusText || 'Ungültige Serverantwort')
  }
  return result as EntryListing & { worker_id: string }
}

export async function exchange_local_link(token: string, signal?: AbortSignal): Promise<{ worker_id: string; worker_name: string }> {
  const response = await api_fetch('/api/v1/local-worker/exchange', { method: 'POST', body: { token }, signal })
  if (!response.ok) throw await response_error(response, signal)
  const result = await response_json(response, signal)
  if (typeof result !== 'object' || result === null) {
    throw new LocalWorkerError(response.status, response.statusText || 'Ungültige Serverantwort')
  }
  return result as { worker_id: string; worker_name: string }
}
