import type { Node } from '@xyflow/react'
import type { FieldValue, ModuleCounters, ModuleOutput } from '../data/types'

export type DecorationKind = 'original' | 'outputs'

export interface Point {
  x: number
  y: number
}

export type DecorationLayout = Partial<Record<DecorationKind, Point>>

export interface OutputDecorationNodeData extends Record<string, unknown> {
  decoration_kind: DecorationKind
  module_id: string
  outputs: ModuleOutput[]
  label: string
  counters: ModuleCounters
  locked: boolean
}

export type OutputDecorationNode = Node<OutputDecorationNodeData, 'decoration'>

export interface DecorationDimensions {
  module_width: number
  module_height: number
  original_block_height: number
}

function is_record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function is_point(value: unknown): value is Point {
  if (!is_record(value)) return false
  return typeof value.x === 'number' && Number.isFinite(value.x)
    && typeof value.y === 'number' && Number.isFinite(value.y)
}

export function read_decoration_layout(settings: Record<string, FieldValue>): DecorationLayout {
  const raw_layout: unknown = settings._layout as unknown
  if (!is_record(raw_layout)) return {}
  const layout: DecorationLayout = {}
  for (const kind of ['original', 'outputs'] as const) {
    const point = raw_layout[kind]
    if (is_point(point)) layout[kind] = { x: point.x, y: point.y }
  }
  return layout
}

export function default_decoration_positions(
  dimensions: DecorationDimensions,
  has_original: boolean,
  has_outputs: boolean,
): DecorationLayout {
  const positions: DecorationLayout = {}
  if (has_original) positions.original = { x: dimensions.module_width + 60, y: -40 }
  if (has_outputs) {
    const default_y = dimensions.module_height / 2 + 20
    const after_original = -40 + dimensions.original_block_height + 16
    positions.outputs = {
      x: dimensions.module_width + 60,
      y: has_original ? Math.max(default_y, after_original) : default_y,
    }
  }
  return positions
}

export function decoration_positions(
  settings: Record<string, FieldValue>,
  dimensions: DecorationDimensions,
  has_original: boolean,
  has_outputs: boolean,
): DecorationLayout {
  const defaults = default_decoration_positions(dimensions, has_original, has_outputs)
  const saved = read_decoration_layout(settings)
  return {
    ...(has_original ? { original: saved.original ?? defaults.original } : {}),
    ...(has_outputs ? { outputs: saved.outputs ?? defaults.outputs } : {}),
  }
}

export function layout_from_positions(module_position: Point, absolute_positions: DecorationLayout): DecorationLayout {
  const layout: DecorationLayout = {}
  for (const kind of ['original', 'outputs'] as const) {
    const position = absolute_positions[kind]
    if (position && Number.isFinite(position.x) && Number.isFinite(position.y)) {
      layout[kind] = { x: position.x - module_position.x, y: position.y - module_position.y }
    }
  }
  return layout
}

export function settings_with_decoration_positions(
  settings: Record<string, FieldValue>,
  module_position: Point,
  absolute_positions: DecorationLayout,
): Record<string, FieldValue> {
  const layout = { ...read_decoration_layout(settings), ...layout_from_positions(module_position, absolute_positions) }
  return { ...settings, _layout: layout as unknown as FieldValue }
}

export function decoration_node_id(module_id: string, kind: DecorationKind, used_ids: Set<string>): string {
  const base_id = `__marathon_decoration__:${kind}:${encodeURIComponent(module_id)}`
  let candidate = base_id
  let suffix = 1
  while (used_ids.has(candidate)) candidate = `${base_id}:${suffix++}`
  used_ids.add(candidate)
  return candidate
}

export function decoration_edge_id(node_id: string, used_ids: Set<string>): string {
  const base_id = `__marathon_decoration_edge__:${encodeURIComponent(node_id)}`
  let candidate = base_id
  let suffix = 1
  while (used_ids.has(candidate)) candidate = `${base_id}:${suffix++}`
  used_ids.add(candidate)
  return candidate
}

export function decoration_module_handle_id(kind: DecorationKind): string {
  return `__marathon_decoration_handle__:${kind}`
}

export function decoration_anchor_handle_id(kind: DecorationKind): string {
  return `__marathon_decoration_anchor__:${kind}`
}

export function absolute_decoration_positions(module_position: Point, layout: DecorationLayout): DecorationLayout {
  const positions: DecorationLayout = {}
  for (const kind of ['original', 'outputs'] as const) {
    const offset = layout[kind]
    if (offset) positions[kind] = { x: module_position.x + offset.x, y: module_position.y + offset.y }
  }
  return positions
}
