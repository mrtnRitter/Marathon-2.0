// @ts-expect-error The Node test runner requires an explicit TypeScript extension.
import { is_selectable, server_for_path } from './file_browser.ts'
import type { BrowserEntry, BrowserMode, FileServer } from './file_browser'

/** Returns the default title for a file or folder picker. */
export function default_title(mode: BrowserMode): string {
  return mode === 'folder' ? 'Ordner wählen' : 'Datei wählen'
}

/** Returns a trimmed initial folder only when it belongs to a configured server. */
export function initial_folder(initial_path: string | undefined, servers: FileServer[]): string | null {
  const path = initial_path?.trim() ?? ''
  return path !== '' && server_for_path(path, servers) !== null ? path : null
}

/** Reports whether an entry should be hidden from the file listing. */
export function is_hidden(entry: BrowserEntry, mode: BrowserMode, accept_extensions: string[]): boolean {
  return mode === 'file' && accept_extensions.length > 0 && !entry.is_dir && !is_selectable(entry, 'file', accept_extensions)
}

/** Reports whether an entry is unavailable for selection in this mode. */
export function is_dimmed(entry: BrowserEntry, mode: BrowserMode, accept_extensions: string[]): boolean {
  return !entry.is_dir && !is_selectable(entry, mode, accept_extensions)
}

/** Returns the file-dialog action for the marked entry, if any. */
export function open_action(marked: BrowserEntry | null, accept_extensions: string[]): 'open' | 'select' | null {
  if (marked === null) return null
  if (marked.is_dir) return 'open'
  return is_selectable(marked, 'file', accept_extensions) ? 'select' : null
}

/** Chooses the most relevant listing status message. */
export function list_message(state: {
  loading: boolean
  error: string | null
  has_listing: boolean
  server_count: number
  entry_count: number
  shown_count: number
}): string | null {
  if (state.loading) return 'Lade …'
  if (state.error !== null) return state.error
  if (!state.has_listing) return state.server_count > 0 ? 'Links einen Dateiserver wählen' : null
  if (state.entry_count === 0) return 'Dieser Ordner ist leer'
  if (state.shown_count === 0) return 'Keine passenden Einträge'
  return null
}

/** Builds the case-insensitive cache key used by the file dialog. */
export function cache_key(path: string): string {
  const normalized = path.replaceAll('/', '\\')
  const without_trailing_separator = normalized.length > 1 ? normalized.replace(/\\+$/, '') : normalized
  return without_trailing_separator.toLocaleLowerCase('de-DE')
}
