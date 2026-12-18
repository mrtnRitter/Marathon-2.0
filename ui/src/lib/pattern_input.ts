export type PatternPart = { kind: 'text' | 'placeholder'; text: string; start: number; end: number }
export type EditRange = { start: number; end: number }

/** Parses editable patterns while keeping their original UTF-16 storage offsets. */
export function pattern_parts(value: string): PatternPart[] {
  const placeholder_re = /\{([a-z][a-z0-9_]{0,63})\}/y
  const parts: PatternPart[] = []
  let start = 0
  let index = 0
  function flush_text(end: number) {
    if (start < end) parts.push({ kind: 'text', text: value.slice(start, end), start, end })
  }
  while (index < value.length) {
    const char = value[index]
    const escaped = (char === '{' || char === '}') && value[index + 1] === char
    placeholder_re.lastIndex = index
    const match = !escaped && char === '{' ? placeholder_re.exec(value) : null
    if (!escaped && !match) {
      index += 1
      continue
    }
    flush_text(index)
    const end = index + (match ? match[0].length : 2)
    parts.push({ kind: match ? 'placeholder' : 'text', text: match?.[1] ?? char, start: index, end })
    index = start = end
  }
  flush_text(index)
  return parts
}

/** Returns prefix matches in the supplied order, ignoring case. */
export function match_placeholders(placeholders: readonly string[], prefix: string): string[] {
  const folded = prefix.toLocaleLowerCase('de-DE')
  return placeholders.filter((key) => key.toLocaleLowerCase('de-DE').startsWith(folded))
}

/** Replaces a storage range and returns the storage caret immediately after the new token. */
export function replace_placeholder(value: string, start: number, end: number, key: string): { value: string; caret: number } {
  const token = `{${key}}`
  return { value: value.slice(0, start) + token + value.slice(end), caret: start + token.length }
}

function _storage_offset(parts: readonly PatternPart[], position: number): number {
  let left = 0
  for (const part of parts) {
    const right = left + part.text.length
    if (position <= left) return part.start
    if (position < right) return part.start + position - left
    left = right
  }
  return parts.at(-1)?.end ?? 0
}

/** Maps a storage caret to its visible position, snapping past a compressed segment if needed. */
export function display_offset(parts: readonly PatternPart[], position: number): number {
  let offset = 0
  for (const part of parts) {
    if (position <= part.start) return offset
    if (position < part.end && part.text.length === part.end - part.start) return offset + position - part.start
    offset += part.text.length
  }
  return offset
}

/** Normalizes visible selections; carets snap and partial selections include whole tokens. */
export function atomic_selection(parts: readonly PatternPart[], start: number, end: number, direction?: -1 | 1): EditRange {
  let left = 0
  for (const part of parts) {
    const right = left + part.text.length
    if (part.kind === 'placeholder') {
      if (start === end && left < start && start < right) {
        const edge = (direction ? direction === -1 : start - left < right - start) ? left : right
        return { start: edge, end: edge }
      }
      if (left < start && start < right) start = left
      if (left < end && end < right) end = right
    }
    left = right
  }
  return { start, end }
}

/** Converts a visible edit to storage coordinates without dividing a placeholder. */
export function edit_range(parts: readonly PatternPart[], start: number, end: number): EditRange {
  const selection = atomic_selection(parts, start, end)
  return { start: _storage_offset(parts, selection.start), end: _storage_offset(parts, selection.end) }
}

/** Moves a visible caret one position, jumping across a placeholder in one step. */
export function move_caret(parts: readonly PatternPart[], position: number, direction: -1 | 1): number {
  const length = parts.reduce((total, part) => total + part.text.length, 0)
  const next = Math.max(0, Math.min(length, position + direction))
  return atomic_selection(parts, next, next, direction).start
}
