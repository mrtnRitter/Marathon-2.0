import { useLayoutEffect, useRef, type MouseEvent } from 'react'
import { Icon } from '../../components/Icon'
import type { FieldSpec, RowValue } from '../../data/types'
import { new_row_id } from '../../lib/module_outputs'
import { move_block_row, new_block_row, output_row_errors } from '../../lib/module_settings'
import { to_path_ref } from '../../lib/path_ref'
import { column_profile_kind } from '../../lib/profiles'

type OpenProfile = (row_id: string, column_key: string, kind: string) => void

interface Props {
  setting: FieldSpec
  rows: RowValue[]
  read_only: boolean
  profile_names: Readonly<Record<string, string>>
  error?: string
  path_error?: Parameters<typeof output_row_errors>[4]
  on_change: (rows: RowValue[]) => void
  on_output: (row_id: string) => void
  on_new_profile?: OpenProfile
  on_edit_profile: OpenProfile
}

/** Edit output names and open the details for each output. */
export function OutputList({ setting, rows, read_only, profile_names, error, path_error, on_change, on_output, on_new_profile, on_edit_profile }: Props) {
  const flash = useRef<Animation | null>(null)
  useLayoutEffect(() => () => flash.current?.cancel(), [])
  const list = useRef<HTMLUListElement>(null)
  const focus_row_id = useRef<string | null>(null)
  useLayoutEffect(() => {
    const row_id = focus_row_id.current
    if (row_id === null) return
    focus_row_id.current = null
    list.current?.querySelector<HTMLInputElement>(`input[data-row-id="${row_id}"]`)?.focus()
  }, [rows])
  const at_limit = setting.max_rows !== undefined && rows.length >= setting.max_rows
  const profile_column = setting.columns?.find(column => column.type === 'profile')
  const path_column = setting.columns?.find(column => column.type === 'path')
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
    focus_row_id.current = row_id
    on_change([...rows, { ...new_block_row(setting, row_id), id: row_id }])
  }

  return <div className="module-output-list">
    <ul ref={list} aria-label={setting.label}>
      {rows.map((item, index) => {
        const row = item ?? {}
        const row_id = typeof row.id === 'string' ? row.id : null
        const name = typeof row.name === 'string' ? row.name : ''
        const feedback = output_row_errors(setting, row, index, error, path_error)
        const invalid = Boolean(feedback.row || Object.keys(feedback.fields).length)
        const kind = profile_column && column_profile_kind(profile_column, row)
        const cell = profile_column && row[profile_column.key]
        const profile_id = cell && typeof cell === 'object' && 'id' in cell ? cell.id : null
        const open_profile = profile_id !== null ? on_edit_profile : read_only ? undefined : on_new_profile
        const profile_action = row_id !== null && profile_column && kind && open_profile
          ? () => open_profile(row_id, profile_column.key, kind) : undefined
        const profile_label = profile_id === null ? 'Kein Profil' : profile_names[profile_id] ?? 'Profil unbekannt'
        const profile_class = `module-output-link module-output-profile${profile_id === null ? ' dim' : ''}`
        const path = path_column ? to_path_ref(row[path_column.key]).path : ''
        const path_label = path || 'Kein Ordner'
        return <li key={row_id ?? index} className={`module-output-row${invalid ? ' module-output-error' : ''}`}>
          <div className="module-output-line">
            <input className="input module-output-name" data-row-id={row_id ?? undefined}
              aria-label="Name" placeholder="Ohne Name" value={name} disabled={read_only}
              aria-invalid={Boolean(feedback.fields.name)} onChange={event => {
                const name = event.currentTarget.value
                on_change(rows.map((item, position) => position === index ? { ...row, name } : item))
              }} />
            {profile_action
              ? <button type="button" className={profile_class} title={profile_label} onClick={profile_action}>{profile_label}</button>
              : <span className={profile_class} title={profile_label}>{profile_label}</span>}
            <button type="button" className="button" title="Nach oben" aria-label="Nach oben"
              disabled={read_only || index === 0} onClick={event => move(event, index, -1)}><Icon name="chevron-up" /></button>
            <button type="button" className="button" title="Nach unten" aria-label="Nach unten"
              disabled={read_only || index === rows.length - 1} onClick={event => move(event, index, 1)}><Icon name="chevron-down" /></button>
            <button type="button" className="button" title="Entfernen" aria-label="Entfernen" disabled={read_only}
              onClick={() => on_change(rows.filter((_, position) => position !== index))}><Icon name="trash" /></button>
          </div>
          <button type="button" className={`module-output-link module-output-path${path ? '' : ' dim'}`}
            title={path_label} disabled={row_id === null} onClick={() => { if (row_id !== null) on_output(row_id) }}>
            {path_label}
          </button>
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
