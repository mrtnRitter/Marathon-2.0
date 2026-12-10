import { useEffect, useState } from 'react'
import { client_download_url, get_client_info } from '../data/api'
import type { ClientInfo } from '../data/types'
import './DownloadPage.css'

type DownloadState =
  | { kind: 'loading' }
  | { kind: 'loaded'; info: ClientInfo }
  | { kind: 'error' }

export function DownloadPage() {
  const [state, set_state] = useState<DownloadState>({ kind: 'loading' })

  useEffect(() => {
    let active = true
    void get_client_info()
      .then(info => {
        if (active) set_state({ kind: 'loaded', info })
      })
      .catch(() => {
        if (active) set_state({ kind: 'error' })
      })
    return () => { active = false }
  }, [])

  return (
    <main className="download-page">
      <section className="download-card panel">
        <img className="download-logo" src="/favicon.svg" alt="Marathon" width="64" height="64" />
        <h1>Marathon-Worker für Windows</h1>
        <p className="download-description">Der Marathon-Worker ist ein kleines Programm für Deinen Windows-Rechner. Er startet mit Windows, übernimmt Aufträge von Marathon und bearbeitet sie auf diesem Rechner. Außerdem kannst Du im Datei-Dialog die Ordner dieses Rechners auswählen.</p>
        {state.kind === 'loaded' && state.info.available ? (
          <a className="button primary" href={client_download_url} download>Client herunterladen</a>
        ) : (
          <button className="button primary" type="button" disabled>Client herunterladen</button>
        )}
        {state.kind === 'loading' && <p className="download-version" role="status">Lädt</p>}
        {state.kind === 'loaded' && state.info.available && <p className="download-version">Version {state.info.version ?? '—'}</p>}
        {state.kind === 'loaded' && !state.info.available && state.info.detail && <p className="download-detail">{state.info.detail}</p>}
        {state.kind === 'error' && <p className="download-error" role="alert">Server nicht erreichbar</p>}
      </section>
    </main>
  )
}
