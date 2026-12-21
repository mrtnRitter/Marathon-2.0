import type { ButtonSize } from '../lib/button'
import { Button as BaseButton } from './Button'
import { not_available } from './Toast'
import './Toolbar.css'

export interface ToolbarAction {
  label: string
  icon: string
  on_click?: () => void
  disabled?: boolean
  primary?: boolean
  danger?: boolean
  title?: string
  size?: ButtonSize
  icon_only?: boolean
}

function ActionButton({ action, confirm }: { action: ToolbarAction; confirm?: boolean }) {
  const { primary, danger, on_click = not_available, title, ...props } = action
  const variant = danger ? 'danger' : primary ? 'primary' : 'normal'
  return <BaseButton {...props} on_click={on_click} variant={variant} confirm={confirm} title={title} />
}

/** Keeps the standalone toolbar action interface available to existing callers. */
export function Button(action: ToolbarAction) {
  return <ActionButton action={action} />
}

/** Renders a group of actions; confirmation styling is opt-in. */
export function Toolbar({ actions, confirm }: { actions: ToolbarAction[]; confirm?: boolean }) {
  return <div className="toolbar">{actions.map(action => <ActionButton key={action.label} action={action} confirm={confirm} />)}</div>
}
