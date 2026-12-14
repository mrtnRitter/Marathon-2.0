import assert from 'node:assert/strict'
import test from 'node:test'
import { default_module_size, insert_position } from '../src/lib/canvas_placement.ts'

const center = { x: 200, y: 200 }
const candidate = { x: 80, y: 140, ...default_module_size }

test('insert_position centers a module when no rectangles are present', () => {
  assert.deepEqual(insert_position(center, []), { x: 80, y: 140 })
})

test('insert_position shifts down and right when the initial position overlaps', () => {
  assert.deepEqual(insert_position(center, [{ x: candidate.x, y: candidate.y, width: 30, height: 30 }]), { x: 110, y: 170 })
})

test('insert_position picks the first free position in an overlap chain', () => {
  assert.deepEqual(insert_position(center, [
    { x: candidate.x, y: candidate.y, width: 30, height: 30 },
    { x: 110, y: 170, width: 30, height: 30 },
  ]), { x: 140, y: 200 })
})

test('insert_position stops after twenty shifts', () => {
  const overlapping_rects = Array.from({ length: 21 }, () => ({ x: 0, y: 0, width: 2000, height: 2000 }))
  assert.deepEqual(insert_position(center, overlapping_rects), { x: 680, y: 740 })
})

test('insert_position does not treat touching edges as overlap', () => {
  assert.deepEqual(insert_position(center, [{ ...candidate, x: candidate.x + candidate.width }]), { x: 80, y: 140 })
})
