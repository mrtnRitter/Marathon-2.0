import { useState } from 'react'
import { FormField } from '../components/FormField'
import { PageHeader } from '../components/PageHeader'
import { RowsField } from '../components/RowsField'
import { SlidePanel } from '../components/SlidePanel'
import { Icon } from '../components/Icon'
import { ApiError, create_preset, get_module_types, list_presets, update_preset } from '../data/api'
import type { FieldValue, ModuleSetting, ModuleType, Preset } from '../data/types'
import { use_data } from '../data/use_data'
import { owner_label } from '../lib/access'
import { setting_errors } from '../lib/module_settings'
import { validate_preset_input } from '../lib/presets'
import { format_datetime } from '../lib/format'
import { to_path_ref, typed_path_ref } from '../lib/path_ref'
import '../components/FormField.css'
import '../components/DataTable.css'
import './ModulesPage.css'

function default_settings(module_type: ModuleType): Record<string, FieldValue> {
  return Object.fromEntries(module_type.settings.map(setting => [
    setting.key,
    setting.default ?? (setting.type === 'boolean' ? false : setting.type === 'rows' || setting.type === 'priolist' ? [] : ''),
  ]))
}

function short_default(setting: ModuleSetting): string {
  const value = setting.default
  if (value === undefined) return '–'
  if (Array.isArray(value)) return `${value.length} Einträge`
  if (typeof value === 'boolean') return value ? 'Ja' : 'Nein'
  if (typeof value === 'object' && value !== null) return to_path_ref(value).path || '–'
  return String(value) || '–'
}

function compare_module_types(left: ModuleType, right: ModuleType): number {
  return left.category.localeCompare(right.category, 'de') || left.name.localeCompare(right.name, 'de')
}

