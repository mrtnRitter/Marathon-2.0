import type { BrowserEntry, SortDirection, SortKey } from './file_browser'
// @ts-expect-error The Node test runner requires an explicit TypeScript extension.
import { format_datetime, format_size } from './format.ts'

export const row_height = 28
export const list_column_width = 260

export function rows_per_column(height: number): number {
  return Math.max(1, Math.floor(height / row_height))
}

export function column_count(count: number, rows: number): number {
  return count === 0 ? 0 : Math.ceil(count / rows)
}

export function column_entries<T>(entries: T[], column: number, rows: number): T[] {
  return entries.slice(column * rows, (column + 1) * rows)
}

export function next_sort(key: SortKey, direction: SortDirection, clicked: SortKey): { key: SortKey; direction: SortDirection } {
  return clicked === key
    ? { key, direction: direction === 'asc' ? 'desc' : 'asc' }
    : { key: clicked, direction: 'asc' }
}

export function type_label(entry: Pick<BrowserEntry, 'is_dir' | 'ext'>): string {
  if (entry.is_dir) return 'Ordner'
  return entry.ext ? `${entry.ext.replace(/^\./, '').toLocaleUpperCase('de-DE')}-Datei` : 'Datei'
}

export function size_label(entry: Pick<BrowserEntry, 'is_dir' | 'size'>): string {
  return entry.is_dir || entry.size === null ? '' : format_size(entry.size)
}

export function date_label(entry: Pick<BrowserEntry, 'modified_at'>): string {
  return entry.modified_at === null ? '' : format_datetime(entry.modified_at)
}
