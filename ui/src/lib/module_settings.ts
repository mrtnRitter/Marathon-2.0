import type { FieldSpec, FieldValue, ModuleSettingColumn, ModuleType, Profile, RowValue } from '../data/types'
// @ts-expect-error Native Node tests require the explicit TypeScript extension.
import { to_path_ref } from './path_ref.ts'
// @ts-expect-error Native Node tests require the explicit TypeScript extension.
import { pattern_parts } from './pattern_input.ts'

export function parse_extensions(raw: string): { values: string[]; invalid: string | null } {
  const values: string[] = []
  const seen = new Set<string>()
  let invalid: string | null = null
  for (const entry of raw.split(',').map(value => value.trim()).filter(Boolean)) {
    const extension = (entry.startsWith('.') ? entry : `.${entry}`).toLowerCase()
    if (extension === '.' || /\s|[\/\\:*?"<>|]/.test(extension)) {
      invalid ??= entry
      continue
    }
    if (!seen.has(extension)) {
      seen.add(extension)
      values.push(extension)
    }
  }
  return { values, invalid }
}

export function validate_path(raw: string): string | null {
  const path = raw.trim()
  if (!path) return 'Ordner fehlt'
  if (path.startsWith('\\\\')) return /^\\\\[^\\/]+[\\/][^\\/]+/.test(path)
    ? null
    : "Netzpfad braucht Server und Freigabe: \\\\server\\freigabe"
  if (/^[A-Za-z]:[\\/]/.test(path) || path.startsWith('/')) return null
  return "Pfad muss absolut sein, z. B. D:\\Ingest oder \\\\server\\freigabe"
}

function _validate_priolist(value: unknown): string | null {
  if (!Array.isArray(value)) return 'Liste erwartet'
  const seen = new Set<string>()
  for (const [index, entry] of value.entries()) {
    if (typeof entry !== 'object' || entry === null || Array.isArray(entry)) return `Eintrag ${index + 1}: Name fehlt`
    const name = (entry as Record<string, unknown>).name
    if (typeof name !== 'string' || !name.trim()) return `Eintrag ${index + 1}: Name fehlt`
    const metadata = (entry as Record<string, unknown>).metadata
    if (metadata !== undefined && (metadata === null || typeof metadata !== 'object' || Array.isArray(metadata))) {
      return `Eintrag ${index + 1}: Metadaten ungültig`
    }
    const normalized_name = name.trim().toLowerCase()
    if (seen.has(normalized_name)) return `Eintrag ${index + 1}: Name doppelt: ${name.trim()}`
    seen.add(normalized_name)
  }
  return null
}

/** Initialize a block row from the column defaults and an externally generated ID. */
export function new_block_row(setting: FieldSpec, row_id: string): RowValue {
  const columns = (setting.columns ?? []).filter(column => !setting.row_id || column.key !== 'id')
  const row = Object.fromEntries(columns.map(column => [column.key, column.default ?? (
    column.type === 'profile' ? null : column.type === 'select' ? column.options?.[0] ?? '' : ''
  )])) as RowValue
  return setting.row_id ? { ...row, id: row_id } : row
}

/** Move one block without changing its identifier or mutating the source list. */
export function move_block_row(rows: RowValue[], index: number, direction: -1 | 1): RowValue[] {
  const destination = index + direction
  if (!Number.isInteger(index) || index < 0 || index >= rows.length || destination < 0 || destination >= rows.length) return rows
  const next = [...rows]
  next[index] = rows[destination]
  next[destination] = rows[index]
  return next
}

/** Keep a custom output name, but replace an empty or inherited name on profile selection. */
export function rename_block_for_profile(original: RowValue, updated: RowValue, profile: Pick<Profile, 'name'> | null, previous_name?: string): RowValue {
  const name = original.name
  return profile && (typeof name !== 'string' || !name.trim() || name === previous_name)
    ? { ...updated, name: profile.name }
    : updated
}

/** Check if a required block cell is empty, including paths stored as objects. */
export function required_block_cell_missing(column: ModuleSettingColumn, value: unknown): boolean {
  if (!column.required) return false
  if (column.type === 'path') return !to_path_ref(value).path.trim()
  return value == null || (typeof value === 'string' && !value.trim())
}

function _output_pattern_error(value: string, filename: boolean): string | undefined {
  let filename_error: string | undefined
  let removed_placeholder = false
  for (const part of pattern_parts(value)) {
    if (part.kind === 'placeholder') {
      removed_placeholder ||= part.text === 'rendition'
      continue
    }
    // Escaped braces are decoded to one character by the pattern editor.
    if (part.text.length === part.end - part.start) {
      const brace = part.text.search(/[{}]/)
      if (brace >= 0) return `Muster: ungültige Klammer an Stelle ${Array.from(value.slice(0, part.start + brace)).length + 1}`
    }
    if (filename && !filename_error) {
      const character = [...part.text].find(char => char.charCodeAt(0) < 32 || '<>:"/\\|?*'.includes(char))
      if (character) filename_error = character.charCodeAt(0) < 32 ? 'Steuerzeichen nicht erlaubt' : `Ungültiges Zeichen: ${character}`
    }
  }
  return removed_placeholder ? 'Muster: Wert fehlt für „rendition“' : filename_error
}

/** Return the same field and row feedback for the output list and detail page. */
export function output_row_errors(setting: FieldSpec, row: RowValue, index: number, setting_error?: string | null,
  path_error?: (row_index: number, column_key: string, path: string) => string | undefined,
): { fields: Record<string, string>; row: string | undefined } {
  const fields: Record<string, string> = {}
  for (const column of setting.columns ?? []) {
    if (setting.row_id && column.key === 'id') continue
    const cell = row[column.key]
    const path = column.type === 'path' ? to_path_ref(cell).path : undefined
    const value = path ?? (typeof cell === 'string' ? cell : '')
    const message = required_block_cell_missing(column, cell) ? `${column.label} fehlt`
      : (column.pattern ? _output_pattern_error(value, column.type === 'text') : undefined)
        ?? (path === undefined ? undefined : path_error?.(index, column.key, path))
    if (message) fields[column.key] = message
  }
  const prefix = `Ausgang ${index + 1}: `
  const message = setting_error?.startsWith(prefix) ? setting_error.slice(prefix.length) : undefined
  return { fields, row: message && !Object.values(fields).includes(message) ? message : undefined }
}

/** Limit the form wait to 15 seconds even if the request ignores its abort signal. */
export async function run_block_profile_request<T>(request: (signal: AbortSignal) => Promise<T>, signal: AbortSignal): Promise<T | null> {
  if (signal.aborted) return null
  const controller = new AbortController()
  let stop: (result: null) => void = () => {}
  const stopped = new Promise<null>(resolve => { stop = resolve })
  const on_abort = () => {
    stop(null)
    controller.abort()
  }
  signal.addEventListener('abort', on_abort, { once: true })
  let timer: ReturnType<typeof setTimeout> | undefined
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(new Error('Zeitlimit beim Anlegen des Profils erreicht.'))
      controller.abort()
    }, 15_000)
  })
  try {
    const result = await Promise.race([request(controller.signal), stopped, deadline])
    return signal.aborted ? null : result
  } catch (error) {
    if (signal.aborted) return null
    throw error
  } finally {
    clearTimeout(timer)
    signal.removeEventListener('abort', on_abort)
  }
}

