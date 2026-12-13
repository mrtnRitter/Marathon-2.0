import { useEffect, useRef, useState } from 'react'
import { FormSection } from '../../components/FormField'
import { FileBrowserDialog } from '../../components/FileBrowserDialog'
import { notify } from '../../components/Toast'
import { check_restore_backup, get_backup, remove_backup_password, restore_backup, run_backup, save_backup_settings, set_backup_password } from '../../data/api'
import type { BackupSettings, BackupStatus, ScheduleInput, ScheduleUnit } from '../../data/types'
import { auto_text, create_backup_poller, default_use_password, keep_help_text, last_backup_text, last_restore_text, next_backup_text, password_mismatch, restore_check_is_current, restore_confirm_text, restore_disabled, restore_password_fields_visible, restore_text, run_disabled_reason, running_text } from '../../lib/backup_status'
import type { BackupPoller, RestoreCheckState } from '../../lib/backup_status'
import { default_schedule, from_local_input, normalize_interval, schedule_error, schedule_unit_meta, to_local_input } from '../../lib/schedule'

function BackupScheduleFields({ value, on_change, disabled }: { value: ScheduleInput | null; on_change: (value: ScheduleInput | null) => void; disabled: boolean }) {
  const [every_text, set_every_text] = useState(value ? String(value.every) : '')

  useEffect(() => {
    if (value && Number.isFinite(value.every) && value.every >= 1) set_every_text(String(value.every))
  }, [value?.every])

  const on_every_change = (text: string) => {
    set_every_text(text)
    if (value) on_change({ ...value, every: text.trim() === '' ? Number.NaN : Number(text) })
  }

  const normalize_current_interval = () => {
    if (!value) return
    const every = Number(every_text)
    if (!Number.isInteger(every) || every < 1) return
    const normalized = normalize_interval(every, value.unit)
    set_every_text(String(normalized.every))
    on_change({ ...value, ...normalized })
  }

  const change_unit = (unit: ScheduleUnit) => {
    if (!value) return
    const every = every_text.trim() === '' ? Number.NaN : Number(every_text)
    const normalized = normalize_interval(every, unit)
    if (Number.isInteger(every) && every >= 1) set_every_text(String(normalized.every))
    on_change({ ...value, ...normalized })
  }

  const error = schedule_error(value)
  return (
    <>
      <div className="form-field">
        <label htmlFor="backup-auto" className="form-field-label">Automatisch sichern</label>
        <div className="form-field-control">
          <label className="form-switch">
            <input id="backup-auto" type="checkbox" checked={value !== null} disabled={disabled} onChange={event => on_change(event.target.checked ? default_schedule(new Date()) : null)} />
            <span className="form-switch-track" />
          </label>
        </div>
      </div>
      {value && <>
        <div className="form-field">
          <label htmlFor="backup-schedule-every" className="form-field-label">Alle</label>
          <div className="form-field-control" style={{ display: 'flex', gap: 'var(--space-2)' }}>
            <input id="backup-schedule-every" className="input" type="number" min={1} max={schedule_unit_meta[value.unit].max} value={every_text} disabled={disabled} onChange={event => on_every_change(event.target.value)} onBlur={normalize_current_interval} />
            <select className="input" aria-label="Zeiteinheit" value={value.unit} disabled={disabled} onChange={event => change_unit(event.target.value as ScheduleUnit)}>
              {(Object.keys(schedule_unit_meta) as ScheduleUnit[]).map(unit => <option key={unit} value={unit}>{schedule_unit_meta[unit].label}</option>)}
            </select>
          </div>
        </div>
        <div className="form-field">
          <label htmlFor="backup-schedule-start" className="form-field-label">Erster Start</label>
          <div className="form-field-control">
            <input id="backup-schedule-start" className="input" type="datetime-local" value={to_local_input(value.start)} disabled={disabled} onChange={event => on_change({ ...value, start: from_local_input(event.target.value) })} />
          </div>
        </div>
        {error && <div className="form-field-help" style={{ color: 'var(--status-failed)' }}>{error}</div>}
      </>}
    </>
  )
}

