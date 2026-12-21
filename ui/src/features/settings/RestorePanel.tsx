import { useEffect, useRef, useState } from 'react'
import { Button } from '../../components/Button'
import { FileBrowserDialog } from '../../components/FileBrowserDialog'
import { SlidePanel } from '../../components/SlidePanel'
import { check_restore_backup, restore_backup } from '../../data/api'
import type { BackupStatus } from '../../data/types'
import { default_use_password, restore_check_is_current, restore_confirm_text, restore_disabled, restore_password_fields_visible, restore_response_actions } from '../../lib/backup_status'
import type { RestoreCheckState } from '../../lib/backup_status'

interface Props {
  open: boolean
  status: BackupStatus | null
  disabled: boolean
  on_status: (status: BackupStatus, request_sequence: number) => void
  on_restore_start: () => number
  on_close: () => void
}

function error_message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export function RestorePanel({ open, status, disabled, on_status, on_restore_start, on_close }: Props) {
  const [restore_path, set_restore_path] = useState('')
  const [restore_check, set_restore_check] = useState<RestoreCheckState>({ state: 'idle' })
  const [file_dialog_open, set_file_dialog_open] = useState(false)
  const [restore_password, set_restore_password] = useState('')
  const [restore_settings, set_restore_settings] = useState(true)
  const [restore_data, set_restore_data] = useState(true)
  const [use_password, set_use_password] = useState(true)
  const [restore_sending, set_restore_sending] = useState(false)
  const [action_error, set_action_error] = useState('')
  const open_ref = useRef(open)
  const restore_check_id = useRef(0)
  const restore_check_controller = useRef<AbortController | null>(null)
  const panel_session = useRef(0)
  const restore_request_in_flight = useRef(false)

  open_ref.current = open

  const invalidate_check = () => {
    restore_check_id.current += 1
    restore_check_controller.current?.abort()
    restore_check_controller.current = null
  }

  const close_panel = () => {
    open_ref.current = false
    panel_session.current += 1
    invalidate_check()
    set_restore_password('')
    set_restore_check({ state: 'idle' })
    set_restore_sending(false)
    set_action_error('')
    on_close()
  }

  const check_restore_file = async (candidate: string) => {
    const check_id = ++restore_check_id.current
    restore_check_controller.current?.abort()
    restore_check_controller.current = null
    if (!candidate.trim() || !open_ref.current) {
      set_restore_check({ state: 'idle' })
      return
    }
    const controller = new AbortController()
    restore_check_controller.current = controller
    set_restore_check({ state: 'checking' })
    try {
      const result = await check_restore_backup(candidate, controller.signal)
      if (!open_ref.current || !restore_check_is_current(check_id, restore_check_id.current, controller.signal)) return
      set_restore_check({ state: 'ready', encrypted: result.encrypted })
    } catch (error) {
      if (!open_ref.current || !restore_check_is_current(check_id, restore_check_id.current, controller.signal)) return
      set_restore_check({ state: 'failed', error: error_message(error) })
    } finally {
      if (restore_check_controller.current === controller) restore_check_controller.current = null
    }
  }

  const update_restore_path = (next_path: string) => {
    set_restore_path(next_path)
    set_restore_password('')
    panel_session.current += 1
    invalidate_check()
    set_restore_check({ state: 'idle' })
    set_action_error('')
  }

  const start_restore = async () => {
    if (restore_check.state !== 'ready' || restore_sending || restore_request_in_flight.current) return
    const request_session = panel_session.current
    const request_sequence = on_restore_start()
    const encrypted = restore_check.encrypted
    restore_request_in_flight.current = true
    set_restore_sending(true)
    set_action_error('')
    try {
      const next_status = await restore_backup({
        path: restore_path,
        password: encrypted ? restore_password : '',
        restore_settings,
        restore_data,
        use_password: encrypted && use_password,
      })
      const actions = restore_response_actions(open_ref.current && request_session === panel_session.current)
      on_status(next_status, request_sequence)
      if (actions.update_panel) set_action_error('')
    } catch (error) {
      if (restore_response_actions(open_ref.current && request_session === panel_session.current).update_panel) set_action_error(error_message(error))
    } finally {
      restore_request_in_flight.current = false
      if (open_ref.current) {
        set_restore_sending(false)
        if (request_session === panel_session.current) set_restore_password('')
      }
    }
  }

  useEffect(() => {
    open_ref.current = open
    if (!open) {
      invalidate_check()
      set_restore_check({ state: 'idle' })
      return
    }
    if (restore_path.trim()) void check_restore_file(restore_path)
  }, [open])

  useEffect(() => {
    if (open && status) set_use_password(default_use_password(status.password_set))
  }, [open, status?.password_set])

  useEffect(() => () => {
    open_ref.current = false
    invalidate_check()
  }, [])

  const busy = disabled || !status || restore_sending || restore_request_in_flight.current
  const submit_disabled = busy || restore_disabled(restore_check) || (!restore_settings && !restore_data)

  return (
    <SlidePanel open={open} title="Backup einspielen" icon="upload" on_close={close_panel} actions={[
      { label: 'Abbrechen', icon: 'close', on_click: close_panel },
      { label: 'Backup einspielen', icon: 'upload', primary: true, on_click: () => { void start_restore() }, disabled: submit_disabled },
    ]}>
      <p>{restore_confirm_text}</p>
      <div className="form-field">
        <label htmlFor="backup-restore-path" className="form-field-label">Backup-Datei</label>
        <div className="form-field-control">
          <div className="form-field-row">
            <input
              id="backup-restore-path"
              className={`input${restore_check.state === 'failed' ? ' input-error' : ''}`}
              type="text"
              value={restore_path}
              disabled={busy}
              aria-describedby={restore_check.state === 'failed' ? 'backup-restore-error' : undefined}
              onChange={event => update_restore_path(event.target.value)}
              onBlur={() => { void check_restore_file(restore_path) }}
            />
            <Button label="Durchsuchen …" disabled={busy} on_click={() => set_file_dialog_open(true)} />
          </div>
          {restore_check.state === 'checking' && <p>Backup-Datei wird geprüft …</p>}
          {restore_check.state === 'failed' && <p id="backup-restore-error" className="form-field-error" role="alert">{restore_check.error}</p>}
          <FileBrowserDialog open={file_dialog_open} mode="file" accept_extensions={['.mbak']} initial_path={status?.settings.path ?? ''}
            on_select={selected_path => { update_restore_path(selected_path); void check_restore_file(selected_path) }} on_close={() => set_file_dialog_open(false)} />
        </div>
      </div>
      <div className="form-field">
        <span className="form-field-label">Einspielen</span>
        <div className="form-field-control">
          <label><input type="checkbox" checked={restore_settings} disabled={busy} onChange={event => set_restore_settings(event.target.checked)} /> Einstellungen</label>
          <label className="settings-restore-data"><input type="checkbox" checked={restore_data} disabled={busy} onChange={event => set_restore_data(event.target.checked)} /> Daten</label>
        </div>
      </div>
      {restore_password_fields_visible(restore_check) ? <>
        <div className="form-field">
          <label htmlFor="backup-restore-password" className="form-field-label">Backup-Passwort</label>
          <div className="form-field-control">
            <input id="backup-restore-password" className="input" type="password" autoComplete="current-password" value={restore_password} disabled={busy} onChange={event => set_restore_password(event.target.value)} />
          </div>
        </div>
        <div className="form-field">
          <label htmlFor="backup-use-password" className="form-field-label">Dieses Passwort für künftige Backups verwenden</label>
          <div className="form-field-control">
            <label className="form-switch">
              <input id="backup-use-password" type="checkbox" checked={use_password} disabled={busy} onChange={event => set_use_password(event.target.checked)} />
              <span className="form-switch-track" />
            </label>
          </div>
        </div>
      </> : <p className="form-field-help">Unverschlüsseltes Backup – kein Passwort nötig</p>}
      {action_error && <p className="form-field-error" role="alert">{action_error}</p>}
    </SlidePanel>
  )
}
