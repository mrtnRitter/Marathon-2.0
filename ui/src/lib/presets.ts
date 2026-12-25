import type { FieldValue, ModuleSetting, ModuleType, Preset, WorkflowModule } from '../data/types'



function _casefold(value: string): string {
  return value.toLowerCase().replace(/ß/g, 'ss').replace(/ς/g, 'σ')
}

function _compare_text(left: string, right: string): number {
  return left < right ? -1 : left > right ? 1 : 0
}

function _compare_module_types(left: ModuleType, right: ModuleType): number {
  return _compare_text(_casefold(left.category || '–'), _casefold(right.category || '–'))
    || _compare_text(_casefold(left.name), _casefold(right.name))
    || _compare_text(left.id, right.id)
}

function _compare_presets(left: Preset, right: Preset): number {
  return Number(right.is_standard) - Number(left.is_standard)
    || _compare_text(_casefold(left.name), _casefold(right.name))
    || _compare_text(left.id, right.id)
}

export interface ModulePaletteEntry {
  category: string
  label: string
  module_type: ModuleType
  preset: Preset | null
}

export interface ModulePaletteDragData {
  module_type_id: string
  module_name: string
  preset: (Pick<Preset, 'id' | 'module_type_id' | 'revision' | 'settings'> & Partial<Pick<Preset, 'locked_keys' | 'hidden_keys'>>) | null
  module_description: string
}

export function module_palette_entries(module_types: ModuleType[], presets: Preset[]): ModulePaletteEntry[] {
  const sorted_module_types = [...module_types].sort(_compare_module_types)
  return sorted_module_types.flatMap((module_type): ModulePaletteEntry[] => {
    const category = module_type.category || '–'
    if (module_type.settings.length === 0) return [{ category, label: module_type.name, module_type, preset: null }]
    return presets
      .filter(preset => preset.module_type_id === module_type.id)
      .sort(_compare_presets)
      .map(preset => ({ category, label: preset.name, module_type, preset }))
  })
}

export function module_palette_drag_data(entry: ModulePaletteEntry): string {
  const preset = entry.preset
  const has_profile_columns = entry.module_type.settings.some(setting => setting.columns?.some(column => column.type === 'profile'))
  return JSON.stringify({
    module_type_id: entry.module_type.id,
    module_name: entry.label,
    module_description: preset?.description ?? entry.module_type.description,
    preset: preset ? {
      id: preset.id, module_type_id: preset.module_type_id, revision: preset.revision, settings: preset.settings,
      ...(has_profile_columns ? { locked_keys: preset.locked_keys, hidden_keys: preset.hidden_keys } : {}),
    } : null,
  })
}

export function parse_module_palette_drag_data(value: string): ModulePaletteDragData | null {
  try {
    const data = JSON.parse(value) as Partial<ModulePaletteDragData>
    if (typeof data.module_type_id !== 'string' || data.module_type_id.length === 0 || typeof data.module_name !== 'string'
      || typeof data.module_description !== 'string') return null
    if (data.preset === null || data.preset === undefined) return { module_type_id: data.module_type_id, module_name: data.module_name, module_description: data.module_description, preset: null }
    if (typeof data.preset.id !== 'string' || !Number.isInteger(data.preset.revision)
      || (data.preset.module_type_id !== null && typeof data.preset.module_type_id !== 'string')
      || (data.preset.module_type_id !== null && data.preset.module_type_id !== data.module_type_id)
      || typeof data.preset.settings !== 'object' || data.preset.settings === null || Array.isArray(data.preset.settings)) return null
    return { module_type_id: data.module_type_id, module_name: data.module_name, module_description: data.module_description, preset: data.preset as ModulePaletteDragData['preset'] }
  } catch {
    return null
  }
}

export function module_preset_options(
  presets: Preset[],
  module_type: ModuleType,
): { preset: Preset; label: string }[] {
  return presets.filter(preset => preset.module_type_id === module_type.id)
    .sort(_compare_presets)
    .map(preset => ({ preset, label: preset.name }))
}

/** Select the visible standard preset used to derive a replacement. */
export function unavailable_preset_base(
  presets: Preset[],
  module_type_id: string,
  is_admin: boolean,
): { ok: true; base_id: string | null } | { ok: false } {
  if (is_admin) return { ok: true, base_id: null }
  const base = presets.find(preset => preset.module_type_id === module_type_id && preset.is_standard)
  return base ? { ok: true, base_id: base.id } : { ok: false }
}

/** Choose a visible selected preset of the module, falling back to its visible standard. */
export function preset_creation_basis(module_type_id: string, selected_ids: readonly string[], visible_presets: readonly Preset[]): Preset | null {
  const module_presets = visible_presets.filter(preset => preset.module_type_id === module_type_id)
  const selected = selected_ids.length === 1 ? module_presets.find(preset => preset.id === selected_ids[0]) : undefined
  return selected ?? module_presets.find(preset => preset.is_standard) ?? null
}

export function merge_preset_info(local_modules: WorkflowModule[], fetched_modules: WorkflowModule[]): WorkflowModule[] {
  const fetched_by_id = new Map(fetched_modules.map(module => [module.id, module]))
  return local_modules.map(module => {
    const fetched_module = fetched_by_id.get(module.id)
    return fetched_module ? { ...module, preset: fetched_module.preset } : module
  })
}

export function validate_preset_input(name: string, description: string): { name?: string; description?: string } {
  const trimmed_name = name.trim()
  if (!trimmed_name) return { name: 'Name fehlt' }
  if (trimmed_name.length > 100) return { name: 'Name ist zu lang (max. 100 Zeichen)' }
  if (description.trim().length > 2000) return { description: 'Beschreibung ist zu lang (max. 2000 Zeichen)' }
  return {}
}