function read_settings(status: BackupStatus): { path: string; keep: number; schedule: ScheduleInput | null } {
  const { path, every, unit, start, keep } = status.settings
  const schedule = every !== null && unit !== null && start !== null ? { every, unit, start } : null
  return { path, keep, schedule }
}

function error_message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export function BackupSection() {
  const [status, set_status] = useState<BackupStatus | null>(null)
  const status_ref = useRef<BackupStatus | null>(null)
  const [path, set_path] = useState('')
  const [keep, set_keep] = useState(14)
  const [schedule, set_schedule] = useState<ScheduleInput | null>(null)
  const [password, set_password] = useState('')
  const [password_confirmation, set_password_confirmation] = useState('')
  const [password_changing, set_password_changing] = useState(false)
  const [restore_path, set_restore_path] = useState('')
  const [restore_check, set_restore_check] = useState<RestoreCheckState>({ state: 'idle' })
  const restore_check_id = useRef(0)
  const restore_check_controller = useRef<AbortController | null>(null)
  const [folder_dialog_open, set_folder_dialog_open] = useState(false)
  const [file_dialog_open, set_file_dialog_open] = useState(false)
  const [restore_password, set_restore_password] = useState('')
  const [restore_settings, set_restore_settings] = useState(true)
  const [restore_data, set_restore_data] = useState(true)
  const [use_password, set_use_password] = useState(true)
  const [settings_saving, set_settings_saving] = useState(false)
  const [password_saving, set_password_saving] = useState(false)
  const [backup_running, set_backup_running] = useState(false)
  const [restore_sending, set_restore_sending] = useState(false)
  const [poll_error, set_poll_error] = useState('')
  const [action_error, set_action_error] = useState('')
  const initialized = useRef(false)
  const poller_ref = useRef<BackupPoller | null>(null)

  useEffect(() => {
    const poller = create_backup_poller({
      get_status: get_backup,
      on_status: next_status => {
        status_ref.current = next_status
        set_status(next_status)
        set_poll_error('')
        if (!initialized.current) {
          const settings = read_settings(next_status)
          set_path(settings.path)
          set_keep(settings.keep)
          set_schedule(settings.schedule)
          set_use_password(default_use_password(next_status.password_set))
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
  }, [])

  const apply_status = (next_status: BackupStatus) => {
    status_ref.current = next_status
    set_status(next_status)
    set_poll_error('')
    poller_ref.current?.schedule(next_status)
  }

  useEffect(() => () => {
    restore_check_id.current += 1
    restore_check_controller.current?.abort()
  }, [])

  const update_restore_path = (next_path: string) => {
    set_restore_path(next_path)
    set_restore_password('')
    restore_check_id.current += 1
    restore_check_controller.current?.abort()
    restore_check_controller.current = null
    set_restore_check({ state: 'idle' })
  }

  const check_restore_file = async (candidate: string) => {
    const check_id = ++restore_check_id.current
    restore_check_controller.current?.abort()
    restore_check_controller.current = null
    if (!candidate.trim()) {
      set_restore_check({ state: 'idle' })
      return
    }
    const controller = new AbortController()
    restore_check_controller.current = controller
    set_restore_check({ state: 'checking' })
    try {
      const result = await check_restore_backup(candidate, controller.signal)
      if (!restore_check_is_current(check_id, restore_check_id.current, controller.signal)) return
      set_restore_check({ state: 'ready', encrypted: result.encrypted })
    } catch (error) {
      if (!restore_check_is_current(check_id, restore_check_id.current, controller.signal)) return
      set_restore_check({ state: 'failed', error: error_message(error) })
    } finally {
      if (restore_check_controller.current === controller) restore_check_controller.current = null
    }
  }

  const save_settings = async () => {
    if (!status) return
    set_settings_saving(true)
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
      notify('Gespeichert')
    } catch (error) {
      set_action_error(error_message(error))
    } finally {
      set_settings_saving(false)
    }
  }

  const save_password = async () => {
    const mismatch = password_mismatch(password, password_confirmation)
    if (mismatch) {
      set_action_error(mismatch)
      return
    }
    set_password_saving(true)
    set_action_error('')
    try {
      apply_status(await set_backup_password(password))
      set_password('')
      set_password_confirmation('')
      set_password_changing(false)
    } catch (error) {
      set_action_error(error_message(error))
    } finally {
      set_password_saving(false)
    }
  }

  const remove_password = async () => {
    if (!window.confirm('Backup-Passwort entfernen? Künftige Backups werden unverschlüsselt gespeichert.')) return
    set_password_saving(true)
    set_action_error('')
    try {
      apply_status(await remove_backup_password())
      set_password('')
      set_password_confirmation('')
      set_password_changing(false)
    } catch (error) {
      set_action_error(error_message(error))
    } finally {
      set_password_saving(false)
    }
  }

  const start_backup = async () => {
    set_backup_running(true)
    set_action_error('')
    try {
      apply_status(await run_backup())
    } catch (error) {
      set_action_error(error_message(error))
    } finally {
      set_backup_running(false)
    }
  }

  const start_restore = async () => {
    if (restore_check.state !== 'ready' || !window.confirm(restore_confirm_text)) return
    const encrypted = restore_check.encrypted
    set_restore_sending(true)
    set_action_error('')
    try {
      apply_status(await restore_backup({
        path: restore_path,
        password: encrypted ? restore_password : '',
        restore_settings,
        restore_data,
        use_password: encrypted && use_password,
      }))
    } catch (error) {
      set_action_error(error_message(error))
    } finally {
      set_restore_password('')
      set_restore_sending(false)
    }
  }

  const disabled = settings_saving || password_saving || backup_running || restore_sending
  const disabled_reason = status ? run_disabled_reason(status) : 'Backup-Status wird geladen'

  return (
    <FormSection title="Backup">
      {status ? <>
        <p>{auto_text(status)}</p>
        <p>{last_backup_text(status)}</p>
        <p>{next_backup_text(status)}</p>
        {running_text(status) && <p>{running_text(status)}</p>}
        {restore_text(status) && <p>{restore_text(status)}</p>}
        {last_restore_text(status) && <p>{last_restore_text(status)}</p>}
      </> : <p>Backup-Status wird geladen …</p>}
      {(poll_error || action_error) && <p className="form-field-error" role="alert">{action_error || poll_error}</p>}

      <h4>Backup-Einstellungen</h4>
      <div className="form-field">
        <label htmlFor="backup-path" className="form-field-label">Backup-Ordner</label>
        <div className="form-field-control">
          <div className="form-field-row">
            <input id="backup-path" className="input" type="text" value={path} disabled={!status || disabled} onChange={event => set_path(event.target.value)} />
            <button type="button" className="button" disabled={!status || disabled} onClick={() => set_folder_dialog_open(true)}>Durchsuchen …</button>
          </div>
          <FileBrowserDialog open={folder_dialog_open} mode="folder" initial_path={path} on_select={set_path} on_close={() => set_folder_dialog_open(false)} />
        </div>
      </div>
      <BackupScheduleFields value={schedule} on_change={set_schedule} disabled={!status || disabled} />
      <div className="form-field">
        <label htmlFor="backup-keep" className="form-field-label">Aufbewahren</label>
        <div className="form-field-control">
          <input id="backup-keep" className="input" type="number" min={1} max={365} value={keep} disabled={!status || disabled} onChange={event => set_keep(Number(event.target.value))} />
          <div className="form-field-help">{keep_help_text}</div>
        </div>
      </div>
      <button type="button" className="button button-primary" disabled={!status || disabled} onClick={() => { void save_settings() }}>Backup-Einstellungen speichern</button>

      <h4>Backup-Passwort</h4>
      <p>{status ? (status.password_set ? 'gesetzt' : 'nicht gesetzt') : '…'}</p>
      {status && !status.password_set && <p className="form-field-help" style={{ color: 'var(--status-on-hold)' }}>Das Backup enthält Passwörter und Schlüssel. Ein Backup-Passwort wird dringend empfohlen.</p>}
      <div className="form-field-help">Bewahre das Passwort außerhalb von Marathon auf, z. B. in einem Tresor. Ohne Passwort lässt sich ein verschlüsseltes Backup nicht einspielen. Ein neues Passwort gilt für künftige Backups; ältere behalten ihr Passwort.</div>
      <button type="button" className="button" disabled={!status || disabled} onClick={() => { set_password_changing(!password_changing); set_action_error('') }}>Passwort ändern</button>
      {status?.password_set && <button type="button" className="button" disabled={disabled} onClick={() => { void remove_password() }}>Passwort entfernen</button>}
      {password_changing && <>
        <div className="form-field">
          <label htmlFor="backup-new-password" className="form-field-label">Neues Passwort</label>
          <div className="form-field-control">
            <input id="backup-new-password" className="input" type="password" autoComplete="new-password" value={password} disabled={disabled} onChange={event => set_password(event.target.value)} />
          </div>
        </div>
        <div className="form-field">
          <label htmlFor="backup-password-confirmation" className="form-field-label">Passwort wiederholen</label>
          <div className="form-field-control">
            <input id="backup-password-confirmation" className="input" type="password" autoComplete="new-password" value={password_confirmation} disabled={disabled} onChange={event => set_password_confirmation(event.target.value)} />
          </div>
        </div>
        <button type="button" className="button button-primary" disabled={disabled} onClick={() => { void save_password() }}>Passwort speichern</button>
      </>}
      <button type="button" className="button" title={disabled_reason ?? undefined} disabled={!status || disabled || disabled_reason !== null} onClick={() => { void start_backup() }}>Jetzt sichern</button>

      <h4>Backup einspielen</h4>
      <div className="form-field">
        <label htmlFor="backup-restore-path" className="form-field-label">Backup-Datei</label>
        <div className="form-field-control">
          <div className="form-field-row">
            <input
              id="backup-restore-path"
              className={`input${restore_check.state === 'failed' ? ' input-error' : ''}`}
              type="text"
              value={restore_path}
              disabled={!status || disabled}
              aria-describedby={restore_check.state === 'failed' ? 'backup-restore-error' : undefined}
              onChange={event => update_restore_path(event.target.value)}
              onBlur={() => { void check_restore_file(restore_path) }}
            />
            <button type="button" className="button" disabled={!status || disabled} onClick={() => set_file_dialog_open(true)}>Durchsuchen …</button>
          </div>
          {restore_check.state === 'failed' && <p id="backup-restore-error" className="form-field-error" role="alert">{restore_check.error}</p>}
          <FileBrowserDialog open={file_dialog_open} mode="file" accept_extensions={['.mbak']} initial_path={path} on_select={selected_path => { update_restore_path(selected_path); void check_restore_file(selected_path) }} on_close={() => set_file_dialog_open(false)} />
        </div>
      </div>
      <div className="form-field">
        <span className="form-field-label">Einspielen</span>
        <div className="form-field-control">
          <label><input type="checkbox" checked={restore_settings} disabled={disabled} onChange={event => set_restore_settings(event.target.checked)} /> Einstellungen</label>
          <label style={{ marginLeft: 'var(--space-3)' }}><input type="checkbox" checked={restore_data} disabled={disabled} onChange={event => set_restore_data(event.target.checked)} /> Daten</label>
        </div>
      </div>
      {restore_password_fields_visible(restore_check) ? <>
        <div className="form-field">
          <label htmlFor="backup-restore-password" className="form-field-label">Backup-Passwort</label>
          <div className="form-field-control">
            <input id="backup-restore-password" className="input" type="password" autoComplete="current-password" value={restore_password} disabled={!status || disabled} onChange={event => set_restore_password(event.target.value)} />
          </div>
        </div>
        <div className="form-field">
          <label htmlFor="backup-use-password" className="form-field-label">Dieses Passwort für künftige Backups verwenden</label>
          <div className="form-field-control">
            <label className="form-switch">
              <input id="backup-use-password" type="checkbox" checked={use_password} disabled={!status || disabled} onChange={event => set_use_password(event.target.checked)} />
              <span className="form-switch-track" />
            </label>
          </div>
        </div>
      </> : <p className="form-field-help">Unverschlüsseltes Backup – kein Passwort nötig</p>}
      <button type="button" className="button button-primary" disabled={!status || disabled || restore_disabled(restore_check)} onClick={() => { void start_restore() }}>Einspielen</button>
    </FormSection>
  )
}
