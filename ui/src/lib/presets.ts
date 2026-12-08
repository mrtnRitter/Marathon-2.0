import type { FieldValue, Preset } from '../data/types'

export function validate_preset_input(name: string, description: string): { name?: string; description?: string } {
  const trimmed_name = name.trim()
  if (!trimmed_name) return { name: 'Name fehlt' }
  if (trimmed_name.length > 100) return { name: 'Name ist zu lang (max. 100 Zeichen)' }
  if (description.trim().length > 2000) return { description: 'Beschreibung ist zu lang (max. 2000 Zeichen)' }
  return {}
}

export function apply_preset(_settings: Record<string, FieldValue>, preset: Preset): Record<string, FieldValue> {
  return { ...preset.settings, _preset: { id: preset.id, revision: preset.revision } }
}

export function remove_preset(settings: Record<string, FieldValue>): Record<string, FieldValue> {
  return settings_for_save(settings)
}

export function preset_ref(settings: Record<string, FieldValue>): { id: string; revision: number } | null {
  const value = settings._preset
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null
  const reference = value as { id?: unknown; revision?: unknown }
  return typeof reference.id === 'string' && reference.id.length > 0 && Number.isInteger(reference.revision)
    ? { id: reference.id, revision: reference.revision as number }
    : null
}

function _deep_equal(left: unknown, right: unknown): boolean {
  if (Object.is(left, right)) return true
  if (typeof left !== 'object' || left === null || typeof right !== 'object' || right === null) return false
  if (Array.isArray(left) || Array.isArray(right)) {
    return Array.isArray(left) && Array.isArray(right)
      && left.length === right.length
      && left.every((value, index) => _deep_equal(value, right[index]))
  }
  const left_record = left as Record<string, unknown>
  const right_record = right as Record<string, unknown>
  const left_keys = Object.keys(left_record)
  const right_keys = Object.keys(right_record)
  return left_keys.length === right_keys.length
    && left_keys.every(key => Object.hasOwn(right_record, key) && _deep_equal(left_record[key], right_record[key]))
}

export function apply_preset_update(
  settings: Record<string, FieldValue>,
  old_settings: Record<string, FieldValue>,
  new_settings: Record<string, FieldValue>,
  new_locked_keys: string[],
  new_revision: number,
): Record<string, FieldValue> {
  const updated = { ...settings }
  for (const [key, new_value] of Object.entries(new_settings)) {
    if (new_locked_keys.includes(key) || _deep_equal(settings[key], old_settings[key])) updated[key] = new_value
  }
  const reference = preset_ref(settings)
  if (reference) updated._preset = { id: reference.id, revision: new_revision }
  return updated
}

export function hidden_setting_keys(locked_keys: string[], is_admin: boolean): string[] {
  return is_admin ? [] : [...locked_keys]
}

export function settings_for_save(settings: Record<string, FieldValue>): Record<string, FieldValue> {
  return Object.fromEntries(Object.entries(settings).filter(([key]) => key !== '_preset'))
}

export function editable_presets(
  presets: Preset[],
  user: { id: string; is_admin: boolean },
): Preset[] {
  return user.is_admin ? presets : presets.filter(preset => preset.owner?.id === user.id)
}
