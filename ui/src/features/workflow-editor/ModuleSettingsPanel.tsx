import { useContext, useEffect, useLayoutEffect, useRef, useState, type PointerEvent } from 'react'
import { FormField, FormSection } from '../../components/FormField'
import { Icon } from '../../components/Icon'
import { RowsField } from '../../components/RowsField'
import { ApiError, get_preset_revision, list_presets } from '../../data/api'
import { use_auth_user } from '../../data/auth'
import { use_data } from '../../data/use_data'
import type { FieldValue, PresetRevision, WorkflowModule } from '../../data/types'
import { parse_extensions, setting_errors } from '../../lib/module_settings'
import { module_outputs } from '../../lib/module_outputs'
import { check_messages, local_paths, path_hint } from '../../lib/local_hints'
import { to_path_ref } from '../../lib/path_ref'
import { LocalHintsContext } from './ModuleNode'
import type { ModuleNodeData } from './editor_types'
import { output_color } from '../../theme/status'
import { apply_preset, apply_preset_update, hidden_setting_keys, preset_ref, remove_preset } from '../../lib/presets'
import { SavePresetPanel } from './SavePresetPanel'

interface Props {
  data: ModuleNodeData
  on_change: (module: WorkflowModule) => void
  read_only?: boolean
  width: number
  on_width_change: (width: number) => void
}

const preset_revision_cache = new Map<string, Promise<PresetRevision>>()

function cached_preset_revision(id: string, revision: number): Promise<PresetRevision> {
  const key = JSON.stringify([id, revision])
  const cached = preset_revision_cache.get(key)
  if (cached) return cached
  const request = get_preset_revision(id, revision)
  preset_revision_cache.set(key, request)
  void request.catch(() => {
    if (preset_revision_cache.get(key) === request) preset_revision_cache.delete(key)
  })
  return request
}

