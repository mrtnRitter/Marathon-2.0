import type { ShareImpact } from '../data/api'
import type { AccessShare, AccessShares, ObjectType, UserDirectoryEntry, WorkflowOwner } from '../data/types'

export type ShareLevel = 'view' | 'use' | 'edit'
export type ShareAccessLevel = ShareLevel
export type ShareFilter = 'all' | ShareAccessLevel

export function share_impact_line(entry: ShareImpact['workflow_shares'][number]): string {
  return `„${entry.workflow_name}“ – ${entry.display_name}`
}

type ShareDialogMode = 'manage' | 'blocked'
type ShareInput = { user_id: string | null; access: ShareAccessLevel }

const level_labels: Record<ShareAccessLevel, string> = { view: 'Ansicht', use: 'Verwendung', edit: 'Bearbeitung' }

export function share_levels_for(object_type: 'preset' | 'profile'): 'use'[]
export function share_levels_for(object_type: 'workflow'): ShareLevel[]
export function share_levels_for(object_type: ObjectType): ShareLevel[]
export function share_levels_for(object_type: ObjectType): ShareAccessLevel[] {
  return object_type === 'workflow' ? ['view', 'use', 'edit'] : ['use']
}

export interface MergedShare {
  user_id: string | null
  email: string
  display_name: string
  access: 'use' | 'mixed'
}

/** Combine grants by recipient, marking partial or differing access as mixed. */
export function merge_share_lists(lists: AccessShares[]): MergedShare[] {
  const merged = new Map<string | null, { share: AccessShare; accesses: AccessShare['access'][] }>()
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
      ? accesses[0] as 'use'
      : 'mixed') as MergedShare['access'],
  })).sort((left, right) => left.user_id === null ? -1 : right.user_id === null ? 1 : left.email.localeCompare(right.email))
}

/** Remove one recipient row without affecting the other grants. */
export function remove_merged_share(shares: readonly MergedShare[], user_id: string | null): MergedShare[] {
  return shares.filter(share => share.user_id !== user_id)
}

/** Return only the batched grant changes represented by the edited rows. */
export function share_delta(
  initial: MergedShare[],
  edited: { user_id: string | null; access: 'use' | 'mixed' }[],
): { set: { user_id: string | null; access: 'use' }[]; remove: (string | null)[] } {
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


/** Return whether the batch share draft differs from its loaded grants or owner. */
export function share_changed(
  initial: MergedShare[],
  edited: { user_id: string | null; access: 'use' | 'mixed' }[],
  owner_changed: boolean,
): boolean {
  const delta = share_delta(initial, edited)
  return owner_changed || delta.set.length > 0 || delta.remove.length > 0
}

/** Resolve the dialog mode for preset and profile responses; only owners and admins reach the dialog. */
export function share_dialog_mode(response: Pick<AccessShares, 'share_blocked'>, is_admin: boolean): ShareDialogMode {
  return response.share_blocked && !is_admin ? 'blocked' : 'manage'
}

export interface OwnerChoice {
  /** Common owner ID, or '' when the entries belong to different users or to "Server". */
  owner_id: string
  mixed: boolean
  /** At least one entry belongs to "Server"; such owners never change. */
  locked: boolean
}

/** Describe the owner selection for one or more presets and profiles. */
export function owner_choice(owners: readonly (WorkflowOwner | null)[]): OwnerChoice {
  const ids = [...new Set(owners.map(owner => owner?.id ?? null))]
  return { owner_id: ids.length === 1 && ids[0] ? ids[0] : '', mixed: ids.length > 1, locked: ids.includes(null) }
}

/** Build editable grants in list order. */
export function build_shares(
  all_access: ShareAccessLevel | '',
  user_order: readonly string[],
  user_access: Readonly<Record<string, ShareAccessLevel>>,
  owner_id: string | null,
): ShareInput[] {
  const shares: ShareInput[] = []
  if (all_access) shares.push({ user_id: null, access: all_access })
  for (const user_id of user_order) {
    const access = user_access[user_id]
    if (user_id !== owner_id && access) shares.push({ user_id, access })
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
  const normalized_query = query.trim().toLocaleLowerCase('de')
  if (!normalized_query || limit <= 0) return []

  const ranked: { user: UserDirectoryEntry; rank: number; index: number }[] = []
  directory.forEach((user, index) => {
    if (excluded_ids.has(user.id)) return

    const normalized_name = user.display_name.trim().replace(/\s+/g, ' ').toLocaleLowerCase('de')
    const [first_name = '', ...last_name_parts] = normalized_name.split(' ')
    const last_name = last_name_parts.join(' ')
    const email = user.email.toLocaleLowerCase('de')
    const rank = first_name.startsWith(normalized_query) ? 0
      : last_name.startsWith(normalized_query) ? 1
        : email.startsWith(normalized_query) ? 2 : -1
    if (rank >= 0) ranked.push({ user, rank, index })
  })

  return ranked.sort((left, right) => left.rank - right.rank || left.index - right.index)
    .slice(0, limit)
    .map(({ user }) => user)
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
