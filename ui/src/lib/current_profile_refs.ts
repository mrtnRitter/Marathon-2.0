import type { FieldValue, ModuleType, ProfileRef, RowValue } from '../data/types'
// @ts-expect-error Native Node tests require the explicit TypeScript extension.
import { accept_profile_update, module_profile_refs } from './profiles.ts'
// @ts-expect-error Native Node tests require the explicit TypeScript extension.
import { with_timeout } from './with_timeout.ts'

type Settings = Record<string, FieldValue>
type ProfileRefs = Record<string, ProfileRef>
type FetchRefs = (ids: string[], signal: AbortSignal) => Promise<ProfileRefs>
const timeout_ms = 15_000
const batch_size = 200

/** Set known, active profile references to their current revisions. */
export function current_profile_settings(settings: Settings, module_type: ModuleType, refs: ProfileRefs, skip_keys?: ReadonlySet<string>): Settings {
  module_type = editable_profile_type(module_type, skip_keys)
  for (const { id } of module_profile_refs(module_type, settings)) {
    const info = Object.hasOwn(refs, id) ? refs[id] : undefined
    if (info && !info.deleted) settings = accept_profile_update(settings, module_type, id, info.current_revision)
  }
  return settings
}

function editable_profile_type(module_type: ModuleType, skip_keys?: ReadonlySet<string>): ModuleType {
  if (!skip_keys?.size) return module_type
  return { ...module_type, settings: module_type.settings.filter(setting => !skip_keys.has(setting.key)) }
}

function unchanged_profile_settings(settings: Settings, initial: Settings, module_type: ModuleType, refs: ProfileRefs): Settings {
  let updated = settings
  for (const { key, columns } of module_type.settings) {
    const rows = settings[key]
    const initial_rows = initial[key]
    if (!Array.isArray(rows) || !Array.isArray(initial_rows) || !columns) continue
    // Cell identity survives row edits and reordering, but not profile replacement.
    const original_cells = columns.filter(column => column.type === 'profile').map(({ key: column_key }) => ({
      column_key, cells: new Set((initial_rows as RowValue[]).map(row => row?.[column_key])),
    }))
    if (!original_cells.length) continue
    let changed = false
    const next_rows = (rows as RowValue[]).map(row => {
      let next_row = row
      for (const { column_key, cells } of original_cells) {
        const cell = row?.[column_key]
        if (!cells.has(cell) || !cell || typeof cell !== 'object' || !('id' in cell) || !Number.isInteger(cell.revision)) continue
        const info = Object.hasOwn(refs, cell.id) ? refs[cell.id] : undefined
        if (!info || info.deleted || info.current_revision === cell.revision) continue
        next_row = { ...next_row, [column_key]: { ...cell, revision: info.current_revision } }
      }
      changed ||= next_row !== row
      return next_row
    })
    if (changed) updated = { ...updated, [key]: next_rows }
  }
  return updated
}

type Batch = { ids: string[]; controller: AbortController; result: Promise<ProfileRefs | null>; users: number }

/** Share active requests, with no lasting cache of potentially stale profile revisions. */
export function create_profile_ref_lookup(fetch_refs: FetchRefs) {
  const active = new Map<string, Batch>()

  const forget = (batch: Batch) => {
    for (const id of batch.ids) if (active.get(id) === batch) active.delete(id)
  }

  const start = (ids: string[]): Batch => {
    const controller = new AbortController()
    const result = with_timeout(signal => fetch_refs(ids, signal), timeout_ms, controller.signal).catch(() => null)
    const batch = { ids, controller, result, users: 0 }
    for (const id of ids) active.set(id, batch)
    void result.then(() => forget(batch))
    return batch
  }

  return (ids: string[], signal: AbortSignal): Promise<{ refs: ProfileRefs; complete: boolean }> => {
    if (signal.aborted) return Promise.resolve({ refs: {}, complete: false })
    const unique = [...new Set(ids)]
    const batches = new Set(unique.flatMap(id => active.get(id) ?? []))
    const missing = unique.filter(id => !active.has(id))
    for (let offset = 0; offset < missing.length; offset += batch_size) batches.add(start(missing.slice(offset, offset + batch_size)))
    for (const batch of batches) batch.users++

    return new Promise(resolve => {
      const release = () => {
        signal.removeEventListener('abort', on_abort)
        for (const batch of batches) {
          if (--batch.users !== 0) continue
          forget(batch)
          batch.controller.abort()
        }
      }
      const on_abort = () => {
        release()
        resolve({ refs: {}, complete: false })
      }
      signal.addEventListener('abort', on_abort, { once: true })
      void Promise.all([...batches].map(batch => batch.result)).then(results => {
        if (signal.aborted) return
        release()
        const combined = Object.fromEntries(results.flatMap(result => Object.entries(result ?? {})))
        const refs = Object.fromEntries(unique.filter(id => Object.hasOwn(combined, id)).map(id => [id, combined[id]]))
        resolve({ refs, complete: results.every(result => result !== null) })
      })
    })
  }
}

type Insertion = { module_type: ModuleType; initial: Settings; controller: AbortController; refs?: ProfileRefs; saving: boolean; on_ready: () => void }

/** Track optional profile lookups for palette insertions until those modules are saved or removed. */
export function create_palette_profile_updates(fetch_refs: FetchRefs) {
  const lookup = create_profile_ref_lookup(fetch_refs)
  const insertions = new Map<string, Insertion>()
  const cancel = (id?: string) => {
    for (const target of id === undefined ? insertions.keys() : [id]) {
      const insertion = insertions.get(target)
      insertions.delete(target)
      insertion?.controller.abort()
    }
  }
  return {
    start(id: string, module_type: ModuleType, initial: Settings, on_ready: () => void, skip_keys?: ReadonlySet<string>): void {
      module_type = editable_profile_type(module_type, skip_keys)
      const ids = module_profile_refs(module_type, initial).map(ref => ref.id)
      if (!ids.length) return
      const controller = new AbortController()
      const insertion: Insertion = { module_type, initial, controller, saving: false, on_ready }
      insertions.set(id, insertion)
      void lookup(ids, controller.signal).then(({ refs }) => {
        if (insertions.get(id) !== insertion) return
        if (!Object.keys(refs).length) { cancel(id); return }
        insertion.refs = refs
        if (!insertion.saving) on_ready()
      })
    },
    apply(id: string, settings: Settings): Settings {
      const insertion = insertions.get(id)
      return insertion?.refs ? unchanged_profile_settings(settings, insertion.initial, insertion.module_type, insertion.refs) : settings
    },
    begin_save(ids: string[]): void {
      for (const id of ids) {
        const insertion = insertions.get(id)
        if (insertion) insertion.saving = true
      }
    },
    finish_save(ids: string[], saved: boolean): void {
      for (const id of ids) {
        const insertion = insertions.get(id)
        if (!insertion) continue
        if (saved) cancel(id)
        else {
          insertion.saving = false
          if (insertion.refs) insertion.on_ready()
        }
      }
    },
    cancel,
  }
}
