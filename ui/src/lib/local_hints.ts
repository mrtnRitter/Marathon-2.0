import type { FieldSpec, ModuleSetting, Worker } from '../data/types'
// @ts-ignore Node's native TypeScript loader needs the explicit file extension.
import { to_path_ref, type PathRef } from './path_ref.ts'
// @ts-ignore Node's native TypeScript loader needs the explicit file extension.
import { preset_setting_display } from './presets.ts'

export type DetectedWorker = { worker_id: string; worker_name: string } | null
export type HintWorker = Pick<Worker, 'id' | 'name' | 'online' | 'status' | 'approved' | 'available'>
export type LocalPath = { module_id: string; key: string; label?: string; ref: PathRef }
export type Hint = {
  kind: 'no_client' | 'other_machine' | 'worker_state'
  text: string
  action: null | { kind: 'link'; label: string; href: string } | { kind: 'bind'; label: string; worker_id: string }
}

/** Match the server's key for a path column in a settings row. */
export function row_path_key(setting_key: string, row_index: number, column_key: string): string {
  return `${setting_key}[${row_index}].${column_key}`
}

/** Select settings eligible for folder hints; null means the preset locks are unknown. */
export function visible_local_path_settings(settings: ModuleSetting[], hidden_keys: string[] | null, is_admin: boolean): ModuleSetting[] {
  if (is_admin) return settings
  if (!hidden_keys) return []
  return settings.filter(setting => !preset_setting_display(setting.key, [], hidden_keys, false).hidden)
}

/** Returns configured local paths, preserving module, setting, row and column order. */
export function local_paths(
  modules: { id: string; type_id: string; settings: Record<string, unknown> }[],
  module_types: { id: string; settings: FieldSpec[] }[],
): LocalPath[] {
  const types_by_id = new Map(module_types.map(module_type => [module_type.id, module_type]))
  const paths: LocalPath[] = []

  for (const module of modules) {
    const module_type = types_by_id.get(module.type_id)
    if (!module_type) continue

    for (const field of module_type.settings) {
      if (!Object.hasOwn(module.settings, field.key)) continue
      const value = module.settings[field.key]
      if (field.type === 'path') {
        const ref = to_path_ref(value)
        if (ref.location === 'local') paths.push({ module_id: module.id, key: field.key, ref })
      } else if (field.type === 'rows' && Array.isArray(value)) {
        const columns = field.columns?.filter(column => column.type === 'path') ?? []
        for (const [index, row] of value.entries()) {
          if (row === null || typeof row !== 'object' || Array.isArray(row)) continue
          for (const column of columns) {
            if (!Object.hasOwn(row, column.key)) continue
            const ref = to_path_ref(row[column.key])
            if (ref.location === 'local') paths.push({
              module_id: module.id, key: row_path_key(field.key, index, column.key),
              label: `${field.label} ${index + 1}: ${column.label}`, ref,
            })
          }
        }
      }
    }
  }

  return paths
}

