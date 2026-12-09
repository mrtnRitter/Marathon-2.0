import assert from 'node:assert/strict'
import test from 'node:test'
import { create_edge, create_decoration_edges, create_decoration_nodes, prune_module_connections, route_edges_to_decorations, to_graph_input } from '../src/features/workflow-editor/graph_mapping.ts'
import { module_output_groups } from '../src/lib/module_outputs.ts'
import { decoration_node_id, decoration_positions, default_decoration_positions, settings_with_decoration_positions } from '../src/lib/output_decorations.ts'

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

test('decoration nodes include original and require more than one settings output for the outputs node', () => {
  const dimensions = { module_width: 240, module_height: 100, original_block_height: 30 }
  const multiple = create_decoration_nodes(make_module_node(), dimensions, new Set(['module-1']))
  const single = create_decoration_nodes(make_module_node(make_module({ renditions: [{ id: 'r_1', name: 'Proxy 1' }] })), dimensions, new Set(['module-1']))

  assert.deepEqual(multiple.map(node => node.data.decoration_kind), ['original', 'outputs'])
  assert.deepEqual(multiple[1].data.outputs.map(output => output.id), ['r_1', 'r_2'])
  assert.deepEqual(multiple[0].data.counters.outputs, { original: 3, r_1: 2, r_2: 1 })
  assert.ok(multiple.every(node => node.type === 'decoration' && node.deletable === false && node.data.locked === false))
  assert.deepEqual(single.map(node => node.data.decoration_kind), ['original'])
})

test('default decoration positions follow the specified offsets and avoid overlap', () => {
  assert.deepEqual(default_decoration_positions({ module_width: 240, module_height: 100, original_block_height: 30 }, true, true), {
    original: { x: 300, y: -40 },
    outputs: { x: 300, y: 70 },
  })
  assert.deepEqual(default_decoration_positions({ module_width: 240, module_height: 50, original_block_height: 100 }, true, true), {
    original: { x: 300, y: -40 },
    outputs: { x: 300, y: 76 },
  })
  assert.deepEqual(default_decoration_positions({ module_width: 180, module_height: 80, original_block_height: 30 }, false, true), {
    outputs: { x: 240, y: 60 },
  })
})

test('saved _layout offsets override defaults when decoration nodes are built', () => {
  const module = make_module({
    renditions: [{ id: 'r_1', name: 'Proxy 1' }, { id: 'r_2', name: 'Proxy 2' }],
    _layout: { original: { x: 410, y: -25 }, outputs: { x: 520, y: 90 } },
  })
  const nodes = create_decoration_nodes(make_module_node(module), { module_width: 240, module_height: 100, original_block_height: 30 }, new Set([module.id]))

  assert.deepEqual(nodes.map(node => node.position), [{ x: 510, y: 175 }, { x: 620, y: 290 }])
  assert.deepEqual(decoration_positions(module.settings, { module_width: 240, module_height: 100, original_block_height: 30 }, true, true), {
    original: { x: 410, y: -25 }, outputs: { x: 520, y: 90 },
  })
})

test('connections keep their output ID when the dynamic output moves onto a decoration node', () => {
  const module = make_module({ renditions: [{ id: 'r_1', name: 'Proxy 1' }] })
  const node = make_module_node(module)
  const saved_edge = create_edge({ source: module.id, sourceHandle: 'r_1', target: 'target-1' })
  const single_nodes = [node, ...create_decoration_nodes(node, { module_width: 240, module_height: 100, original_block_height: 30 }, new Set([module.id]))]
  const multiple_module = make_module({ renditions: [{ id: 'r_1', name: 'Proxy 1' }, { id: 'r_2', name: 'Proxy 2' }] })
  const multiple_node = make_module_node(multiple_module)
  const multiple_decorations = create_decoration_nodes(multiple_node, { module_width: 240, module_height: 100, original_block_height: 30 }, new Set([multiple_module.id]))
  const routed = route_edges_to_decorations([saved_edge], multiple_decorations)
  const graph_input = to_graph_input(1, [multiple_node, ...multiple_decorations], routed)

  assert.equal(route_edges_to_decorations([saved_edge], single_nodes.slice(1))[0].source, module.id)
  assert.equal(routed[0].source, multiple_decorations.find(item => item.data.decoration_kind === 'outputs').id)
  assert.equal(graph_input.connections[0].source_module_id, module.id)
  assert.equal(graph_input.connections[0].source_output_id, 'r_1')
})

test('fixed decoration edges are non-deletable UI-only lines and are omitted from the graph', () => {
  const module = make_module()
  const node = make_module_node(module)
  const decorations = create_decoration_nodes(node, { module_width: 240, module_height: 100, original_block_height: 30 }, new Set([module.id]))
  const fixed_edges = create_decoration_edges(decorations, new Set())
  const graph_input = to_graph_input(1, [node, ...decorations], fixed_edges)

  assert.equal(fixed_edges.length, 2)
  assert.ok(fixed_edges.every(edge => edge.deletable === false && edge.selectable === false && edge.data.decoration_link))
  assert.equal(graph_input.connections.length, 0)
  assert.equal(graph_input.modules.length, 1)
})

test('layout writing stores module-relative positions without changing other settings and UI IDs avoid collisions', () => {
  const settings = { quality: 'high' }
  const updated = settings_with_decoration_positions(settings, { x: 100, y: 200 }, { original: { x: 400, y: 160 } })
  assert.deepEqual(updated, { quality: 'high', _layout: { original: { x: 300, y: -40 } } })
  assert.deepEqual(settings, { quality: 'high' })

  const used_ids = new Set(['__marathon_decoration__:original:module-1'])
  assert.equal(decoration_node_id('module-1', 'original', used_ids), '__marathon_decoration__:original:module-1:1')
})


test('deleting a module removes its incoming and outgoing connections', () => {
  const connections = [
    { id: 'outgoing', source: 'module-1', target: 'module-2' },
    { id: 'incoming', source: 'module-3', target: 'module-1' },
    { id: 'unrelated', source: 'module-2', target: 'module-3' },
  ]

  assert.deepEqual(prune_module_connections(connections, new Set(['module-1'])), [connections[2]])
})
