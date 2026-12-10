export const palette_collapsed_key = 'marathon.palette.collapsed'

export function parse_collapsed(raw: string | null): string[] {
  if (raw === null) return []

  try {
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return [...new Set(parsed.filter((value): value is string => typeof value === 'string'))]
  } catch {
    return []
  }
}

export function toggle_category(collapsed: string[], category: string): string[] {
  return collapsed.includes(category)
    ? collapsed.filter(item => item !== category)
    : [...collapsed, category]
}

export function is_category_open(collapsed: string[], category: string, search_term: string): boolean {
  return search_term.trim() !== '' || !collapsed.includes(category)
}
