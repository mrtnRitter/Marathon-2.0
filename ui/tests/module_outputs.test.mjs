import assert from 'node:assert/strict'
import test from 'node:test'
import { module_outputs, new_row_id, prune_connections } from '../src/lib/module_outputs.ts'

const transcode_type = {
  id: 'transcode',
  name: 'Transcode',
  category: 'media',
  icon: 'film',
  description: '',
  has_input: true,
  outputs: [
    { id: 'original', label: 'Original', description: 'Master' },
    { id: 'rendition_1', label: 'Fest', description: 'Fester Ausgang' },
    { id: '', label: 'Ungültig', description: '' },
    { id: 4, label: 'Falscher Typ', description: '' },
  ],
  outputs_from: { setting: 'renditions', label_key: 'name', description: 'Proxy' },
  settings: [],
}

test('module_outputs returns row outputs first with stable IDs and non-colliding fixed outputs', () => {
  assert.deepEqual(module_outputs(transcode_type, {
    renditions: [
      { id: 'rendition_1', name: 'Erste' },
      { id: '', name: 'Ohne ID' },
      { id: 'rendition_2', name: '' },
      { id: 'rendition_2', name: 'Duplikat' },
      { id: 'original', name: 'Kollision' },
      { id: 'rendition_3' },
      { id: 'rendition_4', name: 4 },
      { id: 'rendition_5', name: 'Benannt' },
      { id: 4, name: 'Ungültige ID' },
    ],
  }), [
    { id: 'rendition_2', label: '', description: 'Proxy' },
    { id: 'rendition_3', label: '', description: 'Proxy' },
    { id: 'rendition_4', label: '', description: 'Proxy' },
    { id: 'rendition_5', label: 'Benannt', description: 'Proxy' },
    { id: 'original', label: 'Original', description: 'Master' },
    { id: 'rendition_1', label: 'Fest', description: 'Fester Ausgang' },
  ])
})

test('module_outputs returns fixed outputs when no dynamic setting exists', () => {
  const type = { ...transcode_type, outputs_from: null }
  assert.deepEqual(module_outputs(type, {}), type.outputs.slice(0, 2))
})

test('new_row_id uses the row ID format', () => {
  assert.match(new_row_id(), /^r_[0-9a-f]{8}$/)
})

test('prune_connections removes links to removed outputs from the selected module only', () => {
  const connections = [
    { id: 'one', source_module_id: 'm1', source_output_id: 'a' },
    { id: 'two', source_module_id: 'm1', source_output_id: 'gone' },
    { id: 'three', source_module_id: 'm2', source_output_id: 'gone' },
  ]
  assert.deepEqual(prune_connections(connections, 'm1', ['a']), [connections[0], connections[2]])
})
