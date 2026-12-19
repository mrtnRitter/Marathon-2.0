import assert from 'node:assert/strict'
import test from 'node:test'
import { new_module, to_edges, to_graph_input, to_nodes } from '../src/features/workflow-editor/graph_mapping.ts'

const module_type = {
  id: 'copy', name: 'Kopieren', category: 'Dateien', icon: 'files', description: 'Kopiert Dateien',
  has_input: true, outputs: [{ id: 'success', label: 'Erfolg', description: '' }],
  settings: [{ key: 'target', label: 'Ziel', type: 'path', default: '/data' }],
}

const base_module = {
  id: 'instance-1', type_id: module_type.id, name: 'Kopie', description: '', position: { x: 0, y: 0 },
  settings: { target: '/out' }, locked: false,
  counters: { waiting: 1, running: 0, done: 2, failed: 0, discovered: 0, new: 0 },
}

const graph = (modules = [base_module]) => ({ workflow_id: 'workflow-1', version: 1, modules, connections: [] })

test('to_nodes resolves the module type by type_id', () => {
  const node = to_nodes(graph(), [module_type])[0]

  assert.equal(node.data.module_type, module_type)
  assert.equal(node.data.module.name, 'Kopie')
})

test('to_nodes uses the unknown type fallback without outputs or settings', () => {
  const unknown = { ...base_module, type_id: 'removed_type' }
  const node = to_nodes(graph([unknown]), [module_type])[0]

  assert.equal(node.data.module_type.icon, 'workflow')
  assert.equal(node.data.module_type.description, 'Unbekannter Modultyp')
  assert.deepEqual(node.data.module_type.outputs, [])
  assert.deepEqual(node.data.module_type.settings, [])
})

test('new_module initializes all counters including new', () => {
  const module = new_module(module_type, { x: 10, y: 20 }, 0)

  assert.deepEqual(module.counters, { waiting: 0, running: 0, done: 0, failed: 0, discovered: 0, new: 0 })
})

test('new_module uses module type defaults and the direct module shape', () => {
  const module = new_module(module_type, { x: 10, y: 20 }, 0)

  assert.deepEqual(module.settings, { target: '/data' })
  assert.equal(module.type_id, module_type.id)
  assert.equal(module.locked, false)
  assert.deepEqual(Object.keys(module).sort(), ['counters', 'description', 'id', 'locked', 'name', 'position', 'settings', 'type_id'])
})

test('to_graph_input saves modules without retired metadata', () => {
  const node = to_nodes(graph(), [module_type])[0]
  const input = to_graph_input(1, [node], [])

  assert.deepEqual(input.modules[0], {
    id: base_module.id,
    type_id: base_module.type_id,
    name: base_module.name,
    description: base_module.description,
    position: base_module.position,
    settings: base_module.settings,
    locked: base_module.locked,
  })
})

test('saving drops obsolete output layout but leaves the loaded settings alone', () => {
  const settings = { target: '/out', _layout: { original: { x: 10, y: 20 } } }
  const node = to_nodes(graph([{ ...base_module, settings }]), [module_type])[0]
  assert.deepEqual(to_graph_input(1, [node], []).modules[0].settings, { target: '/out' })
  assert.deepEqual(node.data.module.settings, { target: '/out', _layout: { original: { x: 10, y: 20 } } })
})

test('loading omits retired source outputs and preserves fixed and configured connections', () => {
  const transcode = {
    ...module_type, id: 'transcode', outputs: [{ id: 'original', label: 'Original', description: '' }],
    outputs_from: { setting: 'renditions', label_key: 'name', description: 'Rendition' },
  }
  const source = { ...base_module, type_id: transcode.id, settings: { renditions: [{ id: 'r_1', name: 'Proxy' }] } }
  const target = { ...base_module, id: 'instance-2', counters: { ...base_module.counters, running: 1 } }
  const connections = ['rejected', 'original', 'r_1'].map(source_output_id => ({
    id: `connection-${source_output_id}`, source_module_id: source.id, source_output_id, target_module_id: target.id,
  }))
  const loaded_graph = { ...graph([source, target]), connections }
  const nodes = to_nodes(loaded_graph, [transcode, module_type])
  const edges = to_edges(loaded_graph)

  assert.deepEqual(edges.map(edge => edge.sourceHandle), ['original', 'r_1'])
  assert.ok(edges.every(edge => edge.animated))
  const saved_connections = to_graph_input(loaded_graph.version, nodes, edges).connections
  assert.deepEqual(saved_connections, connections.slice(1).map(({ id: _id, ...connection }) => connection))
  assert.equal(loaded_graph.connections.length, 3)
})

test('loading preserves a saved connection from an unknown module type', () => {
  const source = { ...base_module, type_id: 'removed_type' }
  const target = { ...base_module, id: 'instance-2' }
  const connection = { source_module_id: source.id, source_output_id: 'legacy_output', target_module_id: target.id }
  const loaded_graph = { ...graph([source, target]), connections: [{ id: 'connection-1', ...connection }] }
  const nodes = to_nodes(loaded_graph, [module_type])
  const edges = to_edges(loaded_graph)

  assert.equal(edges.length, 1)
  assert.deepEqual(to_graph_input(loaded_graph.version, nodes, edges).connections, [connection])
})
