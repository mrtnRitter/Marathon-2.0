import { useState } from 'react'
import type { ModuleType } from '../data/types'
import { add_skill, available_skills, move_skill, remove_skill, shown_skills } from '../lib/skills'
import { Button } from './Button'
import './SkillListField.css'

interface Props {
  value: string[]
  capabilities: string[]
  modules: Pick<ModuleType, 'id' | 'name'>[]
  on_change: (value: string[]) => void
  disabled?: boolean
}

export function SkillListField({ value, capabilities, modules, on_change, disabled = false }: Props) {
  const [new_skill, set_new_skill] = useState('')
  const skills = shown_skills(value, capabilities)
  const available = available_skills(capabilities, skills)
  const module_name = (id: string) => modules.find(module => module.id === id)?.name || id

  return (
    <div className="skill-list-field">
      {skills.length === 0 ? <div className="skill-list-empty">Noch keine Fähigkeiten</div> : (
        <table className="skill-list-table">
          <thead><tr><th scope="col">Prio</th><th scope="col">Modultyp</th><th scope="col" aria-label="Aktionen" /></tr></thead>
          <tbody>
            {skills.map((id, index) => (
              <tr key={`${id}-${index}`}>
                <td className="skill-list-number">{index + 1}</td>
                <td>{module_name(id)}</td>
                <td>
                  <div className="skill-list-actions">
                    <Button label="Hoch" icon="chevron-up" icon_only size="sm"
                      disabled={disabled || index === 0} on_click={() => on_change(move_skill(skills, index, -1))} />
                    <Button label="Runter" icon="chevron-down" icon_only size="sm"
                      disabled={disabled || index === skills.length - 1} on_click={() => on_change(move_skill(skills, index, 1))} />
                    <Button label={`Entfernen: ${module_name(id)}`} icon="close" icon_only variant="danger" size="sm"
                      disabled={disabled} on_click={() => on_change(remove_skill(skills, index))} />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="skill-list-add">
        <select className="input" aria-label="Fähigkeit hinzufügen" value={new_skill} disabled={disabled || available.length === 0} onChange={event => set_new_skill(event.target.value)}>
          <option value="">Modultyp wählen</option>
          {available.map(id => <option key={id} value={id}>{module_name(id)}</option>)}
        </select>
        <Button label="Fähigkeit hinzufügen" size="md" disabled={disabled || !new_skill || !available.includes(new_skill)}
          on_click={() => { on_change(add_skill(skills, new_skill)); set_new_skill('') }} />
      </div>
    </div>
  )
}
