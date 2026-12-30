import { useMemo, useState, type ReactNode } from 'react'
import { Icon } from '../components/Icon'
import { PageHeader } from '../components/PageHeader'
import { Spinner } from '../components/Spinner'
import { SlidePanel } from '../components/SlidePanel'
import { notify } from '../components/Toast'
import type { ToolbarAction } from '../components/Toolbar'
import { ApiError, delete_user, delete_user_sessions, get_users, unlock_user, update_user_role } from '../data/api'
import { use_auth_user } from '../data/auth'
import type { UserRecord, UserRole } from '../data/types'
import { use_data } from '../data/use_data'
import { InvitePanel } from '../features/users/InvitePanel'
import { UserPanel } from '../features/users/UserPanel'
import { account_label, can_delete_users } from '../lib/users'
import { compare_users } from '../lib/user_names'
import { format_datetime } from '../lib/format'
import './UsersPage.css'

function error_detail(error: unknown): string {
  return error instanceof ApiError ? error.detail : String(error)
}

function _compare_names(left: UserRecord, right: UserRecord, direction: 1 | -1): number {
  const left_unnamed = !left.protected && left.display_name.trim() === ''
  const right_unnamed = !right.protected && right.display_name.trim() === ''
  if (left_unnamed !== right_unnamed) return left_unnamed ? 1 : -1
  return compare_users(
    { display_name: account_label(left), email: left.email },
    { display_name: account_label(right), email: right.email },
  ) * direction
}

