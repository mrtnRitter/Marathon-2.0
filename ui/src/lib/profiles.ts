import type { FieldValue, ModuleSetting, ModuleSettingColumn, ModuleType, Profile, ProfileFieldSpec, ProfileKind, ProfileRef, ProfileReference, WorkflowModule } from '../data/types'
// @ts-ignore Node's native TypeScript loader needs the explicit file extension.
import { preset_ref } from './presets.ts'

function is_record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function get_path(values: Record<string, unknown>, key: string): unknown {
  return key.split('.').reduce<unknown>((current, part) =>
    is_record(current) && Object.hasOwn(current, part) ? current[part] : undefined, values)
}

export function set_path(values: Record<string, unknown>, key: string, value: unknown): Record<string, unknown> {
  const parts = key.split('.')
  if (parts.some(part => !part)) return { ...values }
  const result = { ...values }
  let source = values
  let target = result
  for (const part of parts.slice(0, -1)) {
    const child = is_record(source[part]) ? source[part] as Record<string, unknown> : {}
    const next_child = { ...child }
    target[part] = next_child
    source = child
    target = next_child
  }
  target[parts[parts.length - 1]] = value
  return result
}

function empty_value(value: unknown): boolean {
  return value === undefined || value === null || value === ''
}

function required_default(field: ProfileFieldSpec): unknown {
  if (field.type === 'bool') return false
  if (field.type === 'select') return field.options?.[0] ?? ''
  return ''
}

export function default_profile_values(kind: ProfileKind): Record<string, unknown> {
  let values: Record<string, unknown> = {}
  for (const field of kind.fields) {
    if (field.type === 'info') continue
    const value = field.default ?? (field.required ? required_default(field) : undefined)
    if (!field.required && empty_value(value)) continue
    if (value !== undefined) values = set_path(values, field.key, value)
  }
  return values
}

function _condition_value_equal(left: unknown, right: unknown): boolean {
  if (left === right) return true
  // Python treats booleans as integers and compares JSON collections by value.
  if (typeof left === 'boolean' && typeof right === 'number') return Number(left) === right
  if (typeof left === 'number' && typeof right === 'boolean') return left === Number(right)
  if (Array.isArray(left) && Array.isArray(right)) {
    return left.length === right.length && left.every((value, index) => _condition_value_equal(value, right[index]))
  }
  if (!is_record(left) || !is_record(right)) return false
  const keys = Object.keys(left)
  return keys.length === Object.keys(right).length && keys.every(key =>
    Object.hasOwn(right, key) && _condition_value_equal(left[key], right[key]))
}

function _profile_conditions(fields: readonly ProfileFieldSpec[], values: Record<string, unknown>) {
  const by_key = new Map(fields.map(field => [field.key, field]))
  const visibility = new Map<string, boolean>()

  function matches(conditions: Record<string, unknown[]>): boolean {
    return Object.entries(conditions).every(([source, allowed]) => {
      if (!is_visible(source)) return false
      const current = get_path(values, source)
      const field = by_key.get(source)
      const missing = current === undefined || (!field?.required && empty_value(current))
      if (missing && (!field || !Object.hasOwn(field, 'default'))) return false
      const value = missing ? field?.default : current
      return allowed.some(candidate => _condition_value_equal(value, candidate))
    })
  }

  function is_visible(key: string): boolean {
    const known = visibility.get(key)
    if (known !== undefined) return known
    visibility.set(key, false)
    const visible = matches(by_key.get(key)?.visible_if ?? {})
    visibility.set(key, visible)
    return visible
  }

  return { is_visible, matches }
}

/** Return fields whose conditions match visible sources, in descriptor order. */
export function visible_profile_fields(fields: readonly ProfileFieldSpec[], values: Record<string, unknown>): ProfileFieldSpec[] {
  const { is_visible } = _profile_conditions(fields, values)
  return fields.filter(field => is_visible(field.key))
}

/** Filter options by the first matching rule, retaining descriptor order. */
export function allowed_profile_options(fields: readonly ProfileFieldSpec[], values: Record<string, unknown>, field: ProfileFieldSpec): string[] {
  const options = field.options ?? []
  if (!field.options_if?.length) return options
  const { matches } = _profile_conditions(fields, values)
  const rule = field.options_if.find(rule => matches(rule.if))
  return rule ? options.filter(option => rule.options.includes(option)) : options
}

