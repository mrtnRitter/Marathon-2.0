import { useState } from 'react'
import { SlidePanel } from '../../components/SlidePanel'
import { ApiError, create_preset, update_preset } from '../../data/api'
import { use_auth_user } from '../../data/auth'
import type { FieldValue, ModuleType, Preset, WorkflowModule } from '../../data/types'
import { editable_presets, preset_update_body, settings_for_save, validate_preset_input } from '../../lib/presets'
import '../../components/FormField.css'

interface Props {
  module: WorkflowModule
  module_type: ModuleType
  presets: Preset[]
  on_saved: (ref: { id: string; revision: number }) => void
  on_close: () => void
}

export function SavePresetPanel({ module, module_type, presets, on_saved, on_close }: Props) {
  const user = use_auth_user()
  const available_presets = editable_presets(presets, { id: user?.id ?? '', is_admin: user?.role === 'admin' })
  const [name, set_name] = useState(module.name)
  const [description, set_description] = useState('')
  const [save_as, set_save_as] = useState('new')
  const [errors, set_errors] = useState<{ name?: string; description?: string }>({})
  const [form_error, set_form_error] = useState<string | null>(null)
  const [saving, set_saving] = useState(false)

  const close = () => {
    if (!saving) on_close()
  }

  const save = async () => {
    if (saving) return
    const validation_errors = validate_preset_input(name, description)
    set_errors(validation_errors)
    set_form_error(null)
    if (validation_errors.name || validation_errors.description) return

    set_saving(true)
    try {
      const settings = settings_for_save(module.settings)
      const preset = save_as === 'new'
        ? await create_preset({
          name,
          description,
          module_type_id: module_type.id,
          settings,
          locked_keys: [],
          hidden_keys: [],
        })
        : await update_selected_preset(settings)
      on_saved({ id: preset.id, revision: preset.revision })
      on_close()
    } catch (error) {
      const detail = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
      if (detail === 'Name fehlt' || detail === 'Name ist zu lang (max. 100 Zeichen)') {
        set_errors({ name: detail })
      } else {
        set_form_error(detail)
      }
    } finally {
      set_saving(false)
    }
  }

  const update_selected_preset = (settings: Record<string, FieldValue>) => {
    const selected = available_presets.find(preset => preset.id === save_as)
    if (!selected) throw new Error('Preset nicht verfügbar')
    return update_preset(selected.id, preset_update_body(name, description, settings, selected))
  }

  if (user?.role !== 'admin') return null

  return (
    <SlidePanel open title="Als Preset speichern" icon="presets" on_close={close} actions={[
      { label: 'Abbrechen', icon: 'close', on_click: close, disabled: saving },
      { label: 'Speichern', icon: 'save', primary: true, on_click: save, disabled: saving },
    ]}>
      {form_error && <div className="form-field-error" role="alert">{form_error}</div>}
      <div className="form-field">
        <label htmlFor="preset-save-name" className="form-field-label">Name</label>
        <div className="form-field-control">
          <input id="preset-save-name" className={`input${errors.name ? ' input-error' : ''}`} value={name} disabled={saving}
            aria-invalid={Boolean(errors.name) || undefined} aria-describedby={errors.name ? 'preset-save-name-error' : undefined}
            onChange={event => { set_name(event.target.value); set_errors(current => ({ ...current, name: undefined })); set_form_error(null) }} />
          {errors.name && <div id="preset-save-name-error" className="form-field-error" role="alert">{errors.name}</div>}
        </div>
      </div>
      <div className="form-field">
        <label htmlFor="preset-save-description" className="form-field-label">Beschreibung</label>
        <div className="form-field-control">
          <textarea id="preset-save-description" className={`input${errors.description ? ' input-error' : ''}`} rows={5} value={description} disabled={saving}
            aria-invalid={Boolean(errors.description) || undefined} aria-describedby={errors.description ? 'preset-save-description-error' : undefined}
            onChange={event => { set_description(event.target.value); set_errors(current => ({ ...current, description: undefined })); set_form_error(null) }} />
          {errors.description && <div id="preset-save-description-error" className="form-field-error" role="alert">{errors.description}</div>}
        </div>
      </div>
      <div className="form-field">
        <label htmlFor="preset-save-as" className="form-field-label">Speichern als</label>
        <div className="form-field-control">
          <select id="preset-save-as" className="input" value={save_as} disabled={saving} onChange={event => set_save_as(event.target.value)}>
            <option value="new">Neues Preset</option>
            {available_presets.map(preset => <option key={preset.id} value={preset.id}>{preset.name} überschreiben</option>)}
          </select>
        </div>
      </div>
    </SlidePanel>
  )
}
