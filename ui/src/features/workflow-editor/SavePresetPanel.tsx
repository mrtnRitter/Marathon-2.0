import { useLayoutEffect, useRef, useState } from 'react'
import { Toolbar } from '../../components/Toolbar'
import { ApiError, create_preset, get_module_types, list_presets, update_preset } from '../../data/api'
import { use_auth_user } from '../../data/auth'
import { use_data } from '../../data/use_data'
import type { FieldValue, ModuleType, Preset, WorkflowModule } from '../../data/types'
import { editable_presets, module_preset_update_body, module_settings_for_save, preset_name_error, validate_preset_input } from '../../lib/presets'
import '../../components/FormField.css'

interface Props {
  module: WorkflowModule
  module_type: ModuleType
  presets: Preset[]
  on_saved: (preset: Pick<Preset, 'id' | 'revision' | 'name' | 'description'>) => void
  on_close: () => void
  on_saving_change: (saving: boolean) => void
}

export function SavePresetPanel({ module, module_type, presets, on_saved, on_close, on_saving_change }: Props) {
  const user = use_auth_user()
  const available_presets = editable_presets(presets, { id: user?.id ?? '', is_admin: user?.role === 'admin' })
  const all_presets_state = use_data(list_presets, [], { live: ['presets', 'object_shares'] })
  const module_types_state = use_data(get_module_types, [], { live: ['module_types'] })
  const [name, set_name] = useState(module.name)
  const [description, set_description] = useState('')
  const [save_as, set_save_as] = useState('new')
  const [errors, set_errors] = useState<{ name?: string; description?: string }>({})
  const [form_error, set_form_error] = useState<string | null>(null)
  const [saving, set_saving] = useState(false)
  const active = useRef(false)
  useLayoutEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])
  const selected_preset = available_presets.find(preset => preset.id === save_as) ?? null
  const name_check_ready = all_presets_state.data !== undefined && module_types_state.data !== undefined
  const input_name_validation = validate_preset_input(name, description)
  const name_conflict = input_name_validation.name ? null : preset_name_error(name, all_presets_state.data ?? [], selected_preset)
  const displayed_name_error = name_conflict ?? errors.name
  const name_check_error = all_presets_state.error || module_types_state.error ? 'Namensprüfung konnte nicht geladen werden.' : ''

  const close = () => {
    if (!saving) on_close()
  }

  const save = async () => {
    if (saving) return
    const validation_errors = validate_preset_input(name, description)
    const conflict = validation_errors.name ? null : preset_name_error(name, all_presets_state.data ?? [], selected_preset)
    set_errors(conflict ? { ...validation_errors, name: conflict } : validation_errors)
    set_form_error(null)
    if (!name_check_ready || conflict || validation_errors.name || validation_errors.description) return

    set_saving(true)
    on_saving_change(true)
    try {
      const settings = module_settings_for_save(module.settings, module_type)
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
      if (active.current) on_saved({ id: preset.id, revision: preset.revision, name: preset.name, description: preset.description })
    } catch (error) {
      if (!active.current) return
      const detail = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
      if (detail.startsWith('Name ') || detail === 'Name fehlt') {
        set_errors({ name: detail })
      } else {
        set_form_error(detail)
      }
    } finally {
      if (active.current) {
        set_saving(false)
        on_saving_change(false)
      }
    }
  }

  const update_selected_preset = (settings: Record<string, FieldValue>) => {
    const selected = available_presets.find(preset => preset.id === save_as)
    if (!selected) throw new Error('Preset nicht verfügbar')
    return update_preset(selected.id, module_preset_update_body(name, description, settings, selected, module_type))
  }

  if (user?.role !== 'admin') return null

  return (
    <div className="module-settings-preset-page">
      {form_error && <div className="form-field-error" role="alert">{form_error}</div>}
      {name_check_error && <div className="form-field-error" role="alert">{name_check_error}</div>}
      <div className="form-field">
        <label htmlFor="preset-save-name" className="form-field-label">Name</label>
        <div className="form-field-control">
          <input id="preset-save-name" className={`input${displayed_name_error ? ' input-error' : ''}`} value={name} disabled={saving}
            aria-invalid={Boolean(displayed_name_error) || undefined} aria-describedby={displayed_name_error ? 'preset-save-name-error' : undefined}
            onChange={event => { set_name(event.target.value); set_errors(current => ({ ...current, name: undefined })); set_form_error(null) }} />
          {displayed_name_error && <div id="preset-save-name-error" className="form-field-error" role="alert">{displayed_name_error}</div>}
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
      <div className="module-settings-preset-save"><Toolbar actions={[
        { label: 'Abbrechen', icon: 'close', on_click: close, disabled: saving },
        { label: 'Speichern', icon: 'save', primary: true, on_click: save, disabled: saving || !name_check_ready || Boolean(name_conflict) },
      ]} /></div>
    </div>
  )
}
