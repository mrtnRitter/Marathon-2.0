import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const source = readFileSync(new URL('../src/features/workflow-editor/WorkflowCanvas.tsx', import.meta.url), 'utf8')

test('workflow editor does not select a module when dragging it', () => {
  const react_flow_start = source.indexOf('<ReactFlow\n')
  const react_flow_end = source.indexOf('\n                >', react_flow_start)
  const prop_index = source.indexOf('selectNodesOnDrag={false}', react_flow_start)
  assert.ok(react_flow_start >= 0 && prop_index > react_flow_start && react_flow_end > prop_index)
})
