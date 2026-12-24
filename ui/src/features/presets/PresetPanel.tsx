import { useLayoutEffect, useRef, useState } from 'react'
import { Button } from '../../components/Button'
import { FormField } from '../../components/FormField'
import { RowsField } from '../../components/RowsField'
import { SlidePanel } from '../../components/SlidePanel'
import { ApiError, create_preset, get_module_types, get_profile_refs, list_presets, list_profiles, update_preset } from '../../data/api'
import type { FieldValue, ModuleType, Preset, ProfileRef, RowCellValue, RowValue } from '../../data/types'
import { use_data } from '../../data/use_data'
import { ordered_module_settings } from '../../lib/module_settings'
import { normalize_preset_setting_lists, preset_form_setting_errors, preset_panel_policy, preset_panel_setting_flags, preset_rule_icon_variants, preset_setting_value, required_setting_empty, update_preset_setting } from '../../lib/preset_setting_rules'
import { to_path_ref, typed_path_ref } from '../../lib/path_ref'
import { module_preset_update_body, preset_name_error, validate_preset_input } from '../../lib/presets'
import { choose_profile, module_profile_refs } from '../../lib/profiles'
import { create_profile_ref_lookup, current_profile_settings } from '../../lib/current_profile_refs'
import { with_timeout } from '../../lib/with_timeout'
import '../../components/FormField.css'

