import { useState } from 'react'
import { EyeOff } from 'lucide-react'
import { FormField } from '../../components/FormField'
import { Icon } from '../../components/Icon'
import { RowsField } from '../../components/RowsField'
import { ShareDialog } from '../../components/ShareDialog'
import { SlidePanel } from '../../components/SlidePanel'
import { ApiError, create_preset, delete_preset, get_module_types, get_profile_refs, list_presets, list_profiles, update_preset } from '../../data/api'
import type { FieldValue, ModuleType, Preset, ProfileRef } from '../../data/types'
import { use_data } from '../../data/use_data'
import { setting_errors } from '../../lib/module_settings'
import { normalize_preset_setting_lists, preset_setting_flags, update_preset_setting } from '../../lib/preset_setting_rules'
import { to_path_ref, typed_path_ref } from '../../lib/path_ref'
import { preset_name_error, validate_preset_input } from '../../lib/presets'
import { accept_profile_update, choose_profile, module_profile_refs, profile_hints } from '../../lib/profiles'
import '../../components/FormField.css'

interface PresetPanelProps {
  module_type: ModuleType
  preset: Preset | null
  on_close: () => void
  on_changed: () => void
}

function is_empty_setting_value(value: unknown): boolean {
  if (value === null || value === undefined) return true
  if (typeof value === 'string') return !value.trim()
  if (Array.isArray(value)) return value.length === 0
  return typeof value === 'object' && Object.keys(value).length === 0
}

function default_settings(module_type: ModuleType): Record<string, FieldValue> {
  return Object.fromEntries(module_type.settings.map(setting => [
    setting.key,
    setting.default ?? (setting.type === 'boolean' ? false : setting.type === 'rows' || setting.type === 'priolist' ? [] : ''),
  ]))
}

