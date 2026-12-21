import { useEffect, type ReactNode } from 'react'
import { Button } from './Button'
import { Icon } from './Icon'
import { Toolbar, type ToolbarAction } from './Toolbar'
import './SlidePanel.css'

interface Props {
  open: boolean
  title: ReactNode
  icon?: string
  on_close: () => void
  actions?: ToolbarAction[]
  width?: number | 'fit'
  click_through?: boolean
  body_class_name?: string
  children: ReactNode
}

/** Editor panel that slides in from the right. Escape or the backdrop closes it. */
export function SlidePanel({ open, title, icon, on_close, actions = [], width, click_through = false, body_class_name, children }: Props) {
  useEffect(() => {
    if (!open) return
    const on_key = (event: KeyboardEvent) => event.key === 'Escape' && on_close()
    window.addEventListener('keydown', on_key)
    return () => window.removeEventListener('keydown', on_key)
  }, [open, on_close])

  if (!open) return null
  return (
    <div className={`slide-panel-backdrop${click_through ? ' click-through' : ''}`} onMouseDown={click_through ? undefined : on_close}>
      <aside className={width === 'fit' ? 'slide-panel fit' : 'slide-panel'} style={typeof width === 'number' ? { width } : undefined} onMouseDown={event => event.stopPropagation()}>
        <header className="slide-panel-header">
          {icon && <span className="slide-panel-icon"><Icon name={icon} size="md" /></span>}
          <h2>{title}</h2>
          <Button label="Schließen" icon="close" icon_only size="md" on_click={on_close} />
        </header>
        <div className={`slide-panel-body${body_class_name ? ` ${body_class_name}` : ''}`}>{children}</div>
        {actions.length > 0 && <footer className="slide-panel-footer"><Toolbar actions={actions} confirm /></footer>}
      </aside>
    </div>
  )
}
