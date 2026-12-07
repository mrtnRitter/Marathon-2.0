import { useLayoutEffect, useRef, useState } from 'react'
import { LocalWorkerError, exchange_local_link } from '../data/local_worker'
import './WorkerControlPage.css'

type PageState =
  | { kind: 'loading' }
  | { kind: 'success'; worker_name: string }
  | { kind: 'error'; detail: string }

const invalid_link_message = 'Link ungültig oder abgelaufen. Bitte im Tray-Menü erneut „Mit diesem Browser verbinden“ wählen.'

export function WorkerPresencePage() {
  const [state, set_state] = useState<PageState>({ kind: 'loading' })
  const exchange_started = useRef(false)

  useLayoutEffect(() => {
    if (exchange_started.current) return
    exchange_started.current = true

    const url = new URL(window.location.href)
    const token = url.searchParams.get('token')
    if (url.searchParams.has('token')) {
      url.searchParams.delete('token')
      window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`)
    }

    if (token === null) {
      set_state({ kind: 'error', detail: invalid_link_message })
      return
    }

    void exchange_local_link(token)
      .then(({ worker_name }) => set_state({ kind: 'success', worker_name }))
      .catch((error: unknown) => {
        const detail = error instanceof LocalWorkerError
          ? error.detail
          : error instanceof Error ? error.message : 'Anfrage fehlgeschlagen'
        set_state({ kind: 'error', detail })
      })
  }, [])

  return (
    <main className="worker-control-page">
      <div className="worker-control-content">
        {state.kind === 'loading' && <div className="worker-control-card" role="status">Browser wird verbunden …</div>}
        {state.kind === 'success' && (
          <section className="worker-control-card" role="status">
            <p>Dieser Browser ist jetzt mit {state.worker_name} verbunden.</p>
            <a href="/">Zu Marathon</a>
          </section>
        )}
        {state.kind === 'error' && <div className="worker-control-error" role="alert">{state.detail}</div>}
      </div>
    </main>
  )
}