/** Fill visible defaults; only changes correct disallowed selections. */
export function normalize_profile_values(fields: readonly ProfileFieldSpec[], values: Record<string, unknown>, mode: 'load' | 'change'): Record<string, unknown> {
  let result = values
  for (let pass = 0; pass <= fields.length; pass++) {
    const previous = result
    for (const field of visible_profile_fields(fields, result)) {
      if (field.type === 'info') continue
      let value = get_path(result, field.key)
      const adjust_options = mode === 'change' && field.type === 'select'
      if (value === undefined) {
        value = field.default ?? (field.required ? required_default(field) : undefined)
        if (value === undefined || (!field.required && empty_value(value))) continue
        if (adjust_options) {
          const options = allowed_profile_options(fields, result, field)
          if (options.length && (typeof value !== 'string' || !options.includes(value))) value = options[0]
        }
        result = set_path(result, field.key, value)
      }
      if (adjust_options) {
        const options = allowed_profile_options(fields, result, field)
        if (options.length && (typeof value !== 'string' || !options.includes(value))) {
          const fallback = typeof field.default === 'string' && options.includes(field.default) ? field.default : options[0]
          result = set_path(result, field.key, fallback)
        }
      }
    }
    if (result === previous) break
  }
  if (result === values) return values
  const unchanged = visible_profile_fields(fields, result).every(field =>
    Object.is(get_path(values, field.key), get_path(result, field.key)))
  return unchanged ? values : result
}

function _discard_path(values: Record<string, unknown>, [key, ...remaining]: string[]): boolean {
  if (!Object.hasOwn(values, key)) return false
  if (remaining.length > 0) {
    const child = values[key]
    if (!is_record(child) || !_discard_path(child, remaining)) return false
    if (Object.keys(child).length > 0) return true
  }
  delete values[key]
  return true
}

/** Copy profile data, dropping hidden, info and empty optional declared values. */
export function prune_profile_values(fields: readonly ProfileFieldSpec[], values: Record<string, unknown>): Record<string, unknown> {
  const visible_keys = new Set(visible_profile_fields(fields, values).map(field => field.key))
  const result = structuredClone(values)
  for (const field of fields) {
    const value = get_path(values, field.key)
    if (value !== undefined && (!visible_keys.has(field.key) || field.type === 'info' || (!field.required && empty_value(value)))) {
      _discard_path(result, field.key.split('.'))
    }
  }
  return result
}

/** Report visible required fields whose values are missing. */
export function profile_required_errors(fields: readonly ProfileFieldSpec[], values: Record<string, unknown>): Record<string, string> {
  return Object.fromEntries(visible_profile_fields(fields, values)
    .filter(field => field.required && field.type !== 'info' && field.type !== 'bool' && empty_value(get_path(values, field.key)))
    .map(field => [field.key, 'Pflichtfeld']))
}

const media_checkbox_keys = ['video.enabled', 'audio.enabled']

/** Block saving when neither media stream or none of the top checkboxes is selected. */
export function profile_save_blocked(fields: readonly ProfileFieldSpec[], values: Record<string, unknown>): boolean {
  const top_fields = fields.filter(field => field.type === 'bool' && field.placement === 'top')
  return profile_top_checkbox_error(fields, values) !== null || (top_fields.length > 0 && top_fields.every(field => !_checkbox_checked(field, values)))
}

function _checkbox_checked(field: ProfileFieldSpec, values: Record<string, unknown>): boolean {
  const value = get_path(values, field.key)
  return Boolean(value === undefined ? field.default : value)
}

/** Explain a save block for the Video and Audio checkbox group. */
export function profile_top_checkbox_error(fields: readonly ProfileFieldSpec[], values: Record<string, unknown>): string | null {
  const media_fields = fields.filter(field => field.type === 'bool' && media_checkbox_keys.includes(field.key))
  return media_fields.length === media_checkbox_keys.length && media_fields.every(field => !_checkbox_checked(field, values))
    ? 'Video oder Audio auswählen' : null
}

function casefold(value: string): string {
  return value.toLowerCase().replace(/ß/g, 'ss').replace(/ς/g, 'σ')
}

export function profile_name_taken(
  profiles: readonly Pick<Profile, 'id' | 'kind' | 'name'>[],
  kind: string,
  name: string,
  own_id?: string,
): boolean {
  const normalized_name = casefold(name.trim())
  if (!normalized_name) return false
  return profiles.some(profile =>
    profile.id !== own_id && profile.kind === kind && casefold(profile.name.trim()) === normalized_name,
  )
}

