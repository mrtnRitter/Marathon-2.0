import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { Handle, Position, useConnection, useUpdateNodeInternals, type NodeProps } from '@xyflow/react'
import { Icon } from '../../components/Icon'
import { IssueMark } from '../../components/IssueMark'
import { job_status_meta, module_counter_meta, output_color } from '../../theme/status'
import { module_output_groups } from '../../lib/module_outputs'
import { layered_output_rows } from '../../lib/output_decorations'
import { LayeredOutputs } from './OutputDecorationNode'
import type { ProfileRef } from '../../data/types'
import { module_profile_refs, module_revision_hints } from '../../lib/profiles'
import { preset_ref, preset_setting_display } from '../../lib/presets'
import type { BindLocalWorkerResult, LocalPathCheck } from '../../data/api'
import { local_paths, path_hint, visible_local_path_settings } from '../../lib/local_hints'
import type { DetectedWorker, HintWorker } from '../../lib/local_hints'
import { EditorActionsContext, EditorModeContext, ModuleProgressContext, type ModuleFlowNode } from './editor_types'
import { effective_progress_view, load_progress_view, next_available_progress_view, progress_fill, progress_label, progress_view_key, save_progress_view, type ProgressView } from '../../lib/module_progress'

const short_label = { new: 'neu', discovered: 'erfasst', waiting: 'wartet', running: 'läuft', done: 'erledigt', failed: 'Fehler' }

export interface LocalHintsContextValue {
  detected: DetectedWorker | undefined
  workers: HintWorker[]
  can_edit: boolean
  is_admin: boolean
  checks: LocalPathCheck[]
  dirty: boolean
  binding: boolean
  missing_preset_refs: ReadonlyMap<string, NonNullable<ReturnType<typeof preset_ref>>>
  profile_refs: Readonly<Record<string, ProfileRef>>
  register_profile_ids: (ids: string[]) => void
  on_bind: (worker_id: string) => Promise<BindLocalWorkerResult | null>
}

export const LocalHintsContext = createContext<LocalHintsContextValue | null>(null)

function known_lock_keys(keys: unknown): keys is string[] {
  return Array.isArray(keys) && keys.every(key => typeof key === 'string' && key.length > 0)
}

function progress_storage(): Storage | null {
  try { return typeof window === 'undefined' ? null : window.localStorage } catch { return null }
}

function progress_background(fill: number): string {
  const stop = String(fill * 100) + '%'
  return 'linear-gradient(to right, color-mix(in srgb, ' + job_status_meta.running.color + ' 18%, transparent) ' + stop + ', transparent ' + stop + ')'
}


