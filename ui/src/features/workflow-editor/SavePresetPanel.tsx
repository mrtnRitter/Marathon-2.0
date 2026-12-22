import { useLayoutEffect, useRef, useState } from 'react'
import { Button } from '../../components/Button'
import { ApiError, create_preset, list_presets } from '../../data/api'
import { use_data } from '../../data/use_data'
import type { ModuleType, Preset, WorkflowModule } from '../../data/types'
import { module_settings_for_save, preset_name_error, validate_preset_input } from '../../lib/presets'
import { with_timeout } from '../../lib/with_timeout'
import '../../components/FormField.css'
import '../../components/Toolbar.css'

interface Props {
  module: WorkflowModule
  module_type: ModuleType
  base_preset_id?: string
  on_saved: (preset: Pick<Preset, 'id' | 'revision' | 'name' | 'description'>) => void
  on_close: () => void
  on_saving_change: (saving: boolean) => void
}

/** Collect metadata for a new preset from the module’s current settings. */
export function SavePresetPanel({ module, module_type, base_preset_id, on_saved, on_close, on_saving_change }: Props) {
  const all_presets_state = use_data(list_presets, [], { live: ['presets', 'object_shares'] })
  const [name, set_name] = useState(module.name)
  const [description, set_description] = useState('')
  const [errors, set_errors] = useState<{ name?: string; description?: string }>({})
  const [form_error, set_form_error] = useState<string | null>(null)
  const [saving, set_saving] = useState(false)
  const pending_save = useRef<AbortController | null>(null)
  useLayoutEffect(() => () => {
    const controller = pending_save.current
    if (!controller) return
    pending_save.current = null
    controller.abort()
    on_saving_change(false)
  }, [on_saving_change])
  const input_name_validation = validate_preset_input(name, description)
  const name_conflict = input_name_validation.name ? null : preset_name_error(name, all_presets_state.data ?? [])
  const displayed_name_error = input_name_validation.name ?? name_conflict ?? errors.name
  const name_check_error = all_presets_state.error ? 'Namensprüfung konnte nicht geladen werden.' : ''

  const close = () => {
    const controller = pending_save.current
    pending_save.current = null
    if (controller) {
      controller.abort()
      set_saving(false)
      on_saving_change(false)
    }
    on_close()
  }

  const save = async () => {
    if (pending_save.current) return
    const validation_errors = input_name_validation
    set_errors(name_conflict ? { ...validation_errors, name: name_conflict } : validation_errors)
    set_form_error(null)
    if (name_conflict || validation_errors.name || validation_errors.description) return

    const controller = new AbortController()
    pending_save.current = controller
    set_saving(true)
    on_saving_change(true)
    let saved: Preset
    try {
      const settings = module_settings_for_save(module.settings, module_type)
      saved = await with_timeout(signal => create_preset({
        name,
        description,
        module_type_id: module_type.id,
        settings,
        locked_keys: [],
        hidden_keys: [],
        ...(base_preset_id ? { base_preset_id } : {}),
      }, signal), 30_000, controller.signal)
      if (pending_save.current !== controller) return
    } catch (error) {
      if (pending_save.current !== controller) return
      const detail = error instanceof DOMException && error.name === 'TimeoutError'
        ? 'Speichern dauert zu lange. Versuche es erneut.'
        : error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
      if (detail.startsWith('Name ')) set_errors({ name: detail })
      else if (detail.startsWith('Beschreibung ')) set_errors({ description: detail })
      else set_form_error(detail)
      return
    } finally {
      if (pending_save.current === controller) {
        pending_save.current = null
        set_saving(false)
        on_saving_change(false)
      }
    }
    on_saved(saved)
  }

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
      <div className="module-settings-preset-save">
        <div className="toolbar">
          <Button label="Abbrechen" icon="close" on_click={close} />
          <Button label="Anlegen" icon="save" variant="primary" on_click={save}
            disabled={saving || Boolean(input_name_validation.name || name_conflict)} />
        </div>
      </div>
    </div>
  )
}
