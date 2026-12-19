import { Handle, Position } from '@xyflow/react'
import type { LayeredOutputRow } from '../../lib/output_decorations'
import { output_color } from '../../theme/status'

interface LayeredOutputsProps {
  rows: LayeredOutputRow[]
  counters?: Record<string, number>
  show_counters: boolean
  can_connect: boolean
  connecting: boolean
}

/** Renders output rows inside the module node, with real handles on the cell boundaries. */
export function LayeredOutputs({ rows, counters, show_counters, can_connect, connecting }: LayeredOutputsProps) {
  return (
    <div className="module-output-layers">
      {rows.map(({ outputs, wide }, row_index) => (
        <div key={row_index} className="module-output-layer">
          {outputs.map((output, column) => (
            <div key={output.id} className={`module-layer-output${wide ? ' module-layer-output-wide' : ''}`} title={output.description} style={{ color: output_color(output.id) }}>
              <span title={output.label}>{output.label}</span>
              {show_counters && <b>{counters?.[output.id] ?? 0}</b>}
              <Handle
                type="source"
                id={output.id}
                position={wide ? Position.Bottom : column === 0 ? Position.Left : Position.Right}
                className={`module-handle module-output-handle${connecting ? ' connecting' : ''}`}
                isConnectable={can_connect}
                isConnectableStart={can_connect}
                isConnectableEnd={false}
              />
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}
