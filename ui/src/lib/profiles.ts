import type { FieldValue, ModuleSetting, ModuleSettingColumn, ModuleType, Profile, ProfileKind, ProfileRef, ProfileReference } from '../data/types'

function is_record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function get_path(values: Record<string, unknown>, key: string): unknown {
  return key.split('.').reduce<unknown>((current, part) =>
    is_record(current) ? current[part] : undefined, values)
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

function required_default(field: ModuleSetting): unknown {
  if ((field.type as string) === 'bool' || field.type === 'boolean') return false
  if (field.type === 'select') return field.options?.[0] ?? ''
  return ''
}

export function default_profile_values(kind: ProfileKind): Record<string, unknown> {
  let values: Record<string, unknown> = {}
  for (const field of kind.fields) {
    const value = field.default ?? (field.required ? required_default(field) : undefined)
    if (!field.required && empty_value(value)) continue
    if (value !== undefined) values = set_path(values, field.key, value)
  }
  return values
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

/** Collect the module's profile references once per profile id in settings order. */
export function module_profile_refs(module_type: ModuleType, settings: Record<string, unknown>): ProfileReference[] {
  const references = new Map<string, ProfileReference>()
  for (const setting of module_type.settings) {
    const columns = _profile_columns(setting)
    if (columns.length === 0) continue
    for (const value of _rows_for_setting(settings, setting.key)) {
      if (!is_record(value)) continue
      for (const column of columns) {
        const reference = _profile_reference(value[column.key])
        if (reference && !references.has(reference.id)) references.set(reference.id, reference)
      }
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