/** Returns the context-specific hint for a path, if one is needed. */
export function path_hint(
  ref: PathRef,
  detected: DetectedWorker | undefined,
  workers: HintWorker[],
  opts: { can_edit: boolean; is_admin: boolean },
): Hint | null {
  if (ref.location === 'network') return null

  const bound_worker = ref.worker_id === null ? undefined : workers.find(worker => worker.id === ref.worker_id)
  if (detected === undefined && !bound_worker) return null
  if (detected === null && (ref.worker_id === null || !bound_worker)) {
    return {
      kind: 'no_client',
      text: 'Für „Dieser Rechner“ brauchst Du den Marathon-Client. Ist er installiert, starte ihn (Tray-Icon).',
      action: { kind: 'link', label: 'Worker-Client herunterladen', href: '/api/v1/client/download' },
    }
  }

  if (detected && detected.worker_id !== ref.worker_id) {
    const text = ref.worker_id === null
      ? 'Für diesen Pfad ist kein Rechner gewählt.'
      : bound_worker
        ? `Dieser Workflow arbeitet auf ${bound_worker.name}.`
        : 'Worker oder Pfad existiert nicht mehr'
    return {
      kind: 'other_machine',
      text,
      action: opts.can_edit
        ? { kind: 'bind', label: `Auf diesen Rechner (${detected.worker_name}) umstellen`, worker_id: detected.worker_id }
        : null,
    }
  }

  if (!bound_worker) return { kind: 'worker_state', text: 'Worker oder Pfad existiert nicht mehr', action: null }

  let text: string | null = null
  if (!bound_worker.online) text = `${bound_worker.name} ist offline`
  else if (!bound_worker.approved) text = `${bound_worker.name} wartet auf Freigabe durch einen Administrator`
  else if (bound_worker.status === 'stopped') text = `${bound_worker.name} ist gestoppt`
  else if (bound_worker.status === 'draining') text = `${bound_worker.name} nimmt keine neuen Jobs an`
  else if (bound_worker.status === 'stopping') text = `${bound_worker.name} wird gestoppt`
  else if (!bound_worker.available) text = `${bound_worker.name} ist nicht verfügbar`
  if (text === null) return null

  const action = detected?.worker_id === bound_worker.id
    ? { kind: 'link' as const, label: 'Worker-Steuerung öffnen', href: '/worker-control' }
    : opts.is_admin
      ? { kind: 'link' as const, label: 'Worker-Einstellungen öffnen', href: `/workers/${bound_worker.id}` }
      : null
  return { kind: 'worker_state', text, action }
}

/** Add the numbered field label to a hint for a path inside a settings row. */
export function local_path_hint(
  path: LocalPath, detected: DetectedWorker | undefined, workers: HintWorker[], opts: { can_edit: boolean; is_admin: boolean },
): Hint | null {
  const hint = path_hint(path.ref, detected, workers, opts)
  return hint && path.label ? { ...hint, text: `${path.label}: ${hint.text}` } : hint
}

/** Returns the hint for the first local path in a workflow. */
export function workflow_hint(
  paths: LocalPath[],
  detected: DetectedWorker | undefined,
  workers: HintWorker[],
  opts: { can_edit: boolean; is_admin: boolean },
): Hint | null {
  const first_local_path = paths.find(path => path.ref.location === 'local')
  return first_local_path ? path_hint(first_local_path.ref, detected, workers, opts) : null
}

/** Chooses whether starting requires selecting the detected or bound worker. */
export function start_choice(
  paths: LocalPath[],
  detected: DetectedWorker | undefined,
  workers: HintWorker[],
): { kind: 'direct' } | { kind: 'ask'; here: { worker_id: string; label: string }; bound: { worker_id: string; label: string } | null } {
  const first_local_path = paths.find(path => path.ref.location === 'local')
  if (!first_local_path || !detected || detected.worker_id === first_local_path.ref.worker_id) return { kind: 'direct' }

  const bound_worker = first_local_path.ref.worker_id === null
    ? undefined
    : workers.find(worker => worker.id === first_local_path.ref.worker_id)
  return {
    kind: 'ask',
    here: { worker_id: detected.worker_id, label: `Auf diesem Rechner (${detected.worker_name}) starten` },
    bound: bound_worker ? { worker_id: bound_worker.id, label: `Auf ${bound_worker.name} starten` } : null,
  }
}

/** Returns the first non-ok check message for each module. */
export function check_messages(
  checks: { module_id: string; status: 'ok' | 'missing' | 'error'; message: string | null }[],
): Record<string, string> {
  const messages: Record<string, string> = {}
  for (const check of checks) {
    if (check.status !== 'ok' && check.message !== null && !Object.prototype.hasOwnProperty.call(messages, check.module_id)) {
      messages[check.module_id] = check.message
    }
  }
  return messages
}
