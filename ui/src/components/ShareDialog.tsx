import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { get_access_shares, get_user_directory, set_access_owner, set_access_shares } from '../data/api'
import type { AccessShares, ObjectType } from '../data/types'
import { use_auth_user } from '../data/auth'
import { use_data } from '../data/use_data'
import { share_options } from '../lib/access'
import {
  added_level,
  build_shares,
  cycle_index,
  granted_by_label,
  save_share_changes,
  share_dialog_mode,
  share_filter_items,
  share_filter_visible,
  share_levels_for,
  suggest_users,
  visible_share_users,
  type ShareFilter,
  type ShareLevel,
} from '../lib/share_form'
import { with_timeout } from '../lib/with_timeout'
import { Button } from './Button'
import { FormField } from './FormField'
import { Icon } from './Icon'
import { SlidePanel } from './SlidePanel'
import { StatusTabs } from './StatusTabs'
import { notify } from './Toast'
import './ShareDialog.css'

const level_icons: Record<ShareLevel, string> = { view: 'eye', use: 'mouse-pointer-click', edit: 'pencil' }

type ShareDialogProps = { object_type: ObjectType; object_id: string; on_close: () => void; on_changed: () => void }

/** Edit shares for one workflow, preset or profile. */
export function ShareDialog(props: ShareDialogProps) {
  const key = props.object_type === 'workflow' ? 'workflow' : `${props.object_type}:${props.object_id}`
  return <ShareDialogForm key={key} {...props} />
}

