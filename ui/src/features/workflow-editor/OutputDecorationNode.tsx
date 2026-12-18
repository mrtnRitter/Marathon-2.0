import { Handle, Position } from '@xyflow/react'
import type { ModuleOutput } from '../../data/types'
import { output_color } from '../../theme/status'

interface LayeredOutputsProps {
  rows: ModuleOutput[][]
  counters?: Record<string, number>
  show_counters: boolean
  can_connect: boolean
  connecting: boolean
}

/** Renders output rows inside the module node, with real handles on their outer sides. */
export function LayeredOutputs({ rows, counters, show_counters, can_connect, connecting }: LayeredOutputsProps) {
  return (
    <div className="module-output-layers">
      {rows.map((row, row_index) => (
        <div key={row_index} className="module-output-layer">
          {row.map((output, column) => (
            <div key={output.id} className="module-layer-output" title={output.description} style={{ color: output_color(output.id) }}>
              <span title={output.label}>{output.label}</span>
              {show_counters && <b>{counters?.[output.id] ?? 0}</b>}
              <Handle
                type="source"
                id={output.id}
                position={column === 0 ? Position.Left : Position.Right}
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