/** Settings form generated from the module type description. */
export function ModuleSettingsForm({ data, on_change, read_only = false, width }: { data: ModuleNodeData; on_change?: (module: WorkflowModule) => void; read_only?: boolean; width?: number }) {
  const description_ref = useRef<HTMLTextAreaElement>(null)
  const module_ref = useRef(data.module)
  module_ref.current = data.module
  const [focus_key, set_focus_key] = useState<string | null>(null)
  const [save_preset_open, set_save_preset_open] = useState(false)
  const [applying_update, set_applying_update] = useState(false)
  const [preset_update_error, set_preset_update_error] = useState<string | null>(null)
  const [lock_state, set_lock_state] = useState<{ key: string; keys: string[] | null; error: string | null } | null>(null)
  const local_hints = useContext(LocalHintsContext)
  const user = use_auth_user()
  const is_admin = user?.role === 'admin'
  const { data: presets } = use_data(() => on_change ? list_presets(data.module.type_id) : Promise.resolve([]), [data.module.type_id, Boolean(on_change)], { live: ['presets'] })
  const current_preset_ref = preset_ref(data.module.settings)
  const preset_key = current_preset_ref ? JSON.stringify([current_preset_ref.id, current_preset_ref.revision]) : 'none'
  const graph_locked_key = data.module.preset?.locked_keys.join('\0') ?? ''
  const graph_preset_key = JSON.stringify([data.module.preset?.id ?? null, data.module.preset?.revision ?? null, graph_locked_key])

  useLayoutEffect(() => {
    const element = description_ref.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = `${element.scrollHeight}px`
  }, [data.module.description, width])

  useEffect(() => {
    if (!current_preset_ref) {
      set_lock_state({ key: preset_key, keys: [], error: null })
      return
    }
    if (data.module.preset?.id === current_preset_ref.id && data.module.preset.revision === current_preset_ref.revision) {
      set_lock_state({ key: preset_key, keys: data.module.preset.locked_keys, error: null })
      return
    }
    let active = true
    set_lock_state({ key: preset_key, keys: null, error: null })
    void cached_preset_revision(current_preset_ref.id, current_preset_ref.revision)
      .then(revision => { if (active) set_lock_state({ key: preset_key, keys: revision.locked_keys, error: null }) })
      .catch(() => { if (active) set_lock_state({ key: preset_key, keys: null, error: 'Gesperrte Einstellungen konnten nicht geladen werden.' }) })
    return () => { active = false }
  }, [preset_key, graph_preset_key])

  const lock_keys_known = !current_preset_ref || (lock_state?.key === preset_key && lock_state.keys !== null)
  const locked_keys = lock_state?.key === preset_key && lock_state.keys ? lock_state.keys : []
  const hidden_keys = hidden_setting_keys(lock_keys_known ? locked_keys : data.module_type.settings.map(spec => spec.key), is_admin)
  const lock_load_error = lock_state?.key === preset_key ? lock_state.error : null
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
    const settings = selected ? apply_preset(data.module.settings, selected) : remove_preset(data.module.settings)
    on_change({ ...data.module, settings })
  }
  const matching_graph_preset = current_preset_ref
    && data.module.preset?.id === current_preset_ref.id
    && data.module.preset.revision === current_preset_ref.revision
  const has_preset_update = Boolean(matching_graph_preset && data.module.preset && data.module.preset.current_revision > current_preset_ref!.revision)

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
      on_change?.({
        ...current_module,
        settings: apply_preset_update(current_module.settings, old_revision.settings, new_revision.settings, new_revision.locked_keys, new_revision.revision),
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
      <p className="muted">{data.module_type.description}</p>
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
      <FormSection title="Allgemein">
        <div onBlur={read_only ? undefined : () => {
          if (!data.module.name.trim()) on_change?.({ ...data.module, name: data.module_type.name })
        }}>
          <FormField
            spec={{ key: 'module_name', label: 'Name', type: 'text' }}
            value={data.module.name}
            disabled={read_only}
            on_change={value => { if (!read_only) on_change?.({ ...data.module, name: String(value) }) }}
          />
        </div>
        <div className="form-field">
          <label htmlFor="field-module_description" className="form-field-label">Beschreibung</label>
          <div className="form-field-control">
            <textarea
              ref={description_ref}
              id="field-module_description"
              className="input module-settings-description"
              rows={1}
              value={data.module.description ?? ''}
              disabled={read_only}
              onChange={event => { if (!read_only) on_change?.({ ...data.module, description: event.target.value }) }}
            />
          </div>
        </div>
      </FormSection>
      <FormSection title={`Einstellungen · ${data.module_type.name}`}>
        {on_change && <div className="form-field">
          <label htmlFor="module-preset" className="form-field-label">Preset</label>
          <div className="form-field-control">
            <select id="module-preset" className="input" value={current_preset_ref?.id ?? ''} disabled={read_only || !presets}
              onChange={event => apply_selected_preset(event.target.value)}>
              <option value="">Kein Preset</option>
              {presets?.map(preset => <option key={preset.id} value={preset.id}>{preset.name}</option>)}
            </select>
          </div>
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
          if (hidden_keys.includes(spec.key)) return null
          const is_locked = !lock_keys_known || locked_keys.includes(spec.key)
          if (spec.type === 'rows') return (
            <div key={spec.key}>
              <RowsField
                setting={spec}
                value={data.module.settings[spec.key]}
                read_only={read_only || is_locked}
                error={errors[spec.key]}
                on_change={value => update_settings(spec.key, value)}
              />
              {is_locked && <div className="form-field-help">{lock_keys_known ? 'Im Preset gesperrt' : 'Einstellungen konnten nicht geladen werden.'}</div>}
            </div>
          )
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
              addon={is_locked ? <span className="form-field-help">{lock_keys_known ? 'Im Preset gesperrt' : 'Einstellungen konnten nicht geladen werden.'}</span> : undefined}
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
        {!read_only && on_change && <div className="module-settings-preset-save">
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
      {save_preset_open && <SavePresetPanel
        module={data.module}
        module_type={data.module_type}
        presets={presets ?? []}
        on_close={() => set_save_preset_open(false)}
        on_saved={reference => on_change?.({
          ...module_ref.current,
          settings: { ...module_ref.current.settings, _preset: reference },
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
        <span>{data.module.name}</span>
        {read_only && <Icon name="lock" size={14} />}
      </header>
      <div className="module-settings-body">
        <ModuleSettingsForm data={data} on_change={on_change} read_only={read_only} width={width} />
      </div>
    </aside>
  )
}
