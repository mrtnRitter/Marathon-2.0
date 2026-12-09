import { useEffect, useState } from 'react'
import { EyeOff } from 'lucide-react'
import { FormField } from '../../components/FormField'
import { Icon } from '../../components/Icon'
import { RowsField } from '../../components/RowsField'
import { SlidePanel } from '../../components/SlidePanel'
import { ApiError, create_preset, delete_preset, get_preset_shares, get_user_directory, set_preset_shares, update_preset } from '../../data/api'
import { use_data } from '../../data/use_data'
import type { FieldValue, ModuleType, Preset, UserDirectoryEntry } from '../../data/types'
import { setting_errors } from '../../lib/module_settings'
import { normalize_preset_setting_lists, preset_setting_flags, update_preset_setting } from '../../lib/preset_setting_rules'
import { to_path_ref, typed_path_ref } from '../../lib/path_ref'
import { validate_preset_input } from '../../lib/presets'
import '../../components/FormField.css'
import '../../components/ShareDialog.css'

interface PresetPanelProps {
  module_type: ModuleType
  preset: Preset | null
  on_close: () => void
  on_changed: () => void
}

function default_settings(module_type: ModuleType): Record<string, FieldValue> {
  return Object.fromEntries(module_type.settings.map(setting => [
    setting.key,
    setting.default ?? (setting.type === 'boolean' ? false : setting.type === 'rows' || setting.type === 'priolist' ? [] : ''),
  ]))
}

function PresetSharePanel({ preset, on_close, on_changed }: { preset: Preset; on_close: () => void; on_changed: () => void }) {
  const { data, loading, error } = use_data(
    () => Promise.all([get_user_directory(), get_preset_shares(preset.id)]),
    [preset.id],
  )
  const [enabled, set_enabled] = useState(false)
  const [share_all, set_share_all] = useState(false)
  const [user_ids, set_user_ids] = useState<string[]>([])
  const [filter, set_filter] = useState('')
  const [saving, set_saving] = useState(false)
  const [save_error, set_save_error] = useState('')
  const directory: UserDirectoryEntry[] = data?.[0] ?? []

  useEffect(() => {
    if (!data) return
    const shares = data[1].shares
    set_enabled(shares.length > 0)
    set_share_all(shares.some(share => share.user_id === null && share.access === 'use'))
    set_user_ids(shares.flatMap(share => share.user_id && share.access === 'use' ? [share.user_id] : []))
  }, [data])

  const visible_users = directory.filter(user =>
    user.id !== data?.[1].owner?.id && user.email.toLowerCase().includes(filter.trim().toLowerCase()),
  )

  const close = () => { if (!saving) on_close() }

  const save = async () => {
    if (!data || saving) return
    set_saving(true)
    set_save_error('')
    try {
      const shares = enabled ? [
        ...(share_all ? [{ user_id: null, access: 'use' as const }] : []),
        ...directory.flatMap(user => user_ids.includes(user.id) && user.id !== data[1].owner?.id
          ? [{ user_id: user.id, access: 'use' as const }]
          : []),
      ] : []
      await set_preset_shares(preset.id, shares)
      on_changed()
      on_close()
    } catch (error) {
      set_save_error(error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error))
    } finally {
      set_saving(false)
    }
  }

  return (
    <SlidePanel open title="Teilen" icon="users" on_close={close} body_class_name="share-dialog" actions={[
      { label: 'Abbrechen', icon: 'close', on_click: close, disabled: saving },
      { label: 'Speichern', icon: 'save', primary: true, on_click: save, disabled: loading || !data || saving },
    ]}>
      {error && <p className="form-field-error" role="alert">{error}</p>}
      {save_error && <p className="form-field-error" role="alert">{save_error}</p>}
      <label className="share-dialog-toggle">
        <input type="checkbox" role="switch" checked={enabled} disabled={loading || !data || saving}
          onChange={event => {
            set_enabled(event.target.checked)
            if (!event.target.checked) { set_share_all(false); set_user_ids([]) }
          }} />
        Teilen
      </label>
      {enabled && <>
        <div className="form-field share-dialog-filter">
          <label htmlFor="preset-share-filter" className="form-field-label">Nach E-Mail filtern</label>
          <div className="form-field-control">
            <input id="preset-share-filter" className="input" type="search" value={filter}
              onChange={event => set_filter(event.target.value)} placeholder="E-Mail-Adresse" />
          </div>
        </div>
        <div className="share-dialog-users">
          <div className="share-dialog-user">
            <div className="share-dialog-user-info"><strong>Alle</strong></div>
            <label><input type="checkbox" aria-label="Zur Verwendung für Alle" checked={share_all} disabled={saving}
              onChange={event => set_share_all(event.target.checked)} /> Zur Verwendung</label>
          </div>
          {visible_users.map(user => (
            <div className="share-dialog-user" key={user.id}>
              <div className="share-dialog-user-info">
                <strong>{user.display_name || user.email}</strong>
                <span>{user.email}</span>
              </div>
              <label><input type="checkbox" aria-label={`Zur Verwendung für ${user.email}`} checked={user_ids.includes(user.id)} disabled={saving}
                onChange={event => set_user_ids(current => event.target.checked
                  ? [...current, user.id]
                  : current.filter(id => id !== user.id))} /> Zur Verwendung</label>
            </div>
          ))}
        </div>
      </>}
    </SlidePanel>
  )
}