export function setting_errors(module_type: ModuleType, settings: Record<string, FieldValue>, focus_key?: string | null, check_required_blocks = false): Record<string, string> {
  const errors: Record<string, string> = {}
  const extension_values = new Map<string, string[]>()
  for (const spec of module_type.settings) {
    const value = settings[spec.key] ?? spec.default
    if (spec.type === 'rows') {
      const rows = settings[spec.key] === undefined ? spec.default : settings[spec.key]
      if (!Array.isArray(rows)) {
        errors[spec.key] = 'Liste erwartet'
        continue
      }
      if (spec.layout === 'blocks' && check_required_blocks) {
        if ((spec.required && rows.length === 0) || rows.length > 8) {
          errors[spec.key] = '1 bis 8 Ausgänge'
        } else {
          for (const [index, row] of rows.entries()) {
            const missing = spec.columns?.find(column => required_block_cell_missing(column, (row as RowValue | null)?.[column.key]))
            if (!missing) continue
            errors[spec.key] = `Ausgang ${index + 1}: ${missing.label} fehlt`
            break
          }
        }
        continue
      }
      for (const [row_index, row] of rows.entries()) {
        const row_value = typeof row === 'object' && row !== null && !Array.isArray(row)
          ? row as Record<string, unknown>
          : {}
        for (const column of spec.columns ?? []) {
          const cell = row_value[column.key]
          if (column.type === 'text' && (typeof cell !== 'string' || !cell.trim())) {
            errors[spec.key] = `Eintrag ${row_index + 1}: ${column.label} fehlt`
            break
          }
          if (column.type === 'select' && (typeof cell !== 'string' || !column.options?.includes(cell))) {
            errors[spec.key] = `Eintrag ${row_index + 1}: ${column.label} ungültig`
            break
          }
        }
        if (errors[spec.key]) break
      }
    } else if (spec.type === 'priolist') {
      const raw_value: unknown = settings[spec.key] === undefined ? spec.default : settings[spec.key]
      const error = _validate_priolist(raw_value)
      if (error) errors[spec.key] = error
    } else if (spec.type === 'number') {
      const number = Number(value)
      if (value === '' || !Number.isFinite(number)) errors[spec.key] = 'Zahl erwartet'
      else if (spec.min !== undefined && number < spec.min) errors[spec.key] = `Mindestens ${spec.min}${spec.unit ? ` ${spec.unit}` : ''}`
      else if (spec.max !== undefined && number > spec.max) errors[spec.key] = `Höchstens ${spec.max}${spec.unit ? ` ${spec.unit}` : ''}`
    } else if (spec.type === 'path') {
      const error = validate_path(to_path_ref(value).path)
      if (error) errors[spec.key] = error
    } else if (spec.type === 'extensions') {
      const parsed = parse_extensions(String(value ?? ''))
      extension_values.set(spec.key, parsed.values)
      if (parsed.invalid !== null) errors[spec.key] = `Ungültige Endung: ${parsed.invalid}`
    }
  }

  const settings_by_key = new Map(module_type.settings.map(spec => [spec.key, spec]))
  const checked_pairs = new Set<string>()
  for (let index = 0; index < module_type.settings.length; index += 1) {
    const spec = module_type.settings[index]
    if (spec.type !== 'extensions' || !spec.exclusive_with) continue
    const other = settings_by_key.get(spec.exclusive_with)
    if (other?.type !== 'extensions') continue
    const pair = JSON.stringify([spec.key, other.key].sort())
    if (checked_pairs.has(pair)) continue
    checked_pairs.add(pair)
    if (errors[spec.key] || errors[other.key]) continue
    const spec_values = extension_values.get(spec.key) ?? []
    const other_values = new Set(extension_values.get(other.key) ?? [])
    if (!spec_values.some(value => other_values.has(value))) continue
    const other_index = module_type.settings.findIndex(item => item.key === other.key)
    const marked = focus_key === spec.key || focus_key === other.key
      ? (focus_key === spec.key ? spec : other)
      : (index > other_index ? spec : other)
    const unmarked = marked.key === spec.key ? other : spec
    const marked_values = extension_values.get(marked.key) ?? []
    const unmarked_values = new Set(extension_values.get(unmarked.key) ?? [])
    const conflicts = marked_values.filter(value => unmarked_values.has(value))
    const message = conflicts.length === 1 ? `${conflicts[0]} steht` : `${conflicts.join(', ')} stehen`
    errors[marked.key] = `${message} bereits in der ${unmarked.list_label ?? unmarked.label}`
  }
  return errors
}

export function has_setting_errors(module_type: ModuleType, settings: Record<string, FieldValue>): boolean {
  return Object.keys(setting_errors(module_type, settings, null, true)).length > 0
}

/** Keep schema order within each group, with block settings last. */
export function ordered_module_settings<T extends Pick<FieldSpec, 'layout'>>(settings: readonly T[]): T[] {
  return [...settings.filter(setting => setting.layout !== 'blocks'), ...settings.filter(setting => setting.layout === 'blocks')]
}