function ShareDialogForm(props: ShareDialogProps) {
  const { object_type, object_id, on_close, on_changed } = props
  const { data, loading } = use_data(
    () => Promise.all([
      get_user_directory(),
      get_access_shares(object_type, object_id),
    ] as const),
    [object_type, object_id],
  )
  const [selected_filter, set_filter] = useState<ShareFilter>('all')
  const [all_access, set_all_access] = useState<ShareLevel | ''>('')
  const [user_order, set_user_order] = useState<string[]>([])
  const [user_access, set_user_access] = useState<Record<string, ShareLevel>>({})
  const [owner_id, set_owner_id] = useState('')
  const [input_text, set_input_text] = useState('')
  const [suggestions_open, set_suggestions_open] = useState(false)
  const [marked_index, set_marked_index] = useState(-1)
  const [saving, set_saving] = useState(false)
  const [response, set_response] = useState<AccessShares>()
  const [can_reshare, set_can_reshare] = useState(false)
  const mounted = useRef(false)
  const pending_save = useRef<AbortController | null>(null)
  const saved_owner_id = useRef<string | null>(null)
  const is_admin = use_auth_user()?.role === 'admin'
  const levels = share_levels_for(object_type)
  const show_filter = share_filter_visible(levels)
  const filter = show_filter ? selected_filter : 'all'
  const directory = data?.[0] ?? []
  const is_workflow = object_type === 'workflow'
  const mode = is_workflow ? 'manage' : response && share_dialog_mode(response, is_admin)
  const blocked = mode === 'blocked'
  const disabled = loading || !data || saving || (!is_workflow && (!response || blocked))

  useLayoutEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      pending_save.current?.abort()
    }
  }, [])

  const apply_response = useCallback((next: AccessShares) => {
    set_response(next)
    set_can_reshare(next.can_reshare ?? false)
    const shares = next.shares
    set_all_access(shares.find(share => share.user_id === null)?.access ?? '')
    set_user_order(shares.flatMap(share => share.user_id === null ? [] : [share.user_id]))
    set_user_access(Object.fromEntries(
      shares.flatMap(share => share.user_id === null ? [] : [[share.user_id, share.access]]),
    ))
    const next_owner_id = next.owner?.id ?? null
    saved_owner_id.current = next_owner_id
    set_owner_id(next_owner_id ?? '')
  }, [])

  useEffect(() => {
    if (data) apply_response(data[1])
  }, [data, apply_response])

  const visible_users = visible_share_users(user_order, user_access, filter, owner_id || null)
  const excluded_ids = new Set([...user_order, ...(owner_id ? [owner_id] : [])])
  const suggestions = suggestions_open
    ? suggest_users(directory, input_text, excluded_ids)
    : []
  const show_suggestions = suggestions_open && Boolean(input_text.trim())
  const share_by_id = new Map(((is_workflow ? data?.[1] : response)?.shares ?? [])
    .flatMap(share => share.user_id === null ? [] : [[share.user_id, share] as const]))
  const directory_by_id = new Map(directory.map(user => [user.id, user]))

  const add_user = (user_id: string) => {
    const user = directory_by_id.get(user_id)
    if (!user || (!is_workflow && disabled)) return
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

  const close = () => {
    pending_save.current?.abort()
    on_close()
  }

  const save = async () => {
    if (!data || disabled || !mode || mode === 'blocked' || pending_save.current) return
    const controller = is_workflow ? null : new AbortController()
    pending_save.current = controller
    set_saving(true)
    try {
      if (controller) {
        const shares = build_shares(all_access, user_order, user_access, owner_id || null, mode)
        const next = await with_timeout(signal => set_access_shares(object_type, object_id, shares, {
          can_reshare: mode === 'manage' ? can_reshare : undefined, signal,
        }), 30_000, controller.signal)
        if (!mounted.current || controller.signal.aborted || pending_save.current !== controller) return
        apply_response(next)
        on_changed()
        return
      }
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
    } catch (error) {
      if (controller && mounted.current && !controller.signal.aborted && error instanceof DOMException && error.name === 'TimeoutError') {
        notify('Speichern dauert zu lange. Versuche es erneut.')
      }
    } finally {
      if (pending_save.current === controller) {
        pending_save.current = null
        if (is_workflow || mounted.current) set_saving(false)
      }
    }
  }

  return (
    <SlidePanel open title="Teilen" icon="users" on_close={close} body_class_name="share-dialog" actions={[
      { label: 'Abbrechen', icon: 'close', on_click: close },
      { label: 'Speichern', icon: 'save', primary: true, on_click: save, disabled },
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

      {blocked && <p role="status">Dieses Preset darf nicht geteilt werden</p>}
      {!is_workflow && mode === 'manage' && (
        <FormField
          spec={{ key: 'share-can-reshare', type: 'boolean', label: 'Weiterteilen erlaubt' }}
          value={can_reshare} disabled={disabled} on_change={value => set_can_reshare(Boolean(value))}
        />
      )}

      {show_filter && <StatusTabs items={share_filter_items(levels, user_order, user_access, owner_id || null)}
        active={filter} on_change={id => set_filter(id as ShareFilter)} compact />}

      <>
          <div className="share-dialog-users">
            {mode === 'manage' && <div className="share-dialog-user">
              <div className="share-dialog-user-info"><strong>Alle</strong></div>
              <div className="share-dialog-user-actions">
                <div className="share-dialog-levels">
                  {levels.map(level => {
                    const option = share_options.find(item => item.value === level)!
                    return (
                      <button
                        key={level}
                        type="button"
                        className={`share-dialog-level${all_access === level ? ' active' : ''}`}
                        title={option.label}
                        aria-label={option.label}
                        aria-pressed={all_access === level}
                        disabled={loading || !data || saving}
                        onClick={() => set_all_access(level)}
                      ><Icon name={level_icons[level]} /></button>
                    )
                  })}
                </div>
                <Button
                  label="Alle Freigaben entfernen" icon="close" icon_only variant="danger" size="sm"
                  disabled={loading || !data || saving}
                  on_click={() => { set_all_access(''); set_user_order([]); set_user_access({}) }}
                />
              </div>
            </div>}
            {visible_users.map(user_id => {
              const user = directory_by_id.get(user_id)
              const share = share_by_id.get(user_id)
              const email = user?.email || share?.email || ''
              const display_name = user?.display_name || user?.email || share?.display_name || share?.email || ''
              const access = user_access[user_id]
              const grantor = !is_workflow && mode === 'manage' && granted_by_label(share?.granted_by)
              return (
                <div className="share-dialog-user" key={user_id}>
                  <div className="share-dialog-user-info">
                    <strong>{display_name}</strong>
                    {email && <span>{email}</span>}
                    {grantor && <span>{grantor}</span>}
                  </div>
                  <div className="share-dialog-user-actions">
                    <div className="share-dialog-levels">
                      {levels.map(level => {
                        const option = share_options.find(item => item.value === level)!
                        return (
                          <button
                            key={level}
                            type="button"
                            className={`share-dialog-level${access === level ? ' active' : ''}`}
                            title={option.label}
                            aria-label={option.label}
                            aria-pressed={access === level}
                            disabled={saving || blocked}
                            onClick={() => set_user_access(current => ({ ...current, [user_id]: level }))}
                          ><Icon name={level_icons[level]} /></button>
                        )
                      })}
                    </div>
                    <Button
                      label="Freigabe entfernen" icon="close" icon_only variant="danger" size="sm"
                      disabled={saving || blocked}
                      on_click={() => remove_user(user_id)}
                    />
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
              disabled={disabled}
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
    </SlidePanel>
  )
}
