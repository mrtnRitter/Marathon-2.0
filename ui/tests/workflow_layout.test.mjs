import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { create_edge, prune_module_connections, to_graph_input } from '../src/features/workflow-editor/graph_mapping.ts'
import { module_output_groups } from '../src/lib/module_outputs.ts'
import { layered_output_rows } from '../src/lib/output_decorations.ts'

const module_type = {
  id: 'transcode', name: 'Transcode', category: 'Media', icon: 'film', description: '', has_input: true,
  outputs: [
    { id: 'original', label: 'Original', description: 'Master' },
    { id: 'error', label: 'Fehler', description: '' },
  ],
  outputs_from: { setting: 'renditions', label_key: 'name', description: 'Rendition' },
  settings: [{ key: 'renditions', label: 'Renditions', type: 'rows' }],
}

const make_module = (settings = { renditions: [{ id: 'r_1', name: 'Proxy 1' }, { id: 'r_2', name: 'Proxy 2' }] }) => ({
  id: 'module-1', type_id: 'transcode', name: 'Transcode', description: '', position: { x: 100, y: 200 },
  settings, locked: false,
  counters: { waiting: 0, running: 0, done: 0, failed: 0, discovered: 0, new: 0, outputs: { original: 3, r_1: 2, r_2: 1 } },
})

const make_module_node = (module = make_module()) => ({
  id: module.id, type: 'module', position: module.position, data: { module, module_type },
})

test('module_output_groups separates outputs_from, fixed outputs, and original', () => {
  const groups = module_output_groups(module_type, make_module().settings)

  assert.deepEqual(groups.dynamic_outputs.map(output => output.id), ['r_1', 'r_2'])
  assert.deepEqual(groups.fixed_outputs.map(output => output.id), ['error'])
  assert.equal(groups.original_output.id, 'original')
  assert.equal(groups.settings_output_count, 2)
})

const rows_for = (type, settings) => layered_output_rows(module_output_groups(type, settings), type.outputs_from)
const row_ids = rows => rows.map(({ outputs, wide }) => ({ outputs: outputs.map(output => output.id), wide }))

test('Transcode places its only rendition in a full-width row below original and error', () => {
  const settings = { renditions: [{ id: 'r_1', name: 'Proxy' }] }
  assert.deepEqual(row_ids(rows_for(module_type, settings)), [
    { outputs: ['original', 'error'], wide: false },
    { outputs: ['r_1'], wide: true },
  ])
})

test('Transcode pairs three renditions in list order with the last one on the left', () => {
  const settings = { renditions: ['A1', 'A2', 'A3'].map((name, index) => ({ id: `r_${index + 1}`, name })) }
  assert.deepEqual(row_ids(rows_for(module_type, settings)), [
    { outputs: ['original', 'error'], wide: false },
    { outputs: ['r_1', 'r_2'], wide: false },
    { outputs: ['r_3'], wide: false },
  ])
})

test('Copy places success in a full-width row below original and error', () => {
  const copy = { ...module_type, outputs_from: null, outputs: [
    { id: 'success', label: 'Erfolg', description: '' }, ...module_type.outputs,
  ] }
  assert.deepEqual(row_ids(rows_for(copy, {})), [
    { outputs: ['original', 'error'], wide: false },
    { outputs: ['success'], wide: true },
  ])
})

test('error without original stays in the left cell of the first row', () => {
  const type = { ...module_type, outputs: module_type.outputs.slice(1) }
  assert.deepEqual(row_ids(rows_for(type, make_module().settings)), [
    { outputs: ['error'], wide: false },
    { outputs: ['r_1', 'r_2'], wide: false },
  ])
})

test('modules without original or configured outputs do not get layered rows', () => {
  const type = { ...module_type, outputs_from: null, outputs: module_type.outputs.slice(1) }
  assert.equal(rows_for(type, make_module().settings), null)
})

test('reordering and renaming an output moves its cell without changing its saved connection', () => {
  const module = make_module()
  const edge = create_edge({ source: module.id, sourceHandle: 'r_1', target: 'target-1' })
  const initial = to_graph_input(1, [make_module_node(module)], [edge])
  const changed = make_module({ renditions: [module.settings.renditions[1], { id: 'r_1', name: 'Renamed' }] })
  assert.equal(rows_for(module_type, module.settings)[1].outputs[0].id, 'r_1')
  assert.deepEqual(rows_for(module_type, changed.settings)[1].outputs[1], { id: 'r_1', label: 'Renamed', description: 'Rendition' })
  assert.deepEqual(initial.connections, [{ source_module_id: module.id, source_output_id: 'r_1', target_module_id: 'target-1' }])
  assert.deepEqual(to_graph_input(1, [make_module_node(changed)], [edge]).connections, initial.connections)
})

test('deleting a module removes its incoming and outgoing connections', () => {
  const connections = [
    { id: 'outgoing', source: 'module-1', target: 'module-2' },
    { id: 'incoming', source: 'module-3', target: 'module-1' },
    { id: 'unrelated', source: 'module-2', target: 'module-3' },
  ]

  assert.deepEqual(prune_module_connections(connections, new Set(['module-1'])), [connections[2]])
})


test('preset change warning uses the shrinkable status slot', () => {
  const canvas = readFileSync(new URL('../src/features/workflow-editor/WorkflowCanvas.tsx', import.meta.url), 'utf8')
  const status = canvas.split('header_slots.status && createPortal(')[1].split('header_slots.status,')[0]
  assert.match(status, /Preset geändert:/)
  assert.match(status, /title=/)
})