export function PresetPanel({ module_type, preset, on_close, on_changed }: PresetPanelProps) {
  const setting_order = module_type.settings.map(setting => setting.key)
  const initial_lists = normalize_preset_setting_lists(setting_order, preset?.locked_keys ?? [], preset?.hidden_keys ?? [], preset?.is_standard ?? false)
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
    const next = update_preset_setting(setting_order, locked_keys, hidden_keys, key, control, enabled, is_standard)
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
    const setting_validation = setting_errors(module_type, settings)
    set_name_error(validation.name ?? '')
    set_description_error(validation.description ?? '')
    set_server_setting_errors({})
    set_form_error('')
    if (validation.name || validation.description || Object.keys(setting_validation).length > 0) return

    set_saving(true)
    try {
      const lists = normalize_preset_setting_lists(setting_order, locked_keys, hidden_keys, is_standard)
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
        ...(preset ? [{ label: 'Teilen', icon: 'users', on_click: () => set_share_open(true), disabled: saving || deleting }] : []),
        ...(preset && !is_standard ? [{ label: 'Löschen', icon: 'trash', danger: true, on_click: () => set_delete_confirm_open(true), disabled: saving || deleting }] : []),
        { label: 'Abbrechen', icon: 'close', on_click: close, disabled: saving || deleting },
        { label: preset ? 'Speichern' : 'Anlegen', icon: preset ? 'save' : 'plus', primary: true, on_click: save, disabled: saving || deleting },
      ]}>
        {form_error && <p className="modules-error" role="alert">{form_error}</p>}
        <div className="form-field">
          <label htmlFor="module-preset-name" className="form-field-label">Name</label>
          <div className="form-field-control">
            <input id="module-preset-name" className={`input${name_error ? ' input-error' : ''}`} value={name}
              disabled={saving || deleting || is_standard} aria-invalid={Boolean(name_error) || undefined}
              aria-describedby={name_error ? 'module-preset-name-error' : undefined}
              onChange={event => { set_name(event.target.value); set_name_error(''); set_form_error('') }} />
            {name_error && <div id="module-preset-name-error" className="form-field-error" role="alert">{name_error}</div>}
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
          {module_type.settings.map(setting => {
            const value = settings[setting.key] ?? setting.default
            const display_spec = setting.type === 'path' ? { ...setting, type: 'text' as const } : setting
            const display_value = setting.type === 'path' && value !== undefined ? to_path_ref(value).path : value
            const flags = preset_setting_flags(setting.key, locked_keys, hidden_keys, is_standard)
            const field_error = server_setting_errors[setting.key] ?? form_setting_errors[setting.key]
            return (
              <div className="modules-setting-row" key={setting.key}>
                <div className="modules-setting-field">
                  {setting.type === 'rows' ? (
                    <RowsField setting={setting} value={value} read_only={saving || deleting} error={field_error}
                      on_change={new_value => update_setting(setting.key, new_value)} />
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
      {preset && share_open && <PresetSharePanel preset={preset} on_close={() => set_share_open(false)} on_changed={on_changed} />}
      {preset && delete_confirm_open && <SlidePanel open title="Preset löschen?" icon="trash" on_close={() => { if (!deleting) set_delete_confirm_open(false) }} actions={[
        { label: 'Abbrechen', icon: 'close', on_click: () => set_delete_confirm_open(false), disabled: deleting },
        { label: 'Löschen', icon: 'trash', danger: true, primary: true, on_click: remove, disabled: deleting },
      ]}>
        <p>Preset „{preset.name}“ in den Papierkorb legen? Workflows behalten ihre Werte.</p>
      </SlidePanel>}
    </>
  )
}
