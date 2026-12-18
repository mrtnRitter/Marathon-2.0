import { Fragment, useId } from 'react'
import { FormField, FormSection } from '../../components/FormField'
import type { FieldValue, ProfileFieldSpec } from '../../data/types'
import { get_path, profile_top_checkbox_error, set_path, visible_profile_fields } from '../../lib/profiles'

interface ProfileFormProps {
  kind_fields: ProfileFieldSpec[]
  values: Record<string, unknown>
  on_change: (values: Record<string, unknown>) => void
  errors: Record<string, string>
  read_only: boolean
}

/** Render the profile kind's visible fields independently of the panel. */
export function ProfileForm({ kind_fields, values, on_change, errors, read_only }: ProfileFormProps) {
  const id = useId()
  const visible_fields = new Set(visible_profile_fields(kind_fields, values))
  const fields_by_key = new Map(kind_fields.map(field => [field.key, field]))
  const sections = new Map<string | undefined, ProfileFieldSpec[]>()
  const top_fields: ProfileFieldSpec[] = []
  for (const field of kind_fields) {
    if (field.type === 'bool' && field.placement === 'top') {
      if (visible_fields.has(field)) top_fields.push(field)
      continue
    }
    const section = field.section || undefined
    const section_fields = sections.get(section) ?? []
    if (visible_fields.has(field)) section_fields.push(field)
    sections.set(section, section_fields)
  }

  const render_field = (field: ProfileFieldSpec) => {
    if (field.type === 'info') {
      const source = field.text_from
      const current = source === undefined ? undefined : get_path(values, source)
      const value = current === undefined && source !== undefined ? fields_by_key.get(source)?.default : current
      const text = typeof value === 'string' && field.texts && Object.hasOwn(field.texts, value) ? field.texts[value] : ''
      return <div key={field.key} className="form-field">
        <span className="form-field-label">{field.label}</span>
        <div className="form-field-control" style={{ paddingTop: 6, whiteSpace: 'pre-wrap' }}>{text}</div>
      </div>
    }
    const current = get_path(values, field.key)
    return <FormField
      key={field.key}
      spec={{ ...field, type: field.type === 'bool' ? 'boolean' : field.type, default: field.default ?? undefined }}
      value={(current === null ? '' : current) as FieldValue | undefined}
      disabled={read_only}
      error={errors[field.key]}
      on_change={value => on_change(set_path(values, field.key, value))}
    />
  }

  if (kind_fields.length === 0) return <div className="data-table-empty">Keine Felder</div>
  const top_checkbox_error = profile_top_checkbox_error(kind_fields, values)
  return (
    <>
      {top_fields.length > 0 && <div className="form-field-row" style={{ gap: 'var(--space-4)', margin: 'var(--space-3) 0' }}>
        {top_fields.map(field => {
          const current = get_path(values, field.key)
          const error = errors[field.key]
          const error_id = `${id}-${field.key}-error`
          return <div key={field.key}>
            <label className="form-field-row">
              <input type="checkbox" checked={Boolean(current === undefined ? field.default : current)} disabled={read_only}
                aria-invalid={Boolean(error) || undefined} aria-describedby={error ? error_id : undefined}
                onChange={event => on_change(set_path(values, field.key, event.target.checked))} />
              {field.label}
            </label>
            {error && <div id={error_id} className="form-field-error">{error}</div>}
            {field.help && <div className="form-field-help">{field.help}</div>}
          </div>
        })}
      </div>}
      {top_checkbox_error && <div className="form-field-error">{top_checkbox_error}</div>}
      {[...sections].map(([section, fields]) => fields.length === 0 ? null : section === undefined
        ? <Fragment key="">{fields.map(render_field)}</Fragment>
        : <FormSection key={section} title={section}>{fields.map(render_field)}</FormSection>)}
    </>
  )
}