export function profile_share_label(profile: Pick<Profile, 'shared'>): string {
  return profile.shared ?? '–'
}


export interface ProfileOption {
  profile: Profile | null
  reference: ProfileReference | null
  label: string
}

function _profile_columns(setting: ModuleSetting): ModuleSettingColumn[] {
  return (setting.columns ?? []).filter(column => column.type === 'profile')
}

function _rows_for_setting(settings: Record<string, unknown>, setting_key: string): unknown[] {
  const rows = settings[setting_key]
  return Array.isArray(rows) ? rows : []
}

function _profile_reference(value: unknown): ProfileReference | null {
  if (!is_record(value) || typeof value.id !== 'string' || value.id.length === 0 || !Number.isInteger(value.revision)) return null
  return { id: value.id, revision: value.revision as number }
}

/** Return the profile kind declared by a column or selected in its row. */
export function column_profile_kind(column: ModuleSettingColumn, row: unknown): string | null {
  if (typeof column.profile_kind === 'string' && column.profile_kind.length > 0) return column.profile_kind
  if (typeof column.profile_kind_from !== 'string' || !is_record(row)) return null
  const kind = row[column.profile_kind_from]
  return typeof kind === 'string' && kind.length > 0 ? kind : null
}

/** List usable profiles for a kind, retaining the current reference when it is unavailable. */
export function profile_options(
  profiles: readonly Profile[],
  kind: string | null,
  current: ProfileReference | null,
  refs: Readonly<Record<string, ProfileRef>>,
): ProfileOption[] {
  const matching = kind === null ? [] : profiles
    .filter(profile => profile.kind === kind)
    .sort((left, right) => {
      const left_name = casefold(left.name)
      const right_name = casefold(right.name)
      return (left_name < right_name ? -1 : left_name > right_name ? 1 : 0) || (left.id < right.id ? -1 : left.id > right.id ? 1 : 0)
    })
  const options: ProfileOption[] = [
    { profile: null, reference: null, label: 'Kein Profil' },
    ...matching.map(profile => ({
      profile,
      reference: { id: profile.id, revision: profile.revision },
      label: profile.name,
    })),
  ]
  if (current && !matching.some(profile => profile.id === current.id)) {
    const ref = refs[current.id]
    const profile = profiles.find(item => item.id === current.id) ?? null
    options.push({
      profile: null,
      reference: current,
      label: ref?.name ?? profile?.name ?? 'Profil unbekannt',
    })
  }
  return options
}

function* _setting_profile_refs(setting: ModuleSetting, settings: Record<string, unknown>): Generator<ProfileReference> {
  const columns = _profile_columns(setting)
  if (columns.length === 0) return
  for (const value of _rows_for_setting(settings, setting.key)) {
    if (!is_record(value)) continue
    for (const column of columns) {
      const reference = _profile_reference(value[column.key])
      if (reference) yield reference
    }
  }
}

/** Collect the module's profile references once per profile id in settings order. */
export function module_profile_refs(module_type: ModuleType, settings: Record<string, unknown>): ProfileReference[] {
  const references = new Map<string, ProfileReference>()
  for (const setting of module_type.settings) {
    for (const reference of _setting_profile_refs(setting, settings)) {
      if (!references.has(reference.id)) references.set(reference.id, reference)
    }
  }
  return [...references.values()]
}

/** Set a row's profile, preserving a revision already used elsewhere in this module. */
export function choose_profile(
  settings: Record<string, FieldValue>,
  setting_key: string,
  row_index: number,
  profile: Profile | null,
  module_type: ModuleType,
): Record<string, FieldValue> {
  const setting = module_type.settings.find(item => item.key === setting_key)
  if (!setting || !Number.isInteger(row_index)) return { ...settings }
  const columns = _profile_columns(setting)
  const rows = _rows_for_setting(settings as Record<string, unknown>, setting_key)
  const row = rows[row_index]
  if (!is_record(row) || columns.length === 0) return { ...settings }
  const column = profile ? columns.find(item => column_profile_kind(item, row) === profile.kind) : columns[0]
  if (!column) return { ...settings }
  const existing = profile ? module_profile_refs(module_type, settings).find(reference => reference.id === profile.id) : undefined
  const reference = profile ? { id: profile.id, revision: existing?.revision ?? profile.revision } : null
  const updated_rows = rows.map((item, index) => index === row_index && is_record(item) ? { ...item, [column.key]: reference } : item)
  return { ...settings, [setting_key]: updated_rows as FieldValue }
}

