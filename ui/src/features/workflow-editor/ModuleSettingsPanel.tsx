import { useContext, useEffect, useLayoutEffect, useRef, useState, type PointerEvent } from 'react'
import { FormField, FormSection } from '../../components/FormField'
import { Icon } from '../../components/Icon'
import { RowsField } from '../../components/RowsField'
import { Toolbar } from '../../components/Toolbar'
import { ApiError, create_profile, get_profile_refs, get_preset_revision, list_presets, list_profiles } from '../../data/api'
import { use_auth_user } from '../../data/auth'
import { use_data } from '../../data/use_data'
import type { FieldSpec, FieldValue, ModuleSettingColumn, PresetRevision, Profile, ProfileKind, ProfileRef, RowValue, WorkflowModule } from '../../data/types'
import { parse_extensions, rename_block_for_profile, run_block_profile_request, setting_errors } from '../../lib/module_settings'
import { module_outputs } from '../../lib/module_outputs'
import { accept_profile_update, choose_profile, column_profile_kind, default_profile_values, get_path, module_profile_refs, profile_hints, profile_name_taken, profile_save_blocked, prune_profile_values, visible_profile_fields } from '../../lib/profiles'
import { check_messages, local_path_hint, local_paths, row_path_key } from '../../lib/local_hints'
import { to_path_ref } from '../../lib/path_ref'
import { LocalHintsContext } from './ModuleNode'
import type { ModuleNodeData } from './editor_types'
import { output_color } from '../../theme/status'
import { apply_preset, apply_preset_update, preset_ref, preset_setting_display } from '../../lib/presets'
import { module_preset_options } from '../../lib/presets'
import { SavePresetPanel } from './SavePresetPanel'
import { ProfileForm } from '../profiles/ProfileForm'

interface Props {
  data: ModuleNodeData
  on_change: (module: WorkflowModule) => void
  read_only?: boolean
  width: number
  on_width_change: (width: number) => void
}

type ProfileTarget = { setting_key: string; row_id: string; column_key: string; kind: string }

interface SettingsFormProps {
  data: ModuleNodeData
  on_change?: (module: WorkflowModule) => void
  read_only?: boolean
  profile_target?: ProfileTarget | null
  on_profile_target_change?: (target: ProfileTarget | null) => void
}

type PresetRevisionWithHidden = PresetRevision & { hidden_keys?: string[] }
type GraphPresetInfo = NonNullable<WorkflowModule['preset']> & { hidden_keys?: string[]; deleted?: boolean }

const preset_revision_cache = new Map<string, Promise<PresetRevisionWithHidden>>()

function cached_preset_revision(id: string, revision: number): Promise<PresetRevisionWithHidden> {
  const key = JSON.stringify([id, revision])
  const cached = preset_revision_cache.get(key)
  if (cached) return cached
  const request = get_preset_revision(id, revision) as Promise<PresetRevisionWithHidden>
  preset_revision_cache.set(key, request)
  void request.catch(() => {
    if (preset_revision_cache.get(key) === request) preset_revision_cache.delete(key)
  })
  return request
}


function PresetSettingIndicator({ icon }: { icon: 'lock' | 'eye-off' }) {
  if (icon === 'lock') return <Icon name="lock" size={14} />
  return (
    <span aria-hidden="true" style={{ position: 'relative', display: 'inline-flex' }}>
      <Icon name="eye" size={14} />
      <svg width="14" height="14" viewBox="0 0 14 14" style={{ position: 'absolute', inset: 0 }}>
        <path d="M2 2l10 10" stroke="currentColor" strokeWidth="1.5" />
      </svg>
    </span>
  )
}

