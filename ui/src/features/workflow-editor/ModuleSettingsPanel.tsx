import { useContext, useEffect, useRef, useState, type PointerEvent } from 'react'
import { FormField, FormSection } from '../../components/FormField'
import { Icon } from '../../components/Icon'
import { RowsField } from '../../components/RowsField'
import { ApiError, get_profile_refs, get_preset_revision, list_presets, list_profiles } from '../../data/api'
import { use_auth_user } from '../../data/auth'
import { use_data } from '../../data/use_data'
import type { FieldValue, PresetRevision, ProfileRef, WorkflowModule } from '../../data/types'
import { parse_extensions, setting_errors } from '../../lib/module_settings'
import { module_outputs } from '../../lib/module_outputs'
import { accept_profile_update, choose_profile, module_profile_refs, profile_hints } from '../../lib/profiles'
import { check_messages, local_paths, path_hint } from '../../lib/local_hints'
import { to_path_ref } from '../../lib/path_ref'
import { LocalHintsContext } from './ModuleNode'
import type { ModuleNodeData } from './editor_types'
import { output_color } from '../../theme/status'
import { apply_preset, apply_preset_update, preset_ref, preset_setting_display, remove_preset } from '../../lib/presets'
import { module_preset_options } from '../../lib/presets'
import { SavePresetPanel } from './SavePresetPanel'

interface Props {
  data: ModuleNodeData
  on_change: (module: WorkflowModule) => void
  read_only?: boolean
  width: number
  on_width_change: (width: number) => void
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
export function ModuleSettingsForm({ data, on_change, read_only = false }: { data: ModuleNodeData; on_change?: (module: WorkflowModule) => void; read_only?: boolean }) {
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
  const { data: available_profiles } = use_data(() => has_profiles ? list_profiles(data.module.type_id) : Promise.resolve([]), [data.module.type_id, has_profiles], { live: ['profiles', 'object_shares'] })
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
  const preset_options = module_preset_options(presets ?? [], data.module_type, Boolean(is_admin))
  const errors = setting_errors(data.module_type, data.module.settings, focus_key)
  const path_hints = local_hints
    ? local_paths([data.module], [data.module_type]).flatMap(path => {
      const hint = path_hint(path.ref, local_hints.detected, local_hints.workers, { can_edit: local_hints.can_edit, is_admin: local_hints.is_admin })
      return hint ? [{ key: path.key, hint }] : []
    })
    : []
  const update_settings = (key: string, value: FieldValue) => {
    if (!read_only) on_change?.({ ...data.module, settings: { ...data.module.settings, [key]: value } })
  }
  const apply_selected_preset = (preset_id: string) => {
    if (read_only || !on_change) return
    const selected = presets?.find(preset => preset.id === preset_id)
    if (!selected && !is_admin) return
    const settings = selected ? apply_preset(data.module.settings, selected) : remove_preset(data.module.settings)
    on_change({
      ...data.module,
      name: selected?.name ?? data.module_type.name,
      description: selected?.description ?? data.module_type.description,
      settings,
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

  return (
    <div className={`module-settings-form${read_only ? ' read-only' : ''}`}>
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
            <select id="module-preset" className="input" value={current_preset_ref?.id ?? ''} disabled={read_only || !presets || !lock_keys_known || preset_selection_locked}
              onChange={event => apply_selected_preset(event.target.value)}>
              {preset_options.map(option => <option key={option.preset?.id ?? 'none'} value={option.preset?.id ?? ''}>{option.label}</option>)}
              {graph_preset?.deleted && current_preset_ref && !presets?.some(preset => preset.id === current_preset_ref.id) && <option value={current_preset_ref.id}>{graph_preset.name}</option>}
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
                  profiles={available_profiles}
                  refs={profile_ref_info}
                  on_profile_change={on_change ? (row_index, profile) => {
                    on_change({ ...data.module, settings: choose_profile(data.module.settings, spec.key, row_index, profile, data.module_type) })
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
          const check = current_path === null ? undefined : local_hints?.checks.find(item =>
            item.module_id === data.module.id && item.key === spec.key && item.path === current_path,
          )
          const check_error = check && check.status !== 'ok' ? check_messages([check])[data.module.id] : undefined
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
  )
}

export function ModuleSettingsPanel({ data, on_change, read_only = false, width, on_width_change }: Props) {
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
      <header className="module-settings-header">
        <span className="module-node-icon"><Icon name={data.module_type.icon} size={14} /></span>
        <span>{data.module.name} · {data.module_type.name}</span>
        {read_only && <Icon name="lock" size={14} />}
      </header>
      <div className="module-settings-body">
        <ModuleSettingsForm data={data} on_change={on_change} read_only={read_only} />
      </div>
    </aside>
  )
}
