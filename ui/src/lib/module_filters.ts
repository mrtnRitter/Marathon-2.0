export type ModuleFilter = 'all' | 'own' | 'shared_with_me' | 'shared_by_me'

export interface ModuleEntryMatch {
  owner_id: string | null
  shared: boolean
}

export interface ModuleFilterUser {
  id: string
  is_admin: boolean
}

export type ModuleFilterCounts = Record<ModuleFilter, number>

const filters: ModuleFilter[] = ['all', 'own', 'shared_with_me', 'shared_by_me']

/** Prefer the owner's display name, then email, then the Server label. */
export function owner_label(owner: { display_name?: string | null; email?: string | null } | null | undefined): string {
  return owner?.display_name || owner?.email || 'Server'
}

/** Match a preset or profile against one of the module page filters. */
export function module_entry_matches(entry: ModuleEntryMatch, filter: ModuleFilter, me: ModuleFilterUser): boolean {
  if (filter === 'all') return true
  const is_own = entry.owner_id === me.id || (me.is_admin && entry.owner_id === null)
  if (filter === 'own') return is_own
  if (filter === 'shared_with_me') return !is_own && (!me.is_admin || entry.shared)
  return is_own && entry.shared
}

/** Check whether a module has any preset or profile visible under a filter. */
export function module_has_visible_entries(
  preset_entries: readonly ModuleEntryMatch[],
  profile_entries: readonly ModuleEntryMatch[],
  filter: ModuleFilter,
  me: ModuleFilterUser,
): boolean {
  return [...preset_entries, ...profile_entries].some(entry => module_entry_matches(entry, filter, me))
}

/** Count presets and profiles matching each module page filter. */
export function module_filter_counts(entries: readonly ModuleEntryMatch[], me: ModuleFilterUser): ModuleFilterCounts {
  return Object.fromEntries(filters.map(filter => [
    filter,
    filter === 'all' ? entries.length : entries.filter(entry => module_entry_matches(entry, filter, me)).length,
  ])) as ModuleFilterCounts
}
