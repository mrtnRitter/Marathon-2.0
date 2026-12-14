import type { FieldSpec, FieldValue, Profile, ProfileRef, ProfileReference, RowCellValue, RowValue } from '../data/types'
import { column_profile_kind, profile_options } from '../lib/profiles'
import { new_row_id } from '../lib/module_outputs'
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
}

function is_profile_reference(value: unknown): value is ProfileReference {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    && typeof (value as ProfileReference).id === 'string'
    && Number.isInteger((value as ProfileReference).revision)
}

/** Editable table for a rows setting; row identifiers stay internal and stable. */
export function RowsField({ setting, value, on_change, read_only = false, error, profiles, refs = {}, on_profile_change }: Props) {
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
