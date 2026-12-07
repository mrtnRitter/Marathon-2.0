export const local_bridge_port = 47125
export const presence_url = `http://127.0.0.1:${local_bridge_port}/presence`
export const token_max_age_ms = 240_000
export const no_client_message = 'Für „Dieser Rechner“ brauchst Du den Marathon-Client. Ist er installiert, starte ihn (Tray-Icon).'
export const denied_message = 'Dein Browser erlaubt keinen Zugriff auf diesen Rechner. Erlaube ihn in den Website-Einstellungen des Browsers oder wähle im Tray-Menü des Marathon-Clients „Mit diesem Browser verbinden“.'

export type LoopbackPermission = 'granted' | 'denied' | 'prompt' | 'unknown'

export type LocalWorker = {
  worker_id: string
  worker_name: string
  online: boolean
  status: string
  approved: boolean
}

export type LocalDetection = { state: 'found'; worker: LocalWorker } | { state: 'no_client' } | { state: 'denied' } | { state: 'idle' }

export function uses_bridge(permission: LoopbackPermission, interactive: boolean): boolean {
  return permission === 'granted' || (interactive && permission !== 'denied')
}

export function failed_detection(permission_after: LoopbackPermission, interactive: boolean): LocalDetection {
  if (!interactive) return { state: 'idle' }
  return permission_after === 'denied' ? { state: 'denied' } : { state: 'no_client' }
}

export function token_is_fresh(fetched_at_ms: number, now_ms: number): boolean {
  const age_ms = now_ms - fetched_at_ms
  return age_ms >= 0 && age_ms < token_max_age_ms
}
