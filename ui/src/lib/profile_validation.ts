export type ProfileValidationState = {
  status: 'pending' | 'valid' | 'invalid' | 'unavailable'
  errors: Record<string, string>
}

type Timer = ReturnType<typeof setTimeout>

interface ProfileValidationOptions {
  request: (values: Record<string, unknown>, signal: AbortSignal) => Promise<Record<string, string>>
  on_state: (state: ProfileValidationState) => void
  delay_ms?: number
  timeout_ms?: number
  set_timer?: typeof setTimeout
  clear_timer?: typeof clearTimeout
}

interface ValidationRun {
  debounce?: Timer
  timeout?: Timer
  controller?: AbortController
}

/** Debounce validation, releasing the current run even if the request ignores cancellation. */
export function create_profile_validator({
  request, on_state, delay_ms = 300, timeout_ms = 5000,
  set_timer = setTimeout, clear_timer = clearTimeout,
}: ProfileValidationOptions): { schedule(values: Record<string, unknown>): void; dispose(): void } {
  let current: ValidationRun | undefined
  let disposed = false

  function _clear_run(run: ValidationRun) {
    current = undefined
    if (run.debounce !== undefined) clear_timer(run.debounce)
    if (run.timeout !== undefined) clear_timer(run.timeout)
  }

  function _cancel() {
    if (!current) return
    const run = current
    _clear_run(run)
    run.controller?.abort()
  }

  async function _validate(run: ValidationRun, values: Record<string, unknown>) {
    if (current !== run) return
    run.debounce = undefined
    const controller = new AbortController()
    run.controller = controller
    run.timeout = set_timer(() => {
      if (current !== run) return
      _cancel()
      on_state({ status: 'unavailable', errors: {} })
    }, timeout_ms)

    let state: ProfileValidationState
    try {
      const errors = await request(values, controller.signal)
      state = { status: Object.keys(errors).length === 0 ? 'valid' : 'invalid', errors }
    } catch {
      state = { status: 'unavailable', errors: {} }
    }
    if (current !== run) return
    _clear_run(run)
    on_state(state)
  }

  return {
    schedule(values) {
      if (disposed) return
      _cancel()
      const run: ValidationRun = {}
      current = run
      run.debounce = set_timer(() => { void _validate(run, values) }, delay_ms)
      on_state({ status: 'pending', errors: {} })
    },
    dispose() {
      disposed = true
      _cancel()
    },
  }
}

/** Block saving only when validation found errors in the current values. */
export function profile_validation_blocks_save(status: ProfileValidationState['status']): boolean {
  return status === 'invalid'
}
