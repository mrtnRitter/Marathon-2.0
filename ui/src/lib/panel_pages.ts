export type PanelPage = { kind: 'module' }
  | { kind: 'profile'; setting_key: string; row_id: string; column_key: string; profile_kind: string; mode: 'new' | 'edit' }

/** Push a page without modifying the current stack. */
export function push_page(stack: readonly PanelPage[], page: PanelPage): PanelPage[] {
  return [...(stack.length ? stack : [{ kind: 'module' } as const]), page]
}

/** Replace the top page without modifying the original stack. */
export function replace_page(stack: readonly PanelPage[], page: PanelPage): PanelPage[] {
  if (!stack.length || (stack.length === 1 && stack[0].kind === 'module')) return push_page(stack, page)
  if (stack[0].kind !== 'module') return [{ kind: 'module' }, ...stack.slice(0, -1), page]
  return [...stack.slice(0, -1), page]
}

/** Go back, keeping the module page at the bottom. */
export function pop_page(stack: readonly PanelPage[]): readonly PanelPage[] {
  if (!stack.length) return [{ kind: 'module' }]
  return stack.length === 1 ? stack : stack.slice(0, -1)
}

/** Read the top page, falling back to the module. */
export function current_page(stack: readonly PanelPage[]): PanelPage {
  return stack.at(-1) ?? { kind: 'module' }
}

/** Identify the animation direction from the change in stack depth. */
export function page_direction(prev_length: number, next_length: number): 'forward' | 'back' | null {
  if (prev_length === next_length) return null
  return next_length > prev_length ? 'forward' : 'back'
}