/** Advance every reference to the selected profile across the module settings. */
export function accept_profile_update(
  settings: Record<string, FieldValue>,
  module_type: ModuleType,
  profile_id: string,
  current_revision: number,
): Record<string, FieldValue> {
  let updated = settings
  for (const setting of module_type.settings) {
    const columns = _profile_columns(setting)
    if (columns.length === 0) continue
    const rows = _rows_for_setting(updated as Record<string, unknown>, setting.key)
    let changed = false
    const updated_rows = rows.map(value => {
      if (!is_record(value)) return value
      let row_changed = false
      const changes = Object.fromEntries(columns.flatMap(column => {
        const reference = _profile_reference(value[column.key])
        if (reference?.id !== profile_id || reference.revision === current_revision) return []
        row_changed = true
        return [[column.key, { id: profile_id, revision: current_revision }]]
      }))
      if (!row_changed) return value
      changed = true
      return { ...value, ...changes }
    })
    if (changed) updated = { ...updated, [setting.key]: updated_rows as FieldValue }
  }
  return updated
}

/** Describe changed and deleted profile references in module order. */
export function profile_hints(
  refs_in_module: readonly ProfileReference[],
  ref_info: Readonly<Record<string, ProfileRef>>,
): { id: string; text: string; can_accept: boolean }[] {
  const seen = new Set<string>()
  const hints: { id: string; text: string; can_accept: boolean }[] = []
  for (const reference of refs_in_module) {
    if (seen.has(reference.id)) continue
    seen.add(reference.id)
    const info = ref_info[reference.id]
    if (!info) continue
    if (info.deleted) hints.push({ id: reference.id, text: `Profil „${info.name}“ wurde gelöscht.`, can_accept: false })
    else if (info.current_revision > reference.revision) hints.push({ id: reference.id, text: `Profil „${info.name}“ wurde geändert.`, can_accept: true })
  }
  return hints
}

export type RevisionHintAccess = {
  preset_missing?: boolean
  profile_setting: (key: string) => { hidden: boolean; locked: boolean } | null
}

export type ModuleRevisionHint = { kind: 'preset' | 'profile'; id: string; text: string; accept_revision?: number }

/** Report stale or deleted references; only known, visible profile settings can produce hints. */
export function module_revision_hints(
  module: WorkflowModule,
  module_type: ModuleType,
  refs: Readonly<Record<string, ProfileRef>>,
  access: RevisionHintAccess,
): ModuleRevisionHint[] {
  const hints: ModuleRevisionHint[] = []
  const reference = preset_ref(module.settings)
  const preset = module.preset as (NonNullable<WorkflowModule['preset']> & { deleted?: boolean }) | undefined
  if (reference) {
    const matching_preset = preset?.id === reference.id ? preset : undefined
    if (access.preset_missing || matching_preset?.deleted) {
      const name = matching_preset?.deleted ? matching_preset.name : undefined
      hints.push({ kind: 'preset', id: reference.id, text: name ? `Preset „${name}“ wurde gelöscht.` : 'Preset wurde gelöscht.' })
    } else if (matching_preset?.revision === reference.revision && matching_preset.current_revision > reference.revision) {
      hints.push({ kind: 'preset', id: reference.id, text: `Preset „${matching_preset.name}“ wurde geändert.`, accept_revision: matching_preset.current_revision })
    }
  }
  const visible = new Map<string, ProfileReference>()
  const locked = new Set<string>()
  for (const setting of module_type.settings) {
    const display = access.profile_setting(setting.key)
    if (!display) continue
    for (const profile of _setting_profile_refs(setting, module.settings)) {
      if (display.locked) locked.add(profile.id)
      if (!display.hidden && (visible.get(profile.id)?.revision ?? Infinity) > profile.revision) visible.set(profile.id, profile)
    }
  }
  for (const { id, text, can_accept } of profile_hints([...visible.values()], refs)) {
    const accept_revision = can_accept && !locked.has(id) ? refs[id].current_revision : undefined
    hints.push({ kind: 'profile', id, text, accept_revision })
  }
  return hints
}
