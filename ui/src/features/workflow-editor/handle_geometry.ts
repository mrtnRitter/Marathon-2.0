export interface Point {
  x: number
  y: number
}

type HandlePosition = 'left' | 'right' | 'top' | 'bottom'

export interface HandleMeasurement {
  type: 'source' | 'target'
  position?: HandlePosition
  width: number
  height: number
}

export interface ConnectionPoints {
  source: Point
  target: Point
}

const visible_handle_diameter = 10
const visible_handle_radius = visible_handle_diameter / 2

function _offset_to_rim(point: Point, position: HandlePosition, offset: number): Point {
  switch (position) {
    case 'left': return { x: point.x - offset, y: point.y }
    case 'right': return { x: point.x + offset, y: point.y }
    case 'top': return { x: point.x, y: point.y - offset }
    case 'bottom': return { x: point.x, y: point.y + offset }
  }
}

/** Moves the saved edge's output anchor from the handle boundary to the circle rim. */
export function saved_edge_points(source: Point, target: Point, source_position: HandlePosition = 'bottom'): ConnectionPoints {
  return { source: _offset_to_rim(source, source_position, visible_handle_radius), target }
}

function _measured_rim(point: Point, handle: HandleMeasurement): Point {
  const position = handle.position ?? (handle.type === 'source' ? 'bottom' : 'top')
  const half_size = (position === 'left' || position === 'right' ? handle.width : handle.height) / 2
  return _offset_to_rim(point, position, half_size + (handle.type === 'source' ? visible_handle_radius : 0))
}

/** Converts XYFlow's measured-handle center anchors to circle rims while dragging. */
export function connection_points(
  from: Point,
  from_handle: HandleMeasurement,
  to: Point,
  to_handle: HandleMeasurement | null,
): ConnectionPoints {
  return { source: _measured_rim(from, from_handle), target: to_handle ? _measured_rim(to, to_handle) : to }
}
