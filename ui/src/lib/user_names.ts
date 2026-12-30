export const name_error_text = 'Name: Vor- und Nachname, z. B. Alex Beispiel'
const valid_name = /^\p{L}+(?:[-']\p{L}+)* \p{L}+(?:[-']\p{L}+)*$/u

export function normalize_name(value: string): string {
  return value.normalize('NFC').replace(/[\p{Z}\u0009-\u000d\u001c-\u001f\u0085]+/gu, ' ').trim()
}

export function name_error(value: string): string {
  const normalized = normalize_name(value)
  return [...normalized].length <= 100 && valid_name.test(normalized) ? '' : name_error_text
}

export function name_parts(display_name: string): { first: string; last: string } {
  const parts = normalize_name(display_name).split(' ')
  return { first: parts[0] ?? '', last: parts.slice(1).join(' ') }
}

export function needs_name(user: { display_name: string } | null | undefined): boolean {
  return user != null && user.display_name.trim() === ''
}

export function compare_users(a: { display_name: string; email: string }, b: { display_name: string; email: string }): number {
  const a_empty = a.display_name.trim() === ''
  const b_empty = b.display_name.trim() === ''
  if (a_empty !== b_empty) return a_empty ? 1 : -1
  return a.display_name.localeCompare(b.display_name, 'de', { sensitivity: 'base' })
    || a.email.localeCompare(b.email, 'de', { sensitivity: 'base' })
}
