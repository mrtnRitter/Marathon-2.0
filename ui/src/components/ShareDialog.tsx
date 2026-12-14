import { useEffect, useRef, useState } from 'react'
import { get_access_events, get_access_shares, get_user_directory, set_access_owner, set_access_shares } from '../data/api'
import type { ObjectType } from '../data/types'
import { use_auth_user } from '../data/auth'
import { use_data } from '../data/use_data'
import { share_options } from '../lib/access'
import { format_datetime } from '../lib/format'
import {
  added_level,
  build_shares,
  cycle_index,
  save_share_changes,
  share_filter_items,
  share_levels_for,
  suggest_users,
  visible_share_users,
  type ShareFilter,
  type ShareLevel,
} from '../lib/share_form'
import { Icon } from './Icon'
import { SlidePanel } from './SlidePanel'
import { StatusTabs } from './StatusTabs'
import './ShareDialog.css'

const level_icons: Record<ShareLevel, string> = { view: 'eye', use: 'play', edit: 'pencil' }

export function ShareDialog(props: { object_type: ObjectType; object_id: string; on_close: () => void; on_changed: () => void }) {
  const { object_type, object_id, on_close, on_changed } = props
  const { data, loading } = use_data(
    () => Promise.all([
      get_user_directory(),
      get_access_shares(object_type, object_id),
      object_type === 'workflow' ? get_access_events(object_type, object_id) : Promise.resolve(null),
    ] as const),
    [object_type, object_id],
  )
  const [filter, set_filter] = useState<ShareFilter>('all')
  const [all_access, set_all_access] = useState<ShareLevel | ''>('')
  const [user_order, set_user_order] = useState<string[]>([])
  const [user_access, set_user_access] = useState<Record<string, ShareLevel>>({})
  const [owner_id, set_owner_id] = useState('')
  const [input_text, set_input_text] = useState('')
  const [suggestions_open, set_suggestions_open] = useState(false)
  const [marked_index, set_marked_index] = useState(-1)
  const [saving, set_saving] = useState(false)
  const saved_owner_id = useRef<string | null>(null)
  const is_admin = use_auth_user()?.role === 'admin'
  const levels = share_levels_for(object_type)
  const directory = data?.[0] ?? []
  const events = data?.[2] ?? []
  const history_count = object_type === 'workflow' ? events.length : null

  useEffect(() => {
    if (!data) return
    const shares = data[1].shares
    set_all_access(shares.find(share => share.user_id === null)?.access ?? '')
    set_user_order(shares.flatMap(share => share.user_id === null ? [] : [share.user_id]))
    set_user_access(Object.fromEntries(
      shares.flatMap(share => share.user_id === null ? [] : [[share.user_id, share.access]]),
    ))
    const next_owner_id = data[1].owner?.id ?? null
    saved_owner_id.current = next_owner_id
    set_owner_id(next_owner_id ?? '')
  }, [data])

  const visible_users = visible_share_users(user_order, user_access, filter, owner_id || null)
  const filter_items = share_filter_items(levels, user_order, user_access, owner_id || null, history_count)
  const excluded_ids = new Set([...user_order, ...(owner_id ? [owner_id] : [])])
  const suggestions = suggestions_open
    ? suggest_users(directory, input_text, excluded_ids)
    : []
  const show_suggestions = suggestions_open && Boolean(input_text.trim())
  const share_by_id = new Map((data?.[1].shares ?? [])
    .flatMap(share => share.user_id === null ? [] : [[share.user_id, share] as const]))
  const directory_by_id = new Map(directory.map(user => [user.id, user]))

  const add_user = (user_id: string) => {
    const user = directory_by_id.get(user_id)
    if (!user) return
    const access = added_level(filter, levels)
    set_user_order(current => current.includes(user_id) ? current : [...current, user_id])
    set_user_access(current => ({ ...current, [user_id]: access }))
    set_input_text('')
    set_suggestions_open(false)
    set_marked_index(-1)
  }

  const remove_user = (user_id: string) => {
    set_user_order(current => current.filter(id => id !== user_id))
    set_user_access(current => {
      const next = { ...current }
      delete next[user_id]
      return next
    })
  }

  const save = async () => {
    if (!data || saving) return
    set_saving(true)
    try {
      const next_owner_id = object_type === 'workflow' && is_admin ? owner_id || null : data[1].owner?.id ?? null
      const api = {
        set_owner: (id: string | null) => set_access_owner(object_type, object_id, id).then(() => {
          saved_owner_id.current = id
        }),
        set_shares: (shares: { user_id: string | null; access: ShareLevel }[]) =>
          set_access_shares(object_type, object_id, shares),
      }
      await save_share_changes(api, {
        change_owner: object_type === 'workflow' && is_admin && next_owner_id !== saved_owner_id.current,
        owner_id: next_owner_id,
        shares: build_shares(all_access, user_order, user_access, next_owner_id),
      })
      on_changed()
      on_close()
    } catch {
      // The API client already reports save errors.
    } finally {
      set_saving(false)
    }
  }

  const history_view = filter === 'history' && object_type === 'workflow'

  return (
    <SlidePanel open title="Teilen" icon="users" on_close={on_close} body_class_name="share-dialog" actions={[
      { label: 'Abbrechen', icon: 'close', on_click: on_close },
      { label: 'Speichern', icon: 'save', primary: true, on_click: save, disabled: loading || !data || saving },
    ]}>
      {object_type === 'workflow' && is_admin && (
        <div className="form-field share-dialog-owner">
          <label htmlFor="share-owner" className="form-field-label">Besitzer</label>
          <div className="form-field-control">
            <select id="share-owner" className="input" value={owner_id} disabled={loading || !data || saving} onChange={event => set_owner_id(event.target.value)}>
              <option value="">Admin</option>
              {directory.map(user => <option key={user.id} value={user.id}>{user.display_name || user.email}</option>)}
            </select>
          </div>
        </div>
      )}

      <StatusTabs items={filter_items} active={filter} on_change={id => set_filter(id as ShareFilter)} compact />

      {history_view ? (
        <div className="share-dialog-history">
          <table>
            <thead><tr><th>Zeit</th><th>Wer</th><th>Text</th></tr></thead>
            <tbody>
              {data && events.length > 0
                ? events.map((event, index) => (
                  <tr key={`${event.ts}-${index}`}><td>{format_datetime(event.ts)}</td><td>{event.actor}</td><td>{event.text}</td></tr>
                ))
                : data && <tr><td colSpan={3}>Keine Einträge</td></tr>}
            </tbody>
          </table>
        </div>
      ) : (
        <>
          <div className="share-dialog-users">
            <div className="share-dialog-user">
              <div className="share-dialog-user-info"><strong>Alle</strong></div>
              <div className="share-dialog-user-actions">
                <div className="share-dialog-levels">
                  {levels.map(level => {
                    const option = share_options.find(item => item.value === level)!
                    return (
                      <button
                        key={level}
                        type="button"
                        className={`button share-dialog-level${all_access === level ? ' active' : ''}`}
                        title={option.label}
                        aria-label={option.label}
                        aria-pressed={all_access === level}
                        disabled={loading || !data || saving}
                        onClick={() => set_all_access(level)}
                      ><Icon name={level_icons[level]} /></button>
                    )
                  })}
                </div>
                <button
                  type="button"
                  className="button share-dialog-remove"
                  title="Alle Freigaben entfernen"
                  aria-label="Alle Freigaben entfernen"
                  disabled={loading || !data || saving}
                  onClick={() => { set_all_access(''); set_user_order([]); set_user_access({}) }}
                ><Icon name="close" /></button>
              </div>
            </div>
            {visible_users.map(user_id => {
              const user = directory_by_id.get(user_id)
              const share = share_by_id.get(user_id)
              const email = user?.email || share?.email || ''
              const display_name = user?.display_name || user?.email || share?.display_name || share?.email || ''
              const access = user_access[user_id]
              return (
                <div className="share-dialog-user" key={user_id}>
                  <div className="share-dialog-user-info">
                    <strong>{display_name}</strong>
                    {email && <span>{email}</span>}
                  </div>
                  <div className="share-dialog-user-actions">
                    <div className="share-dialog-levels">
                      {levels.map(level => {
                        const option = share_options.find(item => item.value === level)!
                        return (
                          <button
                            key={level}
                            type="button"
                            className={`button share-dialog-level${access === level ? ' active' : ''}`}
                            title={option.label}
                            aria-label={option.label}
                            aria-pressed={access === level}
                            disabled={saving}
                            onClick={() => set_user_access(current => ({ ...current, [user_id]: level }))}
                          ><Icon name={level_icons[level]} /></button>
                        )
                      })}
                    </div>
                    <button
                      type="button"
                      className="button share-dialog-remove"
                      title="Freigabe entfernen"
                      aria-label="Freigabe entfernen"
                      disabled={saving}
                      onClick={() => remove_user(user_id)}
                    ><Icon name="close" /></button>
                  </div>
                </div>
              )
            })}
          </div>

          <div className="share-dialog-add">
            <input
              id="share-add-user"
              className="input"
              type="text"
              placeholder="Name oder E-Mail hinzufügen"
              aria-label="Name oder E-Mail hinzufügen"
              aria-autocomplete="list"
              aria-controls="share-user-suggestions"
              aria-expanded={show_suggestions}
              value={input_text}
              disabled={loading || !data || saving}
              onChange={event => { set_input_text(event.target.value); set_suggestions_open(true); set_marked_index(-1) }}
              onKeyDown={event => {
                if (event.key === 'Tab' && show_suggestions && suggestions.length > 0) {
                  event.preventDefault()
                  set_marked_index(index => cycle_index(index, suggestions.length, event.shiftKey))
                } else if (event.key === 'Enter' && show_suggestions && suggestions.length > 0) {
                  event.preventDefault()
                  add_user(suggestions[marked_index]?.id ?? suggestions[0].id)
                } else if (event.key === 'Escape' && show_suggestions) {
                  event.stopPropagation()
                  set_suggestions_open(false)
                  set_marked_index(-1)
                }
              }}
            />
            {show_suggestions && (
              <div id="share-user-suggestions" className="share-dialog-suggestions" role="listbox">
                {suggestions.length > 0 ? suggestions.map((user, index) => (
                  <div
                    key={user.id}
                    className={`share-dialog-suggestion${marked_index === index ? ' active' : ''}`}
                    role="option"
                    aria-selected={marked_index === index}
                    onMouseDown={event => { event.preventDefault(); add_user(user.id) }}
                  >
                    <strong>{user.display_name || user.email}</strong>
                    <span>{user.email}</span>
                  </div>
                )) : <div className="share-dialog-suggestion-empty" role="option" aria-selected={false}>Keine Treffer</div>}
              </div>
            )}
          </div>
        </>
      )}
    </SlidePanel>
  )
}
