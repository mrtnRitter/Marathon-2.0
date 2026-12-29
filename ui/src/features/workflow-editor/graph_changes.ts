import type { GraphInput } from '../../data/types'

function compare_text(left: string, right: string): number {
  return left < right ? -1 : left > right ? 1 : 0
}

function sort_object_keys(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sort_object_keys)
  if (value === null || typeof value !== 'object') return value
  return Object.fromEntries(Object.entries(value).sort(([left], [right]) => compare_text(left, right))
    .map(([key, item]) => [key, sort_object_keys(item)]))
}

function compare_connections(left: GraphInput['connections'][number], right: GraphInput['connections'][number]): number {
  return compare_text(left.source_module_id, right.source_module_id)
    || compare_text(left.source_output_id, right.source_output_id)
    || compare_text(left.target_module_id, right.target_module_id)
}

function comparable_graph(input: GraphInput): unknown {
  return {
    modules: [...input.modules].sort((left, right) => compare_text(left.id, right.id)).map(sort_object_keys),
    connections: [...input.connections].sort(compare_connections).map(sort_object_keys),
  }
}

/** Compares the persisted graph payload, ignoring its optimistic-lock version. */
export function graph_changed(current: GraphInput, saved: GraphInput): boolean {
  return JSON.stringify(comparable_graph(current)) !== JSON.stringify(comparable_graph(saved))
}
