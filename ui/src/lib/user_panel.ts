import type { UserChanges } from '../data/types'
// @ts-expect-error Direct Node tests need the TypeScript file extension.
import { name_error, normalize_name } from './user_names.ts'

export const test_dummy_id = 'test-dummy'

export function name_locked(user: { id: string; protected: boolean }): boolean {
  return user.protected || user.id === test_dummy_id
}

export function email_locked(user: { id: string }): boolean {
  return user.id === test_dummy_id
}

export function panel_title(user: { protected: boolean; display_name: string; email: string }): string {
  if (user.protected) return 'Server'
  return user.display_name.trim() || user.email
}

export function user_changes(
  user: { id: string; protected: boolean; display_name: string; email: string },
  name: string,
  email: string,
): UserChanges {
  const changes: UserChanges = {}
  const trimmed_email = email.trim()
  if (!name_locked(user)) {
    const normalized_name = normalize_name(name)
    if (normalized_name !== normalize_name(user.display_name)) changes.name = normalized_name
  }
  if (!email_locked(user) && trimmed_email.toLowerCase() !== user.email.trim().toLowerCase()) changes.email = trimmed_email
  return changes
}

export function can_save_user(
  user: { id: string; protected: boolean; display_name: string; email: string },
  name: string,
  email: string,
  busy: boolean,
): boolean {
  if (busy) return false
  const changes = user_changes(user, name, email)
  if (Object.keys(changes).length === 0) return false
  if (!name_locked(user) && name_error(name) !== '') return false
  return user.protected || email.trim() !== ''
}

export function last_active_text(iso: string, now = Date.now()): string {
  const timestamp = Date.parse(iso)
  const elapsed_ms = Number.isFinite(timestamp) ? Math.max(0, now - timestamp) : 0
  const minutes = Math.floor(elapsed_ms / 60_000)
  if (minutes < 5) return 'gerade aktiv'
  if (minutes < 60) return `vor ${minutes} Min aktiv`

  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `vor ${hours} ${hours === 1 ? 'Stunde' : 'Stunden'} aktiv`

  const days = Math.floor(hours / 24)
  if (days < 7) return `vor ${days} ${days === 1 ? 'Tag' : 'Tagen'} aktiv`
  if (days < 30) {
    const weeks = Math.floor(days / 7)
    return `vor ${weeks} ${weeks === 1 ? 'Woche' : 'Wochen'} aktiv`
  }

  const months = Math.floor(days / 30)
  return `vor ${months} ${months === 1 ? 'Monat' : 'Monaten'} aktiv`
}

export function toggle_id(ids: readonly string[], id: string): string[] {
  return ids.includes(id) ? ids.filter(current_id => current_id !== id) : [...ids, id]
}

export function toggle_all(ids: readonly string[], all_ids: readonly string[]): string[] {
  return all_ids.length > 0 && all_ids.every(id => ids.includes(id)) ? [] : [...all_ids]
}
