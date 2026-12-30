import type { UserChanges } from '../data/types'
// @ts-expect-error Direct Node tests need the TypeScript file extension.
import { name_error, normalize_name } from './user_names.ts'

export const test_dummy_id = 'test-dummy'

export function user_locked(user: { id: string; protected: boolean }): boolean {
  return user.protected || user.id === test_dummy_id
}

export function panel_title(user: { protected: boolean; display_name: string; email: string }): string {
  if (user.protected) return 'Server'
  return user.display_name.trim() || user.email
}

export function user_changes(user: { display_name: string; email: string }, name: string, email: string): UserChanges {
  const changes: UserChanges = {}
  const normalized_name = normalize_name(name)
  const trimmed_email = email.trim()
  if (normalized_name !== normalize_name(user.display_name)) changes.name = normalized_name
  if (trimmed_email.toLowerCase() !== user.email.trim().toLowerCase()) changes.email = trimmed_email
  return changes
}

export function can_save_user(user: { id: string; protected: boolean; display_name: string; email: string }, name: string, email: string, busy: boolean): boolean {
  return !user_locked(user) && !busy && Object.keys(user_changes(user, name, email)).length > 0 && name_error(name) === '' && email.trim() !== ''
}

export function toggle_id(ids: readonly string[], id: string): string[] {
  return ids.includes(id) ? ids.filter(current_id => current_id !== id) : [...ids, id]
}

export function toggle_all(ids: readonly string[], all_ids: readonly string[]): string[] {
  return all_ids.length > 0 && all_ids.every(id => ids.includes(id)) ? [] : [...all_ids]
}
