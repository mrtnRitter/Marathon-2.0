import { useEffect, useState } from 'react'
import { FormSection } from '../../components/FormField'
import { FileBrowserDialog } from '../../components/FileBrowserDialog'
import { SlidePanel } from '../../components/SlidePanel'
import { remove_backup_password, set_backup_password } from '../../data/api'
import { backup_status_line, keep_help_text, last_restore_text, password_mismatch, restore_text, running_text } from '../../lib/backup_status'
import type { BackupController } from './use_backup'
import { default_schedule, from_local_input, normalize_interval, schedule_error, schedule_unit_meta, to_local_input } from '../../lib/schedule'
import type { ScheduleInput, ScheduleUnit } from '../../data/types'

function error_message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function BackupScheduleFields({ value, on_change, disabled }: { value: ScheduleInput | null; on_change: (value: ScheduleInput | null) => void; disabled: boolean }) {
  const [every_text, set_every_text] = useState(value ? String(value.every) : '')

  useEffect(() => {
    if (value && Number.isFinite(value.every) && value.every >= 1) set_every_text(String(value.every))
  }, [value?.every])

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
            <input id="backup-schedule-every" className="input" type="number" min={1} max={schedule_unit_meta[value.unit].max} value={every_text} disabled={disabled} onChange={event => {
              set_every_text(event.target.value)
              on_change({ ...value, every: event.target.value.trim() === '' ? Number.NaN : Number(event.target.value) })
            }} onBlur={normalize_current_interval} />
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

export function BackupSection({ backup, disabled }: { backup: BackupController; disabled: boolean }) {
  const [folder_dialog_open, set_folder_dialog_open] = useState(false)
  const [password, set_password] = useState('')
  const [password_confirmation, set_password_confirmation] = useState('')
  const [password_changing, set_password_changing] = useState(false)
  const [remove_panel_open, set_remove_panel_open] = useState(false)
  const [password_saving, set_password_saving] = useState(false)
  const [password_error, set_password_error] = useState('')

  const status = backup.status
  const busy = disabled || backup.loading || backup.saving || backup.backup_running || password_saving

  const save_password = async () => {
    const mismatch = password_mismatch(password, password_confirmation)
    if (mismatch) {
      set_password_error(mismatch)
      return
    }
    set_password_saving(true)
    set_password_error('')
    try {
      backup.apply_status(await set_backup_password(password))
      set_password('')
      set_password_confirmation('')
      set_password_changing(false)
    } catch (error) {
      set_password_error(error_message(error))
    } finally {
      set_password_saving(false)
    }
  }

  const remove_password = async () => {
    set_password_saving(true)
    set_password_error('')
    try {
      backup.apply_status(await remove_backup_password())
      set_password('')
      set_password_confirmation('')
      set_password_changing(false)
      set_remove_panel_open(false)
    } catch (error) {
      set_password_error(error_message(error))
    } finally {
      set_password_saving(false)
    }
  }

  return (
    <FormSection title="Backup">
      <h4>Status</h4>
      {status ? <p>{backup_status_line(status)}</p> : <p>Backup-Status wird geladen …</p>}
      {status && running_text(status) && <p>{running_text(status)}</p>}
      {status && restore_text(status) && <p>{restore_text(status)}</p>}
      {status && last_restore_text(status) && <p>{last_restore_text(status)}</p>}
      {(backup.poll_error || backup.action_error || password_error) && <p className="form-field-error" role="alert">{backup.action_error || password_error || backup.poll_error}</p>}

      <h4>Backup-Einstellungen</h4>
      <div className="form-field">
        <label htmlFor="backup-path" className="form-field-label">Backup-Ordner</label>
        <div className="form-field-control">
          <div className="form-field-row">
            <input id="backup-path" className="input" type="text" value={backup.path} disabled={!status || busy} onChange={event => backup.set_path(event.target.value)} />
            <button type="button" className="button" disabled={!status || busy} onClick={() => set_folder_dialog_open(true)}>Durchsuchen …</button>
          </div>
          <FileBrowserDialog open={folder_dialog_open} mode="folder" initial_path={backup.path} on_select={backup.set_path} on_close={() => set_folder_dialog_open(false)} />
        </div>
      </div>
      <BackupScheduleFields value={backup.schedule} on_change={backup.set_schedule} disabled={!status || busy} />
      <div className="form-field">
        <label htmlFor="backup-keep" className="form-field-label">Aufbewahren</label>
        <div className="form-field-control">
          <input id="backup-keep" className="input" type="number" min={1} max={365} value={backup.keep} disabled={!status || busy} onChange={event => backup.set_keep(Number(event.target.value))} />
          <div className="form-field-help">{keep_help_text}</div>
        </div>
      </div>

      <h4>Backup-Passwort</h4>
      <p>{status ? (status.password_set ? 'gesetzt' : 'nicht gesetzt') : '…'}</p>
      {status && !status.password_set && <p className="form-field-help" style={{ color: 'var(--status-on-hold)' }}>Das Backup enthält Passwörter und Schlüssel. Ein Backup-Passwort wird dringend empfohlen.</p>}
      <div className="form-field-help">Bewahre das Passwort außerhalb von Marathon auf, z. B. in einem Tresor. Ohne Passwort lässt sich ein verschlüsseltes Backup nicht einspielen. Ein neues Passwort gilt für künftige Backups; ältere behalten ihr Passwort.</div>
      <button type="button" className="button" disabled={!status || busy} onClick={() => { set_password_changing(!password_changing); set_password_error('') }}>Passwort ändern</button>
      {status?.password_set && <button type="button" className="button" disabled={busy} onClick={() => set_remove_panel_open(true)}>Passwort entfernen</button>}
      {password_changing && <>
        <div className="form-field">
          <label htmlFor="backup-new-password" className="form-field-label">Neues Passwort</label>
          <div className="form-field-control">
            <input id="backup-new-password" className="input" type="password" autoComplete="new-password" value={password} disabled={busy} onChange={event => set_password(event.target.value)} />
          </div>
        </div>
        <div className="form-field">
          <label htmlFor="backup-password-confirmation" className="form-field-label">Passwort wiederholen</label>
          <div className="form-field-control">
            <input id="backup-password-confirmation" className="input" type="password" autoComplete="new-password" value={password_confirmation} disabled={busy} onChange={event => set_password_confirmation(event.target.value)} />
          </div>
        </div>
        <button type="button" className="button button-primary" disabled={busy} onClick={() => { void save_password() }}>Passwort speichern</button>
      </>}
      <SlidePanel open={remove_panel_open} title="Backup-Passwort entfernen?" icon="close" on_close={() => set_remove_panel_open(false)} actions={[
        { label: 'Abbrechen', icon: 'close', on_click: () => set_remove_panel_open(false) },
        { label: 'Entfernen', icon: 'close', danger: true, on_click: () => { void remove_password() }, disabled: password_saving },
      ]}>
        <p>Backup-Passwort entfernen? Künftige Backups werden unverschlüsselt gespeichert.</p>
      </SlidePanel>
    </FormSection>
  )
}
