import type { FieldValue, ModuleSetting, ModuleType, Preset, RowValue } from '../data/types'
import type { ButtonVariant } from './button'
// @ts-expect-error Native Node tests require the explicit TypeScript extension.
import { setting_errors } from './module_settings.ts'

export interface PresetSettingLists {
  locked_keys: string[]
  hidden_keys: string[]
}

export interface PresetSettingFlags {
  show_controls: boolean
  locked: boolean
  hidden: boolean
  lock_disabled: boolean
  eye_disabled: boolean
}

function _row_record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function _blank_required_value(value: unknown, type?: string): boolean {
  if (type === 'path' && _row_record(value)) value = value.path
  return value == null || (typeof value === 'string' && /^[\p{White_Space}\x1c-\x1f]*$/u.test(value)) || (Array.isArray(value) && value.length === 0)
}

/** Match the server's required-value rule for preset lock and eye controls. */
export function required_setting_empty(setting: Pick<ModuleSetting, 'type' | 'required' | 'columns'>, value: unknown): boolean {
  if (setting.required === true && _blank_required_value(value, setting.type)) return true
  if (setting.type !== 'rows' || !Array.isArray(value)) return false
  const required_columns = setting.columns?.filter(column => column.required === true) ?? []
  return value.some(row => _row_record(row) && required_columns.some(column => _blank_required_value(row[column.key], column.type)))
}

function _blank_path_ref(value: unknown): boolean {
  return _row_record(value) && typeof value.path === 'string' && !value.path.trim()
}

/** Store cleared required paths in the empty string form recognized by the server. */
export function preset_setting_value(setting: ModuleSetting, value: FieldValue): FieldValue {
  if (setting.type === 'path' && setting.required === true && _blank_path_ref(value)) return ''
  if (setting.type !== 'rows' || !Array.isArray(value)) return value
  const required_paths = setting.columns?.filter(column => column.type === 'path' && column.required === true) ?? []
  if (!required_paths.length) return value
  return (value as RowValue[]).map(row => {
    if (!_row_record(row)) return row
    const empty_paths = required_paths.filter(column => _blank_path_ref(row[column.key]))
    return empty_paths.length ? { ...row, ...Object.fromEntries(empty_paths.map(column => [column.key, ''])) } : row
  })
}

function _preset_row_error(setting: ModuleSetting, rows: unknown[]): string | undefined {
  for (const [index, row] of rows.entries()) {
    const record = _row_record(row) ? row : null
    for (const column of setting.columns ?? []) {
      const cell = record?.[column.key]
      if (record && column.required === true && _blank_required_value(cell)) continue
      if (column.type === 'text' && (typeof cell !== 'string' || !cell.trim())) {
        return `Eintrag ${index + 1}: ${column.label} fehlt`
      }
      if (column.type === 'select' && (typeof cell !== 'string' || !column.options?.includes(cell))) {
        return `Eintrag ${index + 1}: ${column.label} ungültig`
      }
    }
  }
}

/** Keep regular validation errors, except for missing required values in presets. */
export function preset_form_setting_errors(module_type: ModuleType, settings: Record<string, FieldValue>): Record<string, string> {
  const errors = setting_errors(module_type, settings)
  for (const setting of module_type.settings) {
    if (!errors[setting.key]) continue
    const value = settings[setting.key] === undefined ? setting.default : settings[setting.key]
    if (!required_setting_empty(setting, value)) continue
    const row_error = setting.type === 'rows' && Array.isArray(value) ? _preset_row_error(setting, value) : undefined
    if (row_error) errors[setting.key] = row_error
    else delete errors[setting.key]
  }
  return errors
}

/** Order preset rule keys and ensure that hidden settings are also locked. */
export function normalize_preset_setting_lists(
  setting_order: string[],
  locked_keys: string[],
  hidden_keys: string[],
): PresetSettingLists {
  const hidden = new Set(hidden_keys.filter(key => key !== '_preset'))
  const locked = new Set([...locked_keys, ...hidden_keys])
  return {
    locked_keys: [...(locked.has('_preset') ? ['_preset'] : []), ...setting_order.filter(key => locked.has(key))],
    hidden_keys: setting_order.filter(key => hidden.has(key)),
  }
}

