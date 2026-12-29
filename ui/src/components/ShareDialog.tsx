import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { batch_access_shares, get_access_shares, get_user_directory, post_share_impact, set_access_owner, set_access_shares } from '../data/api'
import type { ShareImpact } from '../data/api'
import type { AccessShares, ObjectType, UserDirectoryEntry } from '../data/types'
import { use_auth_user } from '../data/auth'
import { use_data } from '../data/use_data'
import { share_options } from '../lib/access'
import {
  added_level,
  build_shares,
  cycle_index,
  merge_share_lists,
  owner_choice,
  remove_merged_share,
  save_share_changes,
  share_delta,
  share_changed,
  share_dialog_mode,
  share_filter_items,
  share_filter_visible,
  share_impact_line,
  share_levels_for,
  suggest_users,
  visible_share_users,
  type MergedShare,
  type ShareFilter,
  type ShareAccessLevel,
  type ShareLevel,
} from '../lib/share_form'
import { with_timeout } from '../lib/with_timeout'
import { Button } from './Button'
import { Icon } from './Icon'
import { SlidePanel } from './SlidePanel'
import { StatusTabs } from './StatusTabs'
import { notify } from './Toast'
import './ShareDialog.css'

const level_icons: Record<ShareAccessLevel, string> = { view: 'eye', use: 'mouse-pointer-click', edit: 'pencil' }
const server_owner_title = 'Dieser Besitzer kann nicht geändert werden'
const ShareRemoveButton = Button

export type ShareDialogProps =
  | { object_type: 'workflow'; object_id: string; on_close: () => void; on_changed: () => void }
  | { objects: { object_type: 'preset' | 'profile'; object_id: string }[]; on_close: () => void; on_changed: () => void }

/** Edit workflow access or share presets and profiles in one batch. */
export function ShareDialog(props: ShareDialogProps) {
  if ('objects' in props) {
    const key = props.objects.map(object => `${object.object_type}:${object.object_id}`).join('|')
    return <BatchShareDialog key={key} {...props} />
  }
  return <ShareDialogForm key={`workflow:${props.object_id}`} {...props} />
}