export function PresetPanel({ module_type, preset, on_close, on_changed }: PresetPanelProps) {
  const setting_order = module_type.settings.map(setting => setting.key)
  const initial_lists = normalize_preset_setting_lists(setting_order, preset?.locked_keys ?? [], preset?.hidden_keys ?? [])
  const [name, set_name] = useState(preset?.name ?? '')
  const [description, set_description] = useState(preset?.description ?? '')
  const [settings, set_settings] = useState<Record<string, FieldValue>>(() => ({ ...default_settings(module_type), ...(preset?.settings ?? {}) }))
  const [locked_keys, set_locked_keys] = useState(initial_lists.locked_keys)
  const [hidden_keys, set_hidden_keys] = useState(initial_lists.hidden_keys)
  const [name_error, set_name_error] = useState('')
  const [description_error, set_description_error] = useState('')
  const [server_setting_errors, set_server_setting_errors] = useState<Record<string, string>>({})
  const [form_error, set_form_error] = useState('')
  const [saving, set_saving] = useState(false)
  const [deleting, set_deleting] = useState(false)
  const [share_open, set_share_open] = useState(false)
  const [delete_confirm_open, set_delete_confirm_open] = useState(false)
  const is_standard = preset?.is_standard ?? false
  const presets_state = use_data(list_presets, [], { live: ['presets', 'object_shares'] })
  const module_types_state = use_data(get_module_types, [], { live: ['module_types'] })
  const has_profiles = Boolean(module_type.profiles?.length)
  const profiles_state = use_data(() => has_profiles ? list_profiles(module_type.id) : Promise.resolve([]), [module_type.id, has_profiles], { live: ['profiles', 'object_shares'] })
  const profile_references = module_profile_refs(module_type, settings)
  const profile_reference_ids = profile_references.map(reference => reference.id)
  const profile_reference_key = JSON.stringify(profile_reference_ids)
  const profile_refs_state = use_data<Record<string, ProfileRef>>(() => has_profiles && profile_reference_ids.length ? get_profile_refs(profile_reference_ids) : Promise.resolve({}), [module_type.id, has_profiles, profile_reference_key], { live: ['profiles', 'object_shares'] })
  const name_check_ready = presets_state.data !== undefined && module_types_state.data !== undefined
  const input_name_validation = validate_preset_input(name, description)
  const name_conflict = input_name_validation.name ? null : preset_name_error(name, presets_state.data ?? [], preset)
  const displayed_name_error = name_conflict ?? name_error
  const name_check_error = presets_state.error || module_types_state.error ? 'Namensprüfung konnte nicht geladen werden.' : ''
  const preset_locked = locked_keys.includes('_preset')
  const form_setting_errors = setting_errors(module_type, settings)

  const close = () => {
    if (saving || deleting) return
    if (delete_confirm_open) { set_delete_confirm_open(false); return }
    if (share_open) { set_share_open(false); return }
    on_close()
  }

  const update_setting = (key: string, value: FieldValue) => {
    set_settings(current => ({ ...current, [key]: value }))
    set_server_setting_errors(current => {
      const next = { ...current }
      delete next[key]
      return next
    })
    set_form_error('')
  }

  const change_setting_rule = (key: string, control: 'lock' | 'eye', enabled: boolean) => {
    const next = update_preset_setting(setting_order, locked_keys, hidden_keys, key, control, enabled)
    set_locked_keys(next.locked_keys)
    set_hidden_keys(next.hidden_keys)
  }

  const show_api_error = (error: unknown) => {
    const detail = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
    if (detail.startsWith('Name ') || detail === 'Name fehlt') set_name_error(detail)
    else if (detail.startsWith('Beschreibung ')) set_description_error(detail)
    else {
      const setting = module_type.settings.find(item => detail.startsWith(`${item.label}: `))
      if (setting) set_server_setting_errors(current => ({ ...current, [setting.key]: detail }))
      else set_form_error(detail)
    }
  }

  const save = async () => {
    if (saving) return
    const validation = validate_preset_input(name, description)
    const conflict = validation.name ? null : preset_name_error(name, presets_state.data ?? [], preset)
    const setting_validation = Object.fromEntries(Object.entries(setting_errors(module_type, settings)).filter(
      ([key]) => !is_empty_setting_value(settings[key]),
    ))
    set_name_error(conflict ?? validation.name ?? '')
    set_description_error(validation.description ?? '')
    set_server_setting_errors({})
    set_form_error('')
    if (!name_check_ready || conflict || validation.name || validation.description || Object.keys(setting_validation).length > 0) return

    set_saving(true)
    try {
      const lists = normalize_preset_setting_lists(setting_order, locked_keys, hidden_keys)
      if (preset) {
        await update_preset(preset.id, {
          name,
          description,
          settings,
          locked_keys: lists.locked_keys,
          hidden_keys: lists.hidden_keys,
        })
      } else {
        await create_preset({
          name,
          description,
          module_type_id: module_type.id,
          settings,
          locked_keys: lists.locked_keys,
          hidden_keys: lists.hidden_keys,
        })
      }
      on_changed()
      on_close()
    } catch (error) {
      show_api_error(error)
    } finally {
      set_saving(false)
    }
  }

  const remove = async () => {
    if (!preset || is_standard || deleting) return
    set_deleting(true)
    set_form_error('')
    try {
      await delete_preset(preset.id)
      on_changed()
      on_close()
    } catch (error) {
      show_api_error(error)
      set_delete_confirm_open(false)
    } finally {
      set_deleting(false)
    }
  }

  return (
    <>
      <SlidePanel open title={preset?.name ?? 'Neues Preset'} icon="presets" on_close={close} width={650} actions={[
        ...(preset && !is_standard ? [{ label: 'Löschen', icon: 'trash', danger: true, on_click: () => set_delete_confirm_open(true), disabled: saving || deleting }] : []),
        { label: 'Abbrechen', icon: 'close', on_click: close, disabled: saving || deleting },
        { label: preset ? 'Speichern' : 'Anlegen', icon: preset ? 'save' : 'plus', primary: true, on_click: save, disabled: saving || deleting || !name_check_ready || Boolean(name_conflict) },
      ]}>
        {form_error && <p className="modules-error" role="alert">{form_error}</p>}
        {name_check_error && <p className="modules-error" role="alert">{name_check_error}</p>}
        <div className="form-field">
          <label htmlFor="module-preset-name" className="form-field-label">Name</label>
          <div className="form-field-control">
            <input id="module-preset-name" className={`input${displayed_name_error ? ' input-error' : ''}`} value={name}
              disabled={saving || deleting} aria-invalid={Boolean(displayed_name_error) || undefined}
              aria-describedby={displayed_name_error ? 'module-preset-name-error' : undefined}
              onChange={event => { set_name(event.target.value); set_name_error(''); set_form_error('') }} />
            {displayed_name_error && <div id="module-preset-name-error" className="form-field-error" role="alert">{displayed_name_error}</div>}
          </div>
        </div>
        <div className="form-field">
          <label htmlFor="module-preset-description" className="form-field-label">Beschreibung</label>
          <div className="form-field-control">
            <textarea id="module-preset-description" className={`input${description_error ? ' input-error' : ''}`} rows={4}
              value={description} disabled={saving || deleting} aria-invalid={Boolean(description_error) || undefined}
              aria-describedby={description_error ? 'module-preset-description-error' : undefined}
              onChange={event => { set_description(event.target.value); set_description_error(''); set_form_error('') }} />
            {description_error && <div id="module-preset-description-error" className="form-field-error" role="alert">{description_error}</div>}
          </div>
        </div>
        <section className="modules-form-settings">
          <h3>Einstellungen</h3>
          <div className="modules-setting-row">
            <div className="modules-setting-field"><span className="form-field-label">Preset</span></div>
            <div className="modules-setting-controls">
              <button type="button" className="button" title={preset_locked ? 'Gesperrt' : 'Frei'}
                aria-label={`Preset: ${preset_locked ? 'Gesperrt' : 'Frei'}`} disabled={saving || deleting}
                onClick={() => change_setting_rule('_preset', 'lock', !preset_locked)}>
                <Icon name={preset_locked ? 'lock' : 'lock-open'} />
              </button>
            </div>
          </div>
          {module_type.settings.map(setting => {
            const value = settings[setting.key] ?? setting.default
            const display_spec = setting.type === 'path' ? { ...setting, type: 'text' as const } : setting
            const display_value = setting.type === 'path' && value !== undefined ? to_path_ref(value).path : value
            const flags = preset_setting_flags(setting.key, locked_keys, hidden_keys)
            const field_error = server_setting_errors[setting.key] ?? form_setting_errors[setting.key]
            const setting_refs = setting.type === 'rows' ? module_profile_refs({ ...module_type, settings: [setting] }, settings) : []
            const setting_hints = profile_hints(setting_refs, profile_refs_state.data ?? {})
            return (
              <div className="modules-setting-row" key={setting.key}>
                <div className="modules-setting-field">
                  {setting.type === 'rows' ? (
                    <>
                      <RowsField setting={setting} value={value} read_only={saving || deleting} error={field_error}
                        profiles={profiles_state.data} refs={profile_refs_state.data}
                        on_profile_change={(row_index, profile) => {
                          const updated = choose_profile(settings, setting.key, row_index, profile, module_type)
                          update_setting(setting.key, updated[setting.key] as FieldValue)
                        }}
                        on_change={new_value => update_setting(setting.key, new_value)} />
                      {setting_hints.length > 0 && <div className="module-settings-local-hints" role="status">
                        {setting_hints.map(hint => {
                          const current_revision = profile_refs_state.data?.[hint.id]?.current_revision
                          const can_accept = hint.can_accept && current_revision !== undefined && !flags.locked && !flags.hidden && !saving && !deleting
                          return <div className="module-settings-local-hint" key={hint.id}>
                            <span>{hint.text}</span>
                            {can_accept && <button type="button" className="button" onClick={() => {
                              set_settings(accept_profile_update(settings, module_type, hint.id, current_revision))
                              set_server_setting_errors({})
                              set_form_error('')
                            }}>Übernehmen</button>}
                          </div>
                        })}
                      </div>}
                    </>
                  ) : (
                    <FormField spec={display_spec} value={display_value} disabled={saving || deleting} error={field_error}
                      on_change={new_value => update_setting(setting.key, setting.type === 'path' ? typed_path_ref(String(new_value)) : new_value)} />
                  )}
                </div>
                {flags.show_controls && <div className="modules-setting-controls">
                  <button type="button" className="button" title={flags.locked ? 'Gesperrt' : 'Frei'}
                    aria-label={`${setting.label}: ${flags.locked ? 'Gesperrt' : 'Frei'}`}
                    disabled={saving || deleting || flags.hidden}
                    onClick={() => change_setting_rule(setting.key, 'lock', !flags.locked)}>
                    <Icon name={flags.locked ? 'lock' : 'lock-open'} />
                  </button>
                  <button type="button" className="button" title={flags.hidden ? 'Ausgeblendet' : 'Sichtbar'}
                    aria-label={`${setting.label}: ${flags.hidden ? 'Ausgeblendet' : 'Sichtbar'}`}
                    disabled={saving || deleting}
                    onClick={() => change_setting_rule(setting.key, 'eye', !flags.hidden)}>
                    {flags.hidden ? <EyeOff size={15} strokeWidth={1.75} aria-hidden /> : <Icon name="eye" />}
                  </button>
                </div>}
              </div>
            )
          })}
          {module_type.settings.length === 0 && <div className="data-table-empty">Keine Einstellungen</div>}
        </section>
      </SlidePanel>
      {preset && share_open && <ShareDialog object_type="preset" object_id={preset.id} on_close={() => set_share_open(false)} on_changed={on_changed} />}
      {preset && delete_confirm_open && <SlidePanel open title="Preset löschen?" icon="trash" on_close={() => { if (!deleting) set_delete_confirm_open(false) }} actions={[
        { label: 'Abbrechen', icon: 'close', on_click: () => set_delete_confirm_open(false), disabled: deleting },
        { label: 'Löschen', icon: 'trash', danger: true, primary: true, on_click: remove, disabled: deleting },
      ]}>
        <p>Preset „{preset.name}“ in den Papierkorb legen? Workflows behalten ihre Werte.</p>
      </SlidePanel>}
    </>
  )
}
