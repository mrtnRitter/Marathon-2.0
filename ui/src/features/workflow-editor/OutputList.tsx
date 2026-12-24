import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Button } from '../../components/Button'
import { Icon } from '../../components/Icon'
import { SingleRowBlock } from '../../components/RowsField'
import { ShortPath } from '../../components/ShortPath'
import { get_profile_revision } from '../../data/api'
import type { FieldSpec, ModuleSettingColumn, Profile, ProfileRef, ProfileReference, RowCellValue, RowValue } from '../../data/types'
import { new_row_id } from '../../lib/module_outputs'
import { move_block_row, new_block_row, output_row_errors } from '../../lib/module_settings'
import { output_profile_text, toggle_output } from '../../lib/output_list'
import { output_path_label, pinned_container } from '../../lib/output_path'
import { to_path_ref } from '../../lib/path_ref'
import { column_profile_kind, profile_options } from '../../lib/profiles'
import { with_timeout } from '../../lib/with_timeout'

type OpenProfile = (row_id: string, column_key: string, kind: string) => void

interface Props {
  setting: FieldSpec
  rows: RowValue[]
  read_only: boolean
  expandable?: boolean
  profiles: readonly Profile[] | undefined
  refs: Readonly<Record<string, ProfileRef>>
  error?: string
  path_error?: Parameters<typeof output_row_errors>[4]
  on_change: (rows: RowValue[]) => void
  open_row_id: string | null
  on_open_row_change: (row_id: string | null) => void
  block: Omit<Parameters<typeof SingleRowBlock>[0], 'row_id'>
  on_profile_change: (row_index: number, column: ModuleSettingColumn, profile: Profile | null) => void
  on_new_profile?: OpenProfile
  on_edit_profile: OpenProfile
}

const new_profile_value = ':new-profile'

function _profile_reference(cell: RowCellValue | undefined): ProfileReference | null {
  return cell && typeof cell === 'object' && 'id' in cell
    && typeof cell.id === 'string' && Number.isInteger(cell.revision) ? cell : null
}

