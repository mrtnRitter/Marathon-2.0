import type { Profile, ProfileReference } from '../data/types'

// @ts-expect-error Native Node tests require the explicit TypeScript extension.
import { pattern_parts } from './pattern_input.ts'

/** Renders stored placeholders in angle brackets and preserves literal text. */
export function display_pattern(value: string): string {
  return pattern_parts(value).map(({ kind, text }) => kind === 'placeholder' ? `<${text}>` : text).join('')
}

/** Builds the display path without resolving placeholders. */
export function output_path_label(folder: string, name_pattern: string, extension: string | null): string {
  const displayed_folder = display_pattern(folder.trim())
  if (!displayed_folder) return ''
  const sep = displayed_folder.includes('/') && !displayed_folder.includes('\\') ? '/' : '\\'
  const base = displayed_folder.replace(/[\\/]+$/, '')
  const file = display_pattern(name_pattern.trim()) + (extension ? `.${extension.toLowerCase()}` : '')
  return file ? base + sep + file : base
}

/** Gets the output container from the exact profile revision. */
export function pinned_container(
  reference: ProfileReference | null,
  profiles: readonly Profile[] | undefined,
  revisions: Readonly<Record<string, Record<string, unknown>>>,
): string | null {
  if (!reference) return null
  const { id, revision } = reference
  const current = profiles?.find(profile => profile.id === id && profile.revision === revision)
  const container = current ? current.values.container : revisions[`${id}:${revision}`]?.container
  return typeof container === 'string' ? container : null
}

/** Keeps the root and as much of the path suffix as fits. */
export function shorten_path(path: string, fits: (text: string) => boolean): string {
  const sep = path.includes('\\') ? '\\' : '/'
  const prefix = path.startsWith('\\\\') ? '\\\\' : path.startsWith('/') ? '/' : ''
  const parts = path.slice(prefix.length).split(sep)
  const root = prefix + parts.slice(0, 2).join(sep)
  const segments = parts.slice(2)
  if (fits(path) || segments.length < 2) return path
  for (let keep = segments.length - 1; keep >= 1; keep -= 1) {
    const candidate = [root, '...', ...segments.slice(-keep)].join(sep)
    if (fits(candidate)) return candidate
  }
  return [root, '...', segments.at(-1)].join(sep)
}
