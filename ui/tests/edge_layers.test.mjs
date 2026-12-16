import assert from 'node:assert/strict'
import test from 'node:test'
import { edge_view } from '../src/features/workflow-editor/connections.ts'

const edge = { id: 'edge', source: 'source', target: 'target', selected: true }

for (const [name, editing, reconnectable, locked, expected] of [
  ['allows reconnecting the target in edit mode', true, true, false, 'target'],
  ['disables reconnecting outside edit mode', false, true, false, false],
  ['disables reconnecting an ineligible edge', true, false, false, false],
  ['disables reconnecting a locked edge', true, true, true, false],
]) {
  test(`edge_view ${name} without elevating the edge`, () => {
    for (const input of [edge, { ...edge, zIndex: 1001 }]) {
      assert.deepEqual(edge_view(Object.freeze(input), editing, reconnectable, locked), {
        ...edge, reconnectable: expected,
      })
    }
  })
}
