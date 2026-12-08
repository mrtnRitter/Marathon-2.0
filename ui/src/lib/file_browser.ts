import type { MappedDrive } from './path_ref'

export type BrowserEntry = { name: string; path: string; is_dir: boolean; size: number | null; modified_at: string | null; ext: string; unc?: string }
export type FileServer = { name: string; address: string }
export type BrowserMode = 'folder' | 'file'
export type SortKey = 'name' | 'modified_at' | 'ext' | 'size'
export type SortDirection = 'asc' | 'desc'
export type BrowserView = 'list' | 'details'

/** Returns the display label for a browser entry, including its mapped UNC path when present. */
export function entry_label(entry: BrowserEntry): string {
  return entry.unc === undefined ? entry.name : `${entry.name} (${entry.unc})`
}
/** Returns mapped drive roots and their UNC paths from a directory listing. */
export function mapped_drives(entries: BrowserEntry[]): MappedDrive[] {
  return entries
    .filter((entry): entry is BrowserEntry & { unc: string } => entry.unc !== undefined)
    .map(({ name, unc }) => ({ drive: name, unc }))
}

export type IconGroup = 'folder' | 'video' | 'audio' | 'image' | 'document' | 'archive' | 'file'
export type History = { entries: string[]; index: number }
export type PathSource = 'local' | 'server'
export type BrowserSource = { kind: 'server' } | { kind: 'local'; worker_id: string; worker_name: string }

const name_collator = new Intl.Collator('de', { sensitivity: 'base', numeric: true })
const count_format = new Intl.NumberFormat('de-DE')
const view_storage_key = 'marathon.file_dialog.view'

function _normalize_path(path: string): string {
  return path.replaceAll('/', '\\')
}

function _unc_host(path: string): string | null {
  const normalized = _normalize_path(path)
  if (!normalized.startsWith('\\\\')) return null
  const host = normalized.slice(2).split('\\', 1)[0]
  return host || null
}

function _compare_name(left: BrowserEntry, right: BrowserEntry): number {
  return name_collator.compare(left.name, right.name)
}

/** Matches a name with a substring, extension suffix, or whole-name wildcard pattern. */
export function matches_filter(name: string, filter: string): boolean {
  if (filter.trim() === '') return true
  const normalized_name = name.toLocaleLowerCase('de-DE')
  const normalized_filter = filter.toLocaleLowerCase('de-DE')
  if (filter.includes('*') || filter.includes('?')) {
    const pattern = [...normalized_filter].map((character) => {
      if (character === '*') return '[\\s\\S]*'
      if (character === '?') return '[\\s\\S]'
      return character.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    }).join('')
    return new RegExp(`^${pattern}$`, 'u').test(normalized_name)
  }
  if (filter.startsWith('.')) return normalized_name.endsWith(normalized_filter)
  return normalized_name.includes(normalized_filter)
}

/** Returns matching entries in their original order. */
export function filter_entries<T extends { name: string }>(entries: T[], filter: string): T[] {
  return entries.filter(({ name }) => matches_filter(name, filter))
}

/** Returns a sorted copy, keeping directories first and null metadata last. */
export function sort_entries<T extends BrowserEntry>(entries: T[], key: SortKey, direction: SortDirection): T[] {
  const multiplier = direction === 'asc' ? 1 : -1
  return [...entries].sort((left, right) => {
    if (left.is_dir !== right.is_dir) return left.is_dir ? -1 : 1
    if (key === 'name') return multiplier * _compare_name(left, right)

    if (key === 'ext') {
      const ext_result = name_collator.compare(left.ext, right.ext)
      return ext_result === 0 ? _compare_name(left, right) : multiplier * ext_result
    }

    const left_value = left[key]
    const right_value = right[key]
    if (left_value === null || right_value === null) {
      if (left_value === right_value) return _compare_name(left, right)
      return left_value === null ? 1 : -1
    }
    const value_result = left_value < right_value ? -1 : left_value > right_value ? 1 : 0
    return value_result === 0 ? _compare_name(left, right) : multiplier * value_result
  })
}