export function ModulesPage() {
  const module_state = use_data(get_module_types, [], { live: ['module_types'] })
  const module_types = [...(module_state.data ?? [])].sort(compare_module_types)
  const [selected_module_id, set_selected_module_id] = useState<string | null>(null)
  const selected_module = module_types.find(module_type => module_type.id === selected_module_id) ?? module_types[0] ?? null
  const presets_state = use_data(
    () => selected_module ? list_presets(selected_module.id) : Promise.resolve([]),
    [selected_module?.id],
    { live: ['presets'] },
  )
  const [panel_module_id, set_panel_module_id] = useState<string | null>(null)
  const panel_module = module_types.find(module_type => module_type.id === panel_module_id) ?? null
  const [editing_preset, set_editing_preset] = useState<Preset | null>(null)
  const [name, set_name] = useState('')
  const [description, set_description] = useState('')
  const [settings, set_settings] = useState<Record<string, FieldValue>>({})
  const [locked_keys, set_locked_keys] = useState<string[]>([])
  const [name_error, set_name_error] = useState('')
  const [description_error, set_description_error] = useState('')
  const [form_error, set_form_error] = useState('')
  const [saving, set_saving] = useState(false)

  const open_new_preset = (module_type: ModuleType) => {
    set_panel_module_id(module_type.id)
    set_editing_preset(null)
    set_name('')
    set_description('')
    set_settings(default_settings(module_type))
    set_locked_keys([])
    set_name_error('')
    set_description_error('')
    set_form_error('')
  }

  const open_existing_preset = (module_type: ModuleType, preset: Preset) => {
    set_panel_module_id(module_type.id)
    set_editing_preset(preset)
    set_name(preset.name)
    set_description(preset.description)
    set_settings({ ...default_settings(module_type), ...preset.settings })
    set_locked_keys([...preset.locked_keys])
    set_name_error('')
    set_description_error('')
    set_form_error('')
  }

  const close_panel = () => {
    if (saving) return
    set_panel_module_id(null)
    set_editing_preset(null)
  }

  const update_setting = (key: string, value: FieldValue) => {
    set_settings(current => ({ ...current, [key]: value }))
    set_form_error('')
  }

  const save_preset = async () => {
    if (!panel_module || saving) return
    const validation = validate_preset_input(name, description)
    const field_errors = setting_errors(panel_module, settings)
    set_name_error(validation.name ?? '')
    set_description_error(validation.description ?? '')
    set_form_error('')
    if (validation.name || validation.description || Object.keys(field_errors).length > 0) return

    set_saving(true)
    try {
      const ordered_locked_keys = panel_module.settings
        .filter(setting => locked_keys.includes(setting.key))
        .map(setting => setting.key)
      if (editing_preset) {
        await update_preset(editing_preset.id, { name, description, settings, locked_keys: ordered_locked_keys })
      } else {
        await create_preset({ name, description, module_type_id: panel_module.id, settings, locked_keys: ordered_locked_keys })
      }
      set_panel_module_id(null)
      set_editing_preset(null)
      presets_state.reload()
    } catch (error) {
      const detail = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
      if (detail === 'Name fehlt' || detail === 'Name ist zu lang (max. 100 Zeichen)') set_name_error(detail)
      else set_form_error(detail)
    } finally {
      set_saving(false)
    }
  }

  const groups = new Map<string, ModuleType[]>()
  for (const module_type of module_types) {
    const category = module_type.category || '–'
    groups.set(category, [...(groups.get(category) ?? []), module_type])
  }

  const form_errors = panel_module ? setting_errors(panel_module, settings) : {}
  const panel_open = panel_module !== null

  return (
    <>
      <PageHeader title="Module" />
      <div className="page-content modules-page-content">
        {module_state.error ? <p className="modules-error" role="alert">{module_state.error}</p> : module_state.loading && !module_state.data ? <div className="loading">Lade</div> : module_types.length === 0 ? <div className="data-table-empty">Keine Bausteine</div> : (
          <div className="modules-layout">
            <nav className="modules-list" aria-label="Bausteine">
              {[...groups.entries()].map(([category, items]) => (
                <section className="modules-category" key={category}>
                  <h2>{category}</h2>
                  {items.map(module_type => (
                    <button type="button" key={module_type.id}
                      className={`modules-list-item${selected_module?.id === module_type.id ? ' selected' : ''}`}
                      aria-current={selected_module?.id === module_type.id ? 'true' : undefined}
                      onClick={() => set_selected_module_id(module_type.id)}>
                      <Icon name={module_type.icon} size={16} />
                      <span>{module_type.name}</span>
                    </button>
                  ))}
                </section>
              ))}
            </nav>
            {selected_module && <section className="modules-details" aria-label={selected_module.name}>
              <header className="modules-details-header">
                <div>
                  <h2><Icon name={selected_module.icon} size={18} />{selected_module.name}</h2>
                  <p>{selected_module.description}</p>
                </div>
              </header>
              <section className="modules-section">
                <h3>Einstellungen</h3>
                <div className="data-table-frame"><div className="data-table-wrap">
                  <table className="data-table">
                    <thead><tr><th>Einstellung</th><th>Typ</th><th>Standard</th></tr></thead>
                    <tbody>{selected_module.settings.map(setting => (
                      <tr key={setting.key}><td>{setting.label}</td><td>{setting.type}</td><td>{short_default(setting)}</td></tr>
                    ))}</tbody>
                  </table>
                  {selected_module.settings.length === 0 && <div className="data-table-empty">Keine Einstellungen</div>}
                </div></div>
              </section>
              <section className="modules-section">
                <div className="modules-section-heading">
                  <h3>Presets</h3>
                  <button type="button" className="button button-primary" onClick={() => open_new_preset(selected_module)}>
                    <Icon name="plus" size={14} /><span>Neues Preset</span>
                  </button>
                </div>
                {presets_state.error ? <p className="modules-error" role="alert">{presets_state.error}</p> : presets_state.loading ? <div className="loading">Lade</div> : (
                  <div className="data-table-frame"><div className="data-table-wrap">
                    <table className="data-table">
                      <thead><tr><th>Name</th><th>Besitzer</th><th>Stand</th><th>Geändert</th></tr></thead>
                      <tbody>{(presets_state.data ?? []).map(preset => (
                        <tr key={preset.id}>
                          <td><button type="button" className="modules-preset-link" onClick={() => open_existing_preset(selected_module, preset)}>{preset.name}</button></td>
                          <td>{owner_label(preset.owner)}</td>
                          <td>{preset.revision}</td>
                          <td>{format_datetime(preset.updated_at)}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                    {!presets_state.loading && (presets_state.data?.length ?? 0) === 0 && <div className="data-table-empty">Noch keine Presets</div>}
                  </div></div>
                )}
              </section>
            </section>}
          </div>
        )}
      </div>
      <SlidePanel open={panel_open} title={editing_preset?.name ?? 'Neues Preset'} icon="presets" on_close={close_panel} width={650} actions={[
        { label: 'Abbrechen', icon: 'close', on_click: close_panel, disabled: saving },
        { label: editing_preset ? 'Speichern' : 'Anlegen', icon: editing_preset ? 'save' : 'plus', primary: true, on_click: () => { void save_preset() }, disabled: saving },
      ]}>
        {form_error && <p className="modules-error" role="alert">{form_error}</p>}
        <div className="form-field">
          <label htmlFor="module-preset-name" className="form-field-label">Name</label>
          <div className="form-field-control">
            <input id="module-preset-name" className={`input${name_error ? ' input-error' : ''}`} value={name} disabled={saving}
              aria-invalid={Boolean(name_error) || undefined} aria-describedby={name_error ? 'module-preset-name-error' : undefined}
              onChange={event => { set_name(event.target.value); set_name_error(''); set_form_error('') }} />
            {name_error && <div id="module-preset-name-error" className="form-field-error" role="alert">{name_error}</div>}
          </div>
        </div>
        <div className="form-field">
          <label htmlFor="module-preset-description" className="form-field-label">Beschreibung</label>
          <div className="form-field-control">
            <textarea id="module-preset-description" className={`input${description_error ? ' input-error' : ''}`} rows={4} value={description} disabled={saving}
              aria-invalid={Boolean(description_error) || undefined} aria-describedby={description_error ? 'module-preset-description-error' : undefined}
              onChange={event => { set_description(event.target.value); set_description_error(''); set_form_error('') }} />
            {description_error && <div id="module-preset-description-error" className="form-field-error" role="alert">{description_error}</div>}
          </div>
        </div>
        {panel_module && <section className="modules-form-settings">
          <h3>Einstellungen</h3>
          {panel_module.settings.map(setting => {
            const value = settings[setting.key] ?? setting.default
            const display_spec = setting.type === 'path' ? { ...setting, type: 'text' as const } : setting
            return <div className="modules-setting-row" key={setting.key}>
              <div className="modules-setting-field">
                {setting.type === 'rows' ? (
                  <RowsField setting={setting} value={settings[setting.key]} error={form_errors[setting.key]}
                    on_change={new_value => update_setting(setting.key, new_value)} />
                ) : (
                  <FormField spec={display_spec}
                    value={setting.type === 'path' ? to_path_ref(value).path : settings[setting.key]}
                    error={form_errors[setting.key]}
                    on_change={new_value => update_setting(setting.key, setting.type === 'path' ? typed_path_ref(String(new_value)) : new_value)} />
                )}
              </div>
              <label className="form-switch modules-lock-switch">
                <input type="checkbox" aria-label={`${setting.label}: Gesperrt`} checked={locked_keys.includes(setting.key)} disabled={saving}
                  onChange={event => set_locked_keys(current => event.target.checked
                    ? [...current, setting.key]
                    : current.filter(key => key !== setting.key))} />
                <span className="form-switch-track" />
                <span className="modules-lock-label">Gesperrt</span>
              </label>
            </div>
          })}
        </section>}
      </SlidePanel>
    </>
  )
}
