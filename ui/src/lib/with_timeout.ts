/** Bound a request and its wait even if the dependency ignores abort. */
export async function with_timeout<T>(run: (signal: AbortSignal) => Promise<T>, timeout_ms: number, parent_signal?: AbortSignal): Promise<T> {
  parent_signal?.throwIfAborted()
  const controller = new AbortController()
  let reject_wait: (reason: unknown) => void = () => {}
  const stopped = new Promise<never>((_, reject) => { reject_wait = reject })
  const stop = (reason: unknown) => {
    reject_wait(reason)
    controller.abort(reason)
  }
  const on_abort = () => stop(parent_signal?.reason)
  parent_signal?.addEventListener('abort', on_abort, { once: true })
  const timer = setTimeout(() => stop(new DOMException('Zeitlimit erreicht', 'TimeoutError')), timeout_ms)
  try {
    const result = await Promise.race([stopped, Promise.resolve().then(() => {
      controller.signal.throwIfAborted()
      return run(controller.signal)
    })])
    controller.signal.throwIfAborted()
    return result
  } finally {
    clearTimeout(timer)
    parent_signal?.removeEventListener('abort', on_abort)
  }
}
