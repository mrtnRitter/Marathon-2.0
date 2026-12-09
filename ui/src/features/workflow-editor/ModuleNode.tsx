import { createContext, useContext, useEffect, useRef } from 'react'
import { Handle, Position, useConnection, useUpdateNodeInternals, type NodeProps } from '@xyflow/react'
import { Icon } from '../../components/Icon'
import { module_counter_meta, output_color } from '../../theme/status'
import { module_output_groups } from '../../lib/module_outputs'
import { decoration_module_handle_id } from '../../lib/output_decorations'
import type { BindLocalWorkerResult, LocalPathCheck } from '../../data/api'
import { local_paths, path_hint } from '../../lib/local_hints'
import type { DetectedWorker, HintWorker } from '../../lib/local_hints'
import { EditorActionsContext, EditorModeContext, type ModuleFlowNode } from './editor_types'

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

/** Module box: input on top, labeled outputs at the bottom, live counters in monitor mode. */
export function ModuleNode({ data, selected }: NodeProps<ModuleFlowNode>) {
  const mode = useContext(EditorModeContext)
  const actions = useContext(EditorActionsContext)
  const connection_in_progress = useConnection(connection => connection.inProgress)
  const update_node_internals = useUpdateNodeInternals()
  const previous_connection_state = useRef(connection_in_progress)
  const { module, module_type } = data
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
      <div className="module-node-head">
        <span className="module-node-icon"><Icon name={module_type.icon} size={16} /></span>
        <div className="module-node-title">
          <div className="module-node-name" title={module.name}>{module.name}</div>
          <div className="module-node-type">{module_type.name}</div>
          {description && <div className="module-node-desc" title={description}>{description}</div>}
        </div>
        {local_hint && <span className="module-node-local-warning" title={local_hint.text} aria-label={local_hint.text}><Icon name="alert" size={14} /></span>}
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
