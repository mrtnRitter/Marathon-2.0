import type { Connection, Edge } from '@xyflow/react'
import type { GraphInput, ModuleType, WorkflowGraph, WorkflowModule } from '../../data/types'
// @ts-expect-error Node's native TypeScript test runner needs explicit file extensions.
import { module_output_groups } from '../../lib/module_outputs.ts'
// @ts-expect-error Node's native TypeScript test runner needs explicit file extensions.
import { absolute_decoration_positions, decoration_anchor_handle_id, decoration_edge_id, decoration_module_handle_id, decoration_node_id, decoration_positions, type DecorationDimensions, type OutputDecorationNode } from '../../lib/output_decorations.ts'
import type { ModuleFlowNode } from './editor_types'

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
  return graph.modules.map(module => {
    const module_type = module_types.find(type => type.id === module.type_id) ?? {
      id: module.type_id,
      name: 'Unbekannter Modultyp',
      category: '',
      icon: 'workflow',
      description: 'Unbekannter Modultyp',
      has_input: true,
      outputs: [],
      settings: [],
    }
    return create_node(module, module_type)
  })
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

export type WorkflowCanvasNode = ModuleFlowNode | OutputDecorationNode

export function to_graph_input(base_version: number, nodes: WorkflowCanvasNode[], edges: Edge[]): GraphInput {
  const modules = nodes.filter((node): node is ModuleFlowNode => node.type === 'module')
  const decoration_modules = new Map(nodes.filter((node): node is OutputDecorationNode => node.type === 'decoration')
    .map(node => [node.id, node.data.module_id]))
  return {
    base_version,
    modules: modules.map(node => {
      const module = node.data.module
      return {
        id: module.id,
        type_id: module.type_id,
        name: module.name,
        description: module.description,
        position: node.position,
        settings: module.settings,
        locked: module.locked,
      }
    }),
    connections: edges
      .filter(edge => edge.data?.decoration_link !== true)
      .map(edge => ({
        source_module_id: decoration_modules.get(edge.source) ?? edge.source,
        source_output_id: edge.sourceHandle ?? '',
        target_module_id: decoration_modules.get(edge.target) ?? edge.target,
      })),
  }
}

export function to_edges(graph: WorkflowGraph): Edge[] {
  const running = new Set(graph.modules.filter(module => module.counters.running > 0).map(module => module.id))
  return graph.connections.map(connection => create_edge({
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

export function create_decoration_nodes(
  module_node: ModuleFlowNode,
  dimensions: DecorationDimensions,
  used_ids: Set<string>,
): OutputDecorationNode[] {
  const { module, module_type } = module_node.data
  const { dynamic_outputs, original_output, settings_output_count } = module_output_groups(module_type, module.settings)
  const has_outputs = settings_output_count > 1
  const relative_positions = decoration_positions(module.settings, dimensions, original_output !== null, has_outputs)
  const absolute_positions = absolute_decoration_positions(module_node.position, relative_positions)
  const nodes: OutputDecorationNode[] = []
  const outputs_setting = module_type.outputs_from?.setting
  const output_label = module_type.settings.find(setting => setting.key === outputs_setting)?.label ?? outputs_setting ?? ''

  if (original_output && absolute_positions.original) {
    nodes.push({
      id: decoration_node_id(module.id, 'original', used_ids),
      type: 'decoration',
      position: absolute_positions.original,
      data: { decoration_kind: 'original', module_id: module.id, outputs: [original_output], label: 'Original', counters: module.counters, locked: module.locked },
      draggable: true,
      selectable: true,
      deletable: false,
      connectable: true,
    })
  }
  if (has_outputs && absolute_positions.outputs) {
    nodes.push({
      id: decoration_node_id(module.id, 'outputs', used_ids),
      type: 'decoration',
      position: absolute_positions.outputs,
      data: {
        decoration_kind: 'outputs',
        module_id: module.id,
        outputs: dynamic_outputs.filter(output => output.id !== original_output?.id),
        label: output_label,
        counters: module.counters,
        locked: module.locked,
      },
      draggable: true,
      selectable: true,
      deletable: false,
      connectable: true,
    })
  }
  return nodes
}

export function route_edges_to_decorations(edges: Edge[], decoration_nodes: OutputDecorationNode[]): Edge[] {
  const output_routes = new Map<string, string>()
  for (const node of decoration_nodes) {
    for (const output of node.data.outputs) output_routes.set(`${node.data.module_id}\0${output.id}`, node.id)
  }
  return edges.map(edge => ({
    ...edge,
    source: edge.data?.decoration_link === true
      ? edge.source
      : output_routes.get(`${edge.source}\0${edge.sourceHandle ?? ''}`) ?? edge.source,
  }))
}

export function prune_module_connections(edges: Edge[], module_ids: Set<string>): Edge[] {
  return edges.filter(edge => !module_ids.has(edge.source) && !module_ids.has(edge.target))
}

export function create_decoration_edges(
  decoration_nodes: OutputDecorationNode[],
  used_edge_ids: Set<string>,
): Edge[] {
  return decoration_nodes.map(node => {
    const kind = node.data.decoration_kind
    return {
      id: decoration_edge_id(node.id, used_edge_ids),
      source: node.data.module_id,
      sourceHandle: decoration_module_handle_id(kind),
      target: node.id,
      targetHandle: decoration_anchor_handle_id(kind),
      type: 'smoothstep',
      deletable: false,
      selectable: false,
      focusable: false,
      interactionWidth: 0,
      data: { decoration_link: true },
    }
  })
}
