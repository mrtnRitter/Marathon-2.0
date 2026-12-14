import { useState } from 'react'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { FormField } from '../../components/FormField'
import { ShareDialog } from '../../components/ShareDialog'
import { SlidePanel } from '../../components/SlidePanel'
import { ApiError, create_profile, delete_profile, update_profile } from '../../data/api'
import type { FieldValue, ModuleType, Profile } from '../../data/types'
import { default_profile_values, get_path, profile_name_taken, set_path } from '../../lib/profiles'
import '../../components/FormField.css'

interface ProfilePanelProps {
  module_type: ModuleType
  profile: Profile | null
  profiles: readonly Profile[]
  on_close: () => void
  on_changed: () => void
}

export function ProfilePanel({ module_type, profile, profiles, on_close, on_changed }: ProfilePanelProps) {
  const profile_kinds = module_type.profiles ?? []
  const [kind_name, set_kind_name] = useState(profile?.kind ?? profile_kinds[0]?.kind ?? '')
  const current_kind = profile_kinds.find(item => item.kind === kind_name) ?? profile_kinds[0]
  const [name, set_name] = useState(profile?.name ?? '')
  const [values, set_values] = useState<Record<string, unknown>>(() => profile?.values ?? (current_kind ? default_profile_values(current_kind) : {}))
  const [server_field_errors, set_server_field_errors] = useState<Record<string, string>>({})
  const [name_error, set_name_error] = useState('')
  const [form_error, set_form_error] = useState('')
  const [saving, set_saving] = useState(false)
  const [deleting, set_deleting] = useState(false)
  const [share_open, set_share_open] = useState(false)
  const [delete_confirm_open, set_delete_confirm_open] = useState(false)
  const can_edit = profile?.can_edit ?? true
  const duplicate_name = profile_name_taken(profiles, kind_name, name, profile?.id)
  const visible_name_error = name_error || (duplicate_name && name.trim() ? `Name bereits vergeben: ${name.trim()}` : '')

  const close = () => {
    if (saving || deleting) return
    if (delete_confirm_open) { set_delete_confirm_open(false); return }
    if (share_open) { set_share_open(false); return }
    on_close()
  }

  const update_field = (key: string, value: FieldValue) => {
    set_values(current => set_path(current, key, value))
    set_server_field_errors(current => {
      const next = { ...current }
      delete next[key]
      return next
    })
    set_form_error('')
  }

  const show_api_error = (error: unknown) => {
    const detail = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
    const field_errors = error instanceof ApiError ? error.errors : {}
    set_server_field_errors(field_errors)
    const has_known_field_error = current_kind?.fields.some(field => field_errors[field.key]) ?? false
    if (detail.startsWith('Name ') || detail === 'Name fehlt') set_name_error(detail)
    else if (!has_known_field_error) set_form_error(detail)
  }

  const save = async () => {
    if (saving || !can_edit || !current_kind) return
    set_name_error('')
    set_server_field_errors({})
    set_form_error('')
    if (duplicate_name) {
      set_name_error(`Name bereits vergeben: ${name.trim()}`)
      return
    }
    set_saving(true)
    try {
      if (profile) await update_profile(profile.id, { name, values })
      else await create_profile({ module_type_id: module_type.id, kind: kind_name, name, values })
      on_changed()
      on_close()
    } catch (error) {
      show_api_error(error)
    } finally {
      set_saving(false)
    }
  }

  const remove = async () => {
    if (!profile || deleting) return
    set_deleting(true)
    try {
      await delete_profile(profile.id)
      set_delete_confirm_open(false)
      on_changed()
      on_close()
    } catch (error) {
      set_delete_confirm_open(false)
      show_api_error(error)
    } finally {
      set_deleting(false)
    }
  }

  const change_kind = (next_kind: string) => {
    const next = profile_kinds.find(item => item.kind === next_kind)
    if (!next) return
    set_kind_name(next_kind)
    set_values(default_profile_values(next))
    set_server_field_errors({})
    set_form_error('')
  }

  const actions = can_edit ? [
    { label: 'Abbrechen', icon: 'close', on_click: close, disabled: saving || deleting },
    ...(profile ? [{ label: 'Teilen', icon: 'users', on_click: () => set_share_open(true), disabled: saving || deleting }] : []),
    ...(profile ? [{ label: 'Löschen', icon: 'trash', on_click: () => set_delete_confirm_open(true), danger: true, disabled: saving || deleting }] : []),
    { label: profile ? 'Speichern' : 'Anlegen', icon: profile ? 'save' : 'plus', on_click: save, primary: true, disabled: saving || deleting || !name.trim() || Boolean(visible_name_error) || !current_kind },
  ] : [{ label: 'Abbrechen', icon: 'close', on_click: close }]

  return (
    <>
      <SlidePanel open title={profile?.name ?? 'Neues Profil'} icon="settings" on_close={close} actions={actions}>
        {form_error && <p className="modules-error" role="alert">{form_error}</p>}
        <FormField spec={{ key: 'profile-name', label: 'Name', type: 'text' }} value={name} disabled={!can_edit || saving || deleting} error={visible_name_error} on_change={value => { set_name(String(value)); set_name_error(''); set_form_error('') }} />
        {profile_kinds.length > 1 && (
          <div className="form-field">
            <label htmlFor="profile-kind" className="form-field-label">Art</label>
            <div className="form-field-control">
              <select id="profile-kind" className="input" value={kind_name} disabled={!can_edit || Boolean(profile) || saving || deleting} onChange={event => change_kind(event.target.value)}>
                {profile_kinds.map(item => <option key={item.kind} value={item.kind}>{item.label}</option>)}
              </select>
            </div>
          </div>
        )}
        {current_kind?.fields.map(field => {
          const form_spec = (field.type as string) === 'bool' ? { ...field, type: 'boolean' as const } : field
          return <FormField
            key={field.key}
            spec={form_spec}
            value={get_path(values, field.key) as FieldValue | undefined}
            disabled={!can_edit || saving || deleting}
            error={server_field_errors[field.key]}
            on_change={value => update_field(field.key, value)}
          />
        })}
        {current_kind && current_kind.fields.length === 0 && <div className="data-table-empty">Keine Felder</div>}
      </SlidePanel>
      {profile && can_edit && share_open && <ShareDialog object_type="profile" object_id={profile.id} on_close={() => set_share_open(false)} on_changed={on_changed} />}
      {profile && can_edit && <ConfirmDialog
        open={delete_confirm_open}
        title="Profil löschen?"
        text={`Profil „${profile.name}“ in den Papierkorb legen? Workflows behalten ihre Werte.`}
        confirm_label="Löschen"
        danger
        busy={deleting}
        on_confirm={() => { void remove() }}
        on_cancel={() => { if (!deleting) set_delete_confirm_open(false) }}
      />}
    </>
  )
}
