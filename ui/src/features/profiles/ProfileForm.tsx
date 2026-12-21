import { Fragment, useEffect, useId, useState, type ReactNode } from 'react'
import { FormField, FormSection } from '../../components/FormField'
import { Icon } from '../../components/Icon'
import type { FieldValue, ProfileFieldSpec } from '../../data/types'
import { allowed_profile_options, get_path, normalize_profile_values, profile_top_checkbox_error, set_path, visible_profile_fields } from '../../lib/profiles'
import './ProfileForm.css'

interface ProfileFormProps {
  kind_fields: ProfileFieldSpec[]
  values: Record<string, unknown>
  on_change: (values: Record<string, unknown>) => void
  errors: Record<string, string>
  read_only: boolean
}

function AdvancedFields({ children, error_signature }: { children: ReactNode; error_signature: string }) {
  const id = useId()
  const [open, set_open] = useState(Boolean(error_signature))
  useEffect(() => {
    if (error_signature) set_open(true)
  }, [error_signature])

  return <div className="profile-advanced">
    <button type="button" className="form-section-toggle" aria-expanded={open} aria-controls={id} onClick={() => set_open(!open)}>
      <Icon name={open ? 'chevron-down' : 'chevron-right'} />
      Erweitert
    </button>
    <div id={id} hidden={!open}>{children}</div>
  </div>
}

function _field_groups(fields: ProfileFieldSpec[]): ProfileFieldSpec[][] {
  const groups: ProfileFieldSpec[][] = []
  for (const field of fields) {
    const previous = groups.at(-1)
    if (previous && field.row && previous[0].row === field.row) previous.push(field)
    else groups.push([field])
  }
  return groups
}

function _is_media_checkbox(field: ProfileFieldSpec): boolean {
  return field.type === 'bool' && (field.key === 'video.enabled' || field.key === 'audio.enabled')
}

/** Render the profile kind's visible fields independently of the panel. */
export function ProfileForm({ kind_fields, values, on_change, errors, read_only }: ProfileFormProps) {
  const id = useId()
  const visible_fields = visible_profile_fields(kind_fields, values)
  const fields_by_key = new Map(kind_fields.map(field => [field.key, field]))
  const sections = new Map<string | undefined, ProfileFieldSpec[]>()
  const top_fields: ProfileFieldSpec[] = []
  for (const field of visible_fields) {
    if (field.type === 'bool' && field.placement === 'top') {
      top_fields.push(field)
      continue
    }
    const section = field.section || undefined
    const section_fields = sections.get(section) ?? []
    section_fields.push(field)
    sections.set(section, section_fields)
  }

  const media_error = profile_top_checkbox_error(visible_fields, values)
  const media_error_id = `${id}-streams-error`
  const last_media_key = [...top_fields, ...[...sections.values()].flat()].filter(_is_media_checkbox).at(-1)?.key
  const media_error_element = media_error && <div id={media_error_id} className="form-field-error">{media_error}</div>

  const change_value = (key: string, value: FieldValue) => {
    const next = set_path(values, key, value)
    on_change(normalize_profile_values(kind_fields, next, 'change'))
  }

  const render_field = (field: ProfileFieldSpec) => {
    if (field.type === 'info') {
      const source = field.text_from
      const current = source === undefined ? undefined : get_path(values, source)
      const value = current === undefined && source !== undefined ? fields_by_key.get(source)?.default : current
      const text = typeof value === 'string' && field.texts && Object.hasOwn(field.texts, value) ? field.texts[value] : ''
      return <div key={field.key} className="form-field">
        <span className="form-field-label">{field.label}</span>
        <div className="form-field-control profile-info">{text}</div>
      </div>
    }
    const current = get_path(values, field.key)
    if (field.type === 'bool') {
      const group_error = media_error && _is_media_checkbox(field)
      const error = errors[field.key] === media_error && group_error ? undefined : errors[field.key]
      const error_id = `${id}-${field.key}-error`
      const help_id = `${id}-${field.key}-help`
      const descriptions = [error && error_id, group_error && media_error_id, field.help && help_id].filter(Boolean).join(' ')
      const input_id = `${id}-${field.key}`
      return <div key={field.key} className="form-field profile-checkbox">
        <label htmlFor={input_id} className="form-field-label">{field.label}</label>
        <div className="form-field-control">
          <div className="profile-checkbox-box">
            <input id={input_id} type="checkbox" checked={Boolean(current === undefined ? field.default : current)} disabled={read_only}
              aria-invalid={Boolean(error || group_error) || undefined} aria-describedby={descriptions || undefined}
              onChange={event => change_value(field.key, event.target.checked)} />
          </div>
          {error && <div id={error_id} className="form-field-error">{error}</div>}
          {field.help && <div id={help_id} className="form-field-help">{field.help}</div>}
          {field.key === last_media_key && media_error_element}
        </div>
      </div>
    }
    let options = field.type === 'select' ? allowed_profile_options(kind_fields, values, field) : field.options
    if (field.type === 'select' && typeof current === 'string' && current && !options?.includes(current)) {
      options = [...(options ?? []), current]
    }
    return <FormField
      key={field.key}
      spec={{ ...field, options, type: field.type, default: field.default ?? undefined }}
      value={(current === null ? '' : current) as FieldValue | undefined}
      disabled={read_only}
      error={errors[field.key]}
      on_change={value => change_value(field.key, value)}
    />
  }

  const render_groups = (fields: ProfileFieldSpec[]) => _field_groups(fields).map(group => (
    <Fragment key={group[0].key}>
      {group[0].row ? <div className="profile-field-grid">{group.map(render_field)}</div> : render_field(group[0])}
    </Fragment>
  ))

  if (kind_fields.length === 0) return <div className="data-table-empty">Keine Felder</div>
  return (
    <>
      {top_fields.length > 0 && <div className="form-field-row profile-top-fields">{top_fields.map(render_field)}</div>}
      {[...sections].map(([section, fields]) => {
        const advanced = fields.filter(field => field.advanced)
        const regular = fields.filter(field => !field.advanced)
        const advanced_errors = advanced.filter(field => errors[field.key]).map(field => [field.key, errors[field.key]])
        const children = <>
          {render_groups(regular)}
          {advanced.length > 0 && <AdvancedFields error_signature={advanced_errors.length ? JSON.stringify(advanced_errors) : ''}>
            {render_groups(advanced)}
          </AdvancedFields>}
        </>
        return section === undefined ? <Fragment key="">{children}</Fragment>
          : <FormSection key={section} title={section}>{children}</FormSection>
      })}
    </>
  )
}