interface PresetPanelProps {
  module_type: ModuleType
  preset: Preset | null
  base_preset?: Preset | null
  is_admin: boolean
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

export function PresetPanel({ module_type, preset, base_preset = null, is_admin, on_close, on_changed }: PresetPanelProps) {
  const setting_order = module_type.settings.map(setting => setting.key)
  const source = preset ?? base_preset
  const policy = preset_panel_policy(preset, base_preset, is_admin)
  const can_edit = policy.can_edit
  const visible_settings = ordered_module_settings(module_type.settings).filter(setting => !policy.omitted_keys.has(setting.key))
  const initial_lists = normalize_preset_setting_lists(setting_order, source?.locked_keys ?? [], source?.hidden_keys ?? [])
  const [name, set_name] = useState(preset?.name ?? '')
  const [description, set_description] = useState(preset?.description ?? '')
  const initial_settings = Object.fromEntries(
    Object.entries({ ...default_settings(module_type), ...source?.settings }).filter(([key]) => !policy.omitted_keys.has(key)),
  )
  const [settings, set_settings] = useState<Record<string, FieldValue>>(() => initial_settings)
  const initial_preset = useRef(preset ? {
    name: preset.name,
    description: preset.description,
    settings: initial_settings,
    locked_keys: initial_lists.locked_keys,
    hidden_keys: initial_lists.hidden_keys,
  } : null).current
  const [locked_keys, set_locked_keys] = useState(initial_lists.locked_keys)
  const [hidden_keys, set_hidden_keys] = useState(initial_lists.hidden_keys)
  const [name_error, set_name_error] = useState('')
  const [description_error, set_description_error] = useState('')
  const [server_setting_errors, set_server_setting_errors] = useState<Record<string, string>>({})
  const [form_error, set_form_error] = useState('')
  const [saving, set_saving] = useState(false)
  const pending_save = useRef<AbortController | null>(null)
  const pending_profiles = useRef<AbortController | null>(null)
  const lookup_profiles = useRef(create_profile_ref_lookup((ids, signal) => get_profile_refs(ids, { quiet: true, signal }))).current
  useLayoutEffect(() => () => {
    const pending = pending_save.current
    pending_save.current = null
    pending?.abort()
    pending_profiles.current?.abort()
  }, [])
  const presets_state = use_data(() => can_edit ? list_presets() : Promise.resolve([]), [can_edit], { live: ['presets', 'object_shares'] })
  const module_types_state = use_data(() => can_edit ? get_module_types() : Promise.resolve([]), [can_edit], { live: ['module_types'] })
  const has_profiles = Boolean(module_type.profiles?.length)
  const profiles_state = use_data(() => can_edit && has_profiles ? list_profiles(module_type.id) : Promise.resolve([]), [module_type.id, has_profiles, can_edit], { live: ['profiles', 'object_shares'] })
  const profile_references = module_profile_refs(module_type, settings)
  const profile_reference_ids = profile_references.map(reference => reference.id)
  const profile_reference_key = JSON.stringify(profile_reference_ids)
  const profile_refs_state = use_data(async () => {
    pending_profiles.current?.abort()
    const controller = new AbortController()
    pending_profiles.current = controller
    try {
      const result = await lookup_profiles(profile_reference_ids, controller.signal)
      return { ...result, key: profile_reference_key }
    } finally {
      if (pending_profiles.current === controller) pending_profiles.current = null
    }
  }, [module_type.id, has_profiles, profile_reference_key], { live: ['profiles', 'object_shares'] })
  const name_check_ready = presets_state.data !== undefined && module_types_state.data !== undefined
  const input_name_validation = validate_preset_input(name, description)
  const name_conflict = !can_edit || input_name_validation.name ? null : preset_name_error(name, presets_state.data ?? [], preset)
  const displayed_name_error = name_conflict ?? name_error
  const name_check_error = presets_state.error || module_types_state.error ? 'Namensprüfung konnte nicht geladen werden.' : ''
  const flags_for = (key: string, required_empty = false) => preset_panel_setting_flags(key, locked_keys, hidden_keys, required_empty, policy)
  const skip_profile_keys = new Set([...policy.protected_locks, ...policy.protected_hidden])
  const profile_edit_type = { ...module_type, settings: visible_settings.filter(setting => !skip_profile_keys.has(setting.key)) }
  const profile_data = profile_refs_state.data?.key === profile_reference_key ? profile_refs_state.data : undefined
  const display_settings = can_edit ? current_profile_settings(settings, module_type, profile_data?.refs ?? {}, skip_profile_keys) : settings
  const restore_profile_revisions = (key: string, value: FieldValue): FieldValue => {
    const original = settings[key]
    const projected = display_settings[key]
    if (original === projected || !Array.isArray(original) || !Array.isArray(projected) || !Array.isArray(value)) return value
    // An unrelated row edit must not persist a revision changed only for display.
    const originals_by_cell = new Map<RowCellValue, RowCellValue>()
    for (const [index, row] of (projected as RowValue[]).entries()) {
      for (const [column, cell] of Object.entries(row ?? {})) {
        const previous = (original as RowValue[])[index]?.[column]
        if (previous !== undefined && cell !== previous) originals_by_cell.set(cell, previous)
      }
    }
    return (value as RowValue[]).map(row => row && Object.fromEntries(Object.entries(row).map(([column, cell]) => [
      column, originals_by_cell.get(cell) ?? cell,
    ])))
  }
  const preset_flags = flags_for('_preset')
  const preset_icon_variants = preset_rule_icon_variants(preset_flags)
  const form_setting_errors = preset_form_setting_errors(module_type, settings)
  const comparable_preset = (preset_name: string, preset_description: string, preset_settings: Record<string, FieldValue>,
    preset_locked_keys: string[], preset_hidden_keys: string[]) => module_preset_update_body(
      preset_name,
      preset_description,
      current_profile_settings(preset_settings, module_type, profile_data?.refs ?? {}, skip_profile_keys),
      { locked_keys: preset_locked_keys, hidden_keys: preset_hidden_keys },
      module_type,
    )
  const unchanged = Boolean(preset && initial_preset && JSON.stringify(comparable_preset(
    name, description, settings, locked_keys, hidden_keys,
  )) === JSON.stringify(comparable_preset(
    initial_preset.name, initial_preset.description, initial_preset.settings,
    initial_preset.locked_keys, initial_preset.hidden_keys,
  )))

  const close = () => {
    const pending = pending_save.current
    pending_save.current = null
    pending?.abort()
    pending_profiles.current?.abort()
    set_saving(false)
    on_close()
  }

  const update_setting = (key: string, value: FieldValue) => {
    if (saving || flags_for(key).value_disabled) return
    set_settings(current => ({ ...current, [key]: value }))
    set_server_setting_errors(current => {
      const next = { ...current }
      delete next[key]
      return next
    })
    set_form_error('')
  }

  const change_setting_rule = (key: string, control: 'lock' | 'eye', enabled: boolean) => {
    const setting = module_type.settings.find(setting => setting.key === key)
    const flags = flags_for(key, setting ? required_setting_empty(setting, settings[key]) : false)
    if (saving || (control === 'lock' ? flags.lock_disabled : flags.eye_disabled)) return
    const next = update_preset_setting(setting_order, locked_keys, hidden_keys, key, control, enabled)
    set_locked_keys(next.locked_keys)
    set_hidden_keys(next.hidden_keys)
  }

  const show_api_error = (error: unknown) => {
    const detail = (error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)).trim() || 'Speichern fehlgeschlagen. Versuche es erneut.'
    if (module_type.settings.some(setting => detail === `${setting.label}: Sperren und Ausblenden nur mit Wert`)) set_form_error(detail)
    else if (detail.startsWith('Name ') || detail === 'Name fehlt') set_name_error(detail)
    else if (detail.startsWith('Beschreibung ')) set_description_error(detail)
    else {
      const setting = module_type.settings.find(item => detail.startsWith(`${item.label}: `))
      if (setting) set_server_setting_errors(current => ({ ...current, [setting.key]: detail }))
      else set_form_error(detail)
    }
  }

