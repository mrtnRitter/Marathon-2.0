import { useLayoutEffect, useRef, useState } from 'react'
import { FormField } from '../../components/FormField'
import { Toolbar } from '../../components/Toolbar'
import { ApiError, get_profile_revision, update_profile, type UpdateProfileInput } from '../../data/api'
import type { Profile, ProfileKind, ProfileReference } from '../../data/types'
import { normalize_profile_values, profile_name_taken, profile_required_errors, profile_save_blocked, prune_profile_values, visible_profile_fields } from '../../lib/profiles'
import { with_timeout } from '../../lib/with_timeout'
import { ProfileForm } from '../profiles/ProfileForm'
import { use_profile_validation } from '../profiles/use_profile_validation'

interface ProfileFormProps {
  kind: ProfileKind
  module_type_id: string
  profiles: readonly Profile[]
  read_only?: boolean
  on_cancel: () => void
  on_saved: (profile: Profile) => void
}

interface EditModuleProfileProps extends ProfileFormProps {
  reference: ProfileReference
}

/** Load the exact revision pinned by the output, not the latest profile. */
export function EditModuleProfile({ reference, ...props }: EditModuleProfileProps) {
  const { id, revision } = reference
  const [loaded, set_loaded] = useState<{ draft: UpdateProfileInput } | { error: string } | null>(null)
  useLayoutEffect(() => {
    const controller = new AbortController()
    void with_timeout(signal => get_profile_revision(id, revision, signal), 15_000, controller.signal).then(draft => {
      if (!controller.signal.aborted) set_loaded({ draft })
    }).catch(error => {
      if (controller.signal.aborted) return
      const detail = error instanceof DOMException && error.name === 'TimeoutError' ? 'Profil konnte nicht geladen werden.'
        : error instanceof Error ? error.message : String(error)
      set_loaded({ error: detail })
    })
    return () => controller.abort()
  }, [id, revision])

  if (!loaded) return <p role="status">Profil wird geladen …</p>
  if ('error' in loaded) return <div className="form-field-error" role="alert">{loaded.error}</div>
  return <ModuleProfileForm {...props} profile_id={id} initial={loaded.draft}
    on_save={(draft, parent_signal) => with_timeout(signal => update_profile(id, draft, signal), 30_000, parent_signal)} />
}

interface ModuleProfileFormProps extends ProfileFormProps {
  profile_id?: string
  initial: UpdateProfileInput
  on_save: (draft: UpdateProfileInput, signal: AbortSignal) => Promise<Profile | null>
}

/** Show and validate the editor's new or existing profile draft. */
export function ModuleProfileForm({ kind, module_type_id, profiles, profile_id, initial, read_only = false,
  on_cancel, on_saved, on_save }: ModuleProfileFormProps) {
  const [name, set_name] = useState(initial.name)
  const [values, set_values] = useState(() => normalize_profile_values(kind.fields, initial.values, 'load'))
  const [server_errors, set_server_errors] = useState<Record<string, string>>({})
  const [name_error, set_name_error] = useState('')
  const [form_error, set_form_error] = useState('')
  const [saving, set_saving] = useState(false)
  const pending = useRef<AbortController | null>(null)
  const on_saved_ref = useRef(on_saved)
  on_saved_ref.current = on_saved
  useLayoutEffect(() => () => { pending.current?.abort() }, [])

  const validation = use_profile_validation(module_type_id, read_only ? null : kind.kind, values)
  const required_errors = read_only ? {} : profile_required_errors(kind.fields, values)
  const field_errors = read_only ? {} : { ...validation.errors, ...required_errors, ...server_errors }
  const trimmed_name = name.trim()
  const local_name_error = Array.from(trimmed_name).length > 100 ? 'Name ist zu lang (max. 100 Zeichen)'
    : profile_name_taken(profiles, kind.kind, name, profile_id) ? `Name bereits vergeben: ${trimmed_name}` : ''
  const visible_name_error = read_only ? '' : name_error || local_name_error
  const can_save = !read_only && !saving && Boolean(trimmed_name) && !visible_name_error
    && !profile_save_blocked(kind.fields, values) && Object.keys(required_errors).length === 0
    && (validation.status === 'valid' || validation.status === 'unavailable')

  const update_values = (next: Record<string, unknown>) => {
    set_values(next)
    set_server_errors({})
    set_form_error('')
  }

  const save = async () => {
    if (!can_save || pending.current) return
    const controller = new AbortController()
    pending.current = controller
    set_name_error('')
    set_server_errors({})
    set_form_error('')
    set_saving(true)
    let profile: Profile | null = null
    try {
      profile = await on_save({ name, values: prune_profile_values(kind.fields, values) }, controller.signal)
    } catch (error) {
      if (controller.signal.aborted) return
      const detail = error instanceof DOMException && error.name === 'TimeoutError' ? 'Speichern dauert zu lange. Bitte erneut versuchen.'
        : error instanceof Error ? error.message : String(error)
      const errors = error instanceof ApiError ? error.errors : {}
      set_server_errors(errors)
      const has_known_field_error = visible_profile_fields(kind.fields, values).some(field => field.type !== 'info' && errors[field.key])
      if (detail.startsWith('Name ') || detail === 'Name fehlt') set_name_error(detail)
      else if (!has_known_field_error) set_form_error(detail)
    } finally {
      pending.current = null
      if (!controller.signal.aborted) set_saving(false)
    }
    if (profile && !controller.signal.aborted) on_saved_ref.current(profile)
  }

  return <div>
    {!read_only && form_error && <div className="form-field-error" role="alert">{form_error}</div>}
    <FormField spec={{ key: 'editor-profile-name', label: 'Name', type: 'text' }} value={name} disabled={read_only || saving}
      error={visible_name_error} on_change={value => { set_name(String(value)); set_name_error(''); set_server_errors({}); set_form_error('') }} />
    <ProfileForm kind_fields={kind.fields} values={values} on_change={update_values} errors={field_errors} read_only={read_only || saving} />
    {!read_only && <div className="rows-field-profile-actions"><Toolbar actions={[
      { label: 'Abbrechen', icon: 'close', on_click: on_cancel },
      { label: profile_id ? 'Speichern' : 'Anlegen', icon: profile_id ? 'save' : 'plus', primary: true,
        disabled: !can_save, on_click: () => { void save() } },
    ]} /></div>}
  </div>
}
