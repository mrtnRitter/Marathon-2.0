import type { Profile, ProfileRef, ProfileReference } from '../data/types'

/** Toggle the selected output, allowing only one open row. */
export function toggle_output(open_id: string | null, row_id: string): string | null {
  return row_id === open_id ? null : row_id
}

/** Keep the open row only while its id is present. */
export function open_output_after_change(open_id: string | null, rows: readonly unknown[]): string | null {
  if (open_id === null) return null
  return rows.some(row => row !== null && typeof row === 'object' && 'id' in row && row.id === open_id)
    ? open_id : null
}

/** Resolve the display name from the available profiles or their references. */
export function output_profile_text(
  reference: ProfileReference | null,
  profiles: readonly Profile[] | undefined,
  refs: Readonly<Record<string, ProfileRef>>,
): { text: string; dim: boolean } {
  if (reference === null) return { text: 'Kein Profil', dim: true }
  const name = profiles?.find(profile => profile.id === reference.id)?.name ?? refs[reference.id]?.name
  return name === undefined ? { text: 'Profil unbekannt', dim: true } : { text: name, dim: false }
}
