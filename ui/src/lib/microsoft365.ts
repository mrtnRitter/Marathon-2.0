import type { Microsoft365Certificate, Microsoft365Settings } from '../data/types'

export function microsoft365_status_text(settings: Microsoft365Settings): string {
  if (settings.error !== null) return settings.error
  if (settings.connected) return `Verbunden als ${settings.account}`
  return 'Nicht verbunden'
}

export function can_connect_microsoft365(settings: Microsoft365Settings): boolean {
  return settings.tenant_id.trim().length > 0
    && settings.client_id.trim().length > 0
    && settings.certificate !== null
}

function _local_certificate_date(iso: string): string {
  const date = new Date(iso)
  const day = String(date.getDate()).padStart(2, '0')
  const month = String(date.getMonth() + 1).padStart(2, '0')
  return `${day}.${month}.${date.getFullYear()}`
}

export function certificate_text(certificate: Microsoft365Certificate): string {
  return `Gültig bis ${_local_certificate_date(certificate.expires_at)} · Fingerabdruck ${certificate.thumbprint}`
}

export function pending_certificate_text(certificate: Microsoft365Certificate): string {
  return `Neues Zertifikat: gültig bis ${_local_certificate_date(certificate.expires_at)} · Fingerabdruck ${certificate.thumbprint}`
}

export const certificate_year_options: { value: 1 | 2 | 3; label: string }[] = [
  { value: 1, label: '1 Jahr' },
  { value: 2, label: '2 Jahre' },
  { value: 3, label: '3 Jahre' },
]

export function generate_certificate_label(settings: Microsoft365Settings): string {
  return settings.certificate === null ? 'Zertifikat erzeugen' : 'Neues Zertifikat erzeugen'
}

export function microsoft365_connect_label(settings: Microsoft365Settings): string {
  return settings.connected ? 'Neu verbinden' : 'Mit Microsoft 365 verbinden'
}

export function watch_popup(
  popup: { closed: boolean },
  on_closed: () => void,
  options: {
    interval_ms?: number
    max_ms?: number
    set_interval?: (fn: () => void, ms: number) => unknown
    clear_interval?: (handle: unknown) => void
    now?: () => number
  } = {},
): () => void {
  const interval_ms = options.interval_ms ?? 500
  const max_ms = options.max_ms ?? 600_000
  const set_interval = options.set_interval ?? ((fn, ms) => globalThis.setInterval(fn, ms))
  const clear_interval = options.clear_interval ?? (handle => globalThis.clearInterval(handle as number))
  const now = options.now ?? Date.now
  const started_at = now()
  let active = true
  let has_handle = false
  let handle: unknown

  const stop = (): void => {
    if (!active) return
    active = false
    if (has_handle) clear_interval(handle)
  }

  const check = (): void => {
    if (!active) return
    let closed = false
    try {
      closed = popup.closed
    } catch {
      closed = false
    }
    if (!closed && now() - started_at < max_ms) return
    stop()
    on_closed()
  }

  handle = set_interval(check, interval_ms)
  has_handle = true
  if (!active) clear_interval(handle)
  return stop
}
