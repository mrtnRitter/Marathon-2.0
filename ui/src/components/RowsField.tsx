import { useEffect, useId, useRef, useState, type MouseEvent, type ReactNode } from 'react'
import type { FieldSpec, FieldValue, ModuleSettingColumn, Profile, ProfileRef, ProfileReference, RowCellValue, RowValue } from '../data/types'
import { column_profile_kind, profile_options } from '../lib/profiles'
import { new_row_id } from '../lib/module_outputs'
import { move_block_row, new_block_row, output_row_errors, rename_block_for_profile, required_block_cell_missing } from '../lib/module_settings'
import { get_workers } from '../data/api'
import { path_chip, selected_path_ref, to_path_ref, typed_path_ref } from '../lib/path_ref'
import { FileBrowserDialog } from './FileBrowserDialog'
import { PatternInput } from './PatternInput'
import { Icon } from './Icon'
import './RowsField.css'

interface Props {
  setting: FieldSpec
  value: FieldValue | undefined
  on_change: (value: FieldValue) => void
  read_only?: boolean
  error?: string | null
  profiles?: readonly Profile[]
  refs?: Readonly<Record<string, ProfileRef>>
  on_profile_change?: (row_index: number, profile: Profile | null) => void
  on_block_profile_change?: (row_index: number, column: ModuleSettingColumn, profile: Profile | null) => void
  on_new_profile?: (row_id: string, column_key: string, kind: string) => void
  on_edit_profile?: (row_id: string, column_key: string, kind: string) => void
  mark_required?: boolean
  worker_names?: Readonly<Record<string, string>>
  path_error?: (row_index: number, column_key: string, path: string) => string | undefined
}

function is_profile_reference(value: unknown): value is ProfileReference {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    && typeof (value as ProfileReference).id === 'string'
    && Number.isInteger((value as ProfileReference).revision)
}

const new_profile_value = ':new-profile'

/** Edit a rows setting as blocks or a table, keeping identifiers internal. */
export function RowsField(props: Props) {
  return props.setting.layout === 'blocks' ? <BlockRows {...props} /> : <RowsTable {...props} />
}

