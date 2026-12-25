import type { FieldValue, ModuleNotice, ModuleType, NoticeModuleInput } from '../data/types'
// @ts-ignore Node's native TypeScript loader needs the explicit file extension.
import { module_profile_refs } from './profiles.ts'
// @ts-ignore Node's native TypeScript loader needs the explicit file extension.
import { preset_ref } from './presets.ts'
// @ts-ignore Node's native TypeScript loader needs the explicit file extension.
import { with_timeout } from './with_timeout.ts'

export type ModuleRevisionHint = { kind: 'preset' | 'profile'; id: string; name: string; text: string; accept_revision?: number; unavailable?: boolean }
export type ModuleNoticeStore = {
  get(module: NoticeModuleInput, module_type: ModuleType): ModuleNotice[] | null
  version(): number
  subscribe(listener: () => void): () => void
  invalidate(): void
  dispose(): void
}

type ProfileRef = { id: string; revision: number }
type ActiveModule = { key: string; input: NoticeModuleInput; module_type: ModuleType }
type PendingRequest = { key: string; input: NoticeModuleInput }

function profile_references(setting: ModuleType['settings'][number], settings: Record<string, unknown>): ProfileRef[] {
  const columns = (setting.columns ?? []).filter(column => column.type === 'profile')
  const rows = settings[setting.key]
  if (columns.length === 0 || !Array.isArray(rows)) return []
  const references: ProfileRef[] = []
  for (const row of rows) {
    if (typeof row !== 'object' || row === null || Array.isArray(row)) continue
    for (const column of columns) {
      const value = (row as Record<string, unknown>)[column.key]
      if (typeof value !== 'object' || value === null || Array.isArray(value)) continue
      const reference = value as { id?: unknown; revision?: unknown }
      if (typeof reference.id === 'string' && reference.id.length > 0 && Number.isInteger(reference.revision)) {
        references.push({ id: reference.id, revision: reference.revision as number })
      }
    }
  }
  return references
}

/** Build a stable key from preset and profile references, ignoring other values. */
export function notice_key(module: { type_id: string; settings: Record<string, FieldValue> }, module_type: ModuleType): string {
  const preset = preset_ref(module.settings)
  const profile_settings = module_type.settings.flatMap(setting => {
    if (!(setting.columns ?? []).some(column => column.type === 'profile')) return []
    const references = profile_references(setting, module.settings).map(({ id, revision }) => [id, revision])
    return [[setting.key, references]]
  })
  return JSON.stringify([module.type_id, preset ? [preset.id, preset.revision] : null, profile_settings])
}

/** Return only server notices whose referenced preset or profile is still in the module. */
export function notice_hints(
  module: { settings: Record<string, FieldValue> },
  module_type: ModuleType,
  notices: readonly ModuleNotice[] | null,
): ModuleRevisionHint[] {
  if (notices === null) return []
  const settings = module.settings
  const preset = preset_ref(settings)
  const profile_ids = new Set(module_profile_refs(module_type, settings).map(reference => reference.id))
  const profile_revisions = new Map<string, number[]>()
  for (const setting of module_type.settings) {
    for (const reference of profile_references(setting, settings)) {
      const revisions = profile_revisions.get(reference.id) ?? []
      revisions.push(reference.revision)
      profile_revisions.set(reference.id, revisions)
    }
  }
  const hints: ModuleRevisionHint[] = []
  for (const notice of notices) {
    if (notice.kind === 'preset') {
      if (preset?.id !== notice.id) continue
      if (notice.deleted) {
        hints.push({
          kind: 'preset', id: notice.id, name: notice.name,
          text: notice.name ? `Preset „${notice.name}“ wurde gelöscht.` : 'Preset wurde gelöscht.',
        })
        continue
      }
      if (notice.unavailable) {
        hints.push({
          kind: 'preset', id: notice.id, name: notice.name,
          text: `Preset „${notice.name}“ ist für Dich nicht mehr freigegeben.`, unavailable: true,
        })
        continue
      }
      if (notice.current_revision === null || preset.revision >= notice.current_revision) continue
      hints.push({
        kind: 'preset', id: notice.id, name: notice.name,
        text: `Preset „${notice.name}“ wurde geändert.`, accept_revision: notice.current_revision,
      })
      continue
    }
    if (!profile_ids.has(notice.id)) continue
    const revisions = profile_revisions.get(notice.id) ?? []
    if (notice.deleted) {
      hints.push({ kind: 'profile', id: notice.id, name: notice.name, text: `Profil „${notice.name}“ wurde gelöscht.` })
      continue
    }
    if (notice.unavailable) {
      hints.push({
        kind: 'profile', id: notice.id, name: notice.name,
        text: `Profil „${notice.name}“ ist für Dich nicht mehr freigegeben.`, unavailable: true,
      })
      continue
    }
    const current_revision = notice.current_revision
    if (current_revision === null || !revisions.some(revision => revision < current_revision)) continue
    hints.push({
      kind: 'profile', id: notice.id, name: notice.name,
      text: `Profil „${notice.name}“ wurde geändert.`, accept_revision: current_revision,
    })
  }
  return hints
}

