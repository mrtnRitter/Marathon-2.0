import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { Handle, Position, useConnection, useUpdateNodeInternals, type NodeProps } from '@xyflow/react'
import { Icon } from '../../components/Icon'
import { job_status_meta, module_counter_meta, output_color } from '../../theme/status'
import { module_output_groups } from '../../lib/module_outputs'
import { decoration_module_handle_id } from '../../lib/output_decorations'
import type { BindLocalWorkerResult, LocalPathCheck } from '../../data/api'
import { local_paths, path_hint } from '../../lib/local_hints'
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
  on_bind: (worker_id: string) => Promise<BindLocalWorkerResult | null>
}

export const LocalHintsContext = createContext<LocalHintsContextValue | null>(null)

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
  const local_hint = local_hints
    ? local_paths([module], [module_type])
      .map(path => path_hint(path.ref, local_hints.detected, local_hints.workers, { can_edit: local_hints.can_edit, is_admin: local_hints.is_admin }))
      .find(candidate => candidate !== null) ?? null
    : null
  const counter_keys = module_type.id === 'watchfolder' ? ['new', 'discovered'] as const : ['waiting', 'running', 'done', 'failed'] as const
  const { dynamic_outputs, fixed_outputs, original_output, settings_output_count } = module_output_groups(module_type, module.settings)
  const visible_outputs = [...(settings_output_count === 1 ? dynamic_outputs : []), ...fixed_outputs]
  const description = module.description?.trim() ?? ''
  const running = module.counters.running > 0
  const lock_icon = <Icon name="lock" size={13} />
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
          <Icon name={module.locked ? 'lock' : 'lock-open'} size={13} />
        </button>
      ) : module.locked ? (
        <span className="module-node-lock locked" title="Gesperrt" aria-label="Gesperrt">{lock_icon}</span>
      ) : null}
      {module_type.has_input && <Handle type="target" id="in" position={Position.Top} className={`module-handle module-input-handle${connection_in_progress ? ' connecting' : ''}`} isConnectable={mode === 'edit' && !module.locked} isConnectableStart={false} isConnectableEnd={mode === 'edit' && !module.locked} />}
      {original_output && <Handle type="source" id={decoration_module_handle_id('original')} position={Position.Right} isConnectable={false} style={{ width: 1, height: 1, minWidth: 1, minHeight: 1, opacity: 0, border: 0, pointerEvents: 'none' }} />}
      {settings_output_count > 1 && <Handle type="source" id={decoration_module_handle_id('outputs')} position={Position.Right} isConnectable={false} style={{ width: 1, height: 1, minWidth: 1, minHeight: 1, opacity: 0, border: 0, pointerEvents: 'none' }} />}
      <div className="module-node-head" style={progress_amount === null ? undefined : { backgroundImage: progress_background(progress_amount) }}>
        <span className="module-node-icon"><Icon name={module_type.icon} size={16} /></span>
        <div className="module-node-title">
          <div className="module-node-name" title={module.name}>{module.name}</div>
          <div className="module-node-type">{module_type.name}</div>
          {description && <div className="module-node-desc" title={description}>{description}</div>}
        </div>
        {local_hint && <span className="module-node-local-warning" title={local_hint.text} aria-label={local_hint.text}><Icon name="alert" size={14} /></span>}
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
            style={{ appearance: 'none', background: 'none', border: 0, padding: 0, color: 'var(--text-muted)', fontSize: 'var(--font-size-xs)', whiteSpace: 'nowrap', cursor: 'pointer' }}
          >{progress_text}</button>
        ) : (
          <span className="module-node-progress" style={{ color: "var(--text-muted)", fontSize: "var(--font-size-xs)", whiteSpace: "nowrap" }}>{progress_text}</span>
        ))}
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
      <div className="module-node-outputs">
        {visible_outputs.map(output => (
          <div key={output.id} className="module-output" style={{ color: output_color(output.id) }} data-tip={output.description}>
            <span>{output.label}{mode === 'monitor' && (module.counters.outputs?.[output.id] ?? 0) > 0 ? ` · ${module.counters.outputs?.[output.id]}` : ''}</span>
            <Handle type="source" id={output.id} position={Position.Bottom} className={`module-handle module-output-handle${connection_in_progress ? ' connecting' : ''}`} isConnectable={mode === 'edit' && !module.locked} isConnectableStart={mode === 'edit' && !module.locked} isConnectableEnd={false} />
          </div>
        ))}
      </div>
    </div>
  )
}