/** Returns the icon group for an entry based on its directory flag and extension. */
export function icon_group(entry: Pick<BrowserEntry, 'is_dir' | 'ext'>): IconGroup {
  if (entry.is_dir) return 'folder'
  const groups: Record<Exclude<IconGroup, 'folder' | 'file'>, Set<string>> = {
    video: new Set('.mp4 .mov .mxf .avi .mkv .m4v .mpg .mpeg .wmv .webm .mts .m2ts .ts .r3d .braw'.split(' ')),
    audio: new Set('.wav .mp3 .aac .m4a .flac .aif .aiff .ogg .wma .opus'.split(' ')),
    image: new Set('.jpg .jpeg .png .gif .tif .tiff .bmp .webp .heic .dpx .exr .svg .psd'.split(' ')),
    document: new Set('.txt .csv .json .pdf .doc .docx .xls .xlsx .ppt .pptx .rtf .md .xml .odt .ods .odp'.split(' ')),
    archive: new Set('.zip .7z .rar .tar .gz .tgz .bz2 .xz .mbak'.split(' ')),
  }
  const ext = entry.ext.toLocaleLowerCase('de-DE')
  for (const [group, extensions] of Object.entries(groups) as [Exclude<IconGroup, 'folder' | 'file'>, Set<string>][]) {
    if (extensions.has(ext)) return group
  }
  return 'file'
}

/** Returns whether a path is exactly an UNC host root, optionally with a trailing separator. */
export function is_host_root(path: string | null): boolean {
  if (path === null) return false
  return /^\\\\[^\\]+\\?$/.test(_normalize_path(path))
}

/** Returns the parent path, or null when the path has no parent. */
export function parent_path(path: string): string | null {
  const normalized = _normalize_path(path)
  if (normalized === '' || is_host_root(normalized)) return null
  const without_trailing_separator = normalized.endsWith('\\') ? normalized.slice(0, -1) : normalized
  const separator_index = without_trailing_separator.lastIndexOf('\\')
  if (separator_index < 0) return null
  if (separator_index === 2 && /^[A-Za-z]:\\/.test(normalized)) return normalized.slice(0, 3)
  const parent = without_trailing_separator.slice(0, separator_index)
  return parent || (normalized.startsWith('\\') ? '\\' : null)
}

/** Finds the configured file server for a UNC path. */
export function server_for_path(path: string, servers: FileServer[]): FileServer | null {
  const host = _unc_host(path)
  if (host === null) return null
  return servers.find(({ address }) => address.replace(/^\\+|\\+$/g, '').toLocaleLowerCase('de-DE') === host.toLocaleLowerCase('de-DE')) ?? null
}

/** Builds clickable path segments for a UNC path, using a configured server name when available. */
export function path_segments(path: string, servers: FileServer[]): { label: string; path: string }[] {
  const normalized = _normalize_path(path)
  const host = _unc_host(normalized)
  if (host === null) return []
  const segments = normalized.slice(2).split('\\').filter(Boolean)
  if (segments.length === 0) return []
  const host_path = `\\\\${host}`
  const server = server_for_path(host_path, servers)
  const result = [{ label: server?.name ?? host_path, path: host_path }]
  let current_path = host_path
  for (const segment of segments.slice(1)) {
    current_path += `\\${segment}`
    result.push({ label: segment, path: current_path })
  }
  return result
}

/** Identifies a local drive path or a UNC file-server path. */
export function path_input_source(input: string): PathSource | null {
  const normalized = _normalize_path(input.trim())
  if (/^[A-Za-z]:(?:\\|$)/.test(normalized)) return 'local'
  return /^\\\\[^\\]+/.test(normalized) ? 'server' : null
}

/** Builds clickable local path segments from the worker root through its folders. */
export function local_path_segments(path: string, worker_name: string): { label: string; path: string }[] {
  const normalized = _normalize_path(path)
  const result = [{ label: worker_name, path: '' }]
  const drive = normalized.match(/^([A-Za-z]):(?:\\|$)/)
  if (drive === null) return result
  const drive_root = `${drive[1]}:\\`
  result.push({ label: `${drive[1]}:`, path: drive_root })
  let current_path = drive_root
  for (const segment of normalized.slice(3).split('\\').filter(Boolean)) {
    current_path += current_path.endsWith('\\') ? segment : `\\${segment}`
    result.push({ label: segment, path: current_path })
  }
  return result
}

