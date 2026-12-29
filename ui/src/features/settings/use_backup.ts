import { useEffect, useRef, useState } from 'react'
import { get_backup, run_backup as api_run_backup, save_backup_settings } from '../../data/api'
import type { BackupSettings, BackupStatus, ScheduleInput } from '../../data/types'
import { create_backup_poller, restore_response_is_current, run_disabled_reason } from '../../lib/backup_status'
import type { BackupPoller } from '../../lib/backup_status'

export interface BackupController {
  status: BackupStatus | null
  path: string
  set_path: (value: string) => void
  keep: number
  set_keep: (value: number) => void
  schedule: ScheduleInput | null
  set_schedule: (value: ScheduleInput | null) => void
  loading: boolean
  saving: boolean
  settings_changed: boolean
  backup_running: boolean
  poll_error: string
  action_error: string
  disabled_reason: string | null
  save_settings: () => Promise<void>
  start_backup: () => Promise<void>
  apply_status: (status: BackupStatus) => void
  begin_restore: () => number
  apply_restore_status: (status: BackupStatus, request_sequence: number) => void
}

function read_settings(status: BackupStatus): { path: string; keep: number; schedule: ScheduleInput | null } {
  const { path, every, unit, start, keep } = status.settings
  const schedule = every !== null && unit !== null && start !== null ? { every, unit, start } : null
  return { path, keep, schedule }
}

function error_message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export function use_backup(enabled: boolean): BackupController {
  const [status, set_status] = useState<BackupStatus | null>(null)
  const status_ref = useRef<BackupStatus | null>(null)
  const [path, set_path] = useState('')
  const [keep, set_keep] = useState(14)
  const [schedule, set_schedule] = useState<ScheduleInput | null>(null)
  const [saving, set_saving] = useState(false)
  const [settings_baseline, set_settings_baseline] = useState<BackupSettings | null>(null)
  const [backup_running, set_backup_running] = useState(false)
  const [poll_error, set_poll_error] = useState('')
  const [action_error, set_action_error] = useState('')
  const initialized = useRef(false)
  const poller_ref = useRef<BackupPoller | null>(null)
  const restore_sequence = useRef(0)

  useEffect(() => {
    if (!enabled) return
    const poller = create_backup_poller({
      get_status: get_backup,
      on_status: next_status => {
        restore_sequence.current += 1
        status_ref.current = next_status
        set_status(next_status)
        set_poll_error('')
        if (!initialized.current) {
          const settings = read_settings(next_status)
          set_path(settings.path)
          set_keep(settings.keep)
          set_schedule(settings.schedule)
          set_settings_baseline({ ...next_status.settings })
          initialized.current = true
        }
      },
      on_error: (error, ignored) => {
        if (!ignored) set_poll_error(error_message(error))
      },
    })
    poller_ref.current = poller
    poller.start()
    return () => {
      poller.stop()
      if (poller_ref.current === poller) poller_ref.current = null
    }
  }, [enabled])

  const apply_status = (next_status: BackupStatus) => {
    restore_sequence.current += 1
    status_ref.current = next_status
    set_status(next_status)
    set_poll_error('')
    poller_ref.current?.schedule(next_status)
  }

  const begin_restore = () => {
    const request_sequence = ++restore_sequence.current
    if (status_ref.current) poller_ref.current?.schedule(status_ref.current)
    return request_sequence
  }

  const apply_restore_status = (next_status: BackupStatus, request_sequence: number) => {
    if (!restore_response_is_current(request_sequence, restore_sequence.current)) return
    apply_status(next_status)
  }

  const save_settings = async () => {
    if (!status_ref.current) return
    set_saving(true)
    set_action_error('')
    const input: BackupSettings = {
      path,
      every: schedule?.every ?? null,
      unit: schedule?.unit ?? null,
      start: schedule?.start ?? null,
      keep,
    }
    try {
      const next_status = await save_backup_settings(input)
      apply_status(next_status)
      const saved = read_settings(next_status)
      set_path(saved.path)
      set_keep(saved.keep)
      set_schedule(saved.schedule)
      set_settings_baseline({ ...next_status.settings })
    } catch (error) {
      set_action_error(error_message(error))
      throw error
    } finally {
      set_saving(false)
    }
  }

  const start_backup = async () => {
    set_backup_running(true)
    set_action_error('')
    try {
      apply_status(await api_run_backup())
    } catch (error) {
      set_action_error(error_message(error))
    } finally {
      set_backup_running(false)
    }
  }

  return {
    status,
    path,
    set_path,
    keep,
    set_keep,
    schedule,
    set_schedule,
    loading: enabled && status === null,
    saving,
    settings_changed: settings_baseline !== null && (
      path !== settings_baseline.path ||
      keep !== settings_baseline.keep ||
      (schedule?.every ?? null) !== settings_baseline.every ||
      (schedule?.unit ?? null) !== settings_baseline.unit ||
      (schedule?.start ?? null) !== settings_baseline.start
    ),
    backup_running,
    poll_error,
    action_error,
    disabled_reason: status ? run_disabled_reason(status) : 'Backup-Status wird geladen',
    save_settings,
    start_backup,
    apply_status,
    begin_restore,
    apply_restore_status,
  }
}
