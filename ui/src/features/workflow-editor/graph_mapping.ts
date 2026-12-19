import type { Connection, Edge } from '@xyflow/react'
import type { GraphInput, ModuleType, WorkflowGraph, WorkflowModule } from '../../data/types'
import type { ModuleFlowNode } from './editor_types'
// @ts-expect-error Node's native TypeScript loader needs the explicit extension.
import { module_outputs } from '../../lib/module_outputs.ts'

// The editor resolves nodes before mapping edges for the same graph snapshot.
const known_nodes_by_graph = new WeakMap<WorkflowGraph, ModuleFlowNode[]>()

export function apply_lock(node: ModuleFlowNode): ModuleFlowNode {
  const locked = node.data.module.locked
  return { ...node, draggable: !locked, selectable: !locked, deletable: !locked, connectable: !locked }
}

export function view_nodes(nodes: ModuleFlowNode[], editing: boolean): ModuleFlowNode[] {
  return editing ? nodes : nodes.map(node => node.draggable === false ? node : { ...node, draggable: false })
}

export function carry_node_selection<T extends { id: string; selected?: boolean }>(previous_nodes: T[], next_nodes: T[]): T[] {
  const previous_selection = new Map(previous_nodes.map(node => [node.id, node.selected]))
  return next_nodes.map(node => previous_selection.has(node.id)
    ? { ...node, selected: previous_selection.get(node.id) } as T
    : node)
}

export function lock_targets(nodes: ModuleFlowNode[], module_id: string): { ids: string[]; locked: boolean } {
  const module_node = nodes.find(node => node.id === module_id)
  if (!module_node) return { ids: [], locked: false }
  const locked = !module_node.data.module.locked
  const selected_nodes = nodes.filter(node => node.selected)
  const ids = !module_node.data.module.locked && module_node.selected && selected_nodes.length >= 2
    ? selected_nodes.map(node => node.id)
    : [module_id]
  return { ids, locked }
}

export function locked_ids(nodes: ModuleFlowNode[]): Set<string> {
  return new Set(nodes.filter(node => node.data.module.locked).map(node => node.id))
}

export function lock_edges(edges: Edge[], locked_module_ids: Set<string>): Edge[] {
  return edges.map(edge => {
    const locked = locked_module_ids.has(edge.source) || locked_module_ids.has(edge.target)
    return { ...edge, deletable: !locked, selectable: !locked }
  })
}

export function to_nodes(graph: WorkflowGraph, module_types: ModuleType[]): ModuleFlowNode[] {
  const known_nodes: ModuleFlowNode[] = []
  const nodes = graph.modules.map(module => {
    const module_type = module_types.find(type => type.id === module.type_id)
    const node = create_node(module, module_type ?? {
      id: module.type_id,
      name: 'Unbekannter Modultyp',
      category: '',
      icon: 'workflow',
      description: 'Unbekannter Modultyp',
      has_input: true,
      outputs: [],
      settings: [],
    })
    if (module_type) known_nodes.push(node)
    return node
  })
  known_nodes_by_graph.set(graph, known_nodes)
  return nodes
}

export const create_node = (module: WorkflowModule, module_type: ModuleType): ModuleFlowNode =>
  apply_lock({ id: module.id, type: 'module', position: module.position, data: { module, module_type } })

export function create_edge(connection: Connection | Edge, running = false): Edge {
  const output = connection.sourceHandle ?? ''
  return {
    id: `${connection.source}-${output}-${connection.target}`,
    source: connection.source,
    sourceHandle: output,
    target: connection.target,
    targetHandle: 'in',
    type: 'smoothstep',
    animated: running,
    className: output === 'success' ? 'edge-success' : output === 'error' ? 'edge-error' : undefined,
  }
}

export function to_graph_input(base_version: number, nodes: ModuleFlowNode[], edges: Edge[]): GraphInput {
  return {
    base_version,
    modules: nodes.map(node => {
      const module = node.data.module
      return {
        id: module.id,
        type_id: module.type_id,
        name: module.name,
        description: module.description,
        position: node.position,
        settings: Object.fromEntries(Object.entries(module.settings).filter(([key]) => key !== '_layout')),
        locked: module.locked,
      }
    }),
    connections: edges.map(edge => ({
      source_module_id: edge.source,
      source_output_id: edge.sourceHandle ?? '',
      target_module_id: edge.target,
    })),
  }
}

/** Maps saved connections, checking outputs only for catalogued source types. */
export function to_edges(graph: WorkflowGraph): Edge[] {
  const known_nodes = known_nodes_by_graph.get(graph)
  const output_ids = known_nodes && new Map(known_nodes.map(({ id, data }) => [
    id, new Set(module_outputs(data.module_type, data.module.settings).map(output => output.id)),
  ]))
  const connections = output_ids
    ? graph.connections.filter(connection => output_ids.get(connection.source_module_id)?.has(connection.source_output_id) ?? true)
    : graph.connections
  const running = new Set(graph.modules.filter(module => module.counters.running > 0).map(module => module.id))
  return connections.map(connection => create_edge({
    source: connection.source_module_id,
    sourceHandle: connection.source_output_id,
    target: connection.target_module_id,
    targetHandle: 'in',
  }, running.has(connection.target_module_id)))
}

export function new_module(module_type: ModuleType, position: { x: number; y: number }, index: number): WorkflowModule {
  return {
    id: `new-${Date.now()}-${index}`,
    type_id: module_type.id,
    name: module_type.name,
    description: '',
    position,
    settings: Object.fromEntries(module_type.settings.flatMap(spec => (spec.default === undefined ? [] : [[spec.key, spec.default]]))),
    counters: { waiting: 0, running: 0, done: 0, failed: 0, discovered: 0, new: 0 },
    locked: false,
  }
}

export function prune_module_connections(edges: Edge[], module_ids: Set<string>): Edge[] {
  return edges.filter(edge => !module_ids.has(edge.source) && !module_ids.has(edge.target))
}
