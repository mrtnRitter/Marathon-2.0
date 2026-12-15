import type { Worker } from '../data/types'

export type WorkerDisplayStatus = 'pending_approval' | 'offline' | 'stopped' | 'stopping' | 'draining' | 'unavailable' | 'ready'

export const worker_display_order: WorkerDisplayStatus[] = ['pending_approval', 'offline', 'stopped', 'stopping', 'draining', 'unavailable', 'ready']

export function worker_display_status(worker: Worker, connected = true): WorkerDisplayStatus {
  if (!worker.approved) return 'pending_approval'
  if (!(connected && worker.online)) return 'offline'
  if (worker.status === 'stopped' || worker.status === 'stopping' || worker.status === 'draining') return worker.status
  if (worker.status === 'ready' && !worker.available) return 'unavailable'
  return 'ready'
}

export function worker_status_title(worker: Worker, connected = true): string | undefined {
  if (worker_display_status(worker, connected) !== 'unavailable') return undefined
  return worker.availability_reason.trim() || 'nicht verfügbar'
}

export const can_start = (worker: Worker): boolean =>
  worker.approved && (worker.status === 'stopped' || worker.status === 'draining')

export const can_stop_drain = (worker: Worker): boolean => worker.status === 'ready'

export const can_stop_now = (worker: Worker): boolean =>
  worker.status === 'ready' || worker.status === 'draining'

export const can_delete = (worker: Worker): boolean =>
  worker.id !== 'server-worker' && worker.running_jobs === 0

export const worker_toggle_action = (worker: Worker): 'pause' | 'start' =>
  worker.status === 'ready' ? 'pause' : 'start'

export const worker_stop_confirm_text = (count: number): string =>
  count === 1
    ? '1 laufender Job wird sofort abgebrochen; das Asset kehrt zum letzten fertigen Ausgang zurück.'
    : `${count} laufende Jobs werden sofort abgebrochen; die Assets kehren zum letzten fertigen Ausgang zurück.`

export const worker_action_message = (action: 'start' | 'pause' | 'stop', count: number): string => {
  if (action === 'start') return count === 1 ? 'Worker gestartet' : `${count} Worker gestartet`
  if (action === 'pause') return count === 1 ? 'Worker nimmt keine neuen Jobs an' : `${count} Worker nehmen keine neuen Jobs an`
  return 'Jobs werden abgebrochen'
}