/** Shows output summaries and edits one expanded output at a time. */
export function OutputList({ setting, rows, read_only, expandable = true, profiles, refs, error, path_error, on_change, open_row_id,
  on_open_row_change, block, on_profile_change, on_new_profile, on_edit_profile }: Props) {
  const flash = useRef<Animation | null>(null)
  useLayoutEffect(() => () => flash.current?.cancel(), [])
  const list = useRef<HTMLUListElement>(null)
  const focus_row_id = useRef<string | null>(null)
  useLayoutEffect(() => {
    const row_id = focus_row_id.current
    if (!expandable || row_id === null || row_id !== open_row_id) return
    focus_row_id.current = null
    list.current?.querySelector<HTMLInputElement>(`input[data-row-id="${row_id}"]`)?.focus()
  }, [rows, open_row_id, expandable])
  const at_limit = setting.max_rows !== undefined && rows.length >= setting.max_rows
  const profile_column = setting.columns?.find(column => column.type === 'profile')
  const path_column = setting.columns?.find(column => column.type === 'path')
  const file_column = setting.columns?.find(column => column.pattern === true && column.type !== 'path')
  const [revisions, set_revisions] = useState<Record<string, Record<string, unknown>>>({})
  const revision_requests = useRef<{ controller: AbortController; requested: Set<string> } | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    revision_requests.current = { controller, requested: new Set() }
    return () => {
      revision_requests.current = null
      controller.abort()
    }
  }, [])
  useEffect(() => {
    const requests = revision_requests.current
    if (!profile_column || !requests) return
    const { controller, requested } = requests
    for (const row of rows) {
      const reference = _profile_reference(row?.[profile_column.key])
      if (!reference) continue
      const { id, revision } = reference
      const key = `${id}:${revision}`
      if (requested.has(key) || profiles?.some(profile => profile.id === id && profile.revision === revision)) continue
      requested.add(key)
      void with_timeout(signal => get_profile_revision(id, revision, signal, true), 15_000, controller.signal)
        .then(({ values }) => {
          if (!controller.signal.aborted) set_revisions(current => ({ ...current, [key]: values }))
        }).catch(() => {})
    }
  }, [profile_column, profiles, rows])
  const move = (index: number, direction: -1 | 1) => {
    const moved = move_block_row(rows, index, direction)
    if (moved === rows) return
    flash.current?.cancel()
    const item = list.current?.children.item(index)
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      flash.current = item?.animate?.([
        { boxShadow: 'inset 0 0 0 var(--line-mark) var(--accent)' },
        { boxShadow: 'inset 0 0 0 var(--line-mark) transparent' },
      ], { duration: 1000 }) ?? null
    }
    on_change(moved)
  }
  const add = () => {
    const row_id = new_row_id()
    if (expandable) focus_row_id.current = row_id
    on_change([...rows, { ...new_block_row(setting, row_id), id: row_id }])
    if (expandable) on_open_row_change(row_id)
  }

  return <div className="module-output-list">
    <ul ref={list} aria-label={setting.label}>
      {rows.map((item, index) => {
        const row = item ?? {}
        const row_id = typeof row.id === 'string' ? row.id : null
        const expanded = expandable && row_id !== null && row_id === open_row_id
        const name = typeof row.name === 'string' ? row.name : ''
        const feedback = output_row_errors(setting, row, index, error, path_error)
        const invalid = Boolean(feedback.row || Object.keys(feedback.fields).length)
        const kind = profile_column ? column_profile_kind(profile_column, row) : null
        const reference = _profile_reference(profile_column && row[profile_column.key])
        const profile_text = output_profile_text(reference, profiles, refs)
        const options = expanded ? profile_options(profiles ?? [], kind, reference, refs)
          .filter((option): option is typeof option & { reference: ProfileReference } => option.reference !== null) : []
        const offer_new = !read_only && on_new_profile && kind !== null && row_id !== null
        const folder = path_column ? to_path_ref(row[path_column.key]).path : ''
        const name_pattern = file_column ? String(row[file_column.key] ?? '') : ''
        const extension = pinned_container(reference, profiles, revisions)
        const path_label = output_path_label(folder, name_pattern, extension)
        const summary = <>
          <span className="module-output-heading">
            {expandable && <Icon name={expanded ? 'chevron-down' : 'chevron-right'} size="sm" />}
            <span className={`module-output-name${name ? '' : ' dim'}`} title={name || 'Ohne Name'}>{name || 'Ohne Name'}</span>
            <span className="module-output-separator" aria-hidden="true">·</span>
            <span className={`module-output-profile${profile_text.dim ? ' dim' : ''}`} title={profile_text.text}>{profile_text.text}</span>
          </span>
          <span className={`module-output-path${path_label ? '' : ' dim'}`} title={path_label || 'Kein Ordner'}>
            {path_label ? <ShortPath path={path_label} /> : 'Kein Ordner'}
          </span>
        </>
        return <li key={row_id ?? index} className={`module-output-row${expanded ? ' module-output-open' : ''}${invalid ? ' module-output-error' : ''}`}>
          <div className="module-output-head">
            {expandable ? <button type="button" className="module-output-toggle" aria-expanded={expanded} disabled={row_id === null}
              onClick={() => { if (row_id !== null) on_open_row_change(toggle_output(open_row_id, row_id)) }}>
              {summary}
            </button> : <div>{summary}</div>}
            {(expandable || !read_only) && <div className="module-output-actions rows-field-block-actions">
              <Button label="Nach oben" icon="chevron-up" icon_only size="sm"
                disabled={read_only || index === 0} on_click={() => move(index, -1)} />
              <Button label="Nach unten" icon="chevron-down" icon_only size="sm"
                disabled={read_only || index === rows.length - 1} on_click={() => move(index, 1)} />
              <Button label="Entfernen" icon="trash" icon_only size="sm" disabled={read_only}
                on_click={() => on_change(rows.filter((_, position) => position !== index))} />
            </div>}
          </div>
          {expanded && <div className="module-output-detail">
            <div className="form-field">
              <label className="form-field-label" htmlFor={`module-output-name-${row_id}`}>Name</label>
              <div className="form-field-control">
                <input className={`input${feedback.fields.name ? ' input-error' : ''}`} id={`module-output-name-${row_id}`} data-row-id={row_id}
                  placeholder="Ohne Name" value={name} disabled={read_only}
                  aria-invalid={Boolean(feedback.fields.name)} onChange={event => {
                    const name = event.currentTarget.value
                    on_change(rows.map((item, position) => position === index ? { ...row, name } : item))
                  }} />
                {feedback.fields.name && <div className="form-field-error">{feedback.fields.name}</div>}
              </div>
            </div>
            <div className="form-field">
              <label className="form-field-label" htmlFor={`module-output-profile-${row_id}`}>Profil</label>
              <div className="form-field-control">
                <div className="form-field-row">
                  <select className={`input${feedback.fields.profile ? ' input-error' : ''}`} id={`module-output-profile-${row_id}`}
                    value={reference?.id ?? ''} aria-invalid={Boolean(feedback.fields.profile)}
                    disabled={read_only || kind === null} onChange={event => {
                      if (!profile_column || kind === null) return
                      const value = event.currentTarget.value
                      if (value === new_profile_value) {
                        if (offer_new) on_new_profile(row_id, profile_column.key, kind)
                        return
                      }
                      const profile = profiles?.find(profile => profile.id === value && profile.kind === kind)
                      if (profile) on_profile_change(index, profile_column, profile)
                    }}>
                    {!reference && <option value="" disabled>Profil wählen</option>}
                    {options.map(({ reference, label }) => <option key={reference.id} value={reference.id}>{label}</option>)}
                    {offer_new && <option value={new_profile_value}>Neues Profil</option>}
                  </select>
                  <Button label="Profil bearbeiten" icon="pencil" icon_only size="md" title="Profil bearbeiten"
                    disabled={!reference || kind === null} on_click={() => {
                      if (reference && profile_column && kind !== null) on_edit_profile(row_id, profile_column.key, kind)
                    }} />
                </div>
                {feedback.fields.profile && <div className="form-field-error">{feedback.fields.profile}</div>}
              </div>
            </div>
            <SingleRowBlock {...block} row_id={row_id} />
          </div>}
        </li>
      })}
    </ul>
    {!read_only && <div className="module-output-add">
      <Button label={setting.add_label ?? 'Ausgang hinzufügen'} icon="plus" size="md" disabled={at_limit} on_click={add} />
      {at_limit && <span className="form-field-help">Höchstens {setting.max_rows} Ausgänge</span>}
    </div>}
    {error && !rows.some((row, index) => typeof row?.id === 'string' && error.startsWith(`Ausgang ${index + 1}: `))
      && <div className="form-field-error">{error}</div>}
  </div>
}
