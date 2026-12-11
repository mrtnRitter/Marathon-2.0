import type { PathMapping } from '../data/types'

export function uses_path_mappings(platform: string): boolean {
  return platform !== 'Windows'
}

export function clean_path_mappings(rows: PathMapping[]): PathMapping[] {
  return rows.map(({ share, local }) => ({ share: share.trim(), local: local.trim() }))
    .filter(({ share, local }) => share !== '' || local !== '')
}

export function path_mappings_changed(before: PathMapping[], after: PathMapping[]): boolean {
  return JSON.stringify(clean_path_mappings(before)) !== JSON.stringify(clean_path_mappings(after))
}

export function platform_label(platform: string): string {
  return platform || 'unbekannt'
}

export function update_path_mapping(rows: PathMapping[], index: number, field: 'share' | 'local', value: string): PathMapping[] {
  return rows.map((row, row_index) => row_index === index ? { ...row, [field]: value } : row)
}

export function remove_path_mapping(rows: PathMapping[], index: number): PathMapping[] {
  return rows.filter((_, row_index) => row_index !== index)
}
