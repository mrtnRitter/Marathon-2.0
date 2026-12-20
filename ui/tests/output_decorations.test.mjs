import assert from 'node:assert/strict'
import test from 'node:test'
import { layered_output_rows } from '../src/lib/output_decorations.ts'

const original = { id: 'original', label: 'Original', description: '' }
const error = { id: 'error', label: 'Fehler', description: '' }
const [d1, d2, d3] = ['d1', 'd2', 'd3'].map(id => ({ id, label: id, description: '' }))
const outputs_from = { setting: 'renditions', label_key: 'name', description: '' }

test('layered_output_rows makes only the trailing output wide after two pairs', () => {
  assert.deepEqual(layered_output_rows({
    original_output: original, dynamic_outputs: [d1, d2, d3], fixed_outputs: [error],
  }, outputs_from), [
    { outputs: [original, error], wide: false },
    { outputs: [d1, d2], wide: false },
    { outputs: [d3], wide: true },
  ])
})

test('layered_output_rows makes a single original or error in the first row wide', () => {
  for (const first of [original, error]) {
    assert.deepEqual(layered_output_rows({
      original_output: first === original ? original : null,
      dynamic_outputs: [d1, d2],
      fixed_outputs: first === error ? [error] : [],
    }, outputs_from), [
      { outputs: [first], wide: true },
      { outputs: [d1, d2], wide: false },
    ])
  }
})

test('layered_output_rows keeps a single remaining output wide', () => {
  assert.deepEqual(layered_output_rows({
    original_output: original, dynamic_outputs: [d1], fixed_outputs: [error],
  }, outputs_from), [
    { outputs: [original, error], wide: false },
    { outputs: [d1], wide: true },
  ])
})
