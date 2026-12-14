export interface Point {
  x: number
  y: number
}

export interface Segment {
  from: Point
  to: Point
}

export const bridge_radius = 6

interface MoveCommand {
  type: 'M'
  point: Point
}

interface LineCommand {
  type: 'L'
  point: Point
}

interface QuadraticCommand {
  type: 'Q'
  control: Point
  point: Point
}

type PathCommand = MoveCommand | LineCommand | QuadraticCommand

const number_pattern = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/
const token_pattern = /[A-Za-z]|[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/g

function parse_path(path: string): PathCommand[] | null {
  token_pattern.lastIndex = 0
  const tokens: string[] = []
  let last_index = 0
  let previous_token = ''
  let match: RegExpExecArray | null

  while ((match = token_pattern.exec(path)) !== null) {
    const separator = path.slice(last_index, match.index)
    if (!/^[\s,]*$/.test(separator) || (number_pattern.test(previous_token) && number_pattern.test(match[0]) && separator.length === 0)) return null
    tokens.push(match[0])
    previous_token = match[0]
    last_index = token_pattern.lastIndex
  }
  if (!/^[\s,]*$/.test(path.slice(last_index))) return null

  const commands: PathCommand[] = []
  let current: Point | null = null
  let index = 0
  while (index < tokens.length) {
    const type = tokens[index]
    if (type !== 'M' && type !== 'L' && type !== 'Q') return null
    const value_count = type === 'Q' ? 4 : 2
    const values = tokens.slice(index + 1, index + 1 + value_count)
    if (values.length !== value_count || values.some(value => !number_pattern.test(value))) return null
    const numbers = values.map(Number)
    if (numbers.some(value => !Number.isFinite(value))) return null

    if (type === 'M') {
      current = { x: numbers[0], y: numbers[1] }
      commands.push({ type, point: current })
    } else if (type === 'L') {
      if (!current) return null
      current = { x: numbers[0], y: numbers[1] }
      commands.push({ type, point: current })
    } else {
      if (!current) return null
      const control = { x: numbers[0], y: numbers[1] }
      current = { x: numbers[2], y: numbers[3] }
      commands.push({ type, control, point: current })
    }
    index += value_count + 1
  }

  return commands[0]?.type === 'M' ? commands : null
}

function format_number(value: number): string {
  return String(value)
}

function format_point(point: Point): string {
  return `${format_number(point.x)} ${format_number(point.y)}`
}

function vertical_crossings(from: Point, to: Point, others: readonly Segment[]): number[] {
  const direction = Math.sign(to.x - from.x)
  const length = Math.abs(to.x - from.x)
  return others
    .filter(segment => {
      if (Math.abs(segment.to.x - segment.from.x) >= 0.5) return false
      const distance = (segment.from.x - from.x) * direction
      const min_y = Math.min(segment.from.y, segment.to.y) + 0.5
      const max_y = Math.max(segment.from.y, segment.to.y) - 0.5
      return distance >= 11 && distance <= length - 11 && from.y > min_y && from.y < max_y
    })
    .map(segment => segment.from.x)
    .sort((left, right) => (left - right) * direction)
}

export function vertical_segments(path: string): Segment[] {
  const commands = parse_path(path)
  if (!commands) return []

  const segments: Segment[] = []
  let current: Point | null = null
  for (const command of commands) {
    if (command.type === 'M') {
      current = command.point
      continue
    }
    if (command.type === 'L' && current) {
      const delta_x = command.point.x - current.x
      const delta_y = command.point.y - current.y
      if (Math.abs(delta_x) < 0.5 && Math.abs(delta_y) >= 1) segments.push({ from: current, to: command.point })
    }
    current = command.point
  }
  return segments
}

export function bridge_path(path: string, others: readonly Segment[], radius = bridge_radius): string {
  const commands = parse_path(path)
  if (!commands) return path

  let current: Point | null = null
  let has_bridges = false
  const rendered: string[] = []
  for (const command of commands) {
    if (command.type === 'M') {
      rendered.push(`M${format_point(command.point)}`)
      current = command.point
      continue
    }
    if (command.type === 'Q') {
      rendered.push(`Q${format_point(command.control)} ${format_point(command.point)}`)
      current = command.point
      continue
    }
    if (!current) return path

    const delta_x = command.point.x - current.x
    const delta_y = command.point.y - current.y
    const direction = Math.sign(delta_x)
    const crossings = Math.abs(delta_y) < 0.5 && Math.abs(delta_x) >= 1
      ? vertical_crossings(current, command.point, others)
      : []
    if (crossings.length === 0) {
      rendered.push(`L${format_point(command.point)}`)
      current = command.point
      continue
    }

    has_bridges = true
    let group_start = crossings[0]
    let group_end = crossings[0]
    for (const crossing of crossings.slice(1)) {
      if (Math.abs(crossing - group_end) < radius * 2) {
        group_end = crossing
        continue
      }
      rendered.push(...render_bridge(group_start, group_end, current.y, direction, radius))
      group_start = crossing
      group_end = crossing
    }
    rendered.push(...render_bridge(group_start, group_end, current.y, direction, radius))
    rendered.push(`L${format_point(command.point)}`)
    current = command.point
  }

  return has_bridges ? rendered.join(' ') : path
}

function render_bridge(first: number, last: number, y: number, direction: number, radius: number): string[] {
  const start = first - radius * direction
  const end = last + radius * direction
  const rx = Math.abs(end - start) / 2
  const sweep = direction === 1 ? 1 : 0
  return [
    `L${format_number(start)} ${format_number(y)}`,
    `A${format_number(rx)} ${format_number(radius)} 0 0 ${sweep} ${format_number(end)} ${format_number(y)}`,
  ]
}

export interface BridgeRegistry {
  set(id: string, segments: readonly Segment[]): void
  remove(id: string): void
  subscribe(listener: () => void): () => void
  snapshot(): ReadonlyMap<string, readonly Segment[]>
}

function segment_key(segments: readonly Segment[]): string {
  return JSON.stringify(segments.map(({ from, to }) => [from.x, from.y, to.x, to.y]))
}

export function create_bridge_registry(): BridgeRegistry {
  const listeners = new Set<() => void>()
  const keys = new Map<string, string>()
  let current_snapshot: ReadonlyMap<string, readonly Segment[]> = new Map()

  const set = (id: string, segments: readonly Segment[]) => {
    const key = segment_key(segments)
    if (current_snapshot.has(id) && keys.get(id) === key) return

    const copied_segments = segments.map(({ from, to }) => ({ from: { ...from }, to: { ...to } }))
    const next_snapshot = new Map(current_snapshot)
    next_snapshot.set(id, copied_segments)
    current_snapshot = next_snapshot
    keys.set(id, key)
    listeners.forEach(listener => listener())
  }

  const remove = (id: string) => {
    if (!current_snapshot.has(id)) return

    const next_snapshot = new Map(current_snapshot)
    next_snapshot.delete(id)
    current_snapshot = next_snapshot
    keys.delete(id)
    listeners.forEach(listener => listener())
  }

  const subscribe = (listener: () => void) => {
    listeners.add(listener)
    return () => { listeners.delete(listener) }
  }

  const snapshot = () => current_snapshot
  return { set, remove, subscribe, snapshot }
}

export function other_segments(snapshot: ReadonlyMap<string, readonly Segment[]>, id: string): Segment[] {
  return [...snapshot]
    .filter(([segment_id]) => segment_id !== id)
    .flatMap(([, segments]) => segments)
}
