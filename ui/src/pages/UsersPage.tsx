import { useState } from 'react'
import { DataTable, type Column } from '../components/DataTable'
import { PageHeader } from '../components/PageHeader'
import { SlidePanel } from '../components/SlidePanel'
import { notify } from '../components/Toast'
import type { ToolbarAction } from '../components/Toolbar'
import { ApiError, delete_user, delete_user_session, delete_user_sessions, get_user_sessions, get_users, unlock_user, update_user_role } from '../data/api'
import { use_auth_user } from '../data/auth'
import type { UserRecord, UserRole, UserSession } from '../data/types'
import { use_data } from '../data/use_data'
import { account_label, can_delete_users } from '../lib/users'
import { format_datetime } from '../lib/format'
import './UsersPage.css'

function error_detail(error: unknown): string {
  return error instanceof ApiError ? error.detail : String(error)
}

export function UsersPage() {
  const current_user = use_auth_user()
  const { data: users, loading, error, reload } = use_data(get_users, [], { live: ['users'] })
  const [selected, set_selected] = useState<string[]>([])
  const [sessions_user, set_sessions_user] = useState<UserRecord | null>(null)
  const [sessions_by_user, set_sessions_by_user] = useState<Record<string, UserSession[]>>({})
  const [loading_sessions, set_loading_sessions] = useState<string | null>(null)
  const [busy_user_ids, set_busy_user_ids] = useState<string[]>([])
  const [busy_session_id, set_busy_session_id] = useState<string | null>(null)
  const [action_error, set_action_error] = useState('')
  const [delete_targets, set_delete_targets] = useState<UserRecord[]>([])
  const [deleting, set_deleting] = useState(false)

  const selected_users = users?.filter(user => selected.includes(user.id)) ?? []
  const selected_sessions_count = selected_users.reduce((sum, user) => sum + user.session_count, 0)
  const selection_can_be_deleted = selected.length === selected_users.length
    && can_delete_users(selected_users, current_user?.id)

  const load_sessions = async (user_id: string) => {
    set_loading_sessions(user_id)
    try {
      const sessions = await get_user_sessions(user_id)
      set_sessions_by_user(previous => ({ ...previous, [user_id]: sessions }))
    } catch (reason) {
      set_action_error(error_detail(reason))
    } finally {
      set_loading_sessions(current => current === user_id ? null : current)
    }
  }

  const open_sessions = (user: UserRecord) => {
    set_action_error('')
    set_sessions_user(user)
    if (!Object.hasOwn(sessions_by_user, user.id)) void load_sessions(user.id)
  }

  const perform_user_action = async (user_id: string, action: () => Promise<void>) => {
    set_busy_user_ids(previous => [...previous, user_id])
    set_action_error('')
    try {
      await action()
      reload()
    } catch (reason) {
      set_action_error(error_detail(reason))
    } finally {
      set_busy_user_ids(previous => previous.filter(id => id !== user_id))
    }
  }

  const sign_out_all = async (user_id: string) => {
    await delete_user_sessions(user_id)
    if (sessions_user?.id === user_id) await load_sessions(user_id)
  }

  const sign_out_selected = async () => {
    if (!selected_users.length || selected_sessions_count === 0) return
    const user_ids = selected_users.map(user => user.id)
    set_busy_user_ids(user_ids)
    set_action_error('')
    try {
      for (const user of selected_users) await delete_user_sessions(user.id)
      if (sessions_user && user_ids.includes(sessions_user.id)) await load_sessions(sessions_user.id)
    } catch (reason) {
      set_action_error(error_detail(reason))
    } finally {
      set_selected([])
      set_busy_user_ids([])
      reload()
    }
  }

  const close_delete_panel = () => {
    if (!deleting) set_delete_targets([])
  }

  const request_delete = (targets: UserRecord[]) => {
    if (can_delete_users(targets, current_user?.id)) {
      set_action_error('')
      set_delete_targets(targets)
    }
  }

  const delete_selected = () => {
    if (selection_can_be_deleted) request_delete(selected_users)
  }

  const confirm_delete = async () => {
    if (!delete_targets.length || deleting || !can_delete_users(delete_targets, current_user?.id)) return
    const targets = delete_targets
    let deleted = 0
    set_deleting(true)
    set_action_error('')
    try {
      for (const user of targets) {
        await delete_user(user.id)
        deleted += 1
      }
    } catch (reason) {
      set_action_error(error_detail(reason))
    } finally {
      set_delete_targets([])
      set_selected([])
      set_deleting(false)
      reload()
    }
    if (deleted > 0) notify(deleted === 1 ? 'Konto gelöscht' : `${deleted} Konten gelöscht`)
  }

  const remove_session = async (user_id: string, session_id: string) => {
    set_busy_session_id(session_id)
    set_action_error('')
    try {
      await delete_user_session(user_id, session_id)
      await load_sessions(user_id)
      reload()
    } catch (reason) {
      set_action_error(error_detail(reason))
    } finally {
      set_busy_session_id(null)
    }
  }

  const columns: Column<UserRecord>[] = [
    { key: 'email', label: 'E-Mail', render: user => account_label(user), sort_value: user => account_label(user) },
    {
      key: 'role', label: 'Rolle', render: user => <select className="input users-role-select"
        aria-label={`Rolle für ${account_label(user)}`} value={user.role}
        disabled={user.protected || busy_user_ids.includes(user.id)}
        onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}
        onChange={event => { event.stopPropagation(); void perform_user_action(user.id, () => update_user_role(user.id, event.target.value as UserRole)) }}>
        <option value="user">Nutzer</option>
        <option value="admin">Admin</option>
      </select>,
      sort_value: user => user.role,
    },
    { key: 'last_login_at', label: 'Letzte Anmeldung', render: user => user.last_login_at ? format_datetime(user.last_login_at) : 'noch nie', sort_value: user => user.last_login_at ?? '' },
    {
      key: 'session_count', label: 'Sitzungen', sort_value: user => user.session_count,
      render: user => <button type="button" className="users-count-button"
        aria-label={`${user.session_count} Details zu Sitzungen von ${account_label(user)}`}
        onClick={event => { event.stopPropagation(); open_sessions(user) }}
        onDoubleClick={event => event.stopPropagation()}>{user.session_count} Details</button>,
    },
    { key: 'locked_until', label: 'Status', render: user => user.locked_until ? `Gesperrt bis ${format_datetime(user.locked_until)}` : '', sort_value: user => user.locked_until ?? '' },
    {
      key: 'actions', label: 'Aktionen', render: user => <div className="users-actions">
        <button type="button" className="button" disabled={busy_user_ids.includes(user.id) || user.session_count === 0}
          onClick={event => { event.stopPropagation(); void perform_user_action(user.id, () => sign_out_all(user.id)) }}
          onDoubleClick={event => event.stopPropagation()}>Alle abmelden</button>
        {user.locked_until && <button type="button" className="button" disabled={busy_user_ids.includes(user.id)}
          onClick={event => { event.stopPropagation(); void perform_user_action(user.id, () => unlock_user(user.id)) }}
          onDoubleClick={event => event.stopPropagation()}>Sperre aufheben</button>}
        <button type="button" className="button" disabled={busy_user_ids.includes(user.id) || user.protected || user.id === current_user?.id}
          onClick={event => { event.stopPropagation(); request_delete([user]) }}
          onDoubleClick={event => event.stopPropagation()}>Löschen</button>
      </div>,
    },
  ]

  const actions: ToolbarAction[] = [
    { label: 'Alle abmelden', icon: 'log-out', on_click: () => { void sign_out_selected() }, disabled: selected_sessions_count === 0 || busy_user_ids.length > 0 },
    { label: 'Löschen', icon: 'trash', danger: true, on_click: delete_selected, disabled: !selection_can_be_deleted || busy_user_ids.length > 0 },
  ]

  const delete_count = delete_targets.length
  const delete_title = delete_count === 1 ? 'Konto löschen?' : 'Konten löschen?'
  const delete_text = delete_count === 1
    ? `Konto ${account_label(delete_targets[0])} löschen? Workflows dieses Nutzers sind danach nur noch für Admins sichtbar.`
    : `${delete_count} Konten löschen? Workflows dieser Nutzer sind danach nur noch für Admins sichtbar.`

  return (
    <>
      <PageHeader title="Nutzer" actions={actions} />
      <div className="page-content">
        {error && <p className="users-error" role="alert">{error}</p>}
        {action_error && <p className="users-error" role="alert">{action_error}</p>}
        <div className="users-table-wrap">
          <DataTable columns={columns} rows={users ?? []} row_key={user => user.id} selected={selected}
            on_selection_change={set_selected} empty_text="Keine Nutzer" loading={loading} />
        </div>
      </div>
      <SlidePanel open={sessions_user !== null}
        title={sessions_user ? `Sitzungen von ${account_label(sessions_user)}` : ''} icon="users"
        on_close={() => set_sessions_user(null)}>
        {sessions_user && (loading_sessions === sessions_user.id
          ? <div className="users-sessions-empty">Lädt</div>
          : !sessions_by_user[sessions_user.id]?.length
            ? <div className="users-sessions-empty">Keine Sitzungen</div>
            : <table className="users-sessions-table">
              <thead><tr><th>Gerät</th><th>Angemeldet</th><th>Zuletzt aktiv</th><th>Läuft ab</th><th>Aktion</th></tr></thead>
              <tbody>{sessions_by_user[sessions_user.id].map(session => <tr key={session.id}>
                <td>{session.user_agent || '–'}{session.current ? ' (diese Sitzung)' : ''}</td>
                <td>{format_datetime(session.created_at)}</td>
                <td>{format_datetime(session.last_seen_at)}</td>
                <td>{format_datetime(session.expires_at)}</td>
                <td><button type="button" className="button" disabled={busy_session_id === session.id}
                  onClick={event => { event.stopPropagation(); void remove_session(sessions_user.id, session.id) }}
                  onDoubleClick={event => event.stopPropagation()}>Abmelden</button></td>
              </tr>)}</tbody>
            </table>)}
      </SlidePanel>
      <SlidePanel open={delete_count > 0} title={delete_title} icon="trash"
        on_close={close_delete_panel} actions={[
          { label: 'Abbrechen', icon: 'close', on_click: close_delete_panel, disabled: deleting },
          { label: 'Löschen', icon: 'trash', danger: true, on_click: () => { void confirm_delete() }, disabled: deleting },
        ]}>
        <p>{delete_text}</p>
      </SlidePanel>
    </>
  )
}