/** Keep stored flags intact while disabling controls for empty required settings. */
export function preset_setting_flags(
  key: string,
  locked_keys: string[],
  hidden_keys: string[],
  required_empty = false,
): PresetSettingFlags {
  const hidden = hidden_keys.includes(key)
  return {
    show_controls: true,
    locked: hidden || locked_keys.includes(key),
    hidden,
    lock_disabled: required_empty || hidden,
    eye_disabled: required_empty,
  }
}

type PanelPreset = Pick<Preset, 'can_edit' | 'locked_keys' | 'hidden_keys' | 'base_locked_keys' | 'base_hidden_keys'>

interface PresetPanelPolicy {
  can_edit: boolean
  protected_locks: ReadonlySet<string>
  protected_hidden: ReadonlySet<string>
  omitted_keys: ReadonlySet<string>
}

/** Derive what the panel may display or change for view, edit, and create. */
export function preset_panel_policy(preset: PanelPreset | null, base: PanelPreset | null, is_admin: boolean): PresetPanelPolicy {
  const can_edit = preset ? preset.can_edit : is_admin || base !== null
  const inherited_hidden = preset ? preset.base_hidden_keys : base?.hidden_keys
  const protected_hidden = new Set(is_admin ? [] : inherited_hidden)
  const protected_locks = new Set(is_admin ? [] : preset ? preset.base_locked_keys : base?.locked_keys)
  return {
    can_edit,
    protected_locks,
    protected_hidden,
    omitted_keys: new Set(can_edit ? protected_hidden : preset?.hidden_keys),
  }
}

/** Apply the panel policy without changing the existing behaviour of local locks and eyes. */
export function preset_panel_setting_flags(
  key: string,
  locked_keys: string[],
  hidden_keys: string[],
  required_empty: boolean,
  policy: PresetPanelPolicy,
): PresetSettingFlags & { visible: boolean; value_disabled: boolean } {
  const flags = preset_setting_flags(key, locked_keys, hidden_keys, required_empty)
  const protected_hidden = policy.protected_hidden.has(key)
  const protected_value = protected_hidden || policy.protected_locks.has(key)
  return {
    show_controls: policy.can_edit,
    visible: !policy.omitted_keys.has(key),
    locked: flags.locked || protected_value,
    hidden: flags.hidden || protected_hidden,
    value_disabled: !policy.can_edit || protected_value,
    lock_disabled: !policy.can_edit || protected_value || flags.lock_disabled,
    eye_disabled: !policy.can_edit || protected_hidden || flags.eye_disabled,
  }
}

/** Toggle a preset rule without allowing hidden settings to become unlocked. */
export function update_preset_setting(
  setting_order: string[],
  locked_keys: string[],
  hidden_keys: string[],
  key: string,
  control: 'lock' | 'eye',
  enabled: boolean,
): PresetSettingLists {
  const current = normalize_preset_setting_lists(setting_order, locked_keys, hidden_keys)
  if ((key !== '_preset' && !setting_order.includes(key)) || (key === '_preset' && control === 'eye')) return current

  const locked = new Set(current.locked_keys)
  const hidden = new Set(current.hidden_keys)
  if (key === '_preset') {
    if (enabled) locked.add(key)
    else locked.delete(key)
    return normalize_preset_setting_lists(setting_order, [...locked], [...hidden])
  }
  if (control === 'eye') {
    if (enabled) {
      hidden.add(key)
      locked.add(key)
    } else {
      hidden.delete(key)
    }
  } else if (enabled || hidden.has(key)) {
    locked.add(key)
  } else {
    locked.delete(key)
  }

  return normalize_preset_setting_lists(setting_order, [...locked], [...hidden])
}

/** Highlight only the effective rule, with hiding taking precedence over locking. */
export function preset_rule_icon_variants(flags: { locked: boolean; hidden: boolean }): { lock: ButtonVariant; eye: ButtonVariant } {
  return { lock: flags.locked && !flags.hidden ? 'danger' : 'normal', eye: flags.hidden ? 'danger' : 'normal' }
}