/** Settings form generated from the module type description. */
export function ModuleSettingsForm({ data, on_change, read_only = false, profile_target, on_profile_target_change }: SettingsFormProps) {
  const module_ref = useRef(data.module)
  module_ref.current = data.module
  const [focus_key, set_focus_key] = useState<string | null>(null)
  const [save_preset_open, set_save_preset_open] = useState(false)
  const [applying_update, set_applying_update] = useState(false)
  const [preset_update_error, set_preset_update_error] = useState<string | null>(null)
  const [lock_state, set_lock_state] = useState<{ key: string; locked_keys: string[] | null; hidden_keys: string[] | null; error: string | null } | null>(null)
  const local_hints = useContext(LocalHintsContext)
  const user = use_auth_user()
  const is_admin = user?.role === 'admin'
  const { data: presets } = use_data(() => on_change ? list_presets(data.module.type_id) : Promise.resolve([]), [data.module.type_id, Boolean(on_change)], { live: ['presets', 'object_shares'] })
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
  const { data: profile_ref_info } = use_data<Record<string, ProfileRef>>(() => has_profiles && profile_reference_ids.length ? get_profile_refs(profile_reference_ids) : Promise.resolve({}), [data.module.type_id, has_profiles, profile_reference_key], { live: ['profiles', 'object_shares'] })
  const current_preset_ref = preset_ref(data.module.settings)
  const graph_preset = data.module.preset as GraphPresetInfo | null | undefined
  const preset_key = current_preset_ref ? JSON.stringify([current_preset_ref.id, current_preset_ref.revision]) : 'none'
  const graph_locked_key = [...(graph_preset?.locked_keys ?? []), ...(graph_preset?.hidden_keys ?? [])].join('\0')
  const graph_preset_key = JSON.stringify([graph_preset?.id ?? null, graph_preset?.revision ?? null, graph_locked_key, graph_preset?.deleted ?? false])


  useEffect(() => {
    if (!current_preset_ref) {
      set_lock_state({ key: preset_key, locked_keys: [], hidden_keys: [], error: null })
      return
    }
    if (graph_preset?.id === current_preset_ref.id && graph_preset.revision === current_preset_ref.revision) {
      set_lock_state({ key: preset_key, locked_keys: graph_preset.locked_keys, hidden_keys: graph_preset.hidden_keys ?? [], error: null })
      return
    }
    let active = true
    set_lock_state({ key: preset_key, locked_keys: null, hidden_keys: null, error: null })
    void cached_preset_revision(current_preset_ref.id, current_preset_ref.revision)
      .then(revision => { if (active) set_lock_state({ key: preset_key, locked_keys: revision.locked_keys, hidden_keys: revision.hidden_keys ?? [], error: null }) })
      .catch(() => { if (active) set_lock_state({ key: preset_key, locked_keys: null, hidden_keys: null, error: 'Gesperrte Einstellungen konnten nicht geladen werden.' }) })
    return () => { active = false }
  }, [preset_key, graph_preset_key])

  const lock_keys_known = !current_preset_ref || (lock_state?.key === preset_key && lock_state.locked_keys !== null && lock_state.hidden_keys !== null)
  const stored_locked_keys = lock_state?.key === preset_key ? lock_state.locked_keys ?? [] : []
  const stored_hidden_keys = lock_state?.key === preset_key ? lock_state.hidden_keys ?? [] : []
  const locked_keys = lock_keys_known ? [...stored_locked_keys, ...stored_hidden_keys] : data.module_type.settings.map(spec => spec.key)
  const lock_load_error = lock_state?.key === preset_key ? lock_state.error : null
  const preset_options = module_preset_options(presets ?? [], data.module_type)
  const selected_preset_id = current_preset_ref && !graph_preset?.deleted
    && presets?.some(preset => preset.id === current_preset_ref.id) ? current_preset_ref.id : ''
  const errors = setting_errors(data.module_type, data.module.settings, focus_key, true)
  const path_hints = local_hints
    ? local_paths([data.module], [data.module_type]).flatMap(path => {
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
  const preset_selection_locked = Boolean(current_preset_ref && lock_keys_known && stored_locked_keys.includes('_preset'))
  const matching_graph_preset = current_preset_ref
    && data.module.preset?.id === current_preset_ref.id
    && data.module.preset.revision === current_preset_ref.revision
  const has_preset_update = Boolean(matching_graph_preset && graph_preset && !graph_preset.deleted && graph_preset.current_revision > current_preset_ref!.revision)

  const accept_preset_update = async () => {
    const reference = current_preset_ref
    const current_revision = data.module.preset?.current_revision
    if (!reference || !current_revision || applying_update) return
    set_applying_update(true)
    set_preset_update_error(null)
    try {
      const [old_revision, new_revision] = await Promise.all([
        cached_preset_revision(reference.id, reference.revision),
        cached_preset_revision(reference.id, current_revision),
      ])
      const current_module = module_ref.current
      const current_reference = preset_ref(current_module.settings)
      if (!current_reference || current_reference.id !== reference.id || current_reference.revision !== reference.revision) return
      const updated_preset = presets?.find(preset => preset.id === reference.id)
      on_change?.({
        ...current_module,
        ...(updated_preset ? { name: updated_preset.name, description: updated_preset.description } : {}),
        settings: apply_preset_update(current_module.settings, old_revision.settings, new_revision.settings, new_revision.locked_keys, new_revision.revision, new_revision.hidden_keys ?? []),
      })
    } catch (error) {
      const detail = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : 'Preset-Stände konnten nicht geladen werden.'
      set_preset_update_error(detail)
    } finally {
      set_applying_update(false)
    }
  }

  const update_block_profile = (spec: FieldSpec, row_index: number, column: ModuleSettingColumn, profile: Profile | null) => {
    if (!on_change || read_only || locked_keys.includes(spec.key)) return
    const module = module_ref.current
    const rows = module.settings[spec.key] ?? spec.default
    if (!Array.isArray(rows)) return
    const row = (rows as RowValue[])[row_index]
    if (!row || (profile && column_profile_kind(column, row) !== profile.kind)) return
    const settings = choose_profile({ ...module.settings, [spec.key]: rows }, spec.key, row_index, profile, data.module_type)
    const updated = settings[spec.key] as RowValue[]
    const previous = row[column.key]
    const previous_id = previous && typeof previous === 'object' && 'id' in previous ? previous.id : undefined
    const previous_name = previous_id === undefined ? undefined
      : profiles?.find(item => item.id === previous_id)?.name ?? profile_ref_info?.[previous_id]?.name
    on_change({ ...module, settings: { ...settings, [spec.key]: updated.map((item, index) =>
      index === row_index ? rename_block_for_profile(row, item, profile, previous_name) : item) } })
  }
  const profile_kind = profile_target && data.module_type.profiles?.find(kind => kind.kind === profile_target.kind)
  const accept_created_profile = (profile: Profile) => {
    if (!profile_target) return
    const spec = data.module_type.settings.find(setting => setting.key === profile_target.setting_key && setting.layout === 'blocks')
    const column = spec?.columns?.find(item => item.key === profile_target.column_key && item.type === 'profile')
    const rows = spec && (module_ref.current.settings[spec.key] ?? spec.default)
    const row_index = Array.isArray(rows) ? (rows as RowValue[]).findIndex(row => row?.id === profile_target.row_id) : -1
    if (spec && column && row_index >= 0) update_block_profile(spec, row_index, column, profile)
    on_profile_target_change?.(null)
    set_created_profiles(current => [...current, profile])
    reload_profiles()
  }

  return (<>
    <div className={`module-settings-form${read_only ? ' read-only' : ''}`} hidden={Boolean(profile_kind)}>
      <p className="muted">{data.module.description}</p>
      {path_hints.length > 0 && <div className="module-settings-local-hints" role="status">
        {path_hints.map(({ key, hint }, index) => {
          const action = hint.action
          return <div className="module-settings-local-hint" key={`${key}-${index}`}>
            <span>{hint.text}</span>
            {action?.kind === 'bind' && <span title={local_hints?.dirty ? 'Erst speichern oder verwerfen' : undefined}><button type="button" className="button" onClick={() => { void local_hints?.on_bind(action.worker_id) }} disabled={!local_hints?.can_edit || local_hints.dirty || local_hints.binding}>{action.label}</button></span>}
            {action?.kind === 'link' && <a className="button" href={action.href}>{action.label}</a>}
          </div>
        })}
      </div>}
      <FormSection title={`Einstellungen · ${data.module_type.name}`}>
        {on_change && data.module_type.settings.length > 0 && <div className="form-field">
          <label htmlFor="module-preset" className="form-field-label">Preset</label>
          <div className="form-field-control">
            <select id="module-preset" className="input" value={selected_preset_id} disabled={read_only || !presets || !lock_keys_known || preset_selection_locked}
              onChange={event => apply_selected_preset(event.target.value)}>
              {!selected_preset_id && <option value="" disabled>Preset wählen</option>}
              {preset_options.map(option => <option key={option.preset.id} value={option.preset.id}>{option.label}</option>)}
            </select>
            {preset_selection_locked && <span className="form-field-help module-preset-setting-status"><Icon name="lock" size={14} />Gesperrt</span>}
          </div>
        </div>}
        {graph_preset?.deleted && current_preset_ref && <div className="module-settings-local-hints" role="status">
          <div className="module-settings-local-hint"><span>Preset „{graph_preset.name}“ wurde gelöscht.</span></div>
        </div>}
        {has_preset_update && <div className="module-settings-local-hints" role="status">
          <div className="module-settings-local-hint">
            <span>Preset „{data.module.preset!.name}“ wurde geändert.</span>
            {!read_only && <button type="button" className="button" disabled={applying_update} onClick={() => { void accept_preset_update() }}>Übernehmen</button>}
          </div>
          {preset_update_error && <div className="form-field-error" role="alert">{preset_update_error}</div>}
        </div>}
        {lock_load_error && <div className="form-field-error" role="alert">{lock_load_error}</div>}
        {data.module_type.settings.map(spec => {
          const display = preset_setting_display(spec.key, locked_keys, lock_keys_known ? stored_hidden_keys : [], Boolean(is_admin))
          if (display.hidden) return null
          const is_locked = !lock_keys_known || display.locked
          const status = is_locked && <span className="form-field-help module-preset-setting-status">
            {lock_keys_known && display.icon && <PresetSettingIndicator icon={display.icon} />}
            {lock_keys_known ? display.hint : 'Einstellungen konnten nicht geladen werden.'}
          </span>
          if (spec.type === 'rows') {
            const setting_refs = module_profile_refs({ ...data.module_type, settings: [spec] }, data.module.settings)
            const setting_hints = profile_hints(setting_refs, profile_ref_info ?? {})
            return (
              <div key={spec.key}>
                <RowsField
                  setting={spec}
                  value={data.module.settings[spec.key]}
                  read_only={read_only || is_locked}
                  error={errors[spec.key]}
                  profiles={profiles}
                  mark_required
                  worker_names={worker_names ?? undefined}
                  path_error={(row_index, column_key, path) => path_check_error(row_path_key(spec.key, row_index, column_key), path)}
                  refs={profile_ref_info}
                  on_profile_change={on_change ? (row_index, profile) => {
                    on_change({ ...data.module, settings: choose_profile(data.module.settings, spec.key, row_index, profile, data.module_type) })
                  } : undefined}
                  on_block_profile_change={(row_index, column, profile) => update_block_profile(spec, row_index, column, profile)}
                  on_new_profile={on_change && on_profile_target_change && !is_locked && !read_only && spec.layout === 'blocks'
                    ? (row_id, column_key, kind) => {
                      if (data.module_type.profiles?.some(item => item.kind === kind)) on_profile_target_change({ setting_key: spec.key, row_id, column_key, kind })
                    } : undefined}
                  on_change={value => update_settings(spec.key, value)}
                />
                {setting_hints.length > 0 && <div className="module-settings-local-hints" role="status">
                  {setting_hints.map(hint => {
                    const current_revision = profile_ref_info?.[hint.id]?.current_revision
                    const can_accept = hint.can_accept && current_revision !== undefined && !read_only && !is_locked && Boolean(on_change)
                    return <div className="module-settings-local-hint" key={hint.id}>
                      <span>{hint.text}</span>
                      {can_accept && <button type="button" className="button" onClick={() => on_change?.({
                        ...data.module,
                        settings: accept_profile_update(data.module.settings, data.module_type, hint.id, current_revision),
                      })}>Übernehmen</button>}
                    </div>
                  })}
                </div>}
                {status}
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
              addon={status}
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
        {!read_only && on_change && is_admin && data.module_type.settings.length > 0 && <div className="module-settings-preset-save">
          <button type="button" className="button" onClick={() => set_save_preset_open(true)}>Als Preset speichern</button>
        </div>}
      </FormSection>
      <FormSection title="Ausgänge">
        {module_outputs(data.module_type, data.module.settings).map(output => (
          <div key={output.id} className="module-settings-output">
            <b style={{ color: output_color(output.id) }}>{output.label}</b>
            <span className="dim">{output.description}</span>
          </div>
        ))}
      </FormSection>
      {save_preset_open && is_admin && <SavePresetPanel
        module={data.module}
        module_type={data.module_type}
        presets={presets ?? []}
        on_close={() => set_save_preset_open(false)}
        on_saved={preset => on_change?.({
          ...module_ref.current,
          name: preset.name,
          description: preset.description,
          settings: { ...module_ref.current.settings, _preset: { id: preset.id, revision: preset.revision } },
        })}
      />}
    </div>
    {profile_kind && <NewModuleProfile kind={profile_kind} module_type_id={data.module_type.id} profiles={profiles ?? []}
      on_cancel={() => on_profile_target_change?.(null)} on_created={accept_created_profile} />}
  </>)
}

interface NewModuleProfileProps {
  kind: ProfileKind
  module_type_id: string
  profiles: readonly Profile[]
  on_cancel: () => void
  on_created: (profile: Profile) => void
}

function NewModuleProfile({ kind, module_type_id, profiles, on_cancel, on_created }: NewModuleProfileProps) {
  const [name, set_name] = useState('')
  const [values, set_values] = useState(() => default_profile_values(kind))
  const [field_errors, set_field_errors] = useState<Record<string, string>>({})
  const [name_error, set_name_error] = useState('')
  const [form_error, set_form_error] = useState('')
  const [saving, set_saving] = useState(false)
  const pending = useRef<AbortController | null>(null)
  const on_created_ref = useRef(on_created)
  on_created_ref.current = on_created
  useLayoutEffect(() => () => { pending.current?.abort() }, [])

  const duplicate_name = profile_name_taken(profiles, kind.kind, name)
  const visible_name_error = name_error || (duplicate_name && name.trim() ? `Name bereits vergeben: ${name.trim()}` : '')
  const save_blocked = !name.trim() || Boolean(visible_name_error) || profile_save_blocked(kind.fields, values)
  const update_values = (next: Record<string, unknown>) => {
    set_values(next)
    set_field_errors(current => Object.fromEntries(Object.entries(current).filter(([key]) =>
      Object.is(get_path(values, key), get_path(next, key)))))
    set_form_error('')
  }
  const save = async () => {
    if (pending.current || save_blocked) return
    const controller = new AbortController()
    pending.current = controller
    set_name_error('')
    set_field_errors({})
    set_form_error('')
    set_saving(true)
    const body = { module_type_id, kind: kind.kind, name, values: prune_profile_values(kind.fields, values) }
    let profile: Profile | null = null
    try {
      profile = await run_block_profile_request(signal => create_profile(body, signal), controller.signal)
    } catch (error) {
      if (controller.signal.aborted) return
      const detail = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
      const errors = error instanceof ApiError ? error.errors : {}
      set_field_errors(errors)
      const has_known_field_error = visible_profile_fields(kind.fields, values).some(field => field.type !== 'info' && errors[field.key])
      if (detail.startsWith('Name ') || detail === 'Name fehlt') set_name_error(detail)
      else if (!has_known_field_error) set_form_error(detail)
    } finally {
      if (pending.current === controller) pending.current = null
      if (!controller.signal.aborted) set_saving(false)
    }
    if (profile && !controller.signal.aborted) on_created_ref.current(profile)
  }

  return <div>
    {form_error && <div className="form-field-error" role="alert">{form_error}</div>}
    <FormField spec={{ key: 'editor-profile-name', label: 'Name', type: 'text' }} value={name} disabled={saving}
      error={visible_name_error} on_change={value => { set_name(String(value)); set_name_error(''); set_form_error('') }} />
    <ProfileForm kind_fields={kind.fields} values={values} on_change={update_values} errors={field_errors} read_only={saving} />
    <div className="rows-field-profile-actions"><Toolbar actions={[
      { label: 'Abbrechen', icon: 'close', on_click: on_cancel },
      { label: 'Anlegen', icon: 'plus', primary: true, disabled: saving || save_blocked, on_click: () => { void save() } },
    ]} /></div>
  </div>
}

export function ModuleSettingsPanel({ data, on_change, read_only = false, width, on_width_change }: Props) {
  const drag = useRef<{ pointer_id: number; start_x: number; start_width: number } | null>(null)
  const [resizing, set_resizing] = useState(false)
  const [profile_target, set_profile_target] = useState<ProfileTarget | null>(null)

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
      <header className="module-settings-header">
        {profile_target ? <button className="button" type="button" onClick={() => set_profile_target(null)}>← {data.module.name}</button> : <>
          <span className="module-node-icon"><Icon name={data.module_type.icon} size={14} /></span>
          <span>{data.module.name} · {data.module_type.name}</span>
          {read_only && <Icon name="lock" size={14} />}
        </>}
      </header>
      <div className="module-settings-body">
        <ModuleSettingsForm data={data} on_change={on_change} read_only={read_only}
          profile_target={profile_target} on_profile_target_change={set_profile_target} />
      </div>
    </aside>
  )
}
