export interface Rect { x: number; y: number; width: number; height: number }

export const default_module_size = { width: 240, height: 120 }

export function insert_position(
  center: { x: number; y: number },
  rects: readonly Rect[],
  size: { width: number; height: number } = default_module_size,
  step = 30,
  max_shifts = 20,
): { x: number; y: number } {
  const position = { x: center.x - size.width / 2, y: center.y - size.height / 2 }
  const overlaps = () => rects.some(rect =>
    rect.x < position.x + size.width
    && rect.x + rect.width > position.x
    && rect.y < position.y + size.height
    && rect.y + rect.height > position.y,
  )
  let shifts = 0
  while (shifts < max_shifts && overlaps()) {
    position.x += step
    position.y += step
    shifts += 1
  }
  return position
}
