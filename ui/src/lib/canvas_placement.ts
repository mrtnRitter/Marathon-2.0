export interface Rect { x: number; y: number; width: number; height: number }

/** Returns viewport coordinates that center a node without changing zoom. */
export function centered_viewport(
  node: { x: number; y: number; width: number; height: number },
  zoom: number,
  area: { width: number; height: number },
): { x: number; y: number; zoom: number } {
  return {
    x: area.width / 2 - (node.x + node.width / 2) * zoom,
    y: area.height / 2 - (node.y + node.height / 2) * zoom,
    zoom,
  }
}

/** Returns the canvas area not covered by right-side overlays. */
export function visible_area(
  canvas: { left: number; top: number; width: number; height: number },
  overlays: { left: number; top: number; width: number; height: number }[],
): { width: number; height: number } {
  const canvas_right = canvas.left + canvas.width
  const canvas_bottom = canvas.top + canvas.height
  const visible_right = overlays.reduce((right_edge, overlay) => {
    const overlay_bottom = overlay.top + overlay.height
    const cuts_vertically = overlay.top < canvas_bottom && overlay_bottom > canvas.top
    const starts_inside = overlay.left >= canvas.left && overlay.left <= canvas_right
    return cuts_vertically && starts_inside ? Math.min(right_edge, overlay.left) : right_edge
  }, canvas_right)
  return { width: Math.max(0, visible_right - canvas.left), height: canvas.height }
}

/** Schedules one center operation per changed module and cancels stale animation frames. */
export function create_centering_scheduler(
  center: (module_id: string) => void,
  request_frame: (callback: () => void) => number,
  cancel_frame: (frame_id: number) => void,
): { set_target: (module_id: string | null) => void; dispose: () => void } {
  let target_id: string | null = null
  let first_frame: number | null = null
  let second_frame: number | null = null

  const cancel_pending = () => {
    if (first_frame !== null) cancel_frame(first_frame)
    if (second_frame !== null) cancel_frame(second_frame)
    first_frame = null
    second_frame = null
  }
  const set_target = (module_id: string | null) => {
    if (module_id === target_id) return
    cancel_pending()
    target_id = module_id
    if (module_id === null) return
    first_frame = request_frame(() => {
      if (target_id !== module_id) return
      first_frame = null
      second_frame = request_frame(() => {
        if (target_id !== module_id) return
        second_frame = null
        center(module_id)
      })
    })
  }
  const dispose = () => {
    target_id = null
    cancel_pending()
  }
  return { set_target, dispose }
}

/** Selects the module whose panel or monitor activity was just opened. */
export function centering_target_id(
  mode: 'edit' | 'monitor',
  editing: boolean,
  selected_module_ids: readonly string[],
  inspected_module_id: string | null,
  activity_module_id: string | null = null,
): string | null {
  if (mode === 'monitor') return activity_module_id && selected_module_ids.length === 1 && selected_module_ids[0] === activity_module_id
    ? activity_module_id : null
  if (!editing) return null
  if (selected_module_ids.length === 1) return selected_module_ids[0]
  return selected_module_ids.length === 0 ? inspected_module_id : null
}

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