function ShareDialogForm(props: { object_type: ObjectType; object_id: string; on_close: () => void; on_changed: () => void }) {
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
  const draft_owner_id = object_type === 'workflow' && is_admin ? owner_id || null : saved_owner_id.current
  const draft_shares = build_shares(all_access, user_order, user_access, draft_owner_id)
  const saved_share_keys = (response?.shares ?? [])
    .filter(share => share.user_id !== saved_owner_id.current)
    .map(share => JSON.stringify([share.user_id, share.access]))
    .sort()
  const draft_share_keys = draft_shares.map(share => JSON.stringify([share.user_id, share.access])).sort()
  const owner_changed = object_type === 'workflow' && is_admin && draft_owner_id !== saved_owner_id.current
  const has_changes = Boolean(response && (owner_changed || JSON.stringify(saved_share_keys) !== JSON.stringify(draft_share_keys)))
  const disabled = loading || !data || saving || (!is_workflow && (!response || blocked))
  const save_disabled = disabled || !has_changes

  useLayoutEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      pending_save.current?.abort()
    }
  }, [])

  const apply_response = useCallback((next: AccessShares) => {
    set_response(next)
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
    if (!data || disabled || !has_changes || !mode || mode === 'blocked' || pending_save.current) return
    const controller = is_workflow ? null : new AbortController()
    pending_save.current = controller
    set_saving(true)
    try {
      if (controller) {
        const shares = build_shares(all_access, user_order, user_access, owner_id || null)
        const next = await with_timeout(signal => set_access_shares(object_type, object_id, shares, { signal }), 30_000, controller.signal)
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
      { label: 'Speichern', icon: 'save', primary: true, on_click: save, disabled: save_disabled },
    ]}>
      {object_type === 'workflow' && is_admin && (
        <div className="form-field share-dialog-owner">
          <label htmlFor="share-owner" className="form-field-label">Besitzer</label>
          <div className="form-field-control">
            <select id="share-owner" className="input" value={owner_id} disabled={loading || !data || saving} onChange={event => set_owner_id(event.target.value)}>
              <option value="">Server</option>
              {directory.map(user => <option key={user.id} value={user.id}>{user.display_name || user.email}</option>)}
            </select>
          </div>
        </div>
      )}

      {blocked && <p role="status">Dieses Preset darf nicht geteilt werden</p>}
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


type BatchShareDialogProps = Extract<ShareDialogProps, { objects: { object_type: 'preset' | 'profile'; object_id: string }[] }>

interface LoadedBatchShares {
  directory: UserDirectoryEntry[]
  responses: AccessShares[]
}

function BatchShareDialog({ objects, on_close, on_changed }: BatchShareDialogProps) {
  const auth_user = use_auth_user()
  const is_admin = auth_user?.role === 'admin'
  const objects_key = JSON.stringify(objects)
  const [loaded, set_loaded] = useState<LoadedBatchShares>()
  const [initial, set_initial] = useState<MergedShare[]>([])
  const [edited, set_edited] = useState<MergedShare[]>([])
  const [owner_id, set_owner_id] = useState('')
  const [loading, set_loading] = useState(true)
  const [saving, set_saving] = useState(false)
  const [impact, set_impact] = useState<ShareImpact['workflow_shares'] | null>(null)
  const [input_text, set_input_text] = useState('')
  const [suggestions_open, set_suggestions_open] = useState(false)
  const [marked_index, set_marked_index] = useState(-1)
  const mounted = useRef(false)
  const pending_request = useRef<AbortController | null>(null)
  const levels = share_levels_for('preset')
  const total = objects.length
  const blocked = Boolean(loaded && !is_admin && loaded.responses.some(response => response.share_blocked))
  const owners = owner_choice(loaded?.responses.map(response => response.owner) ?? [])
  const owner_changed = Boolean(owner_id) && owner_id !== owners.owner_id
  const disabled = loading || !loaded || saving || blocked
  const save_disabled = disabled || !share_changed(initial, edited, owner_changed)
  const delta = loaded ? share_delta(initial, edited) : { set: [], remove: [] }
  const changes = { set: delta.set.filter(share => !owner_changed || share.user_id !== owner_id), remove: delta.remove }
  const directory = loaded?.directory ?? []
  const directory_by_id = new Map(directory.map(user => [user.id, user]))
  const excluded_ids = new Set([
    ...edited.flatMap(share => share.user_id === null ? [] : [share.user_id]),
    ...(owner_changed ? [owner_id] : loaded?.responses.flatMap(response => response.owner?.id ? [response.owner.id] : []) ?? []),
  ])
  const suggestions = suggestions_open ? suggest_users(directory, input_text, excluded_ids) : []
  const show_suggestions = suggestions_open && Boolean(input_text.trim())

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      pending_request.current?.abort()
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    pending_request.current = controller
    set_loading(true)
    set_loaded(undefined)
    set_initial([])
    set_edited([])
    void with_timeout(async signal => {
      const [next_directory, responses] = await Promise.all([
        get_user_directory(signal),
        Promise.all(objects.map(object => get_access_shares(object.object_type, object.object_id, signal))),
      ])
      return { directory: next_directory, responses }
    }, 30_000, controller.signal)
      .then(next => {
        if (!mounted.current || controller.signal.aborted || pending_request.current !== controller) return
        const merged = merge_share_lists(next.responses)
        set_loaded(next)
        set_owner_id(owner_choice(next.responses.map(response => response.owner)).owner_id)
        set_initial(merged)
        set_edited(merged)
      })
      .catch(error => {
        if (mounted.current && !controller.signal.aborted && error instanceof DOMException && error.name === 'TimeoutError') {
          notify('Laden dauert zu lange. Versuche es erneut.')
        }
      })
      .finally(() => {
        if (pending_request.current === controller) pending_request.current = null
        if (mounted.current && !controller.signal.aborted) set_loading(false)
      })
    return () => {
      controller.abort()
      if (pending_request.current === controller) pending_request.current = null
    }
  }, [objects_key, auth_user?.id])

  const close = () => {
    pending_request.current?.abort()
    on_close()
  }

  const add_user = (user_id: string) => {
    const user = directory_by_id.get(user_id)
    if (!user || disabled || excluded_ids.has(user_id)) return
    set_edited(current => [...current, {
      user_id,
      email: user.email,
      display_name: user.display_name,
      access: 'use',
    }])
    set_input_text('')
    set_suggestions_open(false)
    set_marked_index(-1)
  }

  const remove_user = (user_id: string | null) => {
    set_edited(current => remove_merged_share(current, user_id))
  }

  const set_access = (user_id: string | null, access: 'use') => {
    set_edited(current => current.some(share => share.user_id === user_id)
      ? current.map(share => share.user_id === user_id ? { ...share, access } : share)
      : user_id === null ? [...current, { user_id, email: '', display_name: 'Alle', access }] : current)
  }

  const report_save_error = (error: unknown, signal: AbortSignal) => {
    if (!mounted.current || signal.aborted) return
    if (error instanceof DOMException && error.name === 'TimeoutError') {
      notify('Speichern dauert zu lange. Versuche es erneut.')
      return
    }
    if (error instanceof Error && (error.name === 'ApiError' || error.message === 'Server nicht erreichbar')) return
    notify(error instanceof Error ? error.message : typeof error === 'string' ? error : 'Server nicht erreichbar')
  }

  const persist_changes = async () => {
    if (disabled || !loaded || pending_request.current) return
    if (!owner_changed && !changes.set.length && !changes.remove.length) {
      on_close()
      return
    }
    const controller = new AbortController()
    pending_request.current = controller
    set_saving(true)
    try {
      await with_timeout(async signal => {
        if (owner_changed) {
          for (const object of objects) await set_access_owner(object.object_type, object.object_id, owner_id, signal)
        }
        if (changes.set.length || changes.remove.length) await batch_access_shares({ objects, ...changes }, signal)
      }, 30_000, controller.signal)
      if (!mounted.current || controller.signal.aborted || pending_request.current !== controller) return
      on_changed()
      on_close()
    } catch (error) {
      report_save_error(error, controller.signal)
    } finally {
      if (pending_request.current === controller) pending_request.current = null
      if (mounted.current) set_saving(false)
    }
  }

  const preview_impact = async () => {
    if (disabled || !loaded || pending_request.current) return
    const controller = new AbortController()
    pending_request.current = controller
    set_saving(true)
    let should_save = false
    try {
      const result = await with_timeout(
        signal => post_share_impact({ objects, ...changes, ...(owner_changed ? { owner_user_id: owner_id } : {}) }, signal),
        30_000,
        controller.signal,
      )
      if (!mounted.current || controller.signal.aborted || pending_request.current !== controller) return
      if (result.workflow_shares.length) set_impact(result.workflow_shares)
      else should_save = true
    } catch (error) {
      report_save_error(error, controller.signal)
    } finally {
      if (pending_request.current === controller) pending_request.current = null
      if (mounted.current) set_saving(false)
    }
    if (should_save && mounted.current && !controller.signal.aborted) await persist_changes()
  }

  const save = async () => {
    if (impact !== null) {
      await persist_changes()
      return
    }
    const impact_preview_supported = objects.every(object => object.object_type === 'preset' || object.object_type === 'profile')
    if (impact_preview_supported && (owner_changed || changes.remove.length)) {
      await preview_impact()
      return
    }
    await persist_changes()
  }

  const back_to_editing = () => set_impact(null)
  const confirming_impact = impact !== null

  return (
    <SlidePanel
      open
      title={confirming_impact ? 'Freigaben entziehen?' : <span className="share-dialog-title"><span>Teilen</span>{total > 1 && <span className="share-dialog-title-count">{total} Einträge</span>}</span>}
      icon="users"
      on_close={close}
      body_class_name="share-dialog"
      actions={confirming_impact ? [
        { label: 'Zurück', icon: 'arrow-left', on_click: back_to_editing, disabled: saving },
        { label: 'Entziehen', icon: 'trash', danger: true, on_click: save, disabled: saving },
      ] : [
        { label: 'Abbrechen', icon: 'close', on_click: close },
        { label: 'Speichern', icon: 'save', primary: true, on_click: save, disabled: save_disabled },
      ]}
    >
      {confirming_impact ? (
        <div className="share-dialog-impact">
          <p>Diese Workflow-Freigaben entfallen, weil die Empfänger ein Preset oder Profil darin nicht mehr verwenden dürfen:</p>
          <ul>{impact.map(entry => <li key={`${entry.workflow_id}:${entry.user_id}`}>{share_impact_line(entry)}</li>)}</ul>
        </div>
      ) : <>
      {is_admin && (
        <div className="form-field share-dialog-owner" title={owners.locked ? server_owner_title : undefined}>
          <label htmlFor="share-owner" className="form-field-label">Besitzer</label>
          <div className="form-field-control">
            <select id="share-owner" className="input" value={owners.locked ? '' : owner_id}
              disabled={disabled || owners.locked} onChange={event => set_owner_id(event.target.value)}>
              {owners.locked ? <option value="">{owners.mixed ? 'Unterschiedlich' : 'Server'}</option>
                : !owner_id && <option value="" disabled>Unterschiedlich</option>}
              {!owners.locked && directory.map(user => <option key={user.id} value={user.id}>{user.display_name || user.email}</option>)}
            </select>
          </div>
        </div>
      )}
      {blocked && <p role="status">Dieses Preset darf nicht geteilt werden</p>}
      <div className="share-dialog-users">
        {(() => {
          const share = edited.find(item => item.user_id === null)
          return (
            <div className="share-dialog-user" key="all">
              <div className="share-dialog-user-info"><strong>Alle</strong>
              </div>
              <div className="share-dialog-user-actions">
                <div className="share-dialog-levels">
                  {share?.access === 'mixed' && <button type="button" className="share-dialog-level active" title="Unterschiedlich" aria-label="Unterschiedlich" aria-pressed="true" disabled><Icon name="circle-dashed" /></button>}
                  {levels.map(level => {
                    const label = 'Verwendung'
                    return (
                      <button key={level} type="button" className={`share-dialog-level${share?.access === level ? ' active' : ''}`}
                        title={label} aria-label={label} aria-pressed={share?.access === level}
                        disabled={saving || blocked} onClick={() => set_access(null, level)}><Icon name={level_icons[level]} /></button>
                    )
                  })}
                </div>
                <ShareRemoveButton label="Alle Freigaben entfernen" icon="close" icon_only variant="danger" size="sm"
                  disabled={saving || blocked || !share} on_click={() => remove_user(null)} />
              </div>
            </div>
          )
        })()}
        {edited.filter(share => share.user_id !== null).map(share => {
          const user = directory_by_id.get(share.user_id!)
          const display_name = user?.display_name || user?.email || share.display_name || share.email
          const email = user?.email || share.email
          return (
            <div className="share-dialog-user" key={share.user_id}>
              <div className="share-dialog-user-info">
                <strong>{display_name}</strong>
                {email && <span>{email}</span>}
              </div>
              <div className="share-dialog-user-actions">
                <div className="share-dialog-levels">
                  {share.access === 'mixed' && <button type="button" className="share-dialog-level active" title="Unterschiedlich" aria-label="Unterschiedlich" aria-pressed="true" disabled><Icon name="circle-dashed" /></button>}
                  {levels.map(level => {
                    const label = 'Verwendung'
                    return (
                      <button key={level} type="button" className={`share-dialog-level${share.access === level ? ' active' : ''}`}
                        title={label} aria-label={label} aria-pressed={share.access === level}
                        disabled={saving || blocked} onClick={() => set_access(share.user_id, level)}><Icon name={level_icons[level]} /></button>
                    )
                  })}
                </div>
                <ShareRemoveButton label="Freigabe entfernen" icon="close" icon_only variant="danger" size="sm"
                  disabled={saving || blocked} on_click={() => remove_user(share.user_id)} />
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
              <div key={user.id} className={`share-dialog-suggestion${marked_index === index ? ' active' : ''}`}
                role="option" aria-selected={marked_index === index}
                onMouseDown={event => { event.preventDefault(); add_user(user.id) }}>
                <strong>{user.display_name || user.email}</strong><span>{user.email}</span>
              </div>
            )) : <div className="share-dialog-suggestion-empty" role="option" aria-selected={false}>Keine Treffer</div>}
          </div>
        )}
      </div>
      </>}
    </SlidePanel>
  )
}
