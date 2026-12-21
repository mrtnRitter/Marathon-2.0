import { useMemo, useState, type DragEvent } from 'react'
import { Icon } from '../../components/Icon'
import { list_presets } from '../../data/api'
import type { ModuleType } from '../../data/types'
import { use_data } from '../../data/use_data'
import { module_palette_drag_data, module_palette_entries } from '../../lib/presets'
import { is_category_open, palette_collapsed_key, parse_collapsed, toggle_category } from '../../lib/palette_groups'
import { drag_mime } from './editor_types'

/** Left-hand list of visible module variants; entries are dragged onto the canvas. */
export function ModulePalette({ module_types, on_add, placeholder = 'Module suchen …', empty_text = 'Keine Modultypen vorhanden' }: {
  module_types: ModuleType[]
  on_add?: (entry: ReturnType<typeof module_palette_entries>[number]) => void
  placeholder?: string
  empty_text?: string
}) {
  const [search, set_search] = useState('')
  const [collapsed, set_collapsed] = useState<string[]>(() => {
    try {
      return parse_collapsed(window.localStorage.getItem(palette_collapsed_key))
    } catch {
      return []
    }
  })
  const { data: presets } = use_data(() => list_presets(), [], { live: ['presets', 'object_shares'] })
  const entries = useMemo(() => module_palette_entries(module_types, presets ?? []), [module_types, presets])
  const term = search.trim().toLowerCase()
  const matches = entries.filter(entry => !term || `${entry.label} ${entry.module_type.name} ${entry.category} ${entry.module_type.description} ${entry.preset?.description ?? ''}`.toLowerCase().includes(term))
  const groups = [...new Set(matches.map(entry => entry.category))].map(category => ({
    category,
    entries: matches.filter(entry => entry.category === category),
  }))

  const toggle_group = (category: string) => {
    const next = toggle_category(collapsed, category)
    set_collapsed(next)
    try {
      window.localStorage.setItem(palette_collapsed_key, JSON.stringify(next))
    } catch {
      // Ignore unavailable local storage.
    }
  }

  const start_drag = (event: DragEvent, entry: (typeof entries)[number]) => {
    event.dataTransfer.setData(drag_mime, module_palette_drag_data(entry))
    event.dataTransfer.effectAllowed = 'move'
  }

  return (
    <aside className="module-palette">
      <div className="module-palette-search">
        <Icon name="search" size="sm" />
        <input className="input" placeholder={placeholder} value={search} onChange={event => set_search(event.target.value)} />
      </div>
      <div className="module-palette-list">
        {module_types.length === 0 ? <div className="dim">{empty_text}</div> : (
          <>
            {groups.map(group => {
              const open = is_category_open(collapsed, group.category, term)
              return (
                <div key={group.category} className="module-palette-group">
                  <button type="button" className="module-palette-category" aria-expanded={open} onClick={() => toggle_group(group.category)}>
                    <Icon name={open ? 'chevron-down' : 'chevron-right'} size="sm" />
                    {group.category}
                  </button>
                  {open && group.entries.map(entry => (
                    <div key={`${entry.module_type.id}:${entry.preset?.id ?? 'none'}`} className="module-palette-item" draggable onClick={() => on_add?.(entry)} onDragStart={event => start_drag(event, entry)} title={entry.module_type.description}>
                      <span className="module-node-icon"><Icon name={entry.module_type.icon} size="sm" /></span>
                      <span>{entry.label}</span>
                    </div>
                  ))}
                </div>
              )
            })}
            {groups.length === 0 && <div className="dim">Keine Treffer</div>}
          </>
        )}
      </div>
      <div className="module-palette-hint dim">Klick oder Ziehen = hinzufügen · Klick auf Modul = Einstellungen · Rahmen = auswählen · Entf = löschen</div>
    </aside>
  )
}