export function preset_name_error(
  name: string,
  presets: Pick<Preset, 'id' | 'name'>[],
  current_preset?: Pick<Preset, 'id'> | null,
): string | null {
  const trimmed_name = name.trim()
  if (!trimmed_name) return null
  const normalized_name = _casefold(trimmed_name)
  const conflicts_with_preset = presets.some(preset => preset.id !== current_preset?.id
    && _casefold(preset.name.trim()) === normalized_name)
  return conflicts_with_preset ? 'Name bereits vergeben: ' + trimmed_name : null
}

export function apply_preset(_settings: Record<string, FieldValue>, preset: Preset): Record<string, FieldValue> {
  return {
    ..._without_layout(preset.settings),
    _preset: { id: preset.id, revision: preset.revision },
  }
}

export function new_module_settings(module_settings: ModuleSetting[], preset: Pick<Preset, 'id' | 'revision' | 'settings'> | null): Record<string, FieldValue> {
  if (preset) return { ...settings_for_save(preset.settings), _preset: { id: preset.id, revision: preset.revision } }
  return Object.fromEntries(module_settings.flatMap(spec => (spec.default === undefined ? [] : [[spec.key, spec.default]])))
}

export function remove_preset(settings: Record<string, FieldValue>): Record<string, FieldValue> {
  return Object.fromEntries(Object.entries(settings).filter(([key]) => key !== '_preset'))
}

export function preset_ref(settings: Record<string, FieldValue>): { id: string; revision: number } | null {
  const value = settings._preset
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null
  const reference = value as { id?: unknown; revision?: unknown }
  return Object.keys(reference).length === 2 && typeof reference.id === 'string' && reference.id.length > 0 && Number.isInteger(reference.revision)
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

function _without_layout<T>(settings: Record<string, T>): Record<string, T> {
  return Object.fromEntries(Object.keys(settings).filter(key => key !== '_layout').map(key => [key, settings[key]]))
}

export function settings_equal_without_layout(left: Record<string, unknown>, right: Record<string, unknown>): boolean {
  return _deep_equal(_without_layout(left), _without_layout(right))
}

export function apply_preset_update(
  settings: Record<string, FieldValue>,
  old_settings: Record<string, FieldValue>,
  new_settings: Record<string, FieldValue>,
  new_locked_keys: string[],
  new_revision: number,
  new_hidden_keys: string[] = [],
): Record<string, FieldValue> {
  const updated = _without_layout(settings)
  for (const [key, new_value] of Object.entries(_without_layout(new_settings))) {
    if (key === '_preset') continue
    if (new_locked_keys.includes(key) || new_hidden_keys.includes(key) || _deep_equal(settings[key], old_settings[key])) updated[key] = new_value
  }
  const reference = preset_ref(settings)
  if (reference) updated._preset = { id: reference.id, revision: new_revision }
  return updated
}

export interface PresetSettingDisplay {
  hidden: boolean
  locked: boolean
}

export function preset_setting_display(
  key: string,
  locked_keys: string[],
  hidden_keys: string[],
  is_admin: boolean,
): PresetSettingDisplay {
  const hidden = hidden_keys.includes(key)
  const hidden_for_user = hidden && !is_admin
  const locked = locked_keys.includes(key) || hidden
  return {
    hidden: hidden_for_user,
    locked,
  }
}

export function hidden_setting_keys(hidden_keys: string[], is_admin: boolean): string[] {
  return is_admin ? [] : [...hidden_keys]
}

export function settings_for_save(settings: Record<string, FieldValue>): Record<string, FieldValue> {
  return Object.fromEntries(Object.entries(settings).filter(([key]) => key !== '_preset' && key !== '_layout'))
}

/** Keeps only declared module settings, without workflow metadata. */
export function module_settings_for_save(
  settings: Record<string, FieldValue>,
  module_type: Pick<ModuleType, 'settings'>,
): Record<string, FieldValue> {
  const declared_keys = new Set(module_type.settings.map(setting => setting.key))
  return Object.fromEntries(Object.entries(settings_for_save(settings)).filter(([key]) => declared_keys.has(key)))
}

export function preset_update_body(
  name: string,
  description: string,
  settings: Record<string, FieldValue>,
  target: Pick<Preset, 'locked_keys' | 'hidden_keys'>,
): { name: string; description: string; settings: Record<string, FieldValue>; locked_keys: string[]; hidden_keys: string[] } {
  return {
    name,
    description,
    settings: settings_for_save(settings),
    locked_keys: [...target.locked_keys],
    hidden_keys: [...target.hidden_keys],
  }
}


/** Prepare a preset save using the current module schema. */
export function module_preset_update_body(
  name: string,
  description: string,
  settings: Record<string, FieldValue>,
  target: Pick<Preset, 'locked_keys' | 'hidden_keys'>,
  module_type: Pick<ModuleType, 'settings'>,
): ReturnType<typeof preset_update_body> {
  const rule_order = ['_preset', ...module_type.settings.map(setting => setting.key)]
  const locked = new Set(target.locked_keys)
  const hidden = new Set(target.hidden_keys)
  return preset_update_body(name, description, module_settings_for_save(settings, module_type), {
    locked_keys: rule_order.filter(key => locked.has(key)),
    hidden_keys: rule_order.filter(key => hidden.has(key)),
  })
}

export function editable_presets(
  presets: Preset[],
  user: { id: string; is_admin: boolean },
): Preset[] {
  return user.is_admin ? presets : presets.filter(preset => preset.owner?.id === user.id)
}
