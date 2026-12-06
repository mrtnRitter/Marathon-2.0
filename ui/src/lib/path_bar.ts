import type { BrowserEntry, BrowserMode } from './file_browser'

export const suggestion_delay_ms = 150

/** Reports whether an unmodified Ctrl+L or Alt+D shortcut starts path editing. */
export function starts_path_edit(event: { key: string; ctrlKey: boolean; altKey: boolean; metaKey: boolean; shiftKey: boolean }): boolean {
  const key = event.key.toLocaleLowerCase('en-US')
  return !event.metaKey && !event.shiftKey && (
    (key === 'l' && event.ctrlKey && !event.altKey) ||
    (key === 'd' && event.altKey && !event.ctrlKey)
  )
}

/** Moves a suggestion highlight while keeping it within the list bounds. */
export function move_highlight(index: number, count: number, delta: 1 | -1): number {
  if (count <= 0) return -1
  return delta === 1 ? Math.min(index + 1, count - 1) : Math.max(index - 1, -1)
}

/** Returns the text inserted when completing an entry. */
export function completion_text(entry: Pick<BrowserEntry, 'path' | 'is_dir'>): string {
  return entry.is_dir ? `${entry.path}\\` : entry.path
}

export type EnterAction = { kind: 'navigate'; path: string } | { kind: 'choose'; path: string } | null

function _is_selectable(entry: BrowserEntry, mode: BrowserMode, accept_extensions: string[]): boolean {
  if (mode === 'folder') return entry.is_dir
  return !entry.is_dir && (accept_extensions.length === 0 || accept_extensions.some((ext) => ext.toLocaleLowerCase('de-DE') === entry.ext.toLocaleLowerCase('de-DE')))
}

/** Resolves Enter against a highlighted entry, the current listing, or a typed path. */
export function enter_action(input: string, highlighted: BrowserEntry | null, parent_entries: BrowserEntry[], mode: BrowserMode, accept_extensions: string[]): EnterAction {
  if (highlighted !== null) {
    if (highlighted.is_dir) return { kind: 'navigate', path: highlighted.path }
    return mode === 'file' && _is_selectable(highlighted, mode, accept_extensions)
      ? { kind: 'choose', path: highlighted.path }
      : null
  }

  const path = input.trim().replaceAll('/', '\\').replace(/\\+$/, '')
  if (path === '') return null
  const match = parent_entries.find((entry) => entry.path.toLocaleLowerCase('de-DE') === path.toLocaleLowerCase('de-DE'))
  if (match !== undefined) {
    if (match.is_dir) return { kind: 'navigate', path: match.path }
    return mode === 'file' && _is_selectable(match, mode, accept_extensions)
      ? { kind: 'choose', path: match.path }
      : null
  }
  return { kind: 'navigate', path }
}