/** Cache server-authoritative module notices without blocking rendering or saving. */
export function create_module_notice_store(
  fetch_notices: (modules: NoticeModuleInput[], signal: AbortSignal) => Promise<Record<string, ModuleNotice[]>>,
  options: { delay_ms?: number; timeout_ms?: number; batch_size?: number } = {},
): ModuleNoticeStore {
  const delay_ms = options.delay_ms ?? 50
  const requested_timeout_ms = options.timeout_ms ?? 15_000
  const timeout_ms = Number.isFinite(requested_timeout_ms)
    ? Math.min(15_000, Math.max(1, requested_timeout_ms)) : 15_000
  const requested_batch_size = options.batch_size ?? 200
  const batch_size = Number.isFinite(requested_batch_size)
    ? Math.min(200, Math.max(1, Math.floor(requested_batch_size))) : 200
  const cache = new Map<string, ModuleNotice[]>()
  const last_results = new Map<string, ModuleNotice[]>()
  const active = new Map<string, ActiveModule>()
  const pending = new Map<string, PendingRequest>()
  const requested = new Set<string>()
  const failed = new Set<string>()
  const listeners = new Set<() => void>()
  const running = new Set<AbortController>()
  let generation = 0
  let current_version = 0
  let next_request_id = 1
  let timer: ReturnType<typeof setTimeout> | null = null
  let disposed = false

  const notify_listeners = () => {
    current_version++
    for (const listener of listeners) {
      try { listener() } catch {}
    }
  }

  const make_snapshot = (module: NoticeModuleInput): NoticeModuleInput => ({ ...module })

  const request_batch = (batch: PendingRequest[], request_generation: number) => {
    const controller = new AbortController()
    const request_ids = new Map<string, string>()
    const modules = batch.map(({ key, input }) => {
      const id = `n${next_request_id++}`
      request_ids.set(id, key)
      return { ...input, id }
    })
    running.add(controller)
    void with_timeout(signal => fetch_notices(modules, signal), timeout_ms, controller.signal)
      .then(response => {
        if (disposed || request_generation !== generation) return
        let changed = false
        for (const [id, key] of request_ids) {
          if (!response || !Object.hasOwn(response, id) || !Array.isArray(response[id])) {
            failed.add(key)
            continue
          }
          const notices = response[id]
          cache.set(key, notices)
          for (const [module_id, entry] of active) {
            if (entry.key === key) last_results.set(module_id, notices)
          }
          changed = true
        }
        if (changed) notify_listeners()
      })
      .catch(() => {
        if (disposed || request_generation !== generation) return
        for (const { key } of batch) failed.add(key)
      })
      .finally(() => running.delete(controller))
  }

  const flush = () => {
    timer = null
    if (disposed || pending.size === 0) return
    const batch = [...pending.values()]
    pending.clear()
    for (let offset = 0; offset < batch.length; offset += batch_size) {
      request_batch(batch.slice(offset, offset + batch_size), generation)
    }
  }

  const schedule = (key: string, input: NoticeModuleInput) => {
    if (disposed || cache.has(key) || requested.has(key) || failed.has(key)) return
    requested.add(key)
    pending.set(key, { key, input })
    if (timer === null) timer = setTimeout(flush, delay_ms)
  }

  return {
    get(module, module_type) {
      if (disposed) return last_results.get(module.id) ?? null
      const key = notice_key(module, module_type)
      const entry = { key, input: make_snapshot(module), module_type }
      active.set(module.id, entry)
      if (cache.has(key)) {
        const notices = cache.get(key)!
        last_results.set(module.id, notices)
        return notices
      }
      schedule(key, entry.input)
      return last_results.get(module.id) ?? null
    },
    version: () => current_version,
    subscribe(listener) {
      if (disposed) return () => {}
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    invalidate() {
      if (disposed) return
      generation++
      if (timer !== null) clearTimeout(timer)
      timer = null
      pending.clear()
      for (const controller of running) controller.abort()
      running.clear()
      cache.clear()
      requested.clear()
      failed.clear()
      for (const entry of active.values()) schedule(entry.key, entry.input)
      notify_listeners()
    },
    dispose() {
      if (disposed) return
      disposed = true
      generation++
      if (timer !== null) clearTimeout(timer)
      timer = null
      pending.clear()
      for (const controller of running) controller.abort()
      running.clear()
      active.clear()
      cache.clear()
      last_results.clear()
      requested.clear()
      failed.clear()
      listeners.clear()
    },
  }
}
