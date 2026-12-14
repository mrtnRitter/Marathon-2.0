import { useLayoutEffect, useRef, useState } from 'react'
import type { PrioEntry } from '../data/types'
import { Icon } from './Icon'
import './PrioListField.css'

interface Props {
  value: PrioEntry[]
  on_change: (value: PrioEntry[]) => void
  disabled?: boolean
}

export function PrioListField({ value, on_change, disabled = false }: Props) {
  const name_refs = useRef<Array<HTMLInputElement | null>>([])
  const row_refs = useRef<Array<HTMLTableRowElement | null>>([])
  const animation_index = useRef<number | null>(null)
  const [focus_index, set_focus_index] = useState<number | null>(null)

  useLayoutEffect(() => {
    if (focus_index === null) return
    name_refs.current[focus_index]?.focus()
    set_focus_index(null)
  }, [focus_index, value])

  useLayoutEffect(() => {
    if (animation_index.current === null) return
    const row = row_refs.current[animation_index.current]
    const color = getComputedStyle(document.documentElement).getPropertyValue('--accent-soft').trim()
    row?.animate([{ backgroundColor: color }, { backgroundColor: 'transparent' }], { duration: 800, easing: 'ease-out' })
    animation_index.current = null
  }, [value])

  const move_entry = (index: number, offset: -1 | 1) => {
    const target = index + offset
    if (target < 0 || target >= value.length) return
    const updated = [...value]
    ;[updated[index], updated[target]] = [updated[target], updated[index]]
    animation_index.current = target
    on_change(updated)
  }

  const add_entry = () => {
    if (disabled) return
    on_change([...value, { name: '', metadata: {} }])
    set_focus_index(value.length)
  }

  return (
    <div className="priolist-field">
      {value.length === 0 ? <div className="priolist-empty">Noch keine Einträge</div> : (
        <table className="priolist-table">
          <thead>
            <tr><th scope="col">Prio</th><th scope="col">Name</th><th scope="col" aria-label="Aktionen" /></tr>
          </thead>
          <tbody>
            {value.map((entry, index) => (
              <tr key={index} ref={element => { row_refs.current[index] = element }}>
                <td className="priolist-number">{index + 1}</td>
                <td>
                  <input
                    ref={element => { name_refs.current[index] = element }}
                    className="input"
                    aria-label={`Name Eintrag ${index + 1}`}
                    value={entry.name}
                    disabled={disabled}
                    onChange={event => on_change(value.map((item, item_index) => item_index === index ? { ...item, name: event.target.value } : item))}
                  />
                </td>
                <td>
                  <div className="priolist-actions">
                    <div className="priolist-order-actions">
                      <button type="button" className="priolist-icon-button" aria-label="Hoch" disabled={disabled || index === 0} onClick={() => move_entry(index, -1)}>
                        <Icon name="chevron-up" />
                      </button>
                      <button type="button" className="priolist-icon-button" aria-label="Runter" disabled={disabled || index === value.length - 1} onClick={() => move_entry(index, 1)}>
                        <Icon name="chevron-down" />
                      </button>
                    </div>
                    <button type="button" className="button priolist-action-button" disabled={disabled} onClick={() => name_refs.current[index]?.focus()}>
                      <Icon name="pencil" size={14} /> Bearbeiten
                    </button>
                    <button type="button" className="button priolist-action-button" disabled={disabled} onClick={() => on_change(value.filter((_, item_index) => item_index !== index))}>
                      <Icon name="trash" size={14} /> Entfernen
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <button type="button" className="button priolist-add" disabled={disabled} onClick={add_entry}>
        <Icon name="plus" size={14} />
        <span>Eintrag hinzufügen</span>
      </button>
    </div>
  )
}
