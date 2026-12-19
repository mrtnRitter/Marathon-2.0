import { useLayoutEffect, useRef, type MouseEvent } from 'react'
import { Icon } from '../../components/Icon'
import type { FieldSpec, RowValue } from '../../data/types'
import { new_row_id } from '../../lib/module_outputs'
import { move_block_row, new_block_row, output_row_errors } from '../../lib/module_settings'
import { column_profile_kind } from '../../lib/profiles'

type OpenProfile = (row_id: string, column_key: string, kind: string) => void

interface Props {
  setting: FieldSpec
  rows: RowValue[]
  read_only: boolean
  error?: string
  path_error?: Parameters<typeof output_row_errors>[4]
  on_change: (rows: RowValue[]) => void
  on_output: (row_id: string) => void
  on_new_profile?: OpenProfile
  on_edit_profile: OpenProfile
}

/** Show and reorder the outputs without mounting their field controls. */
export function OutputList({ setting, rows, read_only, error, path_error, on_change, on_output, on_new_profile, on_edit_profile }: Props) {
  const flash = useRef<Animation | null>(null)
  useLayoutEffect(() => () => flash.current?.cancel(), [])
  const at_limit = setting.max_rows !== undefined && rows.length >= setting.max_rows
  const profile_column = setting.columns?.find(column => column.type === 'profile')
  const move = (event: MouseEvent<HTMLButtonElement>, index: number, direction: -1 | 1) => {
    const moved = move_block_row(rows, index, direction)
    if (moved === rows) return
    flash.current?.cancel()
    const item = event.currentTarget.closest('.module-output-row')
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      flash.current = item?.animate?.([
        { boxShadow: 'inset 0 0 0 2px var(--accent)' },
        { boxShadow: 'inset 0 0 0 2px transparent' },
      ], { duration: 1000 }) ?? null
    }
    on_change(moved)
  }
  const add = () => {
    const row_id = new_row_id()
    on_change([...rows, { ...new_block_row(setting, row_id), id: row_id }])
    on_output(row_id)
  }

  return <div className="module-output-list">
    <ul aria-label={setting.label}>
      {rows.map((item, index) => {
        const row = item ?? {}
        const row_id = typeof row.id === 'string' ? row.id : null
        const name = typeof row.name === 'string' ? row.name.trim() : ''
        const feedback = output_row_errors(setting, row, index, error, path_error)
        const invalid = Boolean(feedback.row || Object.keys(feedback.fields).length)
        const kind = profile_column && column_profile_kind(profile_column, row)
        const cell = profile_column && row[profile_column.key]
        const has_profile = cell && typeof cell === 'object' && 'id' in cell
        const open_profile = has_profile ? on_edit_profile : read_only ? undefined : on_new_profile
        const profile_action = row_id !== null && profile_column && kind && open_profile
          ? () => open_profile(row_id, profile_column.key, kind) : undefined
        const profile_label = has_profile ? 'Profil bearbeiten' : 'Neues Profil'
        return <li key={row_id ?? index} className={`module-output-row${invalid ? ' module-output-error' : ''}`}>
          <span className={name ? undefined : 'dim'} title={name || undefined}>{name || 'Ohne Name'}</span>
          <button type="button" className="button" title="Nach oben" aria-label="Nach oben"
            disabled={read_only || index === 0} onClick={event => move(event, index, -1)}><Icon name="chevron-up" /></button>
          <button type="button" className="button" title="Nach unten" aria-label="Nach unten"
            disabled={read_only || index === rows.length - 1} onClick={event => move(event, index, 1)}><Icon name="chevron-down" /></button>
          <button type="button" className="button" title={read_only ? 'Ausgang ansehen' : 'Ausgang bearbeiten'}
            aria-label={read_only ? 'Ausgang ansehen' : 'Ausgang bearbeiten'} disabled={row_id === null}
            onClick={() => { if (row_id !== null) on_output(row_id) }}><Icon name="folder-input" /></button>
          <button type="button" className="button" title={profile_label} aria-label={profile_label}
            disabled={!profile_action} onClick={profile_action}><Icon name="settings" /></button>
          <button type="button" className="button" title="Entfernen" aria-label="Entfernen" disabled={read_only}
            onClick={() => on_change(rows.filter((_, position) => position !== index))}><Icon name="trash" /></button>
        </li>
      })}
    </ul>
    {!read_only && <div className="module-output-add">
      <button type="button" className="button" disabled={at_limit} onClick={add}>
        <Icon name="plus" />{setting.add_label ?? 'Ausgang hinzufügen'}
      </button>
      {at_limit && <span className="form-field-help">Höchstens {setting.max_rows} Ausgänge</span>}
    </div>}
    {error && <div className="form-field-error">{error}</div>}
  </div>
}