  const save = async () => {
    if (!can_edit || saving || pending_save.current) return
    const validation = validate_preset_input(name, description)
    const conflict = validation.name ? null : preset_name_error(name, presets_state.data ?? [], preset)
    const setting_validation = Object.fromEntries(Object.entries(form_setting_errors).filter(
      ([key]) => !is_empty_setting_value(settings[key]),
    ))
    set_name_error(conflict ?? validation.name ?? '')
    set_description_error(validation.description ?? '')
    set_server_setting_errors({})
    set_form_error('')
    if (!name_check_ready || conflict || validation.name || validation.description || Object.keys(setting_validation).length > 0) return

    const lists = normalize_preset_setting_lists(setting_order, locked_keys, hidden_keys)
    const controller = new AbortController()
    pending_save.current = controller
    set_saving(true)
    let loading_profiles = false
    try {
      await with_timeout(async signal => {
        const editable_ids = module_profile_refs(profile_edit_type, settings).map(ref => ref.id)
        let refs: Record<string, ProfileRef> = profile_data?.refs ?? {}
        if (editable_ids.length && (!profile_data?.complete || pending_profiles.current || profile_refs_state.loading)) {
          loading_profiles = true
          refs = {}
          // The save deadline replaces the default timeout for these requests.
          const options = { quiet: true, signal, deadline_signal: signal }
          for (let offset = 0; offset < editable_ids.length; offset += 200) {
            const batch = await get_profile_refs(editable_ids.slice(offset, offset + 200), options)
            signal.throwIfAborted()
            refs = { ...refs, ...batch }
          }
          loading_profiles = false
        }
        const current_settings = current_profile_settings(settings, module_type, refs, skip_profile_keys)
        const body = module_preset_update_body(name, description, current_settings, lists, module_type)
        return preset
          ? update_preset(preset.id, body, signal)
          : create_preset({ ...body, module_type_id: module_type.id, ...(base_preset ? { base_preset_id: base_preset.id } : {}) }, signal)
      }, 30_000, controller.signal)
      if (pending_save.current !== controller) return
    } catch (error) {
      if (pending_save.current === controller) {
        if (error instanceof DOMException && error.name === 'TimeoutError') set_form_error('Speichern dauert zu lange. Versuche es erneut.')
        else if (loading_profiles) set_form_error((error instanceof Error ? error.message : String(error)).trim() || 'Profilstände konnten nicht geladen werden.')
        else show_api_error(error)
      }
      return
    } finally {
      if (pending_save.current === controller) {
        pending_save.current = null
        set_saving(false)
      }
    }
    on_changed()
    on_close()
  }

