import { useLayoutEffect, useRef, useState } from 'react'
import { Button } from '../../components/Button'
import { FormField } from '../../components/FormField'
import { Icon } from '../../components/Icon'
import { ApiError, create_profile, get_profile_revision, update_profile } from '../../data/api'
import type { Profile, ProfileKind, ProfileReference } from '../../data/types'
import { default_profile_values, normalize_profile_values, profile_name_taken, profile_required_errors, profile_save_blocked, prune_profile_values, visible_profile_fields } from '../../lib/profiles'
import { with_timeout } from '../../lib/with_timeout'
import { ProfileForm } from '../profiles/ProfileForm'
import { use_profile_validation } from '../profiles/use_profile_validation'

interface ProfileFormProps {
  kind: ProfileKind
  module_type_id: string
  profiles: readonly Profile[]
  update_target?: Pick<Profile, 'id' | 'name'>
  read_only: boolean
  direction: string | null
  on_cancel: () => void
  on_saved: (profile: Profile) => void
  on_created: (profile: Profile) => void
}

interface EditModuleProfileProps extends ProfileFormProps {
  reference: ProfileReference | null
}

function can_derive_profile(reference: ProfileReference | null | undefined, profiles: readonly Profile[]): boolean {
  return !reference || profiles.find(profile => profile.id === reference.id)?.can_derive === true
}

function profile_header(on_cancel: () => void) {
  return <header className="module-settings-header">
    <Button label="Zurück" icon="arrow-left" size="md" on_click={on_cancel} />
    <span className="module-node-icon"><Icon name="settings" size="sm" /></span>
    <span>Profil bearbeiten</span>
  </header>
}

function profile_save_actions(show_update: boolean, can_update: boolean, can_create: boolean,
  on_update: () => void, on_create: () => void, create_title?: string) {
  return <div className="module-settings-preset-save">
    <div className="toolbar">
      {show_update && <Button label="Profil aktualisieren" on_click={on_update} disabled={!can_update} />}
      <Button label="Neues Profil …" on_click={on_create} disabled={!can_create} title={create_title} />
    </div>
  </div>
}

/** Load the exact revision pinned by the output, or use defaults for an unassigned output. */
export function EditModuleProfile({ reference, ...props }: EditModuleProfileProps) {
  const id = reference?.id
  const revision = reference?.revision
  const can_derive = can_derive_profile(reference, props.profiles)
  const create_title = can_derive ? undefined : 'Aus diesem Profil darf kein neues Profil angelegt werden'
  const [loaded, set_loaded] = useState<{ values: Record<string, unknown> } | { error: string } | null>(null)
  useLayoutEffect(() => {
    if (id === undefined || revision === undefined) return
    const controller = new AbortController()
    void with_timeout(signal => get_profile_revision(id, revision, signal, true), 15_000, controller.signal).then(draft => {
      if (!controller.signal.aborted) set_loaded({ values: draft.values })
    }).catch(error => {
      if (controller.signal.aborted) return
      const detail = error instanceof DOMException && error.name === 'TimeoutError' ? 'Profil konnte nicht geladen werden.'
        : error instanceof Error ? error.message : String(error)
      set_loaded({ error: detail })
    })
    return () => controller.abort()
  }, [id, revision])

  if (!reference || (loaded && 'values' in loaded)) {
    return <ModuleProfileForm {...props} reference={reference} initial_values={loaded && 'values' in loaded ? loaded.values : undefined} />
  }
  return <>
    {profile_header(props.on_cancel)}
    <div className="module-settings-viewport">
      <div className={`module-settings-body${props.direction ? ` page-${props.direction}` : ''}`}>
        <div className="module-settings-preset-page">
          {!loaded ? <p role="status">Profil wird geladen …</p> : <div className="form-field-error" role="alert">{loaded.error}</div>}
          {profile_save_actions(Boolean(props.update_target), false, false, () => {}, () => {}, create_title)}
        </div>
      </div>
    </div>
  </>
}

interface ModuleProfileFormProps extends ProfileFormProps {
  reference?: ProfileReference | null
  initial_values?: Record<string, unknown>
}

