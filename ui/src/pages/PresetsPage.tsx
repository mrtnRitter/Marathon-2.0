import { useState } from 'react'
import { Icon } from '../components/Icon'
import { PageHeader } from '../components/PageHeader'
import { ShareDialog } from '../components/ShareDialog'
import { SlidePanel } from '../components/SlidePanel'
import { notify } from '../components/Toast'
import { ApiError, create_preset, get_presets } from '../data/api'
import { use_data } from '../data/use_data'
import { access_label, has_access } from '../lib/access'
import { format_datetime } from '../lib/format'
import { macro_owner_label } from '../lib/macros'
import { validate_preset_input } from '../lib/presets'
import '../components/FormField.css'
import '../components/PrioListField.css'

export function PresetsPage() {
  const { data, reload } = use_data(get_presets, [], { live: ['presets', 'object_shares'] })
  const [open_menu, set_open_menu] = useState<string | null>(null)
  const [sharing_id, set_sharing_id] = useState<string | null>(null)
  const [create_open, set_create_open] = useState(false)
  const [name, set_name] = useState('')
  const [description, set_description] = useState('')
  const [errors, set_errors] = useState<{ name?: string; description?: string }>({})
  const [saving, set_saving] = useState(false)

  const open_create = () => {
    set_name('')
    set_description('')
    set_errors({})
    set_create_open(true)
  }

  const close_create = () => {
    if (saving) return
    set_create_open(false)
  }

  const create_selected = async () => {
    if (saving) return
    const validation_errors = validate_preset_input(name, description)
    set_errors(validation_errors)
    if (validation_errors.name || validation_errors.description) return

    set_saving(true)
    try {
      await create_preset(name, description)
      set_create_open(false)
      set_name('')
      set_description('')
      set_errors({})
      reload()
    } catch (error) {
      if (error instanceof ApiError && error.status === 422) {
        if (error.detail === 'Name fehlt' || error.detail === 'Name ist zu lang (max. 100 Zeichen)') {
          set_errors({ name: error.detail })
        } else {
          set_errors({ description: error.detail })
        }
      } else if (!(error instanceof ApiError && error.status === 401)) {
        notify(error instanceof Error ? error.message : String(error))
      }
    } finally {
      set_saving(false)
    }
  }

  const rows = data?.map(preset => (
    <tr key={preset.id}>
      <td><strong>{preset.name}</strong></td>
      <td>{preset.description}</td>
      <td>{macro_owner_label(preset.owner)}</td>
      <td>{access_label(preset.access)}</td>
      <td>{format_datetime(preset.updated_at)}</td>
      <td>
        {has_access(preset.access, 'owner') && <div className="priolist-actions">
          <button type="button" className="priolist-icon-button" aria-label={`Weitere Aktionen für ${preset.name}`} aria-haspopup="menu"
            aria-expanded={open_menu === preset.id}
            onClick={() => set_open_menu(open_menu === preset.id ? null : preset.id)}>
            <Icon name="more" />
          </button>
          {open_menu === preset.id && <div className="priolist-menu" role="menu">
            <button type="button" role="menuitem" onClick={() => { set_open_menu(null); set_sharing_id(preset.id) }}>
              <Icon name="users" /> Teilen
            </button>
          </div>}
        </div>}
      </td>
    </tr>
  ))

  const sharing_preset = data?.find(preset => preset.id === sharing_id && has_access(preset.access, 'owner'))

  return (
    <>
      <PageHeader title="Presets" actions={[{ label: 'Neues Preset', icon: 'plus', primary: true, on_click: open_create }]} />
      <div className="page-content">
        {!data ? <div className="loading">Lade</div> : (
          <div className="data-table-frame">
            <div className="data-table-wrap">
              <table className="data-table">
                <thead><tr>
                  <th>Name</th><th>Beschreibung</th><th>Besitzer</th><th>Zugriff</th><th>Geändert</th><th aria-label="Aktionen" />
                </tr></thead>
                <tbody>{rows}</tbody>
              </table>
              {data.length === 0 && <div className="data-table-empty">Noch keine Presets</div>}
            </div>
          </div>
        )}
      </div>
      <SlidePanel open={create_open} title="Neues Preset" icon="presets" on_close={close_create} actions={[
        { label: 'Abbrechen', icon: 'close', on_click: close_create, disabled: saving },
        { label: 'Anlegen', icon: 'plus', primary: true, on_click: create_selected, disabled: saving },
      ]}>
        <div className="form-field">
          <label htmlFor="preset-name" className="form-field-label">Name</label>
          <div className="form-field-control">
            <input id="preset-name" className={`input${errors.name ? ' input-error' : ''}`} value={name} disabled={saving}
              aria-invalid={Boolean(errors.name) || undefined} aria-describedby={errors.name ? 'preset-name-error' : undefined}
              onChange={event => { set_name(event.target.value); set_errors(current => ({ ...current, name: undefined })) }} />
            {errors.name && <div id="preset-name-error" className="form-field-error" role="alert">{errors.name}</div>}
          </div>
        </div>
        <div className="form-field">
          <label htmlFor="preset-description" className="form-field-label">Beschreibung</label>
          <div className="form-field-control">
            <textarea id="preset-description" className={`input${errors.description ? ' input-error' : ''}`} rows={5} value={description} disabled={saving}
              aria-invalid={Boolean(errors.description) || undefined} aria-describedby={errors.description ? 'preset-description-error' : undefined}
              onChange={event => { set_description(event.target.value); set_errors(current => ({ ...current, description: undefined })) }} />
            {errors.description && <div id="preset-description-error" className="form-field-error" role="alert">{errors.description}</div>}
          </div>
        </div>
      </SlidePanel>
      {sharing_preset && <ShareDialog object_type="preset" object_id={sharing_preset.id} on_close={() => set_sharing_id(null)} on_changed={reload} />}
    </>
  )
}
