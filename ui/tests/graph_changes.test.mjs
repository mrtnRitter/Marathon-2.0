import assert from 'node:assert/strict'
import test from 'node:test'
import { graph_changed } from '../src/features/workflow-editor/graph_changes.ts'

const module = (id, position = { x: 10, y: 20 }) => ({
  id,
  type_id: 'copy',
  name: id,
  description: '',
  position,
  settings: { folder: '/media', options: { enabled: true } },
  locked: false,
})

const connection = (source_module_id, source_output_id, target_module_id) => ({
  source_module_id,
  source_output_id,
  target_module_id,
})

const graph = () => ({
  base_version: 4,
  modules: [module('b'), module('a')],
  connections: [connection('b', 'success', 'a'), connection('a', 'error', 'b')],
})

test('graph_changed ignores base version and canonicalizes module and connection order', () => {
  const saved = graph()
  const current = {
    ...graph(),
    base_version: 99,
    modules: [...graph().modules].reverse(),
    connections: [...graph().connections].reverse(),
  }
  current.modules[0].settings = { options: { enabled: true }, folder: '/media' }
  assert.equal(graph_changed(current, saved), false)
})

test('graph_changed detects a changed persisted field', () => {
  const current = graph()
  current.modules[0].name = 'renamed'
  assert.equal(graph_changed(current, graph()), true)
})

test('graph_changed is false after a graph edit is undone', () => {
  const saved = graph()
  const current = graph()
  current.modules[0].name = 'temporary'
  current.modules[0].name = saved.modules[0].name
  assert.equal(graph_changed(current, saved), false)
})

test('graph_changed treats module position as saved graph state', () => {
  const current = graph()
  current.modules[0].position = { x: 15, y: 20 }
  assert.equal(graph_changed(current, graph()), true)
})