/** Keep the value draft mounted while the separate creation name mask is open. */
export function ModuleProfileForm({ kind, module_type_id, profiles, update_target, reference, initial_values, read_only, direction,
  on_cancel, on_saved, on_created }: ModuleProfileFormProps) {
  const [name_open, set_name_open] = useState(false)
  const [name, set_name] = useState('')
  const [values, set_values] = useState(() => normalize_profile_values(kind.fields, initial_values ?? default_profile_values(kind), 'load'))
  const [server_errors, set_server_errors] = useState<Record<string, string>>({})
  const [name_error, set_name_error] = useState('')
  const [form_error, set_form_error] = useState('')
  const [saving, set_saving] = useState(false)
  const pending = useRef<AbortController | null>(null)
  const saved_handlers = useRef({ on_saved, on_created })
  saved_handlers.current = { on_saved, on_created }
  useLayoutEffect(() => () => pending.current?.abort(), [])

  const validation = use_profile_validation(module_type_id, read_only ? null : kind.kind, values)
  const required_errors = read_only ? {} : profile_required_errors(kind.fields, values)
  const field_errors = read_only ? {} : { ...validation.errors, ...required_errors, ...server_errors }
  const trimmed_name = name.trim()
  const name_too_long = Array.from(trimmed_name).length > 100
  const name_taken = profile_name_taken(profiles, kind.kind, name)
  const visible_name_error = name_taken ? `Name bereits vergeben: ${trimmed_name}`
    : name_error || (name_too_long ? 'Name ist zu lang (max. 100 Zeichen)' : '')
  const valid_values = !profile_save_blocked(kind.fields, values) && Object.keys(required_errors).length === 0
    && (validation.status === 'valid' || validation.status === 'unavailable')
  const can_update = Boolean(update_target) && !read_only && !saving && valid_values
  const can_derive = can_derive_profile(reference, profiles)
  const can_open_name = !read_only && !saving && can_derive
  const can_create = can_open_name && valid_values && Boolean(trimmed_name) && !visible_name_error

  const clear_errors = () => {
    set_server_errors({})
    set_name_error('')
    set_form_error('')
  }
  const open_name = () => {
    if (pending.current || !can_open_name) return
    clear_errors()
    set_name('')
    set_name_open(true)
  }
  const close_name = () => {
    pending.current?.abort()
    pending.current = null
    set_saving(false)
    clear_errors()
    set_name_open(false)
  }
  const leave = () => {
    pending.current?.abort()
    on_cancel()
  }

  const save = async (mode: 'update' | 'create') => {
    if (pending.current || (mode === 'update' ? !can_update || !update_target : !can_create)) return
    const controller = new AbortController()
    pending.current = controller
    clear_errors()
    set_saving(true)
    let profile: Profile
    try {
      const pruned_values = prune_profile_values(kind.fields, values)
      profile = await with_timeout(signal => mode === 'update' && update_target
        ? update_profile(update_target.id, { name: update_target.name, values: pruned_values }, signal)
        : create_profile({ module_type_id, kind: kind.kind, name: trimmed_name, values: pruned_values }, signal),
      30_000, controller.signal)
    } catch (error) {
      if (controller.signal.aborted) return
      const detail = error instanceof DOMException && error.name === 'TimeoutError' ? 'Speichern dauert zu lange. Versuche es erneut.'
        : error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)
      const errors = error instanceof ApiError ? error.errors : {}
      if (mode === 'create' && (errors.name || detail.startsWith('Name ') || detail === 'Name fehlt')) {
        set_name_error(errors.name || detail)
      } else if (mode === 'update' && visible_profile_fields(kind.fields, values).some(field => field.type !== 'info' && errors[field.key])) {
        set_server_errors(errors)
      } else {
        set_form_error(detail)
      }
      return
    } finally {
      if (pending.current === controller) {
        pending.current = null
        if (!controller.signal.aborted) set_saving(false)
      }
    }
    if (!controller.signal.aborted) saved_handlers.current[mode === 'update' ? 'on_saved' : 'on_created'](profile)
  }

  return <>
    {name_open ? <header className="module-settings-header">
      <span className="module-node-icon"><Icon name="settings" size="sm" /></span>
      <span>Neues Profil</span>
    </header> : profile_header(leave)}
    <div className="module-settings-viewport">
      <div key={name_open ? 'name' : 'values'} className={`module-settings-body${name_open ? ' page-forward' : direction ? ` page-${direction}` : ''}`}>
        <div className="module-settings-preset-page">
          {form_error && <div className="form-field-error" role="alert">{form_error}</div>}
          {name_open ? <>
            <FormField spec={{ key: 'editor-profile-name', label: 'Name', type: 'text' }} value={name} disabled={read_only || saving}
              error={visible_name_error} on_change={value => { set_name(String(value)); clear_errors() }} />
            {!valid_values && validation.status !== 'pending' && <div className="form-field-error">Prüfe die Werte im Profil.</div>}
            <div className="module-settings-preset-save">
              <div className="toolbar">
                <Button label="Abbrechen" icon="close" on_click={close_name} />
                <Button label="Anlegen" icon="plus" variant="primary" on_click={() => save('create')} disabled={!can_create} />
              </div>
            </div>
          </> : <>
            <ProfileForm kind_fields={kind.fields} values={values}
              on_change={next => { set_values(next); clear_errors() }} errors={field_errors} read_only={read_only || saving} />
            {profile_save_actions(Boolean(update_target), can_update, can_open_name, () => save('update'), open_name,
              can_derive ? undefined : 'Aus diesem Profil darf kein neues Profil angelegt werden')}
          </>}
        </div>
      </div>
    </div>
  </>
}
