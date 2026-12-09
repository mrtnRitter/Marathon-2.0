import { useContext, useEffect, useRef, type CSSProperties } from 'react'
import { Handle, Position, useConnection, useUpdateNodeInternals, type NodeProps } from '@xyflow/react'
import { output_color } from '../../theme/status'
import { decoration_anchor_handle_id, type OutputDecorationNode as OutputDecorationNodeType } from '../../lib/output_decorations'
import { EditorModeContext } from './editor_types'

export const original_decoration_height = 48

const invisible_handle_style: CSSProperties = {
  width: 1,
  height: 1,
  minWidth: 1,
  minHeight: 1,
  opacity: 0,
  border: 0,
  pointerEvents: 'none',
}

export function OutputDecorationNode({ id, data, selected }: NodeProps<OutputDecorationNodeType>) {
  const mode = useContext(EditorModeContext)
  const connection_in_progress = useConnection(connection => connection.inProgress)
  const update_node_internals = useUpdateNodeInternals()
  const previous_connection_state = useRef(connection_in_progress)
  const is_original = data.decoration_kind === 'original'
  const can_connect = mode === 'edit' && !data.locked
  const root_style: CSSProperties = {
    width: is_original ? 156 : 226,
    height: is_original ? original_decoration_height : undefined,
    boxSizing: 'border-box',
    overflow: 'visible',
    background: 'var(--bg-panel-raised)',
    border: '1px solid var(--border-strong)',
    borderRadius: 'var(--radius-md)',
    boxShadow: selected ? '0 0 0 1px var(--accent), 0 4px 14px var(--bg-overlay)' : '0 4px 14px var(--bg-overlay)',
  }

  useEffect(() => {
    if (previous_connection_state.current === connection_in_progress) return
    previous_connection_state.current = connection_in_progress
    update_node_internals(id)
  }, [connection_in_progress, id, update_node_internals])

  return (
    <div className={`module-node output-decoration-node${selected ? ' selected' : ''}`} style={root_style}>
      <Handle
        type="target"
        id={decoration_anchor_handle_id(data.decoration_kind)}
        position={Position.Left}
        isConnectable={false}
        style={invisible_handle_style}
      />
      <div className="module-node-head" style={{ minHeight: 18, padding: '3px 8px', fontSize: 'var(--font-size-xs)', fontWeight: 600 }}>
        {data.label}
      </div>
      <div className="module-node-outputs" style={{ flexDirection: 'column' }}>
        {data.outputs.map((output, index) => {
          const count = data.counters.outputs?.[output.id] ?? 0
          return (
            <div key={output.id} className="module-output" title={output.description} style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 18,
              minHeight: 24,
              padding: '3px 14px 3px 8px',
              textAlign: 'left',
              borderLeft: 'none',
              borderTop: index > 0 ? '1px solid var(--border)' : 'none',
              color: output_color(output.id),
              cursor: can_connect ? 'crosshair' : 'default',
            }}>
              <span>{output.label}</span>
              {mode === 'monitor' && <b style={{ color: output_color(output.id) }}>{count}</b>}
              <Handle
                type="source"
                id={output.id}
                position={Position.Right}
                className={`module-handle decoration-output-handle${connection_in_progress ? ' connecting' : ''}`}
                isConnectable={can_connect}
                isConnectableStart={can_connect}
                isConnectableEnd={false}
                style={{
                  left: 'auto',
                  right: -6,
                  top: '50%',
                  bottom: 'auto',
                  width: 10,
                  height: 10,
                  minWidth: 10,
                  minHeight: 10,
                  transform: 'translate(50%, -50%)',
                  border: '2px solid currentColor',
                  borderRadius: '50%',
                  background: 'var(--bg-panel)',
                }}
              />
            </div>
          )
        })}
      </div>
    </div>
  )
}
