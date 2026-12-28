import { useLayoutEffect, useRef, useState } from 'react'
import { FormField } from '../../components/FormField'
import { ShareDialog } from '../../components/ShareDialog'
import { SlidePanel } from '../../components/SlidePanel'
import { ApiError, create_profile, update_profile } from '../../data/api'
import type { ModuleType, Profile } from '../../data/types'
import { default_profile_values, normalize_profile_values, profile_name_taken, profile_required_errors, profile_save_blocked, prune_profile_values, visible_profile_fields } from '../../lib/profiles'
import { with_timeout } from '../../lib/with_timeout'
import { profile_validation_blocks_save as imported_profile_validation_blocks_save } from '../../lib/profile_validation'
import { ProfileForm } from './ProfileForm'
import { use_profile_validation } from './use_profile_validation'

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
  const [values, set_values] = useState<Record<string, unknown>>(() => {
    if (!current_kind) return profile?.values ?? {}
    return profile ? normalize_profile_values(current_kind.fields, profile.values, 'load') : default_profile_values(current_kind)
  })
  const initial_profile = useRef(profile ? {
    name: profile.name,
    values: current_kind ? prune_profile_values(current_kind.fields, values) : profile.values,
  } : null).current
  const [server_field_errors, set_server_field_errors] = useState<Record<string, string>>({})
  const [name_error, set_name_error] = useState('')
  const [form_error, set_form_error] = useState('')
  const [saving, set_saving] = useState(false)
  const pending = useRef<AbortController | null>(null)
  useLayoutEffect(() => () => { pending.current?.abort() }, [])
  const [share_open, set_share_open] = useState(false)
  const can_edit = profile?.can_edit ?? true
  const validation = use_profile_validation(module_type.id, can_edit ? current_kind?.kind ?? null : null, values)
  const profile_validation_blocks_save = (status: typeof validation.status) =>
    typeof imported_profile_validation_blocks_save === 'function'
      ? imported_profile_validation_blocks_save(status) : status === 'invalid'
  const required_errors = profile_required_errors(current_kind?.fields ?? [], values)
  const field_errors = { ...validation.errors, ...required_errors, ...server_field_errors }
  const save_blocked = current_kind ? profile_save_blocked(current_kind.fields, values) : false
  const saved_values = current_kind ? prune_profile_values(current_kind.fields, values) : values
  const unchanged = Boolean(profile && initial_profile && name === initial_profile.name
    && JSON.stringify(saved_values) === JSON.stringify(initial_profile.values))
  const duplicate_name = profile_name_taken(profiles, kind_name, name, profile?.id)
  const trimmed_name = name.trim()
  const local_name_error = Array.from(trimmed_name).length > 100 ? 'Name ist zu lang (max. 100 Zeichen)'
    : duplicate_name ? `Name bereits vergeben: ${trimmed_name}` : ''
  const visible_name_error = name_error || local_name_error
  const can_save = can_edit && !saving && Boolean(trimmed_name) && !visible_name_error && !save_blocked
    && Object.keys(required_errors).length === 0 && !profile_validation_blocks_save(validation.status)
    && !unchanged

  const close = () => {
    if (saving) return
    if (share_open) { set_share_open(false); return }
    on_close()
  }

  const update_values = (next: Record<string, unknown>) => {
    set_values(next)
    set_server_field_errors({})
    set_form_error('')
  }

  const show_api_error = (error: unknown) => {
    const detail = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
    const field_errors = error instanceof ApiError ? error.errors : {}
    set_server_field_errors(field_errors)
    const has_known_field_error = visible_profile_fields(current_kind?.fields ?? [], values).some(field => field.type !== 'info' && field_errors[field.key])
    if (detail.startsWith('Name ') || detail === 'Name fehlt') set_name_error(detail)
    else if (!has_known_field_error) set_form_error(detail)
  }

  const save = async () => {
    if (!can_save || !current_kind || pending.current) return
    const controller = new AbortController()
    pending.current = controller
    set_name_error('')
    set_server_field_errors({})
    set_form_error('')
    const saved_values = prune_profile_values(current_kind.fields, values)
    set_saving(true)
    try {
      await with_timeout(signal => profile
        ? update_profile(profile.id, { name, values: saved_values }, signal)
        : create_profile({ module_type_id: module_type.id, kind: kind_name, name, values: saved_values }, signal), 30_000, controller.signal)
      if (controller.signal.aborted) return
      on_changed()
      on_close()
    } catch (error) {
      if (controller.signal.aborted) return
      if (error instanceof DOMException && error.name === 'TimeoutError') {
        set_form_error('Speichern dauert zu lange. Bitte erneut versuchen.')
      } else show_api_error(error)
    } finally {
      pending.current = null
      if (!controller.signal.aborted) set_saving(false)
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
    { label: 'Abbrechen', icon: 'close', on_click: close, disabled: saving },
    { label: profile ? 'Speichern' : 'Anlegen', icon: profile ? 'save' : 'plus', on_click: save, primary: true, disabled: !can_save || !current_kind },
  ] : [{ label: 'Abbrechen', icon: 'close', on_click: close }]

  return (
    <>
      <SlidePanel open title={profile?.name ?? 'Neues Profil'} icon="settings" on_close={close} actions={actions}>
        {form_error && <p className="modules-error" role="alert">{form_error}</p>}
        <div className="form-name-block">
          <FormField spec={{ key: 'profile-name', label: 'Profilname', type: 'text' }} value={name} disabled={!can_edit || saving} error={visible_name_error} on_change={value => { set_name(String(value)); set_name_error(''); set_server_field_errors({}); set_form_error('') }} />
          {profile_kinds.length > 1 && (
            <div className="form-field">
              <label htmlFor="profile-kind" className="form-field-label">Art</label>
              <div className="form-field-control">
                <select id="profile-kind" className="input" value={kind_name} disabled={!can_edit || Boolean(profile) || saving} onChange={event => change_kind(event.target.value)}>
                  {profile_kinds.map(item => <option key={item.kind} value={item.kind}>{item.label}</option>)}
                </select>
              </div>
            </div>
          )}
        </div>
        {current_kind && <ProfileForm
          kind_fields={current_kind.fields}
          values={values}
          on_change={update_values}
          errors={field_errors}
          read_only={!can_edit || saving}
        />}
      </SlidePanel>
      {profile && can_edit && share_open && <ShareDialog objects={[{ object_type: 'profile', object_id: profile.id }]} on_close={() => set_share_open(false)} on_changed={on_changed} />}
    </>
  )
}
