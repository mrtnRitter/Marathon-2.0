import { useContext, useEffect, useLayoutEffect, useRef, useState, type PointerEvent } from 'react'
import { Button } from '../../components/Button'
import { FormField, FormSection } from '../../components/FormField'
import { Icon } from '../../components/Icon'
import { IssueMark } from '../../components/IssueMark'
import { RowsField } from '../../components/RowsField'
import { notify } from '../../components/Toast'
import { ApiError, create_preset, get_profile_refs, find_preset_revision, get_preset_revision, list_presets, list_profiles, update_preset } from '../../data/api'
import { use_auth_user } from '../../data/auth'
import { use_data } from '../../data/use_data'
import type { FieldSpec, FieldValue, ModuleSettingColumn, Preset, PresetRevision, Profile, ProfileRef, RowValue, WorkflowModule } from '../../data/types'
import { ordered_module_settings, parse_extensions, rename_block_for_profile, setting_errors } from '../../lib/module_settings'
import { open_output_after_change } from '../../lib/output_list'
import { with_timeout } from '../../lib/with_timeout'
import { current_page, page_direction, pop_page, push_page, replace_page, type PanelPage } from '../../lib/panel_pages'
import { accept_profile_update, choose_profile, column_profile_kind, module_profile_refs } from '../../lib/profiles'
import { check_messages, local_path_hint, local_paths, row_path_key, visible_local_path_settings } from '../../lib/local_hints'
import { to_path_ref } from '../../lib/path_ref'
import { LocalHintsContext, use_module_notices } from './ModuleNode'
import type { ModuleNodeData } from './editor_types'
import { apply_preset, apply_preset_update, module_settings_for_save, preset_name_error, preset_ref, preset_setting_display, settings_equal_without_layout, unavailable_preset_base, validate_preset_input } from '../../lib/presets'
import { module_preset_options } from '../../lib/presets'
import { current_profile_settings } from '../../lib/current_profile_refs'
import { preset_form_setting_errors } from '../../lib/preset_setting_rules'
import { notice_hints } from '../../lib/module_notices'
import { OutputList } from './OutputList'
import { EditModuleProfile } from './EditModuleProfile'

interface Props {
  data: ModuleNodeData
  on_change: (module: WorkflowModule) => void
  read_only?: boolean
  width: number
  on_width_change: (width: number) => void
  on_profile_mask_open_change?: (open: boolean) => void
  can_discard?: boolean
  on_discard?: () => void
  on_checkpoint?: (module: WorkflowModule) => void
}

interface SettingsFormProps {
  data: ModuleNodeData
  on_change?: (module: WorkflowModule) => void
  read_only?: boolean
  sidebar?: boolean
  on_profile_mask_open_change?: Props['on_profile_mask_open_change']
  can_discard?: Props['can_discard']
  on_discard?: Props['on_discard']
  on_checkpoint?: Props['on_checkpoint']
}

interface Navigation {
  stack: readonly PanelPage[]
  direction: ReturnType<typeof page_direction>
}

const initial_navigation: Navigation = { stack: [{ kind: 'module' }], direction: null }

function block_rows(spec: FieldSpec, settings: WorkflowModule['settings']): RowValue[] {
  const value = settings[spec.key] ?? spec.default
  return Array.isArray(value) ? value as RowValue[] : []
}

type PresetRevisionWithHidden = PresetRevision & { hidden_keys?: string[] }
type GraphPresetInfo = NonNullable<WorkflowModule['preset']> & { hidden_keys?: string[]; deleted?: boolean }

const preset_revision_cache = new Map<string, PresetRevisionWithHidden>()

async function cached_preset_revision(
  id: string, revision: number, options: { signal: AbortSignal; deadline_signal: AbortSignal },
): Promise<PresetRevisionWithHidden> {
  const key = JSON.stringify([id, revision])
  const cached = preset_revision_cache.get(key)
  if (cached) return cached
  const result = await get_preset_revision(id, revision, options)
  options.deadline_signal.throwIfAborted()
  preset_revision_cache.set(key, result)
  return result
}

async function load_preset_lock_revision(id: string, revision: number, signal: AbortSignal, refresh: boolean, is_current: () => boolean): Promise<PresetRevisionWithHidden | null> {
  const key = JSON.stringify([id, revision])
  if (refresh) preset_revision_cache.delete(key)
  const cached = preset_revision_cache.get(key)
  if (cached) return cached
  const result = await find_preset_revision(id, revision, signal)
  signal.throwIfAborted()
  if (!is_current()) throw new DOMException('Abgebrochen', 'AbortError')
  if (result) preset_revision_cache.set(key, result)
  return result
}

/** Distinguish a missing revision from a failed or incomplete load. */
export function preset_lock_load_result(revision: Pick<PresetRevision, 'locked_keys'> & { hidden_keys?: string[] } | null, failed: boolean): { locked_keys: string[] | null; hidden_keys: string[] | null; missing: boolean } {
  if (!failed && revision === null) return { locked_keys: [], hidden_keys: [], missing: true }
  if (failed || !Array.isArray(revision?.locked_keys) || !revision.locked_keys.every(key => typeof key === 'string' && key.length > 0)
    || !Array.isArray(revision?.hidden_keys) || !revision.hidden_keys.every(key => typeof key === 'string' && key.length > 0)) {
    return { locked_keys: null, hidden_keys: null, missing: false }
  }
  return { locked_keys: revision.locked_keys, hidden_keys: revision.hidden_keys, missing: false }
}

