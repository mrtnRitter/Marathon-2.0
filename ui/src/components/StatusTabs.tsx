import type { CSSProperties } from 'react'
import './StatusTabs.css'

export interface StatusTabItem {
  id: string
  label: string
  count?: number
  color: string
}

interface Props {
  items: StatusTabItem[]
  active?: string
  on_change?: (id: string) => void
  compact?: boolean
}

/** Row of status tiles with counters; clickable when on_change is set. */
export function StatusTabs({ items, active, on_change, compact = false }: Props) {
  return (
    <div className={`status-tabs${compact ? ' compact' : ''}`} role={on_change ? 'tablist' : undefined}>
      {items.map(item => (
        <button
          key={item.id}
          type="button"
          role={on_change ? 'tab' : undefined}
          aria-selected={item.id === active}
          className={`status-tab${item.id === active ? ' active' : ''}${on_change ? '' : ' static'}`}
          style={{ '--tab-color': item.color } as CSSProperties}
          onClick={() => on_change?.(item.id)}
        >
          {item.count !== undefined && <span className="status-tab-count">{item.count}</span>}
          <span className="status-tab-label">{item.label}</span>
        </button>
      ))}
    </div>
  )
}
