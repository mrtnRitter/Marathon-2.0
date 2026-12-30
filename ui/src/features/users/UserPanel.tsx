import { useEffect, useRef, useState } from 'react'
import { Button } from '../../components/Button'
import { FormSection } from '../../components/FormField'
import { SlidePanel } from '../../components/SlidePanel'
import { notify } from '../../components/Toast'
import type { ToolbarAction } from '../../components/Toolbar'
import { ApiError, delete_user_session, get_user_sessions, update_user } from '../../data/api'
import type { UserRecord, UserSession } from '../../data/types'
import { name_error } from '../../lib/user_names'
import { can_save_user, email_locked, last_active_text, name_locked, panel_title, toggle_all, toggle_id, user_changes } from '../../lib/user_panel'
import '../../components/DataTable.css'
import './UserPanel.css'

interface Props {
  user: UserRecord | null
  on_close: () => void
  on_saved: (user: UserRecord) => void
  on_sessions_changed: () => void
}

function error_detail(error: unknown): string {
  return error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
}

export function UserPanel({ user, on_close, on_saved, on_sessions_changed }: Props) {
  const run_id_ref = useRef(0)
  const current_user_id_ref = useRef<string | null>(user?.id ?? null)
  current_user_id_ref.current = user?.id ?? null
  const [name, set_name] = useState('')
  const [email, set_email] = useState('')
  const [sessions, set_sessions] = useState<UserSession[]>([])
  const [sessions_user_id, set_sessions_user_id] = useState<string | null>(null)
  const [loading_sessions, set_loading_sessions] = useState(false)
  const [selected_ids, set_selected_ids] = useState<string[]>([])
  const [saving, set_saving] = useState(false)
  const [ending_sessions, set_ending_sessions] = useState(false)
  const [panel_error, set_panel_error] = useState('')

  const is_current = (run_id: number, user_id: string) => run_id_ref.current === run_id && current_user_id_ref.current === user_id

  useEffect(() => {
    const run_id = ++run_id_ref.current
    if (user === null) {
      set_name('')
      set_email('')
      set_sessions([])
      set_sessions_user_id(null)
      set_loading_sessions(false)
      set_selected_ids([])
      set_saving(false)
      set_ending_sessions(false)
      set_panel_error('')
      return () => {
        if (run_id_ref.current === run_id) run_id_ref.current++
      }
    }

    const user_id = user.id
    set_name(user.display_name)
    set_email(user.email)
    set_sessions([])
    set_sessions_user_id(user_id)
    set_loading_sessions(true)
    set_selected_ids([])
    set_saving(false)
    set_ending_sessions(false)
    set_panel_error('')
    void get_user_sessions(user_id)
      .then(loaded_sessions => {
        if (!is_current(run_id, user_id)) return
        set_sessions(loaded_sessions)
      })
      .catch(error => {
        if (is_current(run_id, user_id)) set_panel_error(error_detail(error))
      })
      .finally(() => {
        if (is_current(run_id, user_id)) set_loading_sessions(false)
      })
    return () => {
      if (run_id_ref.current === run_id) run_id_ref.current++
    }
  }, [user?.id])

  if (user === null) return null

  const busy = saving || ending_sessions
  const locked_name = name_locked(user)
  const locked_email = email_locked(user)
  const sessions_ready = sessions_user_id === user.id
  const visible_sessions = sessions_ready ? sessions : []
  const all_session_ids = visible_sessions.map(session => session.id)
  const all_selected = all_session_ids.length > 0 && all_session_ids.every(id => selected_ids.includes(id))
  const shown_name_error = !locked_name && name.trim() !== '' ? name_error(name) : ''
  const title = panel_title(user)
  const show_email = user.email !== '' && user.email !== title

  const save = async () => {
    if (!can_save_user(user, name, email, busy)) return
    const run_id = run_id_ref.current
    const user_id = user.id
    set_saving(true)
    set_panel_error('')
    try {
      const updated = await update_user(user_id, user_changes(user, name, email))
      if (!is_current(run_id, user_id)) return
      set_name(updated.display_name)
      set_email(updated.email)
      notify('Gespeichert')
      on_saved(updated)
      on_close()
    } catch (error) {
      if (is_current(run_id, user_id)) set_panel_error(error_detail(error))
    } finally {
      if (is_current(run_id, user_id)) set_saving(false)
    }
  }

  const sign_out_selected = async () => {
    if (sessions_user_id !== user.id || !selected_ids.length || busy) return
    const run_id = run_id_ref.current
    const user_id = user.id
    const session_ids = selected_ids.filter(id => all_session_ids.includes(id))
    if (!session_ids.length) return
    set_ending_sessions(true)
    set_panel_error('')
    let first_error: unknown = null
    try {
      for (const session_id of session_ids) {
        if (!is_current(run_id, user_id)) return
        try {
          await delete_user_session(user_id, session_id)
        } catch (error) {
          first_error ??= error
        }
      }
      if (!is_current(run_id, user_id)) return
      set_selected_ids([])
      try {
        set_sessions(await get_user_sessions(user_id))
      } catch (error) {
        first_error ??= error
      }
      if (!is_current(run_id, user_id)) return
      if (first_error !== null) set_panel_error(error_detail(first_error))
      on_sessions_changed()
    } finally {
      if (is_current(run_id, user_id)) set_ending_sessions(false)
    }
  }

  const actions: ToolbarAction[] = [
    { label: 'Abbrechen', icon: 'close', on_click: on_close, disabled: busy },
    { label: 'Speichern', icon: 'save', primary: true, on_click: () => { void save() }, disabled: !can_save_user(user, name, email, busy) },
  ]

  return (
    <SlidePanel open title={(
      <span className="user-panel-title">
        <span className="user-panel-name" title={title}>{title}</span>
        {show_email && <span className="user-panel-email" title={user.email}>{user.email}</span>}
      </span>
    )} icon="settings" on_close={on_close} actions={actions}>
      <div className="user-panel-fields">
        <div className="form-field">
          <label htmlFor="user-panel-name" className="form-field-label">Name</label>
          <div className="form-field-control">
            <input id="user-panel-name" className="input" value={name} disabled={locked_name || saving}
              aria-invalid={Boolean(shown_name_error) || undefined}
              onChange={event => { set_name(event.target.value); set_panel_error('') }} />
            {shown_name_error && <div className="form-field-error">{shown_name_error}</div>}
          </div>
        </div>
        <div className="form-field">
          <label htmlFor="user-panel-email" className="form-field-label">E-Mail-Adresse</label>
          <div className="form-field-control">
            <input id="user-panel-email" className="input" type="email" value={email} disabled={locked_email || saving}
              onChange={event => { set_email(event.target.value); set_panel_error('') }} />
          </div>
        </div>
      </div>
      <FormSection title="Verbindungen">
        <div className="data-table-frame">
          <div className="data-table-wrap">
            <table className="data-table user-panel-session-table">
              <thead><tr>
                <th className="data-table-check"><input type="checkbox" aria-label="Alle Verbindungen auswählen"
                  checked={all_selected} disabled={!sessions_ready || loading_sessions || busy}
                  onChange={() => set_selected_ids(current => toggle_all(current, all_session_ids))} /></th>
                <th>Gerät</th>
              </tr></thead>
              <tbody>
                {loading_sessions || !sessions_ready
                  ? <tr><td colSpan={2} className="data-table-empty">Lädt</td></tr>
                  : visible_sessions.length === 0
                    ? <tr><td colSpan={2} className="data-table-empty">Keine Verbindungen</td></tr>
                    : visible_sessions.map(session => <tr key={session.id}>
                      <td className="data-table-check"><input type="checkbox" aria-label={`${session.device} auswählen`}
                        checked={selected_ids.includes(session.id)} disabled={busy}
                        onChange={() => set_selected_ids(current => toggle_id(current, session.id))} /></td>
                      <td title={session.user_agent ?? undefined} className="user-panel-session-device">
                        <div>{session.device}{session.current ? ' (diese Sitzung)' : ''}</div>
                        <div className="user-panel-session-activity">{last_active_text(session.last_seen_at)}</div>
                      </td>
                    </tr>)}
              </tbody>
            </table>
          </div>
        </div>
        <div className="user-panel-session-actions">
          <Button label="Abmelden" icon="log-out" on_click={() => { void sign_out_selected() }}
            disabled={!sessions_ready || selected_ids.length === 0 || busy} />
        </div>
      </FormSection>
      {panel_error && <div className="user-panel-error" role="alert">{panel_error}</div>}
    </SlidePanel>
  )
}