/** Settings form generated from the module type description. */
export function ModuleSettingsForm({ data, on_change, read_only = false, sidebar = false, on_profile_mask_open_change, can_discard = false, on_discard, on_checkpoint }: SettingsFormProps) {
  const module_ref = useRef(data.module)
  module_ref.current = data.module
  const [focus_key, set_focus_key] = useState<string | null>(null)
  const [navigation, set_navigation] = useState(initial_navigation)
  const [open_output, set_open_output] = useState<string | null>(null)
  const [saving_preset, set_saving_preset] = useState(false)
  const [preset_save_error, set_preset_save_error] = useState<string | null>(null)
  const [preset_field_errors, set_preset_field_errors] = useState<{ name?: string; description?: string }>({})
  const [meta_draft, set_meta_draft] = useState<{ key: string; name?: string; description?: string } | null>(null)
  const pending_preset_save = useRef<AbortController | null>(null)
  const navigate = (update: (stack: readonly PanelPage[]) => readonly PanelPage[]) => {
    set_navigation(current => {
      const stack = update(current.stack)
      return { stack, direction: page_direction(current.stack.length, stack.length) }
    })
  }
  const open_page = (page: PanelPage) => navigate(stack => push_page(stack, page))
  const active_profile_page = useRef<PanelPage | null>(null)
  const back = () => {
    active_profile_page.current = null
    navigate(pop_page)
  }
  const pending_adoption = useRef<AbortController | null>(null)
  const [applying_update, set_applying_update] = useState(false)
  const [preset_update_error, set_preset_update_error] = useState<string | null>(null)
  const [lock_state, set_lock_state] = useState<{ key: string; locked_keys: string[] | null; hidden_keys: string[] | null; missing: boolean } | null>(null)
  const local_hints = useContext(LocalHintsContext)
  const user = use_auth_user()
  const is_admin = user?.role === 'admin'
  const { data: presets, loading: preset_list_loading } = use_data(() => on_change ? list_presets(data.module.type_id) : Promise.resolve([]), [data.module.type_id, Boolean(on_change)], { live: ['presets', 'object_shares'] })
  const has_profiles = Boolean(data.module_type.profiles?.length)
  const [created_profiles, set_created_profiles] = useState<Profile[]>([])
  const { data: available_profiles, reload: reload_profiles } = use_data(() => has_profiles ? list_profiles(data.module.type_id) : Promise.resolve([]), [data.module.type_id, has_profiles], { live: ['profiles', 'object_shares'] })
  useEffect(() => {
    if (available_profiles) set_created_profiles(current => {
      const pending = current.filter(profile => !available_profiles.some(item => item.id === profile.id))
      return pending.length === current.length ? current : pending
    })
  }, [available_profiles])
  const profiles = created_profiles.length
    ? [...(available_profiles ?? []), ...created_profiles.filter(profile => !available_profiles?.some(item => item.id === profile.id))]
    : available_profiles
  const profile_references = module_profile_refs(data.module_type, data.module.settings)
  const profile_reference_ids = profile_references.map(reference => reference.id)
  const profile_reference_key = JSON.stringify(profile_reference_ids)
  const shared_profile_refs = local_hints?.profile_refs
  const needs_profile_refs = !shared_profile_refs && has_profiles && profile_reference_ids.length > 0
  const { data: fallback_profile_refs } = use_data<Record<string, ProfileRef>>(() => needs_profile_refs ? get_profile_refs(profile_reference_ids) : Promise.resolve({}), [needs_profile_refs, needs_profile_refs ? profile_reference_key : null], { live: ['profiles', 'object_shares'] })
  const profile_ref_info = shared_profile_refs ?? fallback_profile_refs
  const show_preset_actions = Boolean(sidebar && on_change && !read_only && data.module_type.settings.length > 0)
  const { data: all_presets, error: all_presets_error } = use_data(() => show_preset_actions ? list_presets() : Promise.resolve([]), [show_preset_actions], { live: ['presets', 'object_shares'] })
  const current_preset_ref = preset_ref(data.module.settings)
  const invalid_preset_ref = !current_preset_ref && Object.hasOwn(data.module.settings, '_preset')
  const graph_preset = data.module.preset as GraphPresetInfo | null | undefined
  const graph_preset_deleted = Boolean(current_preset_ref && graph_preset?.id === current_preset_ref.id && graph_preset.deleted)
  const module_notices = use_module_notices(data.module, data.module_type)
  const revision_hints = notice_hints(data.module, data.module_type, module_notices)
  const preset_notice_unavailable = Boolean(current_preset_ref && module_notices?.some(notice =>
    notice.kind === 'preset' && notice.id === current_preset_ref.id && (notice.deleted || notice.unavailable)))
  const graph_preset_key = JSON.stringify([graph_preset?.id ?? null, graph_preset?.revision ?? null, graph_preset?.locked_keys ?? null, graph_preset?.hidden_keys ?? null, graph_preset?.deleted ?? false])
  const preset_key = JSON.stringify([data.module.id, current_preset_ref?.id ?? null, current_preset_ref?.revision ?? null, invalid_preset_ref, graph_preset_key])
  const lock_key_ref = useRef(preset_key)
  lock_key_ref.current = preset_key

  useEffect(() => {
    if (!current_preset_ref) {
      set_lock_state({ key: preset_key, ...preset_lock_load_result(null, invalid_preset_ref), missing: false })
      return
    }
    if (graph_preset?.id === current_preset_ref.id && graph_preset.revision === current_preset_ref.revision) {
      const result = preset_lock_load_result(graph_preset, false)
      if (!graph_preset_deleted || result.locked_keys === null) {
        set_lock_state({ key: preset_key, ...result })
        return
      }
    }
    const controller = new AbortController()
    let active = true
    set_lock_state({ key: preset_key, ...preset_lock_load_result(null, true) })
    void with_timeout(signal => load_preset_lock_revision(current_preset_ref.id, current_preset_ref.revision, signal, graph_preset_deleted, () => lock_key_ref.current === preset_key), 15_000, controller.signal)
      .then(revision => {
        const module = module_ref.current
        const reference = preset_ref(module.settings)
        if (!active || controller.signal.aborted || lock_key_ref.current !== preset_key || module.id !== data.module.id || reference?.id !== current_preset_ref.id || reference.revision !== current_preset_ref.revision) return
        const failed = revision === null && graph_preset?.id === reference.id
        set_lock_state({ key: preset_key, ...preset_lock_load_result(revision, failed) })
      })
      .catch(error => {
        if (!active || controller.signal.aborted || lock_key_ref.current !== preset_key) return
        set_lock_state({ key: preset_key, ...preset_lock_load_result(null, true) })
        if (error instanceof DOMException && error.name === 'TimeoutError') notify('Server nicht erreichbar')
      })
    return () => { active = false; controller.abort() }
  }, [preset_key, graph_preset_key])

  const current_locks = lock_state?.key === preset_key ? lock_state : null
  const preset_in_list = presets?.some(preset => preset.id === current_preset_ref?.id)
  const missing_current = current_locks?.missing === true && (!on_change || (!preset_list_loading && preset_in_list === false))
  const unavailable_preset = Boolean(current_preset_ref && (preset_notice_unavailable || graph_preset_deleted))
  const lock_keys_known = unavailable_preset || (!invalid_preset_ref && (!current_preset_ref || (current_locks !== null
    && current_locks.locked_keys !== null && current_locks.hidden_keys !== null && (!current_locks.missing || missing_current))))
  const stored_locked_keys = current_locks?.locked_keys ?? []
  const stored_hidden_keys = current_locks?.hidden_keys ?? (unavailable_preset ? graph_preset?.hidden_keys : undefined) ?? []
  const locked_keys = unavailable_preset ? data.module_type.settings.map(spec => spec.key)
    : lock_keys_known ? [...stored_locked_keys, ...stored_hidden_keys] : data.module_type.settings.map(spec => spec.key)
  const preset_options = module_preset_options(presets ?? [], data.module_type)
  const selected_preset_id = current_preset_ref && !unavailable_preset && !missing_current && preset_in_list ? current_preset_ref.id : ''
  const errors = setting_errors(data.module_type, data.module.settings, focus_key, true)
  const preset_errors = preset_form_setting_errors(data.module_type, data.module.settings)
  const path_hints = local_hints
    ? local_paths([data.module], [{
      ...data.module_type,
      settings: visible_local_path_settings(data.module_type.settings, lock_keys_known ? stored_hidden_keys : null, is_admin),
    }]).flatMap(path => {
      const hint = local_path_hint(path, local_hints.detected, local_hints.workers, { can_edit: local_hints.can_edit, is_admin: local_hints.is_admin })
      return hint ? [{ key: path.key, hint }] : []
    })
    : []
  const worker_names = local_hints && Object.fromEntries(local_hints.workers.map(worker => [worker.id, worker.name]))
  const path_check_error = (key: string, path: string) => {
    const check = local_hints?.checks.find(item => item.module_id === data.module.id && item.key === key && item.path === path)
    return check ? check_messages([check])[data.module.id] : undefined
  }
  const update_settings = (key: string, value: FieldValue) => {
    if (!read_only) on_change?.({ ...data.module, settings: { ...data.module.settings, [key]: value } })
  }
  const apply_selected_preset = (preset_id: string) => {
    if (read_only || !on_change) return
    const selected = presets?.find(preset => preset.id === preset_id)
    if (!selected) return
    on_change({
      ...data.module,
      name: selected.name,
      description: selected.description,
      settings: apply_preset(data.module.settings, selected),
    })
  }
  const preset_display = preset_setting_display('_preset', locked_keys, stored_hidden_keys, Boolean(is_admin))

  useLayoutEffect(() => {
    set_applying_update(false)
    set_preset_update_error(null)
    return () => {
      const controller = pending_adoption.current
      pending_adoption.current = null
      controller?.abort()
    }
  }, [data.module.id, current_preset_ref?.id, current_preset_ref?.revision, read_only])

  const accept_preset_update = async (accept_revision: number, hint_name: string) => {
    const reference = current_preset_ref
    const module_id = data.module.id
    if (!on_change || read_only || !reference || pending_adoption.current) return
    const controller = new AbortController()
    const is_current = () => {
      const module = module_ref.current
      const current_reference = preset_ref(module.settings)
      return pending_adoption.current === controller && module.id === module_id
        && current_reference?.id === reference.id && current_reference.revision === reference.revision
    }
    pending_adoption.current = controller
    set_applying_update(true)
    set_preset_update_error(null)
    try {
      const [old_revision, new_revision] = await with_timeout(deadline_signal => {
        const signal = controller.signal
        const options = { signal, deadline_signal: AbortSignal.any([signal, deadline_signal]) }
        return Promise.all([
          cached_preset_revision(reference.id, reference.revision, options),
          cached_preset_revision(reference.id, accept_revision, options),
        ])
      }, 30_000, controller.signal)
      if (!is_current()) return
      const current_module = module_ref.current
      const updated_preset = presets?.find(preset => preset.id === reference.id)
      const hidden_keys = new_revision.hidden_keys ?? []
      const settings = apply_preset_update(current_module.settings, old_revision.settings, new_revision.settings, new_revision.locked_keys, new_revision.revision, hidden_keys)
      const adopted_keys = new Set(Object.keys(new_revision.settings).filter(key => key !== '_preset' && key !== '_layout' && !hidden_keys.includes(key)
        && (new_revision.locked_keys.includes(key)
          || settings_equal_without_layout({ value: current_module.settings[key] }, { value: old_revision.settings[key] }))))
      const skipped_profile_keys = new Set(data.module_type.settings.filter(setting => !adopted_keys.has(setting.key)).map(setting => setting.key))
      on_change({
        ...current_module,
        ...(updated_preset ? { name: updated_preset.name, description: updated_preset.description } : {}),
        settings: current_profile_settings(settings, data.module_type, profile_ref_info ?? {}, skipped_profile_keys),
      })
      notify(`Preset „${updated_preset?.name ?? hint_name}“ übernommen`)
    } catch (error) {
      controller.abort()
      if (!is_current()) return
      if (error instanceof DOMException && error.name === 'TimeoutError') {
        notify('Übernehmen dauert zu lange. Versuche es erneut.')
      } else {
        const detail = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : 'Preset-Stände konnten nicht geladen werden.'
        set_preset_update_error(detail)
      }
    } finally {
      if (pending_adoption.current === controller) {
        pending_adoption.current = null
        set_applying_update(false)
      }
    }
  }

  const accept_profile_revision = (id: string, revision: number) => {
    const profile = profile_ref_info?.[id]
    if (!on_change || !profile) return
    on_change({ ...data.module, settings: accept_profile_update(data.module.settings, data.module_type, id, revision) })
    notify(`Profil „${profile.name}“ übernommen`)
  }

  const update_block_profile = (spec: FieldSpec, row_index: number, column: ModuleSettingColumn, profile: Profile | null): WorkflowModule | null => {
    if (!on_change || read_only || locked_keys.includes(spec.key)) return null
    const module = module_ref.current
    const rows = module.settings[spec.key] ?? spec.default
    if (!Array.isArray(rows)) return null
    const row = (rows as RowValue[])[row_index]
    if (!row || (profile && column_profile_kind(column, row) !== profile.kind)) return null
    const settings = choose_profile({ ...module.settings, [spec.key]: rows }, spec.key, row_index, profile, data.module_type)
    const updated = settings[spec.key] as RowValue[]
    const previous = row[column.key]
    const previous_id = previous && typeof previous === 'object' && 'id' in previous ? previous.id : undefined
    const previous_name = previous_id === undefined ? undefined
      : profiles?.find(item => item.id === previous_id)?.name ?? profile_ref_info?.[previous_id]?.name
    const next = { ...module, settings: { ...settings, [spec.key]: updated.map((item, index) =>
      index === row_index ? rename_block_for_profile(row, item, profile, previous_name) : item) } }
    on_change(next)
    return next
  }
  const listed_preset = !unavailable_preset && !missing_current
    ? presets?.find(preset => preset.id === current_preset_ref?.id && preset.module_type_id === data.module.type_id)
    : undefined
  const update_target = listed_preset?.can_edit ? listed_preset : undefined
  const unavailable_base = unavailable_preset
    ? unavailable_preset_base(presets ?? [], data.module_type.id, Boolean(is_admin)) : null
  const base_preset_id = unavailable_preset
    ? unavailable_base?.ok ? unavailable_base.base_id ?? undefined : undefined
    : is_admin ? undefined : current_preset_ref?.id
  const can_create_preset = unavailable_preset
    ? unavailable_base?.ok === true
    : Boolean(is_admin || listed_preset) && listed_preset?.can_derive !== false
  const show_preset_select = Boolean(on_change && data.module_type.settings.length > 0
    && (unavailable_preset || ((lock_keys_known || is_admin) && !preset_display.hidden)))
  const show_preset_meta = Boolean(sidebar && on_change && data.module_type.settings.length > 0 && (lock_keys_known || is_admin || unavailable_preset))
  const name_locked = !unavailable_preset && Boolean(current_preset_ref) && preset_display.locked
  const meta_key = JSON.stringify([data.module.id, current_preset_ref?.id ?? null, current_preset_ref?.revision ?? null])
  const meta = meta_draft?.key === meta_key ? meta_draft : null
  const preset_name_without_draft = listed_preset?.name ?? data.module.name ?? ''
  const preset_description_without_draft = listed_preset?.description ?? data.module.description ?? ''
  const preset_name = meta?.name ?? preset_name_without_draft
  const preset_description = meta?.description ?? preset_description_without_draft
  const meta_changed = meta !== null && (
    (meta.name !== undefined && meta.name !== preset_name_without_draft)
    || (meta.description !== undefined && meta.description !== preset_description_without_draft)
  )
  const discard_disabled = read_only || !on_change || saving_preset || !(can_discard || meta_changed)
  const discard = () => {
    set_meta_draft(null)
    set_preset_field_errors({})
    set_preset_save_error(null)
    if (can_discard) on_discard?.()
  }
  const trimmed_preset_name = preset_name.trim()
  const updating = name_locked || (listed_preset !== undefined && trimmed_preset_name === (listed_preset.name ?? '').trim())
  const meta_errors = validate_preset_input(preset_name, preset_description)
  const name_conflict = updating || meta_errors.name ? null : preset_name_error(preset_name, all_presets ?? [])
  const preset_name_message = updating ? preset_field_errors.name : meta_errors.name ?? name_conflict ?? preset_field_errors.name
  const preset_description_message = meta_errors.description ?? preset_field_errors.description
  const update_blocked = !lock_keys_known || saving_preset || !current_preset_ref
    || (graph_preset?.current_revision ?? 0) > current_preset_ref.revision
    || update_target?.revision !== current_preset_ref.revision
  const preset_changed = !updating || !update_target || preset_description !== (update_target.description ?? '')
    || !settings_equal_without_layout(module_settings_for_save(data.module.settings, data.module_type), module_settings_for_save(update_target.settings ?? {}, data.module_type))
  const save_preset_disabled = saving_preset || !lock_keys_known || Object.keys(preset_errors).length > 0 || Boolean(preset_description_message)
    || (updating ? !update_target || update_blocked || !preset_changed : !can_create_preset || Boolean(preset_name_message))
  const save_preset_title = unavailable_preset && unavailable_base?.ok === false
    ? 'Kein Preset als Basis verfügbar'
    : updating && !update_target
      ? name_locked ? 'Du darfst dieses Preset nicht ändern.' : 'Du darfst dieses Preset nicht ändern. Ändere den Namen, um ein neues anzulegen.'
      : !updating && listed_preset?.can_derive === false ? 'Aus diesem Preset darf kein neues Preset angelegt werden' : undefined
  const change_meta = (patch: { name?: string; description?: string }) => {
    set_meta_draft(current => ({ ...(current?.key === meta_key ? current : {}), ...patch, key: meta_key }))
    set_preset_field_errors({})
    set_preset_save_error(null)
  }

  useLayoutEffect(() => {
    set_saving_preset(false)
    set_preset_save_error(null)
    set_preset_field_errors({})
    return () => {
      const controller = pending_preset_save.current
      pending_preset_save.current = null
      controller?.abort()
    }
  }, [data.module.id, show_preset_actions])

  const save_preset = async () => {
    if (!show_preset_actions || !on_change || save_preset_disabled || pending_preset_save.current) return
    const module_id = data.module.id
    const reference = current_preset_ref
    const target = updating ? update_target : undefined
    const is_current = () => {
      const current = module_ref.current
      const current_reference = preset_ref(current.settings)
      return current.id === module_id && current_reference?.id === reference?.id && current_reference?.revision === reference?.revision
    }
    const settings = module_settings_for_save(data.module.settings, data.module_type)
    const controller = new AbortController()
    pending_preset_save.current = controller
    set_saving_preset(true)
    set_preset_save_error(null)
    set_preset_field_errors({})
    let saved: Preset
    try {
      saved = await with_timeout(signal => target
        ? update_preset(target.id, {
          name: target.name, description: preset_description, settings, locked_keys: target.locked_keys, hidden_keys: target.hidden_keys,
        }, signal)
        : create_preset({
          name: trimmed_preset_name, description: preset_description, module_type_id: data.module_type.id, settings,
          locked_keys: [], hidden_keys: [], ...(base_preset_id ? { base_preset_id } : {}),
        }, signal), 30_000, controller.signal)
      if (pending_preset_save.current !== controller || !is_current()) return
    } catch (error) {
      if (pending_preset_save.current !== controller || !is_current()) return
      const detail = error instanceof DOMException && error.name === 'TimeoutError'
        ? 'Speichern dauert zu lange. Versuche es erneut.'
        : error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
      if (!target && detail.startsWith('Name ')) set_preset_field_errors({ name: detail })
      else if (detail.startsWith('Beschreibung ')) set_preset_field_errors({ description: detail })
      else set_preset_save_error(detail)
      return
    } finally {
      if (pending_preset_save.current === controller) {
        pending_preset_save.current = null
        set_saving_preset(false)
      }
    }
    const current = module_ref.current
    const next = {
      ...current,
      name: saved.name,
      description: saved.description,
      settings: { ...current.settings, _preset: { id: saved.id, revision: saved.revision } },
    }
    on_change(next)
    on_checkpoint?.(next)
    if (target) notify(`Preset „${saved.name}“ aktualisiert`)
  }

  const page = current_page(navigation.stack)
  const page_setting = page.kind === 'profile'
    ? data.module_type.settings.find(spec => spec.key === page.setting_key && spec.layout === 'blocks')
    : undefined
  const page_row = page_setting && page.kind === 'profile'
    ? block_rows(page_setting, data.module.settings).find(row => row?.id === page.row_id) : undefined
  const profile_kind = page.kind === 'profile'
    ? data.module_type.profiles?.find(kind => kind.kind === page.profile_kind)
    : undefined
  const profile_cell = page.kind === 'profile' ? page_row?.[page.column_key] : null
  const profile_reference = profile_cell && typeof profile_cell === 'object' && 'id' in profile_cell ? profile_cell : null
  const editable_page = Boolean(on_change && !read_only && page_setting && !locked_keys.includes(page_setting.key))
  const listed_profile = profiles?.find(profile => profile.id === profile_reference?.id)
  const profile_update_target = editable_page && listed_profile?.can_edit ? listed_profile : undefined
  const profile_reference_name = profile_reference ? listed_profile?.name ?? profile_ref_info?.[profile_reference.id]?.name ?? '' : ''
  const page_valid = page.kind === 'module' || Boolean(page_setting && page_row && (lock_keys_known || is_admin)
    && !preset_setting_display(page_setting.key, locked_keys, lock_keys_known ? stored_hidden_keys : [], Boolean(is_admin)).hidden
    && (page.mode === 'edit' || (profile_kind && editable_page)))
  useLayoutEffect(() => {
    if (!page_valid) {
      set_navigation(current => ({ stack: initial_navigation.stack, direction: page_direction(current.stack.length, 1) }))
    }
    active_profile_page.current = page_valid && page.kind === 'profile' ? page : null
    return () => { active_profile_page.current = null }
  }, [page, page_valid])
  const profile_mask_open = sidebar && page_valid && page.kind !== 'module'
  useLayoutEffect(() => {
    if (!profile_mask_open || !on_profile_mask_open_change) return
    on_profile_mask_open_change(true)
    return () => on_profile_mask_open_change(false)
  }, [profile_mask_open, on_profile_mask_open_change])

  const open_profile = (spec: FieldSpec, mode: 'new' | 'edit') => (row_id: string, column_key: string, kind: string) => {
    if (data.module_type.profiles?.some(item => item.kind === kind)) {
      open_page({ kind: 'profile', setting_key: spec.key, row_id, column_key, profile_kind: kind, mode })
    }
  }
  const row_fields = (spec: FieldSpec, locked: boolean) => ({
    setting: spec,
    value: data.module.settings[spec.key],
    read_only: read_only || locked || !on_change,
    error: errors[spec.key],
    profiles,
    mark_required: true,
    worker_names: worker_names ?? undefined,
    path_error: (row_index: number, column_key: string, path: string) => path_check_error(row_path_key(spec.key, row_index, column_key), path),
    refs: profile_ref_info,
    on_block_profile_change: (row_index: number, column: ModuleSettingColumn, profile: Profile | null) => update_block_profile(spec, row_index, column, profile),
    on_new_profile: sidebar && on_change && !locked && !read_only && spec.layout === 'blocks' ? open_profile(spec, 'new') : undefined,
    on_edit_profile: sidebar && spec.layout === 'blocks' ? open_profile(spec, 'edit') : undefined,
    on_change: (value: FieldValue) => update_settings(spec.key, value),
  })
  const assign_created_profile = (target: Extract<PanelPage, { kind: 'profile' }>, profile: Profile) => {
    const spec = data.module_type.settings.find(setting => setting.key === target.setting_key && setting.layout === 'blocks')
    const column = spec?.columns?.find(item => item.key === target.column_key && item.type === 'profile')
    const row_index = spec ? block_rows(spec, module_ref.current.settings).findIndex(row => row?.id === target.row_id) : -1
    let next: WorkflowModule | null = null
    if (spec && column && row_index >= 0) {
      next = update_block_profile(spec, row_index, column, profile)
      if (next !== null) on_checkpoint?.(next)
    }
    set_created_profiles(current => [...current, profile])
    if (next !== null) navigate(stack => replace_page(stack, { ...target, mode: 'edit' }))
    else back()
    reload_profiles()
  }

  const accept_created_profile = (profile: Profile) => {
    if (active_profile_page.current !== page || page.kind !== 'profile' || !editable_page) return
    assign_created_profile(page, profile)
  }

  const accept_edited_profile = (profile: Profile) => {
    if (active_profile_page.current !== page || profile_update_target?.id !== profile.id) return
    const module = module_ref.current
    const next = {
      ...module,
      settings: accept_profile_update(module.settings, data.module_type, profile.id, profile.revision),
    }
    if (on_change) {
      on_change(next)
      on_checkpoint?.(next)
    }
    notify(`Profil „${profile.name}“ aktualisiert`)
    reload_profiles()
  }

  const settings = ordered_module_settings(data.module_type.settings)
  const module_content = <div className={`module-settings-form${read_only ? ' read-only' : ''}`}>
    <div className="module-settings-fields">
      {revision_hints.length > 0 && <div className="module-settings-local-hints" role="status">
        {revision_hints.map(({ kind, id, name, text, accept_revision }) => (
          <div key={`${kind}-${id}`}>
            <div className="module-settings-local-hint">
              <span><IssueMark issues={[text]} /><span>{text}</span></span>
              {!read_only && accept_revision !== undefined && (kind === 'preset'
                ? <Button label="Übernehmen" size="md" disabled={applying_update} on_click={() => { void accept_preset_update(accept_revision, name) }} />
                : on_change && <Button label="Übernehmen" size="md" on_click={() => accept_profile_revision(id, accept_revision)} />)}
            </div>
            {kind === 'preset' && accept_revision !== undefined && preset_update_error && <div className="form-field-error" role="alert">{preset_update_error}</div>}
          </div>
        ))}
      </div>}
      {preset_save_error && <div className="form-field-error" role="alert">{preset_save_error}</div>}
      {path_hints.length > 0 && <div className="module-settings-local-hints" role="status">
        {path_hints.map(({ key, hint }, index) => {
          const action = hint.action
          return <div className="module-settings-local-hint" key={`${key}-${index}`}>
            <span>{hint.text}</span>
            {action?.kind === 'bind' && <span title={local_hints?.dirty ? 'Erst speichern oder verwerfen' : undefined}>
              <Button label={action.label} size="md" on_click={() => { void local_hints?.on_bind(action.worker_id) }}
                disabled={!local_hints?.can_edit || local_hints.dirty || local_hints.binding} />
            </span>}
            {action?.kind === 'link' && <Button label={action.label} size="md" href={action.href} />}
          </div>
        })}
      </div>}
      {(show_preset_meta || show_preset_select) && <div className="form-name-block">
        {show_preset_select && <div className="form-field">
          <label htmlFor="module-preset" className="form-field-label">Preset</label>
          <div className="form-field-control">
            <select id="module-preset" className="input" value={selected_preset_id} disabled={read_only || saving_preset || !presets || (!unavailable_preset && (!lock_keys_known || preset_display.locked)) || preset_options.length === 0}
              onChange={event => apply_selected_preset(event.target.value)}>
              {!selected_preset_id && <option value="" disabled>Preset wählen</option>}
              {preset_options.map(option => <option key={option.preset.id} value={option.preset.id}>{option.label}</option>)}
            </select>
          </div>
        </div>}
        {show_preset_meta && <>
          <div className="form-field">
            <label htmlFor="editor-preset-name" className="form-field-label">Presetname</label>
            <div className="form-field-control">
              <input id="editor-preset-name" className={`input${preset_name_message ? ' input-error' : ''}`} value={preset_name}
                disabled={read_only || saving_preset || name_locked} aria-invalid={Boolean(preset_name_message) || undefined}
                aria-describedby={preset_name_message ? 'editor-preset-name-error' : undefined}
                onChange={event => change_meta({ name: event.target.value })} />
              {preset_name_message && <div id="editor-preset-name-error" className="form-field-error" role="alert">{preset_name_message}</div>}
              {!updating && all_presets_error && <div className="form-field-error" role="alert">Namensprüfung konnte nicht geladen werden.</div>}
            </div>
          </div>
          <div className="form-field">
            <label htmlFor="editor-preset-description" className="form-field-label">Beschreibung</label>
            <div className="form-field-control">
              <textarea id="editor-preset-description" className={`input${preset_description_message ? ' input-error' : ''}`} rows={4}
                value={preset_description} disabled={read_only || saving_preset} aria-invalid={Boolean(preset_description_message) || undefined}
                aria-describedby={preset_description_message ? 'editor-preset-description-error' : undefined}
                onChange={event => change_meta({ description: event.target.value })} />
              {preset_description_message && <div id="editor-preset-description-error" className="form-field-error" role="alert">{preset_description_message}</div>}
            </div>
          </div>
        </>}
      </div>}
      <FormSection title="Einstellungen">
        {(lock_keys_known || is_admin || unavailable_preset) && settings.map(spec => {
          const display = preset_setting_display(spec.key, locked_keys, lock_keys_known ? stored_hidden_keys : [], Boolean(is_admin))
          if (display.hidden) return null
          const is_locked = unavailable_preset || !lock_keys_known || display.locked
          if (spec.type === 'rows') {
            const fields = row_fields(spec, is_locked)
            const rows = block_rows(spec, data.module.settings)
            return (
              <div key={spec.key}>
                {spec.layout === 'blocks' ? <OutputList
                  setting={spec} rows={rows} read_only={!sidebar || fields.read_only} expandable={sidebar} block={fields}
                  profiles={profiles} refs={profile_ref_info ?? {}} error={fields.error} path_error={fields.path_error} on_change={fields.on_change}
                  on_profile_change={fields.on_block_profile_change}
                  open_row_id={open_output_after_change(open_output, rows)} on_open_row_change={set_open_output}
                  on_new_profile={fields.on_new_profile}
                  on_edit_profile={open_profile(spec, 'edit')}
                /> : <RowsField {...fields}
                  on_profile_change={on_change ? (row_index, profile) => {
                    on_change({ ...data.module, settings: choose_profile(data.module.settings, spec.key, row_index, profile, data.module_type) })
                  } : undefined}
                />}
              </div>
            )
          }
          const current_path = spec.type === 'path' ? to_path_ref(data.module.settings[spec.key]).path : null
          const check_error = current_path === null ? undefined : path_check_error(spec.key, current_path)
          const field = (
            <FormField
              spec={spec}
              value={data.module.settings[spec.key]}
              disabled={read_only || is_locked}
              error={check_error ?? errors[spec.key]}
              on_change={value => {
                if (spec.type === 'extensions') set_focus_key(spec.key)
                update_settings(spec.key, value)
              }}
            />
          )
          if (spec.type !== 'extensions') return <div key={spec.key}>{field}</div>
          return (
            <div key={spec.key} onBlur={event => {
              if (event.relatedTarget && event.currentTarget.contains(event.relatedTarget as Node)) return
              if (read_only || is_locked) return
              const raw = String(data.module.settings[spec.key] ?? spec.default ?? '')
              const normalized = parse_extensions(raw)
              if (normalized.invalid !== null) return
              const value = normalized.values.join(', ')
              if (value !== raw) update_settings(spec.key, value)
            }}>
              {field}
            </div>
          )
        })}
      </FormSection>
    </div>
  </div>

  if (!sidebar) return module_content

  const displayed_page = page_valid ? page : current_page(initial_navigation.stack)
  const direction = page_valid ? navigation.direction : 'back'
  if (displayed_page.kind === 'profile' && profile_kind) {
    return <EditModuleProfile key={JSON.stringify([displayed_page, profile_reference?.id])}
      reference={profile_reference} kind={profile_kind} module_type_id={data.module_type.id} profiles={profiles ?? []}
      update_target={profile_update_target} reference_name={profile_reference_name} initial_name={displayed_page.mode === 'new' ? '' : profile_reference_name}
      read_only={!editable_page} direction={direction}
      on_cancel={back} on_saved={accept_edited_profile} on_created={accept_created_profile} />
  }
  const root = displayed_page.kind === 'module'
  const heading = root
    ? { icon: data.module_type.icon, title: <>{data.module.name}<span className="module-settings-header-type"> · {data.module_type.name}</span></> }
    : { icon: 'settings', title: 'Profil bearbeiten' }
  const profile_action_name = profile_reference_name || profile_update_target?.name || ''
  const profile_initial_name = displayed_page.kind === 'profile' && displayed_page.mode === 'new' ? '' : profile_reference_name
  const profile_updating = Boolean(profile_action_name) && profile_initial_name.trim() === profile_action_name.trim()
  return <>
    <header className="module-settings-header">
      {!root && <Button label="Zurück" icon="arrow-left" size="md" icon_only on_click={back} />}
      <span className="module-node-icon"><Icon name={heading.icon} size="sm" /></span>
      <span className="module-settings-header-title">{heading.title}</span>
      {root && read_only && <Icon name="lock" size="sm" />}
      <span className="module-settings-header-spacer" />
      {root && show_preset_actions && <Button label={updating ? 'Preset aktualisieren' : 'Neues Preset anlegen'}
        variant={save_preset_disabled ? 'normal' : 'primary'} disabled={save_preset_disabled} title={save_preset_title} on_click={save_preset} />}
      {!root && <Button label={profile_updating ? 'Profil aktualisieren' : 'Neues Profil anlegen'} variant="normal" disabled on_click={() => {}} />}
      {sidebar && <Button label="Verwerfen" icon="undo" size="md" on_click={discard} disabled={discard_disabled || !root} />}
    </header>
    <div className="module-settings-viewport">
      <div key={JSON.stringify(displayed_page)} className={`module-settings-body${direction ? ` page-${direction}` : ''}`}>
        {root && module_content}
        {displayed_page.kind === 'profile' && <div className="form-field-error" role="alert">Profil-Stand nicht gefunden</div>}
      </div>
    </div>
  </>
}