  return (
    <>
      <SlidePanel open title={preset?.name ?? 'Neues Preset'} icon="presets" on_close={close} actions={[
        { label: 'Abbrechen', icon: 'close', on_click: close },
        ...(can_edit ? [{ label: preset ? 'Speichern' : 'Anlegen', icon: preset ? 'save' : 'plus', primary: true, on_click: save,
          disabled: saving || !name_check_ready || Boolean(name_conflict) || Boolean(preset && unchanged) }] : []),
      ]}>
        {form_error && <p className="modules-error" role="alert">{form_error}</p>}
        {can_edit && name_check_error && <p className="modules-error" role="alert">{name_check_error}</p>}
        <div className="form-field">
          <label htmlFor="module-preset-name" className="form-field-label">Presetname</label>
          <div className="form-field-control">
            <input id="module-preset-name" className={`input${displayed_name_error ? ' input-error' : ''}`} value={name}
              disabled={!can_edit || saving} aria-invalid={Boolean(displayed_name_error) || undefined}
              aria-describedby={displayed_name_error ? 'module-preset-name-error' : undefined}
              onChange={event => { set_name(event.target.value); set_name_error(''); set_form_error('') }} />
            {displayed_name_error && <div id="module-preset-name-error" className="form-field-error" role="alert">{displayed_name_error}</div>}
          </div>
        </div>
        <div className="form-field">
          <label htmlFor="module-preset-description" className="form-field-label">Beschreibung</label>
          <div className="form-field-control">
            <textarea id="module-preset-description" className={`input${description_error ? ' input-error' : ''}`} rows={4}
              value={description} disabled={!can_edit || saving} aria-invalid={Boolean(description_error) || undefined}
              aria-describedby={description_error ? 'module-preset-description-error' : undefined}
              onChange={event => { set_description(event.target.value); set_description_error(''); set_form_error('') }} />
            {description_error && <div id="module-preset-description-error" className="form-field-error" role="alert">{description_error}</div>}
          </div>
        </div>
        <section className="modules-form-settings">
          <h3>Einstellungen</h3>
          {preset_flags.visible && <div className="modules-setting-row">
            <div className="modules-setting-field"><span className="form-field-label">Preset</span></div>
            {preset_flags.show_controls && <div className="modules-setting-controls">
              <Button label={`Preset: ${preset_flags.locked ? 'Gesperrt' : 'Frei'}`} title={preset_flags.locked ? 'Gesperrt' : 'Frei'}
                icon={preset_flags.locked ? 'lock' : 'lock-open'} variant={preset_icon_variants.lock}
                icon_only size="sm" disabled={saving || preset_flags.lock_disabled}
                on_click={() => change_setting_rule('_preset', 'lock', !preset_flags.locked)} />
              <Button label={`Preset: ${preset_flags.hidden ? 'Ausgeblendet' : 'Sichtbar'}`}
                title={preset_flags.hidden ? 'Ausgeblendet' : 'Sichtbar'} icon={preset_flags.hidden ? 'eye-off' : 'eye'}
                variant={preset_icon_variants.eye} icon_only size="sm" disabled={saving || preset_flags.eye_disabled}
                on_click={() => change_setting_rule('_preset', 'eye', !preset_flags.hidden)} />
            </div>}
          </div>}
          {visible_settings.map(setting => {
            const raw_value = display_settings[setting.key] === undefined ? setting.default : display_settings[setting.key]
            const required_empty = required_setting_empty(setting, raw_value)
            const value = raw_value === null && required_empty ? (setting.type === 'rows' || setting.type === 'priolist' ? [] : '') : raw_value ?? setting.default
            const display_spec = setting.type === 'path' ? { ...setting, type: 'text' as const } : setting
            const display_value = setting.type === 'path' && value !== undefined ? to_path_ref(value).path : value
            const flags = flags_for(setting.key, required_empty)
            const icon_variants = preset_rule_icon_variants(flags)
            const value_disabled = saving || flags.value_disabled
            const control_tooltip = required_empty ? 'Erst einen Wert eintragen' : undefined
            const eye_disabled = saving || flags.eye_disabled
            const on_change = (new_value: FieldValue) => update_setting(setting.key, preset_setting_value(setting, new_value))
            const field_error = can_edit ? server_setting_errors[setting.key] ?? form_setting_errors[setting.key] : undefined
            return (
              <div className="modules-setting-row" key={setting.key}>
                <div className="modules-setting-field">
                  {setting.type === 'rows' ? (
                    <>
                      <RowsField setting={setting} value={value} read_only={value_disabled} error={required_empty ? undefined : field_error}
                        profiles={profiles_state.data} refs={profile_data?.refs}
                        on_profile_change={(row_index, profile) => {
                          const updated = choose_profile(settings, setting.key, row_index, profile, module_type)
                          update_setting(setting.key, updated[setting.key] as FieldValue)
                        }}
                        on_change={next => on_change(restore_profile_revisions(setting.key, next))} />
                      {required_empty && field_error && <div className="form-field-error" role="alert">{field_error}</div>}
                    </>
                  ) : (
                    <FormField spec={display_spec} value={display_value} disabled={value_disabled} error={field_error}
                      on_change={new_value => on_change(setting.type === 'path' ? typed_path_ref(String(new_value)) : new_value)} />
                  )}
                </div>
                {flags.show_controls && <div className="modules-setting-controls" title={control_tooltip}>
                  <Button label={`${setting.label}: ${flags.locked ? 'Gesperrt' : 'Frei'}`}
                    title={control_tooltip ?? (flags.locked ? 'Gesperrt' : 'Frei')} icon={flags.locked ? 'lock' : 'lock-open'}
                    variant={icon_variants.lock} icon_only size="sm" disabled={saving || flags.lock_disabled}
                    on_click={() => change_setting_rule(setting.key, 'lock', !flags.locked)} />
                  <Button label={`${setting.label}: ${flags.hidden ? 'Ausgeblendet' : 'Sichtbar'}`}
                    title={control_tooltip ?? (flags.hidden ? 'Ausgeblendet' : 'Sichtbar')} icon={flags.hidden ? 'eye-off' : 'eye'}
                    variant={icon_variants.eye} icon_only size="sm" disabled={eye_disabled} on_click={() => change_setting_rule(setting.key, 'eye', !flags.hidden)} />
                </div>}
              </div>
            )
          })}
          {visible_settings.length === 0 && <div className="data-table-empty">{module_type.settings.length ? 'Keine sichtbaren Einstellungen' : 'Keine Einstellungen'}</div>}
        </section>
      </SlidePanel>
    </>
  )
}