/** Returns the local parent path, using the empty string for the drive list. */
export function local_parent_path(path: string): string | null {
  const normalized = _normalize_path(path)
  if (normalized === '') return null
  if (!/^[A-Za-z]:(?:\\|$)/.test(normalized)) return null
  if (/^[A-Za-z]:\\?$/.test(normalized)) return ''
  const without_trailing_separator = normalized.replace(/\\+$/, '')
  const separator_index = without_trailing_separator.lastIndexOf('\\')
  if (separator_index === 2) return `${normalized.slice(0, 2)}\\`
  return separator_index >= 0 ? without_trailing_separator.slice(0, separator_index) : null
}

/** Returns the parent folder from which path suggestions should be selected. */
export function suggestion_parent(input: string): string | null {
  const normalized = _normalize_path(input)
  if (path_input_source(normalized) === 'local') {
    const separator_index = normalized.lastIndexOf('\\')
    if (/^[A-Za-z]:\\$/.test(normalized) || separator_index < 0) return ''
    if (separator_index === 2) return normalized.slice(0, 3)
    return normalized.slice(0, separator_index) || ''
  }
  const separator_index = normalized.lastIndexOf('\\')
  if (separator_index < 0) return null
  const parent = normalized.slice(0, separator_index)
  return _unc_host(parent) === null ? null : parent.replace(/\\+$/, '')
}

/** Filters parent-folder entries by the typed final path segment, preserving source order. */
export function suggestions<T extends BrowserEntry>(input: string, parent_entries: T[], mode: BrowserMode): T[] {
  const normalized = _normalize_path(input)
  const prefix = normalized.slice(normalized.lastIndexOf('\\') + 1).toLocaleLowerCase('de-DE')
  return parent_entries
    .filter((entry) => (mode === 'file' || entry.is_dir) && entry.name.toLocaleLowerCase('de-DE').startsWith(prefix))
    .slice(0, 20)
}

/** Adds a path to history, discarding any forward entries. */
export function history_push(h: History, path: string): History {
  if (h.index >= 0 && h.entries[h.index] === path) return h
  return { entries: [...h.entries.slice(0, h.index + 1), path], index: h.index + 1 }
}

/** Moves the history index backward when an earlier entry exists. */
export function history_back(h: History): History {
  return h.index > 0 ? { entries: h.entries, index: h.index - 1 } : h
}

/** Moves the history index forward when a later entry exists. */
export function history_forward(h: History): History {
  return h.index >= 0 && h.index < h.entries.length - 1 ? { entries: h.entries, index: h.index + 1 } : h
}

/** Reports whether an earlier history entry exists. */
export function can_go_back(h: History): boolean {
  return h.index > 0
}

/** Reports whether a later history entry exists. */
export function can_go_forward(h: History): boolean {
  return h.index >= 0 && h.index < h.entries.length - 1
}

/** Checks whether an entry can be selected in the current dialog mode. */
export function is_selectable(entry: BrowserEntry, mode: BrowserMode, accept_extensions: string[] = []): boolean {
  if (mode === 'folder') return entry.is_dir
  return !entry.is_dir && (accept_extensions.length === 0 || accept_extensions.some((ext) => ext.toLocaleLowerCase('de-DE') === entry.ext.toLocaleLowerCase('de-DE')))
}

/** Chooses a marked child folder or the current non-host-root folder. */
export function folder_choice(current_path: string | null, marked: BrowserEntry | null): string | null {
  if (marked?.is_dir) return marked.path
  return current_path === null || is_host_root(current_path) ? null : current_path
}

/** Formats visible-entry counts and reports when the listing was truncated. */
export function status_text(shown: number, total: number, truncated: boolean): string[] {
  const shown_text = count_format.format(shown)
  const total_text = count_format.format(total)
  const result = shown === total
    ? [`${shown_text} ${shown === 1 ? 'Eintrag' : 'Einträge'}`]
    : [`${shown_text} von ${total_text} Einträgen`]
  if (truncated) result.push('Nur die ersten 10.000 Einträge angezeigt')
  return result
}

/** Parses the stored view preference, defaulting to the list view. */
export function parse_view(value: string | null): BrowserView {
  return value === 'details' ? 'details' : 'list'
}

export { view_storage_key }
