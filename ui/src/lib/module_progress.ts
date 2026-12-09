import type { ProgressEntry } from '../data/types'

export type ProgressView = 'rate' | 'eta' | 'percent'

export interface ProgressViewStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

function finite_number(value: number | null | undefined): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function padded(value: number): string {
  return String(value).padStart(2, '0')
}

export function format_rate(rate: number | null | undefined, unit: string | null | undefined): string | null {
  if (!finite_number(rate)) return null
  if (unit === 'MB/s') return rate.toLocaleString('de-DE', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + ' MB/s'
  if (unit === 'fps') return String(Math.round(rate)) + ' fps'
  if (unit === 'x') return rate.toLocaleString('de-DE', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + 'x'
  return null
}

export function format_eta(seconds: number | null | undefined): string | null {
  if (!finite_number(seconds)) return null
  const total_seconds = Math.ceil(Math.max(0, seconds))
  const hours = Math.floor(total_seconds / 3600)
  const minutes = Math.floor(total_seconds % 3600 / 60)
  const remainder = total_seconds % 60
  return hours > 0
    ? 'ETA ' + hours + ':' + padded(minutes) + ':' + padded(remainder)
    : 'ETA ' + minutes + ':' + padded(remainder)
}

export function format_percent(done: number | null | undefined): string | null {
  if (!finite_number(done)) return null
  const percent = Math.min(100, Math.max(0, Math.floor(done * 100)))
  return String(percent) + ' %'
}

export function format_wait(seconds: number | null | undefined): string | null {
  if (!finite_number(seconds)) return null
  const total_seconds = Math.ceil(seconds)
  if (total_seconds < 60) return String(total_seconds) + ' s'
  return String(Math.floor(total_seconds / 60)) + ':' + padded(total_seconds % 60)
}

export function format_scan(seconds: number | null | undefined): string | null {
  return finite_number(seconds) ? String(Math.floor(seconds)) + ' s' : null
}

export function progress_fill(entry: ProgressEntry): number | null {
  if (entry.kind === 'scan' || !finite_number(entry.done)) return null
  return Math.min(1, Math.max(0, entry.done))
}

export function progress_label(entry: ProgressEntry, view: ProgressView): string | null {
  if (entry.kind === 'wait') return format_wait(entry.remaining_s)
  if (entry.kind === 'scan') return format_scan(entry.elapsed_s)
  if (view === 'eta') return format_eta(entry.eta_s)
  if (view === 'percent') return format_percent(entry.done)
  return format_rate(entry.rate, entry.unit)
}

export function effective_progress_view(entry: ProgressEntry, view: ProgressView): ProgressView | null {
  if (entry.kind !== 'job') return view
  const views: ProgressView[] = ['rate', 'eta', 'percent']
  const start = views.indexOf(view)
  for (let offset = 0; offset < views.length; offset++) {
    const candidate = views[(start + offset) % views.length]
    if (progress_label(entry, candidate) !== null) return candidate
  }
  return null
}

export function next_available_progress_view(entry: ProgressEntry, shown: ProgressView): ProgressView {
  if (entry.kind !== 'job') return shown
  const views: ProgressView[] = ['rate', 'eta', 'percent']
  const start = views.indexOf(shown)
  for (let offset = 1; offset < views.length; offset++) {
    const candidate = views[(start + offset) % views.length]
    if (progress_label(entry, candidate) !== null) return candidate
  }
  return shown
}

export function next_progress_view(view: ProgressView): ProgressView {
  if (view === 'rate') return 'eta'
  if (view === 'eta') return 'percent'
  return 'rate'
}

export function progress_view_key(workflow_id: string, module_id: string): string {
  return 'marathon.progress_view.' + workflow_id + '.' + module_id
}

export function load_progress_view(storage: ProgressViewStorage | null | undefined, key: string): ProgressView {
  try {
    const value = storage?.getItem(key)
    return value === 'rate' || value === 'eta' || value === 'percent' ? value : 'rate'
  } catch {
    return 'rate'
  }
}

export function save_progress_view(storage: ProgressViewStorage | null | undefined, key: string, view: ProgressView): void {
  try {
    storage?.setItem(key, view)
  } catch {}
}

export interface ProgressPollingOptions<T> {
  load: (signal: AbortSignal) => Promise<T>
  on_result: (value: T | null) => void
  is_visible: () => boolean
  interval_ms?: number
  timeout_ms?: number
  set_timer?: (callback: () => void, delay: number) => ReturnType<typeof setTimeout>
  clear_timer?: (timer: ReturnType<typeof setTimeout>) => void
}

export interface ProgressPolling {
  stop(): void
  wake(): void
}

type PollResult<T> = { kind: 'value'; value: T } | { kind: 'failure' } | { kind: 'timeout' } | { kind: 'stopped' }

export function start_progress_polling<T>({
  load,
  on_result,
  is_visible,
  interval_ms = 1000,
  timeout_ms = 5000,
  set_timer = (callback, delay) => setTimeout(callback, delay),
  clear_timer = timer => clearTimeout(timer),
}: ProgressPollingOptions<T>): ProgressPolling {
  let stopped = false
  let active = false
  let wake_requested = false
  let interval_timer: ReturnType<typeof setTimeout> | null = null
  let timeout_timer: ReturnType<typeof setTimeout> | null = null
  let controller: AbortController | null = null
  let cancel_active: (() => void) | null = null

  const clear_interval_timer = () => {
    if (interval_timer === null) return
    clear_timer(interval_timer)
    interval_timer = null
  }

  const clear_timeout_timer = () => {
    if (timeout_timer === null) return
    clear_timer(timeout_timer)
    timeout_timer = null
  }

  const schedule = (delay: number) => {
    if (stopped || interval_timer !== null || !is_visible()) return
    interval_timer = set_timer(() => {
      interval_timer = null
      void poll()
    }, delay)
  }

  const poll = async (): Promise<void> => {
    if (stopped || active || !is_visible()) return
    active = true
    wake_requested = false
    const request_controller = new AbortController()
    controller = request_controller
    let cancel_request: (() => void) | null = null
    const stopped_result = new Promise<PollResult<T>>(resolve => {
      cancel_request = () => resolve({ kind: 'stopped' })
    })
    cancel_active = () => cancel_request?.()
    const timeout_result = new Promise<PollResult<T>>(resolve => {
      timeout_timer = set_timer(() => {
        request_controller.abort()
        resolve({ kind: 'timeout' })
      }, timeout_ms)
    })
    let load_result: Promise<PollResult<T>>
    try {
      load_result = Promise.resolve(load(request_controller.signal))
        .then(value => ({ kind: 'value', value } as const), () => ({ kind: 'failure' } as const))
    } catch {
      load_result = Promise.resolve({ kind: 'failure' })
    }

    let result: PollResult<T>
    try {
      result = await Promise.race([load_result, timeout_result, stopped_result])
    } catch {
      result = { kind: 'failure' }
    }
    clear_timeout_timer()
    if (result.kind === 'timeout') request_controller.abort()
    if (controller === request_controller) controller = null
    cancel_active = null
    active = false

    if (stopped) return
    try {
      on_result(result.kind === 'value' ? result.value : null)
    } catch {}
    const delay = wake_requested ? 0 : interval_ms
    wake_requested = false
    schedule(delay)
  }

  const stop = () => {
    if (stopped) return
    stopped = true
    clear_interval_timer()
    clear_timeout_timer()
    controller?.abort()
    cancel_active?.()
    wake_requested = false
  }

  const wake = () => {
    if (stopped) return
    if (!is_visible()) {
      clear_interval_timer()
      wake_requested = false
      return
    }
    clear_interval_timer()
    if (active) {
      wake_requested = true
      return
    }
    void poll()
  }

  void poll()
  return { stop, wake }
}
