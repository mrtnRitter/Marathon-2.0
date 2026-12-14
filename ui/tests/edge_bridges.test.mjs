import assert from 'node:assert/strict'
import test from 'node:test'
import { getSmoothStepPath, Position } from '@xyflow/system'
import { bridge_path, create_bridge_registry, other_segments, vertical_segments } from '../src/features/workflow-editor/edge_bridges.ts'

const vertical = (x, from_y = -20, to_y = 20) => ({ from: { x, y: from_y }, to: { x, y: to_y } })

test('bridge_path draws an upward arc over a crossing from left to right', () => {
  assert.equal(
    bridge_path('M0 0 L100 0', [vertical(50)]),
    'M0 0 L44 0 A6 6 0 0 1 56 0 L100 0',
  )
})

test('bridge_path draws an upward arc over a crossing from right to left', () => {
  assert.equal(
    bridge_path('M100 0 L0 0', [vertical(50)]),
    'M100 0 L56 0 A6 6 0 0 0 44 0 L0 0',
  )
})

test('bridge_path merges crossings less than twelve pixels apart', () => {
  assert.equal(
    bridge_path('M0 0 L100 0', [vertical(50), vertical(58)]),
    'M0 0 L44 0 A10 6 0 0 1 64 0 L100 0',
  )
})

test('bridge_path leaves crossings within eleven pixels of an endpoint unchanged', () => {
  const path = 'M0 0 L100 0'
  assert.equal(bridge_path(path, [vertical(5)]), path)
})

test('bridge_path draws arcs at exactly eleven pixels from either endpoint', () => {
  assert.equal(
    bridge_path('M0 0 L100 0', [vertical(11), vertical(89)]),
    'M0 0 L5 0 A6 6 0 0 1 17 0 L83 0 A6 6 0 0 1 95 0 L100 0',
  )
})

test('bridge_path leaves non-overlapping vertical segments unchanged', () => {
  const path = 'M0 0 L100 0'
  assert.equal(bridge_path(path, [vertical(50, 1, 20)]), path)
})

test('vertical_segments collects only vertical L commands from a smooth-step path', () => {
  const path = getSmoothStepPath({
    sourceX: 0, sourceY: 0, sourcePosition: Position.Right,
    targetX: 50, targetY: 50, targetPosition: Position.Bottom,
  })[0]
  assert.deepEqual(vertical_segments(path), [
    { from: { x: 20, y: 5 }, to: { x: 20, y: 65 } },
    { from: { x: 50, y: 65 }, to: { x: 50, y: 50 } },
  ])
})

test('path parsing accepts signed decimal exponents and rejects unknown commands', () => {
  assert.deepEqual(vertical_segments('M-1.5e1, 2.5 L-15 2.5e1'), [
    { from: { x: -15, y: 2.5 }, to: { x: -15, y: 25 } },
  ])
  assert.deepEqual(vertical_segments('M0 0 C10 10 20 20 30 30'), [])
  const unsupported = 'M0 0 C10 10 20 20 30 30'
  assert.equal(bridge_path(unsupported, [vertical(15)]), unsupported)
})

test('bridge registry publishes changed snapshots once and omits the requested id', () => {
  const registry = create_bridge_registry()
  let notifications = 0
  registry.subscribe(() => { notifications += 1 })
  const original_snapshot = registry.snapshot()
  const segments = [vertical(10)]

  registry.set('first', segments)
  const changed_snapshot = registry.snapshot()
  assert.notEqual(changed_snapshot, original_snapshot)
  registry.set('first', [vertical(10)])
  assert.equal(registry.snapshot(), changed_snapshot)
  assert.equal(notifications, 1)
  registry.set('second', [vertical(20)])
  const second_snapshot = registry.snapshot()
  assert.deepEqual(other_segments(second_snapshot, 'first'), [vertical(20)])
  assert.deepEqual(other_segments(registry.snapshot(), 'missing'), [...segments, vertical(20)])
  assert.equal(notifications, 2)
  registry.remove('missing')
  assert.equal(registry.snapshot(), second_snapshot)
  registry.remove('first')
  assert.notEqual(registry.snapshot(), second_snapshot)
  assert.equal(notifications, 3)
  assert.deepEqual(other_segments(registry.snapshot(), 'second'), [])
})