export function UsersPage() {
  const current_user = use_auth_user()
  const { data: users, loading, error, reload } = use_data(get_users, [], { live: ['users'] })
  const [selected, set_selected] = useState<string[]>([])
  const [action_busy, set_action_busy] = useState(false)
  const [action_error, set_action_error] = useState('')
  const [delete_targets, set_delete_targets] = useState<UserRecord[]>([])
  const [deleting, set_deleting] = useState(false)
  const [invite_open, set_invite_open] = useState(false)
  const [panel_user, set_panel_user] = useState<UserRecord | null>(null)
  const [sort, set_sort] = useState<{ key: string; direction: 1 | -1 } | null>(null)

  const selected_users = users?.filter(user => selected.includes(user.id)) ?? []
  const selected_locked_users = selected_users.filter(user => Boolean(user.locked_until))
  const selected_session_users = selected_users.filter(user => user.session_count > 0)
  const selection_can_be_deleted = selected.length === selected_users.length
    && can_delete_users(selected_users, current_user?.id)
  const busy = action_busy || deleting

  const close_delete_panel = () => {
    if (!deleting) set_delete_targets([])
  }

  const open_user_panel = (user: UserRecord) => {
    set_selected([user.id])
    set_invite_open(false)
    set_delete_targets([])
    set_panel_user(user)
  }

  const open_invite_panel = () => {
    set_panel_user(null)
    set_delete_targets([])
    set_invite_open(true)
  }

  const request_delete = (targets: UserRecord[]) => {
    if (!can_delete_users(targets, current_user?.id)) return
    set_action_error('')
    set_panel_user(null)
    set_invite_open(false)
    set_delete_targets(targets)
  }

  const delete_selected = () => {
    if (selection_can_be_deleted) request_delete(selected_users)
  }

  const perform_selected_action = async (targets: UserRecord[], action: (user_id: string) => Promise<void>) => {
    if (!targets.length || busy) return
    set_action_busy(true)
    set_action_error('')
    try {
      for (const user of targets) await action(user.id)
    } catch (reason) {
      set_action_error(error_detail(reason))
    } finally {
      set_action_busy(false)
      reload()
    }
  }

  const confirm_delete = async () => {
    if (!delete_targets.length || busy || !can_delete_users(delete_targets, current_user?.id)) return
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

  const change_role = async (user_id: string, role: UserRole) => {
    if (busy) return
    set_action_busy(true)
    set_action_error('')
    try {
      await update_user_role(user_id, role)
      reload()
    } catch (reason) {
      set_action_error(error_detail(reason))
    } finally {
      set_action_busy(false)
    }
  }

  const columns: { key: string; label: string; render: (user: UserRecord) => ReactNode; sort_value: (user: UserRecord) => string | number }[] = [
    {
      key: 'display_name', label: 'Name',
      render: user => <>
        <button type="button" className="list-name" onClick={event => { event.stopPropagation(); open_user_panel(user) }}
          onDoubleClick={event => event.stopPropagation()}>{account_label(user)}</button>
        {user.locked_until && <span title={'Gesperrt bis ' + format_datetime(user.locked_until)}><Icon name="lock" size="sm" /></span>}
      </>,
      sort_value: user => account_label(user),
    },
    { key: 'email', label: 'E-Mail', render: user => user.email || '–', sort_value: user => user.email || '' },
    {
      key: 'role', label: 'Rolle', render: user => <select className="input users-role-select"
        aria-label={'Rolle für ' + account_label(user)} value={user.role}
        disabled={user.protected || busy || user.id === current_user?.id}
        title={user.id === current_user?.id ? 'Deine eigene Rolle kann nur ein anderer Admin oder das Konto „Server“ ändern' : undefined}
        onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}
        onChange={event => { event.stopPropagation(); void change_role(user.id, event.currentTarget.value as UserRole) }}>
        <option value="user">Nutzer</option>
        <option value="admin">Admin</option>
      </select>,
      sort_value: user => user.role,
    },
    { key: 'last_login_at', label: 'Letzte Anmeldung', render: user => user.last_login_at ? format_datetime(user.last_login_at) : 'noch nie', sort_value: user => user.last_login_at ?? '' },
    { key: 'session_count', label: 'Sitzungen', render: user => user.session_count, sort_value: user => user.session_count },
  ]
  const sorted_users = useMemo(() => {
    if (!sort) return users ?? []
    const column = columns.find(item => item.key === sort.key)
    if (!column) return users ?? []
    return [...(users ?? [])].sort((left, right) => {
      if (column.key === 'display_name') return _compare_names(left, right, sort.direction)
      const a = column.sort_value(left)
      const b = column.sort_value(right)
      const order = column.key === 'email'
        ? String(a).localeCompare(String(b), 'de', { sensitivity: 'base' })
        : a < b ? -1 : a > b ? 1 : 0
      return order * sort.direction
    })
  }, [users, sort, columns])
  const toggle_sort = (key: string) => set_sort(current => current?.key === key
    ? current.direction === 1 ? { key, direction: -1 } : null
    : { key, direction: 1 })

  const selected_set = new Set(selected)
  const all_selected = Boolean(users?.length) && (users ?? []).every(user => selected_set.has(user.id))
  const toggle_user = (user_id: string) => set_selected(previous => previous.includes(user_id)
    ? previous.filter(id => id !== user_id)
    : [...previous, user_id])

  const actions: ToolbarAction[] = [
    { label: 'Einladen', icon: 'plus', primary: true, on_click: open_invite_panel },
    { label: 'Eigenschaften', icon: 'settings', on_click: () => { if (selected_users.length === 1 && selected.length === 1) open_user_panel(selected_users[0]) }, disabled: selected_users.length !== 1 || selected.length !== 1 },
    { label: 'Sperre aufheben', icon: 'lock-open', on_click: () => { void perform_selected_action(selected_locked_users, unlock_user) }, disabled: selected_locked_users.length === 0 || busy },
    { label: 'Abmelden', icon: 'log-out', on_click: () => { void perform_selected_action(selected_session_users, delete_user_sessions) }, disabled: selected_session_users.length === 0 || busy },
    { label: 'Löschen', icon: 'trash', on_click: delete_selected, disabled: !selection_can_be_deleted || busy },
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
          <div className={`data-table-frame${loading ? ' busy' : ''}`}><Spinner active={loading} />
            <div className="data-table-wrap">
              <table className="data-table">
                <thead><tr>
                  <th className="data-table-check"><input type="checkbox" aria-label="Alle Nutzer auswählen" checked={all_selected}
                    onChange={() => set_selected(all_selected ? [] : (users ?? []).map(user => user.id))} /></th>
                  {columns.map(column => <th key={column.key} onClick={() => toggle_sort(column.key)}>
                    {column.label}<span className="data-table-sort">{sort?.key === column.key ? (sort.direction === 1 ? '▲' : '▼') : ''}</span>
                  </th>)}
                </tr></thead>
                <tbody>
                  {sorted_users.map(user => (
                    <tr key={user.id} className={selected_set.has(user.id) ? 'selected' : undefined}
                      onClick={() => set_selected([user.id])}
                      onDoubleClick={() => open_user_panel(user)}>
                      <td className="data-table-check" onClick={event => { event.stopPropagation(); toggle_user(user.id) }}
                        onDoubleClick={event => event.stopPropagation()}>
                        <input type="checkbox" checked={selected_set.has(user.id)} readOnly />
                      </td>
                      {columns.map(column => <td key={column.key}>{column.render(user)}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
              {(users ?? []).length === 0 && !loading && <div className="data-table-empty">Keine Nutzer</div>}
            </div>
          </div>
        </div>
      </div>
      <UserPanel user={panel_user} on_close={() => set_panel_user(null)} on_saved={() => { set_panel_user(null); reload() }} on_sessions_changed={reload} />
      <InvitePanel open={invite_open} on_close={() => set_invite_open(false)} on_invited={reload} />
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