/** Module box: input on top, labeled outputs at the bottom, live counters in monitor mode. */
export function ModuleNode({ data, selected }: NodeProps<ModuleFlowNode>) {
  const mode = useContext(EditorModeContext)
  const actions = useContext(EditorActionsContext)
  const connection_in_progress = useConnection(connection => connection.inProgress)
  const update_node_internals = useUpdateNodeInternals()
  const previous_connection_state = useRef(connection_in_progress)
  const { module, module_type } = data
  const progress_context = useContext(ModuleProgressContext)
  const progress_key = progress_view_key(progress_context?.workflow_id ?? '', module.id)
  const [progress_view, set_progress_view] = useState<ProgressView>(() => load_progress_view(progress_storage(), progress_key))
  const progress_entry = mode === 'monitor' ? progress_context?.modules[module.id] : undefined
  const displayed_progress_view = progress_entry ? effective_progress_view(progress_entry, progress_view) : null
  const progress_text = progress_entry && displayed_progress_view !== null ? progress_label(progress_entry, displayed_progress_view) : null
  const progress_amount = progress_entry ? progress_fill(progress_entry) : null
  const local_hints = useContext(LocalHintsContext)
  const register_profile_ids = local_hints?.register_profile_ids
  useEffect(() => {
    register_profile_ids?.(module_profile_refs(module_type, module.settings).map(reference => reference.id))
  }, [register_profile_ids, module_type, module.settings])
  const reference = preset_ref(module.settings)
  const preset = module.preset as (NonNullable<typeof module.preset> & { hidden_keys?: string[] }) | undefined
  const matching_preset = preset?.id === reference?.id && preset?.revision === reference?.revision ? preset : undefined
  const hidden = matching_preset?.hidden_keys
  const locked = matching_preset?.locked_keys
  const missing_preset = local_hints?.missing_preset_refs?.get(module.id)
  const revision_hints = module_revision_hints(module, module_type, local_hints?.profile_refs ?? {}, {
    preset_missing: Boolean(missing_preset && missing_preset.id === reference?.id && missing_preset.revision === reference.revision),
    profile_setting: key => {
      if (!Object.hasOwn(module.settings, '_preset')) return { hidden: false, locked: false }
      if (!known_lock_keys(hidden) || !known_lock_keys(locked)) return null
      return preset_setting_display(key, locked, hidden, Boolean(local_hints?.is_admin))
    },
  })
  const folder_hidden_keys = !Object.hasOwn(module.settings, '_preset') ? []
    : known_lock_keys(hidden) && known_lock_keys(locked) ? hidden : null
  const folder_hints = local_hints ? local_paths([module], [{
    ...module_type,
    settings: visible_local_path_settings(module_type.settings, folder_hidden_keys, local_hints.is_admin),
  }]).flatMap(path => {
    const hint = path_hint(path.ref, local_hints.detected, local_hints.workers, { can_edit: local_hints.can_edit, is_admin: local_hints.is_admin })
    return hint ? [hint.text] : []
  }) : []
  const issues = [...revision_hints.map(hint => hint.text), ...new Set(folder_hints)]
  const counter_keys = module_type.id === 'watchfolder' ? ['new', 'discovered'] as const : ['waiting', 'running', 'done', 'failed'] as const
  const output_groups = module_output_groups(module_type, module.settings)
  const layered_rows = layered_output_rows(output_groups, module_type.outputs_from)
  const description = module.description?.trim() ?? ''
  const running = module.counters.running > 0
  const lock_icon = <Icon name="lock" size="sm" />
  useEffect(() => {
    if (previous_connection_state.current === connection_in_progress) return
    previous_connection_state.current = connection_in_progress
    update_node_internals(data.module.id)
  }, [connection_in_progress, data.module.id, update_node_internals])
  return (
    <div className={`module-node${selected ? ' selected' : ''}${mode === 'monitor' && running ? ' running' : ''}${module.locked ? ' locked' : ''}`}>
      {mode === 'edit' ? (
        <button
          type="button"
          className={`module-node-lock nodrag nopan${module.locked ? ' locked' : ''}`}
          title={module.locked ? 'Entsperren' : 'Sperren'}
          aria-label={module.locked ? 'Entsperren' : 'Sperren'}
          onPointerDown={event => event.stopPropagation()}
          onMouseDown={event => event.stopPropagation()}
          onClick={event => { event.stopPropagation(); actions?.toggle_lock(module.id) }}
        >
          <Icon name={module.locked ? 'lock' : 'lock-open'} size="sm" />
        </button>
      ) : module.locked ? (
        <span className="module-node-lock locked" title="Gesperrt" aria-label="Gesperrt">{lock_icon}</span>
      ) : null}
      {module_type.has_input && <Handle type="target" id="in" position={Position.Top} className={`module-handle module-input-handle${connection_in_progress ? ' connecting' : ''}`} isConnectable={mode === 'edit' && !module.locked} isConnectableStart={false} isConnectableEnd={mode === 'edit' && !module.locked} />}
      <div className="module-node-head" style={progress_amount === null ? undefined : { backgroundImage: progress_background(progress_amount) }}>
        <span className="module-node-icon"><Icon name={module_type.icon} size="md" /></span>
        <div className="module-node-title">
          <div className="module-node-name" title={module.name}>{module.name}</div>
          <div className="module-node-type">
            <span>{module_type.name}</span>
            {displayed_progress_view !== null && progress_text && progress_entry && (progress_entry.kind === 'job' ? (
              <button
                type="button"
                className="module-node-progress nodrag nopan"
                aria-label="Fortschrittsansicht wechseln"
                onPointerDown={event => event.stopPropagation()}
                onMouseDown={event => event.stopPropagation()}
                onClick={event => {
                  event.stopPropagation()
                  const next_view = next_available_progress_view(progress_entry, displayed_progress_view)
                  set_progress_view(next_view)
                  save_progress_view(progress_storage(), progress_key, next_view)
                }}
              >{progress_text}</button>
            ) : (
              <span className="module-node-progress">{progress_text}</span>
            ))}
          </div>
          {description && <div className="module-node-desc" title={description}>{description}</div>}
        </div>
        {issues.length > 0 && <IssueMark issues={issues} />}
      </div>
      {mode === 'monitor' && (
        <div className="module-node-counters" style={{ gridTemplateColumns: `repeat(${counter_keys.length}, 1fr)` }}>
          {counter_keys.map(key => (
            <div key={key} className="module-counter" style={{ color: module_counter_meta[key].color }} title={module_counter_meta[key].label}>
              <b>{module.counters[key]}</b>
              <span>{short_label[key]}</span>
            </div>
          ))}
        </div>
      )}
      {layered_rows ? (
        <LayeredOutputs
          rows={layered_rows}
          can_connect={mode === 'edit' && !module.locked}
          connecting={connection_in_progress}
        />
      ) : (
        <div className="module-node-outputs">
          {output_groups.fixed_outputs.map(output => (
            <div key={output.id} className="module-output" style={{ color: output_color(output.id) }} data-tip={output.description}>
              <span>{output.label}</span>
              <Handle type="source" id={output.id} position={Position.Bottom} className={`module-handle module-output-handle${connection_in_progress ? ' connecting' : ''}`} isConnectable={mode === 'edit' && !module.locked} isConnectableStart={mode === 'edit' && !module.locked} isConnectableEnd={false} />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