function RowsTable({ setting, value, on_change, read_only = false, error, profiles, refs = {}, on_profile_change }: Props) {
  const columns = (setting.columns ?? []).filter(column => !setting.row_id || column.key !== 'id')
  const effective_value = value ?? setting.default
  const rows = (Array.isArray(effective_value) ? effective_value : []) as RowValue[]
  const has_error = Boolean(error)

  const add_row = () => {
    const row = Object.fromEntries(columns.map(column => [
      column.key,
      column.type === 'profile' ? null : column.type === 'select' ? column.options?.[0] ?? '' : '',
    ])) as RowValue
    if (setting.row_id) row.id = new_row_id()
    on_change([...rows, row])
  }

  const update_cell = (row_index: number, key: string, cell_value: RowCellValue) => {
    on_change(rows.map((row, index) => index === row_index
      ? { ...(row && typeof row === 'object' && !Array.isArray(row) ? row : {}), [key]: cell_value }
      : row))
  }

  const update_profile = (row_index: number, column_key: string, profile_id: string) => {
    if (!profile_id) {
      if (on_profile_change) on_profile_change(row_index, null)
      else update_cell(row_index, column_key, null)
      return
    }
    const profile = profiles?.find(item => item.id === profile_id)
    if (!profile) return
    if (on_profile_change) on_profile_change(row_index, profile)
    else update_cell(row_index, column_key, { id: profile.id, revision: profile.revision })
  }

  const remove_row = (row_index: number) => {
    on_change(rows.filter((_, index) => index !== row_index))
  }

  return (
    <div className="form-field form-field-rows">
      <div className="form-field-label">{setting.label}</div>
      <div className="form-field-control">
        <table className="rows-field-table" aria-label={setting.label}>
          <thead>
            <tr>
              {columns.map(column => <th key={column.key} scope="col">{column.label}</th>)}
              <th scope="col" aria-label="Aktionen" />
            </tr>
          </thead>
          <tbody>
            {rows.map((row, row_index) => {
              const row_value = row && typeof row === 'object' && !Array.isArray(row) ? row : {}
              return (
                <tr key={setting.row_id ? String(row_value.id ?? row_index) : row_index}>
                  {columns.map(column => {
                    const cell_value = row_value[column.key]
                    if (column.type === 'profile') {
                      const reference = is_profile_reference(cell_value) ? cell_value : null
                      if (read_only) {
                        const label = cell_value == null ? 'Kein Profil' : reference ? refs[reference.id]?.name ?? 'Profil unbekannt' : 'Profil unbekannt'
                        return <td key={column.key}><span>{label}</span></td>
                      }
                      const options = profile_options(profiles ?? [], column_profile_kind(column, row_value), reference, refs)
                      return <td key={column.key}>
                        <select
                          className={has_error ? 'input input-error' : 'input'}
                          aria-label={`${column.label} ${row_index + 1}`}
                          aria-invalid={has_error || undefined}
                          disabled={read_only || profiles === undefined}
                          value={reference?.id ?? ''}
                          onChange={event => update_profile(row_index, column.key, event.target.value)}
                        >
                          {options.map(option => <option key={option.reference?.id ?? 'none'} value={option.reference?.id ?? ''}>{option.label}</option>)}
                        </select>
                      </td>
                    }
                    const control_props = {
                      className: has_error ? 'input input-error' : 'input',
                      'aria-label': `${column.label} ${row_index + 1}`,
                      'aria-invalid': has_error || undefined,
                      disabled: read_only,
                      value: cell_value == null ? '' : String(cell_value),
                      onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => update_cell(row_index, column.key, event.target.value),
                    }
                    return (
                      <td key={column.key}>
                        {column.type === 'select' ? (
                          <select {...control_props}>
                            {(column.options ?? []).map(option => <option key={option} value={option}>{option}</option>)}
                          </select>
                        ) : <input {...control_props} />}
                      </td>
                    )
                  })}
                  <td className="rows-field-actions">
                    <button type="button" className="button rows-field-remove" aria-label="Entfernen" title="Entfernen" disabled={read_only} onClick={() => remove_row(row_index)}>
                      <Icon name="trash" />
                    </button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        <button type="button" className="button rows-field-add" disabled={read_only} onClick={add_row}>
          <Icon name="plus" />
          {setting.add_label ?? 'Hinzufügen'}
        </button>
        {has_error && <div className="form-field-error">{error}</div>}
        {setting.help && <div className="form-field-help">{setting.help}</div>}
      </div>
    </div>
  )
}


/** Render only the specified block's fields, without list actions. */
export function SingleRowBlock(props: Props & { row_id: string }) {
  return <BlockRows {...props} single_row_id={props.row_id} />
}

function BlockRows({ setting, value, on_change, read_only = false, error, profiles, refs = {},
  on_block_profile_change, on_new_profile, on_edit_profile, mark_required = false, worker_names, path_error, single_row_id }: Props & { single_row_id?: string }) {
  const columns = (setting.columns ?? []).filter(column => !setting.row_id || column.key !== 'id')
  const name_column = columns.find(column => column.key === 'name')
  const rows_value = value ?? setting.default
  const rows = (Array.isArray(rows_value) ? rows_value : []) as RowValue[]
  const [loaded_worker_names, set_loaded_worker_names] = useState<Record<string, string>>()
  const needs_worker_names = worker_names === undefined && rows.some(row => columns.some(column =>
    column.type === 'path' && to_path_ref(row?.[column.key]).worker_id !== null))
  useEffect(() => {
    if (!needs_worker_names) return
    let active = true
    void get_workers().then(workers => {
      if (active) set_loaded_worker_names(Object.fromEntries(workers.map(worker => [worker.id, worker.name])))
    }).catch(() => {})
    return () => { active = false }
  }, [needs_worker_names])
  const flash = useRef<Animation | null>(null)
  useEffect(() => () => { flash.current?.cancel() }, [])

  const update_row = (index: number, row: RowValue) => on_change(rows.map((item, position) => position === index ? row : item))
  const move = (event: MouseEvent<HTMLButtonElement>, index: number, direction: -1 | 1) => {
    const next = move_block_row(rows, index, direction)
    if (next === rows) return
    flash.current?.cancel()
    const block = event.currentTarget.closest('.rows-field-block')
    if (block?.animate) flash.current = block.animate([
      { boxShadow: 'inset 0 0 0 2px var(--accent)' },
      { boxShadow: 'inset 0 0 0 2px transparent' },
    ], { duration: 1000 })
    on_change(next)
  }
  const update_profile = (row: RowValue, index: number, column: ModuleSettingColumn, selected: string) => {
    const kind = column_profile_kind(column, row)
    if (selected === new_profile_value) {
      if (kind && typeof row.id === 'string') on_new_profile?.(row.id, column.key, kind)
      return
    }
    const profile = profiles?.find(item => item.id === selected && item.kind === kind) ?? null
    if (selected && !profile) return
    if (on_block_profile_change) {
      on_block_profile_change(index, column, profile)
      return
    }
    const previous = row[column.key]
    const previous_name = is_profile_reference(previous) ? profiles?.find(item => item.id === previous.id)?.name ?? refs[previous.id]?.name : undefined
    const pinned = profile && rows.map(item => item?.[column.key]).find(item => is_profile_reference(item) && item.id === profile.id)
    const reference = profile ? { id: profile.id, revision: is_profile_reference(pinned) ? pinned.revision : profile.revision } : null
    update_row(index, rename_block_for_profile(row, { ...row, [column.key]: reference }, profile, previous_name))
  }
  const render_cell = (row: RowValue, index: number, column: ModuleSettingColumn, output_errors?: Record<string, string>) => <BlockCell
    key={column.key} column={column} row={row} row_index={index} read_only={read_only}
    invalid={!output_errors && (mark_required ? required_block_cell_missing(column, row[column.key]) : Boolean(error))}
    worker_names={worker_names ?? loaded_worker_names}
    field_error={output_errors ? output_errors[column.key]
      : column.type === 'path' ? path_error?.(index, column.key, to_path_ref(row[column.key]).path) : undefined}
    profiles={profiles} refs={refs} allow_new_profile={Boolean(on_new_profile && typeof row.id === 'string')}
    output_page={single_row_id !== undefined}
    on_edit_profile={on_edit_profile && single_row_id !== undefined ? kind => on_edit_profile(single_row_id, column.key, kind) : undefined}
    on_change={cell => update_row(index, { ...row, [column.key]: cell })}
    on_profile_change={selected => update_profile(row, index, column, selected)}
  />

  if (single_row_id !== undefined) {
    const index = rows.findIndex(row => row?.id === single_row_id)
    if (index < 0) return null
    const feedback = output_row_errors(setting, rows[index], index, error, path_error)
    return <div className="rows-field-block">
      {columns.map(column => render_cell(rows[index], index, column, feedback.fields))}
      {feedback.row && <div className="form-field-error">{feedback.row}</div>}
    </div>
  }

  return <div className="form-field form-field-rows">
    <div className="form-field-label">{setting.label}</div>
    <div className="form-field-control">
      <div className="rows-field-blocks" aria-label={setting.label} role="group">
        {rows.map((item, index) => {
          const row = item && typeof item === 'object' && !Array.isArray(item) ? item : {}
          return <div className="rows-field-block" key={setting.row_id ? String(row.id ?? index) : index}>
            <div className="rows-field-block-header">
              {name_column && render_cell(row, index, name_column)}
              <div className="rows-field-block-actions">
                <button type="button" className="button rows-field-remove" aria-label="Nach oben" title="Nach oben"
                  disabled={read_only || index === 0} onClick={event => move(event, index, -1)}><Icon name="chevron-up" /></button>
                <button type="button" className="button rows-field-remove" aria-label="Nach unten" title="Nach unten"
                  disabled={read_only || index === rows.length - 1} onClick={event => move(event, index, 1)}><Icon name="chevron-down" /></button>
                <button type="button" className="button rows-field-remove" aria-label="Entfernen" title="Entfernen"
                  disabled={read_only} onClick={() => on_change(rows.filter((_, position) => position !== index))}><Icon name="trash" /></button>
              </div>
            </div>
            {columns.filter(column => column !== name_column).map(column => render_cell(row, index, column))}
          </div>
        })}
      </div>
      <button type="button" className="button rows-field-add" disabled={read_only} onClick={() => on_change([...rows, new_block_row(setting, setting.row_id ? new_row_id() : '')])}>
        <Icon name="plus" />{setting.add_label ?? 'Hinzufügen'}
      </button>
      {error && <div className="form-field-error">{error}</div>}
      {setting.help && <div className="form-field-help">{setting.help}</div>}
    </div>
  </div>
}

interface BlockCellProps {
  column: ModuleSettingColumn
  row: RowValue
  row_index: number
  read_only: boolean
  invalid: boolean
  profiles?: readonly Profile[]
  refs: Readonly<Record<string, ProfileRef>>
  allow_new_profile: boolean
  output_page: boolean
  on_edit_profile?: (kind: string) => void
  worker_names?: Readonly<Record<string, string>>
  field_error?: string
  on_change: (value: RowCellValue) => void
  on_profile_change: (selected: string) => void
}

function BlockCell({ column, row, row_index, read_only, invalid, profiles, refs, allow_new_profile, output_page, on_edit_profile, worker_names, field_error, on_change, on_profile_change }: BlockCellProps) {
  const id = useId()
  const [dialog_open, set_dialog_open] = useState(false)
  const cell = row[column.key]
  const path_ref = column.type === 'path' ? to_path_ref(cell) : null
  const path = path_ref?.path ?? null
  const chip = path_ref && (path_ref.worker_id === null || worker_names) ? path_chip(path_ref, worker_names ?? {}) : null
  const has_error = invalid || Boolean(field_error)
  const text = path ?? (cell == null ? '' : String(cell))
  const label = `${column.label} ${row_index + 1}`
  const control_props = { id, className: has_error ? 'input input-error' : 'input', 'aria-label': label, 'aria-invalid': has_error || undefined }
  const update_text = (next: string) => on_change(path === null ? next : typed_path_ref(next))
  let control: ReactNode
  if (column.type === 'profile') {
    const reference = is_profile_reference(cell) ? cell : null
    const kind = column_profile_kind(column, row)
    const options = profile_options(profiles ?? [], kind, reference, refs)
    const offer_new = !read_only && allow_new_profile && kind !== null
    control = <select {...control_props} value={reference?.id ?? ''} disabled={read_only || (profiles === undefined && !offer_new)}
      onChange={event => on_profile_change(event.target.value)}>
      {output_page && !reference && <option value="" disabled>Profil wählen</option>}
      {output_page && offer_new && <option value={new_profile_value}>Neues Profil</option>}
      {options.filter(option => !output_page || option.reference !== null).map(option =>
        <option key={option.reference?.id ?? 'none'} value={option.reference?.id ?? ''}>{option.label}</option>)}
      {!output_page && offer_new && <option value={new_profile_value}>Neues Profil</option>}
    </select>
    if (output_page && reference) control = <div className="form-field-row">
      {control}
      <button type="button" className="button" title="Profil bearbeiten" aria-label="Profil bearbeiten"
        disabled={!kind || !on_edit_profile} onClick={() => { if (kind) on_edit_profile?.(kind) }}>
        <Icon name="settings" />
      </button>
    </div>
  } else if (column.type === 'select') {
    control = <select {...control_props} value={text} disabled={read_only} onChange={event => update_text(event.target.value)}>
      {column.options?.map(option => <option key={option}>{option}</option>)}
    </select>
  } else {
    control = column.pattern ? <PatternInput id={id} aria_label={label} invalid={has_error} read_only={read_only}
      value={text} placeholders={column.placeholders ?? []} on_change={update_text} />
      : <input {...control_props} value={text} disabled={read_only} onChange={event => update_text(event.target.value)} />
  }
  return <div className="rows-field-block-cell">
    <label className="form-field-label" htmlFor={id}>{column.label}</label>
    {path === null ? control : <div className="form-field-row form-field-path-row">
      {chip !== null && <span className="form-field-path-chip">{chip}</span>}
      {control}
      {!read_only && <button type="button" className="button" title="Ordner wählen" aria-label="Ordner wählen"
        onClick={() => set_dialog_open(true)}><Icon name="folder-open" /></button>}
      {dialog_open && !read_only && <FileBrowserDialog open mode="folder" initial_path={path}
        on_select={(selected, worker) => on_change(selected_path_ref(selected, worker))} on_close={() => set_dialog_open(false)} />}
    </div>}
    {field_error && <div className="form-field-error">{field_error}</div>}
  </div>
}
