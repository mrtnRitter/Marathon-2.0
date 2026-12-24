import type { AccessShare, AccessShares, ObjectType, ShareAccess, UserDirectoryEntry } from '../data/types'

export type ShareLevel = 'view' | 'use' | 'edit'
export type ShareAccessLevel = ShareLevel | 'reshare'
export type ShareFilter = 'all' | ShareAccessLevel

type ShareDialogMode = 'manage' | 'reshare' | 'blocked'
type ShareInput = { user_id: string | null; access: ShareAccessLevel }

const level_labels: Record<ShareAccessLevel, string> = { view: 'Ansicht', use: 'Verwendung', edit: 'Bearbeitung', reshare: 'Weitergabe' }

export function share_levels_for(object_type: 'preset' | 'profile'): ('use' | 'reshare')[]
export function share_levels_for(object_type: 'workflow'): ShareLevel[]
export function share_levels_for(object_type: ObjectType): ShareLevel[]
export function share_levels_for(object_type: ObjectType): ShareAccessLevel[] {
  return object_type === 'workflow' ? ['view', 'use', 'edit'] : ['use', 'reshare']
}

export interface MergedShare {
  user_id: string | null
  email: string
  display_name: string
  access: 'use' | 'reshare' | 'mixed'
  count: number
}

/** Combine grants by recipient, marking partial or differing access as mixed. */
export function merge_share_lists(lists: AccessShares<ShareAccess>[]): MergedShare[] {
  const merged = new Map<string | null, { share: AccessShare<ShareAccess>; accesses: ShareAccess[] }>()
  for (const list of lists) {
    const seen = new Set<string | null>()
    for (const share of list.shares) {
      if (seen.has(share.user_id)) continue
      seen.add(share.user_id)
      const entry = merged.get(share.user_id)
      if (entry) entry.accesses.push(share.access)
      else merged.set(share.user_id, { share, accesses: [share.access] })
    }
  }
  return [...merged.values()].map(({ share, accesses }) => ({
    user_id: share.user_id,
    email: share.email,
    display_name: share.display_name,
    access: (accesses.length === lists.length && accesses.every(access => access === accesses[0])
      ? accesses[0] as 'use' | 'reshare'
      : 'mixed') as MergedShare['access'],
    count: accesses.length,
  })).sort((left, right) => left.user_id === null ? -1 : right.user_id === null ? 1 : left.email.localeCompare(right.email))
}

/** Remove one recipient row without affecting the other grants. */
export function remove_merged_share(shares: readonly MergedShare[], user_id: string | null): MergedShare[] {
  return shares.filter(share => share.user_id !== user_id)
}

/** Build the preset/profile filter tabs from the currently edited recipient rows. */
export function merged_share_filter_items(
  shares: readonly MergedShare[],
): { id: 'all' | 'use' | 'reshare'; label: string; color: string; count: number }[] {
  return [
    { id: 'all', label: 'Alle', color: 'var(--text-muted)', count: shares.length },
    { id: 'use', label: 'Verwendung', color: 'var(--accent)', count: shares.filter(share => share.access === 'use').length },
    { id: 'reshare', label: 'Weitergabe', color: 'var(--accent)', count: shares.filter(share => share.access === 'reshare').length },
  ]
}

/** Filter merged shares; mixed access is visible only in the all tab. */
export function filter_merged_shares(
  shares: readonly MergedShare[],
  filter: 'all' | 'use' | 'reshare',
): MergedShare[] {
  return filter === 'all' ? [...shares] : shares.filter(share => share.access === filter)
}

/** Return only the batched grant changes represented by the edited rows. */
export function share_delta(
  initial: MergedShare[],
  edited: { user_id: string | null; access: 'use' | 'reshare' | 'mixed' }[],
): { set: { user_id: string | null; access: 'use' | 'reshare' }[]; remove: (string | null)[] } {
  const original = new Map(initial.map(share => [share.user_id, share]))
  const current_ids = new Set(edited.map(share => share.user_id))
  const set = edited.flatMap(share => {
    const previous = original.get(share.user_id)
    return share.access !== 'mixed' && (!previous || previous.access !== share.access)
      ? [{ user_id: share.user_id, access: share.access }]
      : []
  })
  const remove = initial.filter(share => !current_ids.has(share.user_id)).map(share => share.user_id)
  return { set, remove }
}

/** Format the number of entries that currently grant access. */
export function mixed_share_label(count: number, total: number): string | null {
  return count < total ? `in ${count} von ${total} Einträgen` : null
}

/** Resolve the dialog mode for preset and profile responses. */
export function share_dialog_mode(response: Pick<AccessShares, 'can_manage' | 'share_blocked'>, is_admin: boolean): ShareDialogMode {
  if (response.share_blocked && response.can_manage && !is_admin) return 'blocked'
  return response.can_manage ? 'manage' : 'reshare'
}

/** Format the grantor subtitle for an individual share. */
export function granted_by_label(granted_by: AccessShare['granted_by']): string {
  return granted_by ? `weitergegeben von ${granted_by.display_name || granted_by.email}` : ''
}

/** Build editable grants in list order, scoped to individual use grants when resharing. */
export function build_shares(
  all_access: ShareAccessLevel | '',
  user_order: readonly string[],
  user_access: Readonly<Record<string, ShareAccessLevel>>,
  owner_id: string | null,
  mode: Exclude<ShareDialogMode, 'blocked'> = 'manage',
): ShareInput[] {
  const shares: ShareInput[] = []
  if (mode === 'manage' && all_access) shares.push({ user_id: null, access: all_access })
  for (const user_id of user_order) {
    const access = user_access[user_id]
    if (user_id !== owner_id && access) shares.push({ user_id, access: mode === 'reshare' ? 'use' : access })
  }
  return shares
}

export function share_filter_visible(levels: readonly ShareAccessLevel[]): boolean {
  return levels.length > 1
}

export function share_filter_items(
  levels: readonly ShareAccessLevel[],
  user_order: readonly string[],
  user_access: Readonly<Record<string, ShareAccessLevel>>,
  owner_id: string | null,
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
  return items
}

export function visible_share_users(
  user_order: readonly string[],
  user_access: Readonly<Record<string, ShareAccessLevel>>,
  filter: ShareFilter,
  owner_id: string | null,
): string[] {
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

export function added_level<T extends ShareAccessLevel>(filter: ShareFilter, levels: readonly T[]): T {
  return (levels.includes(filter as T) ? filter : levels[0] ?? 'view') as T
}

export interface ShareSaveApi {
  set_owner(user_id: string | null): Promise<unknown>
  set_shares(shares: ShareInput[]): Promise<unknown>
}

export async function save_share_changes(
  api: ShareSaveApi,
  change: {
    change_owner: boolean
    owner_id: string | null
    shares: ShareInput[]
  },
): Promise<void> {
  if (change.change_owner) await api.set_owner(change.owner_id)
  await api.set_shares(change.shares)
}
