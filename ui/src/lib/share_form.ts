import type { ObjectType, UserDirectoryEntry } from '../data/types'

export type ShareLevel = 'view' | 'use' | 'edit'
export type ShareFilter = 'all' | ShareLevel | 'history'

const level_labels: Record<ShareLevel, string> = { view: 'Ansicht', use: 'Verwendung', edit: 'Bearbeitung' }

export function share_levels_for(object_type: ObjectType): ShareLevel[] {
  return object_type === 'workflow' ? ['view', 'use', 'edit'] : ['use']
}

export function build_shares(
  all_access: ShareLevel | '',
  user_order: readonly string[],
  user_access: Readonly<Record<string, ShareLevel>>,
  owner_id: string | null,
): { user_id: string | null; access: ShareLevel }[] {
  const shares: { user_id: string | null; access: ShareLevel }[] = []
  if (all_access) shares.push({ user_id: null, access: all_access })
  for (const user_id of user_order) {
    const access = user_access[user_id]
    if (user_id !== owner_id && access) shares.push({ user_id, access })
  }
  return shares
}

export function share_filter_items(
  levels: readonly ShareLevel[],
  user_order: readonly string[],
  user_access: Readonly<Record<string, ShareLevel>>,
  owner_id: string | null,
  history_count: number | null,
): { id: ShareFilter; label: string; color: string; count: number }[] {
  const users = visible_share_users(user_order, user_access, 'all', owner_id)
  const items: { id: ShareFilter; label: string; color: string; count: number }[] = [
    { id: 'all' as const, label: 'Alle', color: 'var(--text-muted)', count: users.length },
    ...levels.map(level => ({
      id: level,
      label: level_labels[level],
      color: 'var(--accent)',
      count: users.filter(user_id => user_access[user_id] === level).length,
    })),
  ]
  if (history_count !== null) items.push({ id: 'history', label: 'Verlauf', color: 'var(--text-muted)', count: history_count })
  return items
}

export function visible_share_users(
  user_order: readonly string[],
  user_access: Readonly<Record<string, ShareLevel>>,
  filter: ShareFilter,
  owner_id: string | null,
): string[] {
  if (filter === 'history') return []
  return user_order.filter(user_id =>
    user_id !== owner_id && Boolean(user_access[user_id])
      && (filter === 'all' || user_access[user_id] === filter),
  )
}

export function suggest_users(
  directory: readonly UserDirectoryEntry[],
  query: string,
  excluded_ids: ReadonlySet<string>,
  limit = 8,
): UserDirectoryEntry[] {
  const normalized_query = query.trim().toLowerCase()
  if (!normalized_query || limit <= 0) return []
  return directory.filter(user =>
    !excluded_ids.has(user.id)
      && (user.display_name.toLowerCase().includes(normalized_query)
        || user.email.toLowerCase().includes(normalized_query)),
  ).slice(0, limit)
}

export function cycle_index(index: number, length: number, backwards: boolean): number {
  if (length <= 0) return -1
  if (index < 0) return backwards ? length - 1 : 0
  return (index + (backwards ? length - 1 : 1)) % length
}

export function added_level(filter: ShareFilter, levels: readonly ShareLevel[]): ShareLevel {
  return levels.includes(filter as ShareLevel) ? filter as ShareLevel : levels[0] ?? 'view'
}

export interface ShareSaveApi {
  set_owner(user_id: string | null): Promise<unknown>
  set_shares(shares: { user_id: string | null; access: ShareLevel }[]): Promise<unknown>
}

export async function save_share_changes(
  api: ShareSaveApi,
  change: {
    change_owner: boolean
    owner_id: string | null
    shares: { user_id: string | null; access: ShareLevel }[]
  },
): Promise<void> {
  if (change.change_owner) await api.set_owner(change.owner_id)
  await api.set_shares(change.shares)
}