export function ModuleSettingsPanel({ data, on_change, read_only = false, width, on_width_change, on_profile_mask_open_change, can_discard, on_discard, on_checkpoint }: Props) {
  const drag = useRef<{ pointer_id: number; start_x: number; start_width: number } | null>(null)
  const [resizing, set_resizing] = useState(false)

  const end_drag = (event: PointerEvent<HTMLDivElement>) => {
    if (drag.current?.pointer_id !== event.pointerId) return
    drag.current = null
    set_resizing(false)
  }

  return (
    <aside className="module-settings" style={{ width }}>
      <div
        className={`module-settings-resizer${resizing ? ' active' : ''}`}
        role="separator"
        aria-orientation="vertical"
        aria-label="Breite ändern"
        onPointerDown={event => {
          if (drag.current || event.button !== 0) return
          event.preventDefault()
          event.currentTarget.setPointerCapture(event.pointerId)
          drag.current = { pointer_id: event.pointerId, start_x: event.clientX, start_width: width }
          set_resizing(true)
        }}
        onPointerMove={event => {
          if (!drag.current || drag.current.pointer_id !== event.pointerId) return
          on_width_change(drag.current.start_width + drag.current.start_x - event.clientX)
        }}
        onPointerUp={end_drag}
        onPointerCancel={end_drag}
        onLostPointerCapture={end_drag}
      />
      <ModuleSettingsForm key={data.module.id} data={data} on_change={on_change} read_only={read_only} sidebar on_profile_mask_open_change={on_profile_mask_open_change}
        can_discard={can_discard} on_discard={on_discard} on_checkpoint={on_checkpoint} />
    </aside>
  )
}
