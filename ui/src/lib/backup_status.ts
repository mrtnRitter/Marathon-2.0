import type { BackupStatus } from '../data/types'
// @ts-expect-error The Node test runner requires an explicit TypeScript extension.
import { format_datetime } from './format.ts'

/** Describes whether automatic backups are available. */
export function auto_text(status: BackupStatus): string {
  return status.auto.active ? 'Auto-Backup an' : 'Auto-Backup aus'
}

/** Describes the last backup, if one has completed. */
export function last_backup_text(status: BackupStatus): string {
  const result = status.last_result
  if (!result) return 'Letztes Backup: noch keins'
  return `Letztes Backup: ${format_datetime(result.finished_at)} – ${result.message}`
}

/** Describes the next scheduled backup, if one is available. */
export function next_backup_text(status: BackupStatus): string {
  return status.next_run_at ? `Nächstes Backup: ${format_datetime(status.next_run_at)}` : 'Nächstes Backup: –'
}

/** Combines the three backup status values into the single settings status row. */
export function backup_status_line(status: BackupStatus): string {
  return [auto_text(status), last_backup_text(status), next_backup_text(status)].join(' – ')
}

/** Describes a currently running backup. */
export function running_text(status: BackupStatus): string | null {
  return status.running ? `Backup läuft seit ${format_datetime(status.running.started_at)}` : null
}

/** Returns the polling delay for the current backup state. */
export function poll_interval_ms(status: BackupStatus): number {
  return status.running || status.restore ? 2_000 : 30_000
}

/** Explains why a manual backup cannot start from the saved settings. */
export function run_disabled_reason(status: BackupStatus): string | null {
  return status.settings.path.trim() ? null : 'Kein Backup-Ordner eingetragen'
}

export type RestoreCheckState =
  | { state: 'idle' | 'checking' }
  | { state: 'failed'; error: string }
  | { state: 'ready'; encrypted: boolean }

/** Returns whether a restore check still belongs to the selected file and active request. */
export function restore_check_is_current(check_id: number, current_id: number, signal: AbortSignal): boolean {
  return check_id === current_id && !signal.aborted
}

/** Only panel-local restore updates depend on visibility. */
export function restore_response_actions(panel_open: boolean): { update_panel: boolean } {
  return { update_panel: panel_open }
}

/** Rejects a restore response when a later status event has already arrived. */
export function restore_response_is_current(request_sequence: number, current_sequence: number): boolean {
  return request_sequence === current_sequence
}

/** Shows password controls unless a successful check confirms the backup is unencrypted. */
export function restore_password_fields_visible(check: RestoreCheckState): boolean {
  return check.state !== 'ready' || check.encrypted
}

/** Restore is available only after the selected backup has passed its check. */
export function restore_disabled(check: RestoreCheckState): boolean {
  return check.state !== 'ready'
}

/** Reports whether the password confirmation differs from the new password. */
export function password_mismatch(a: string, b: string): string | null {
  return a === b ? null : 'Passwörter stimmen nicht überein'
}

/** Describes a restore currently in progress. */
export function restore_text(status: BackupStatus): string | null {
  if (!status.restore) return null
  return status.restore.state === 'preparing'
    ? 'Backup wird vorbereitet …'
    : 'Backup wird eingespielt – Marathon startet neu'
}

/** Describes the last restore, if one has completed. */
export function last_restore_text(status: BackupStatus): string | null {
  const result = status.last_restore
  if (!result) return null
  return `Letztes Einspielen: ${result.message} (${format_datetime(result.finished_at)})`
}

/** Defaults to retaining the entered password as the future backup password. */
export function default_use_password(password_set: boolean): boolean {
  return !password_set
}

export const restore_confirm_text = 'Backup einspielen? Die gewählten Teile werden ersetzt, Marathon startet danach neu. Laufende Jobs des Server-Workers werden abgebrochen.'
export const keep_help_text = 'Automatische Backups; ältere werden gelöscht, manuelle bleiben'


export interface BackupPoller {
  start(): void
  schedule(status: BackupStatus): void
  stop(): void
}

/** Polls backup status with bounded, cancellable requests and timer cleanup. */
export function create_backup_poller(options: {
  get_status: (ignore_connection_error: boolean, signal: AbortSignal) => Promise<BackupStatus>
  on_status: (status: BackupStatus) => void
  on_error: (error: unknown, ignored: boolean) => void
  set_timeout?: (callback: () => void, delay_ms: number) => number
  clear_timeout?: (timer: number) => void
}): BackupPoller {
  let active = false
  let generation = 0
  let current_status: BackupStatus | null = null
  let timer: number | null = null
  let request_controller: AbortController | null = null
  const set_timeout = options.set_timeout ?? ((callback, delay_ms) => window.setTimeout(callback, delay_ms))
  const clear_timeout = options.clear_timeout ?? (timer_id => window.clearTimeout(timer_id))

  const schedule_delay = (delay_ms: number) => {
    if (!active) return
    if (timer !== null) clear_timeout(timer)
    timer = set_timeout(() => {
      timer = null
      void poll_status()
    }, delay_ms)
  }

  const poll_status = async () => {
    if (!active) return
    const request_generation = generation
    const ignore_connection_error = current_status?.restore?.state === 'restarting'
    const controller = new AbortController()
    request_controller = controller
    try {
      const next_status = await options.get_status(ignore_connection_error, controller.signal)
      if (!active || request_generation !== generation) return
      current_status = next_status
      options.on_status(next_status)
      schedule_delay(poll_interval_ms(next_status))
    } catch (error) {
      if (!active || request_generation !== generation) return
      options.on_error(error, ignore_connection_error)
      schedule_delay(current_status ? poll_interval_ms(current_status) : 30_000)
    } finally {
      if (request_controller === controller) request_controller = null
    }
  }

  return {
    start() {
      if (active) return
      active = true
      void poll_status()
    },
    schedule(status) {
      if (!active) return
      generation += 1
      request_controller?.abort()
      request_controller = null
      current_status = status
      schedule_delay(poll_interval_ms(status))
    },
    stop() {
      active = false
      generation += 1
      if (timer !== null) clear_timeout(timer)
      timer = null
      request_controller?.abort()
      request_controller = null
    },
  }
}
