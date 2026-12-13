import type { AssetMessage, AssetStatus, JobStatus, LogLevel, StepStatus, Worker, WorkerStatus, Workflow } from '../data/types'
import type { WorkerDisplayStatus } from '../lib/worker_actions'

export interface StatusMeta {
  label: string
  color: string
}

const color = (name: string) => `var(--status-${name})`

export const asset_status_meta: Record<AssetStatus, StatusMeta> = {
  pending: { label: 'Ausstehend', color: color('pending') },
  in_progress: { label: 'In Arbeit', color: color('in-progress') },
  done: { label: 'Erledigt', color: color('done') },
  failed: { label: 'Fehlgeschlagen', color: color('failed') },
  on_hold: { label: 'Angehalten', color: color('on-hold') },
  cancelled: { label: 'Abgebrochen', color: color('offline') },
}

export const asset_statuses = Object.keys(asset_status_meta) as AssetStatus[]

export const step_status_meta: Record<StepStatus, StatusMeta> = {
  waiting: { label: 'wartet', color: color('pending') },
  running: { label: 'läuft', color: color('in-progress') },
}

export const worker_status_meta: Record<WorkerStatus, StatusMeta> = {
  ready: { label: 'bereit', color: color('done') },
  draining: { label: 'Keine neuen Jobs', color: color('on-hold') },
  stopping: { label: 'Wird gestoppt', color: color('failed') },
  stopped: { label: 'gestoppt', color: color('failed') },
}

export const worker_approval_meta: StatusMeta = { label: 'wartet auf Freigabe', color: color('pending') }

export const worker_display_meta: Record<WorkerDisplayStatus, StatusMeta> = {
  pending_approval: { label: 'wartet auf Freigabe', color: color('pending') },
  offline: { label: 'Offline', color: color('offline') },
  stopped: { label: 'gestoppt', color: color('failed') },
  stopping: { label: 'Wird gestoppt', color: color('failed') },
  draining: { label: 'Keine neuen Jobs', color: color('on-hold') },
  unavailable: { label: 'nicht verfügbar', color: color('on-hold') },
  ready: { label: 'bereit', color: color('done') },
}

export const job_status_meta: Record<JobStatus, StatusMeta> = {
  open: { label: 'offen', color: color('pending') },
  assigned: { label: 'zugeteilt', color: color('pending') },
  running: { label: 'läuft', color: color('in-progress') },
  cancelling: { label: 'wird abgebrochen', color: color('on-hold') },
  succeeded: { label: 'erfolgreich', color: color('done') },
  failed: { label: 'fehlgeschlagen', color: color('failed') },
  cancelled: { label: 'abgebrochen', color: color('offline') },
  interrupted: { label: 'unterbrochen', color: color('failed') },
}

export const job_statuses = Object.keys(job_status_meta) as JobStatus[]

export const module_counter_meta: Record<'new' | 'discovered' | 'waiting' | 'running' | 'done' | 'failed', StatusMeta> = {
  new: { label: 'neu', color: 'var(--accent)' },
  discovered: { label: 'erfasst', color: color('done') },
  waiting: { label: 'wartet', color: color('pending') },
  running: { label: 'läuft', color: color('in-progress') },
  done: { label: 'erledigt', color: color('done') },
  failed: { label: 'fehlgeschlagen', color: color('failed') },
}

export const log_level_color: Record<LogLevel, string> = {
  debug: 'var(--text-dim)',
  info: 'var(--text-muted)',
  warn: color('on-hold'),
  error: color('failed'),
}

export const active_meta = (active: boolean): StatusMeta =>
  active ? { label: 'aktiv', color: color('done') } : { label: 'gestoppt', color: color('failed') }

export const workflow_state_meta = (workflow: Pick<Workflow, 'active' | 'pausing' | 'paused'>): StatusMeta =>
  workflow.pausing
    ? { label: 'Wird pausiert', color: color('on-hold') }
    : workflow.paused
      ? { label: 'pausiert', color: color('on-hold') }
      : active_meta(workflow.active)

export const shown_worker_status = (worker: Worker, _connected: boolean): WorkerStatus => worker.status

export const is_online = (worker: Worker, connected = true) => connected && worker.online

export const online_meta = (online: boolean): StatusMeta => online ? { label: 'Online', color: color('done') } : { label: 'Offline', color: color('offline') }

export const message_kind_color: Record<AssetMessage['kind'], string> = {
  success: color('done'),
  error: color('failed'),
  info: 'var(--text-muted)',
}

/** Color of a module output; success and error use status colors. */
export const output_color = (output_id: string) => output_id === 'success' ? color('done') : output_id === 'error' ? color('failed') : 'var(--text-muted)'
