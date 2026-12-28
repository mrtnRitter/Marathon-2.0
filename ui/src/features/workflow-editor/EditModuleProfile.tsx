import { useLayoutEffect, useRef, useState } from 'react'
import { Button } from '../../components/Button'
import { FormField } from '../../components/FormField'
import { Icon } from '../../components/Icon'
import { ApiError, create_profile, get_profile_revision, update_profile } from '../../data/api'
import type { Profile, ProfileKind, ProfileReference } from '../../data/types'
import { default_profile_values, normalize_profile_values, profile_name_taken, profile_required_errors, profile_save_blocked, prune_profile_values, visible_profile_fields } from '../../lib/profiles'
import { settings_equal_without_layout } from '../../lib/presets'
import { with_timeout } from '../../lib/with_timeout'
import { profile_validation_blocks_save as imported_profile_validation_blocks_save } from '../../lib/profile_validation'
import { ProfileForm } from '../profiles/ProfileForm'
import { use_profile_validation } from '../profiles/use_profile_validation'

interface ProfileFormProps {
  kind: ProfileKind
  module_type_id: string
  profiles: readonly Profile[]
  update_target?: Pick<Profile, 'id' | 'name'>
  /** Name of the output's profile; the same name updates it, another name creates a profile. */
  reference_name?: string
  /** Prefilled profile name; empty for "Neues Profil". */
  initial_name?: string
  read_only: boolean
  direction: string | null
  on_cancel: () => void
  on_saved: (profile: Profile) => void
  on_created: (profile: Profile) => void
}

interface EditModuleProfileProps extends ProfileFormProps {
  reference: ProfileReference | null
}

const derive_title = 'Aus diesem Profil darf kein neues Profil angelegt werden'

function can_derive_profile(reference: ProfileReference | null | undefined, profiles: readonly Profile[]): boolean {
  return !reference || profiles.find(profile => profile.id === reference.id)?.can_derive === true
}

function profile_header(on_cancel: () => void, updating: boolean, disabled: boolean, on_save: () => void,
  on_discard: () => void, discard_disabled: boolean, title?: string) {
  return <header className="module-settings-header">
    <Button label="Zurück" icon="arrow-left" size="md" icon_only on_click={on_cancel} />
    <span className="module-node-icon"><Icon name="settings" size="sm" /></span>
    <span className="module-settings-header-title">Profil bearbeiten</span>
    <span className="module-settings-header-spacer" />
    <Button label={updating ? 'Profil aktualisieren' : 'Neues Profil anlegen'} variant={disabled ? 'normal' : 'primary'}
      on_click={on_save} disabled={disabled} title={title} />
    <Button label="Verwerfen" icon="undo" size="md" on_click={on_discard} disabled={discard_disabled} />
  </header>
}

/** Load the exact revision pinned by the output, or use defaults for an unassigned output. */
export function EditModuleProfile({ reference, ...props }: EditModuleProfileProps) {
  const id = reference?.id
  const revision = reference?.revision
  const [loaded, set_loaded] = useState<{ values: Record<string, unknown> } | { error: string } | null>(null)
  const values_loaded = useRef(false)
  useLayoutEffect(() => {
    if (values_loaded.current || id === undefined || revision === undefined) return
    const controller = new AbortController()
    void with_timeout(signal => get_profile_revision(id, revision, signal, true), 15_000, controller.signal).then(draft => {
      if (!controller.signal.aborted) {
        values_loaded.current = true
        set_loaded({ values: draft.values })
      }
    }).catch(error => {
      if (controller.signal.aborted || values_loaded.current) return
      const detail = error instanceof DOMException && error.name === 'TimeoutError' ? 'Profil konnte nicht geladen werden.'
        : error instanceof Error ? error.message : String(error)
      set_loaded({ error: detail })
    })
    return () => controller.abort()
  }, [id, revision])

  if (!reference || (loaded && 'values' in loaded)) {
    return <ModuleProfileForm {...props} reference={reference} initial_values={loaded && 'values' in loaded ? loaded.values : undefined} />
  }
  const selected_name = props.reference_name ?? props.update_target?.name ?? ''
  const updating = Boolean(selected_name) && (props.initial_name ?? selected_name).trim() === selected_name.trim()
  return <>
    {profile_header(props.on_cancel, updating, true, () => {}, () => {}, true)}
    <div className="module-settings-viewport">
      <div className={`module-settings-body${props.direction ? ` page-${props.direction}` : ''}`}>
        <div className="module-settings-preset-page">
          {!loaded ? <p role="status">Profil wird geladen …</p> : <div className="form-field-error" role="alert">{loaded.error}</div>}
        </div>
      </div>
    </div>
  </>
}

interface ModuleProfileFormProps extends ProfileFormProps {
  reference?: ProfileReference | null
  initial_values?: Record<string, unknown>
}

/** Edit the profile name and values; one action updates the output's profile or creates a new one. */
export function ModuleProfileForm({ kind, module_type_id, profiles, update_target, reference_name, initial_name, reference, initial_values,
  read_only, direction, on_cancel, on_saved, on_created }: ModuleProfileFormProps) {
  const selected_name = reference_name ?? update_target?.name ?? ''
  const initial_name_value = initial_name ?? selected_name
  const [name, set_name] = useState(initial_name_value)
  const [initial, set_initial] = useState(() => normalize_profile_values(kind.fields, initial_values ?? default_profile_values(kind), 'load'))
  const [values, set_values] = useState(initial)
  const [server_errors, set_server_errors] = useState<Record<string, string>>({})
  const [name_error, set_name_error] = useState('')
  const [form_error, set_form_error] = useState('')
  const [saving, set_saving] = useState(false)
  const pending = useRef<AbortController | null>(null)
  const saved_handlers = useRef({ on_saved, on_created })
  saved_handlers.current = { on_saved, on_created }
  useLayoutEffect(() => () => pending.current?.abort(), [])

  const validation = use_profile_validation(module_type_id, read_only ? null : kind.kind, values)
  const profile_validation_blocks_save = (status: typeof validation.status) =>
    typeof imported_profile_validation_blocks_save === 'function'
      ? imported_profile_validation_blocks_save(status) : status === 'invalid'
  const required_errors = read_only ? {} : profile_required_errors(kind.fields, values)
  const field_errors = read_only ? {} : { ...validation.errors, ...required_errors, ...server_errors }
  const trimmed_name = name.trim()
  const updating = Boolean(selected_name) && trimmed_name === selected_name.trim()
  const name_taken = !updating && profile_name_taken(profiles, kind.kind, name)
  const visible_name_error = name_taken ? `Name bereits vergeben: ${trimmed_name}`
    : name_error || (!updating && Array.from(trimmed_name).length > 100 ? 'Name ist zu lang (max. 100 Zeichen)' : '')
  const valid_values = !profile_save_blocked(kind.fields, values) && Object.keys(required_errors).length === 0
    && !profile_validation_blocks_save(validation.status)
  const changed = !updating || !settings_equal_without_layout(prune_profile_values(kind.fields, values), prune_profile_values(kind.fields, initial))
  const draft_changed = name !== initial_name_value
    || !settings_equal_without_layout(prune_profile_values(kind.fields, values), prune_profile_values(kind.fields, initial))
  const discard_disabled = read_only || saving || !draft_changed
  const can_derive = can_derive_profile(reference, profiles)
  const allowed = updating ? Boolean(update_target) : can_derive && Boolean(trimmed_name) && !visible_name_error
  const can_save = !read_only && !saving && valid_values && changed && allowed
  const title = updating && !update_target ? 'Du darfst dieses Profil nicht ändern. Ändere den Namen, um ein neues anzulegen.'
    : !updating && !can_derive ? derive_title : undefined

  const clear_errors = () => {
    set_server_errors({})
    set_name_error('')
    set_form_error('')
  }
  const leave = () => {
    pending.current?.abort()
    on_cancel()
  }
  const discard = () => {
    set_name(initial_name_value)
    set_values(initial)
    clear_errors()
  }

  const save = async () => {
    if (pending.current || !can_save) return
    const mode = updating ? 'update' : 'create'
    const controller = new AbortController()
    pending.current = controller
    clear_errors()
    set_saving(true)
    let profile: Profile
    const values_at_save = values
    try {
      const pruned_values = prune_profile_values(kind.fields, values_at_save)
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
      } else if (visible_profile_fields(kind.fields, values).some(field => field.type !== 'info' && errors[field.key])) {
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
    if (!controller.signal.aborted) {
      if (mode === 'update') {
        set_initial(normalize_profile_values(kind.fields, prune_profile_values(kind.fields, values_at_save), 'load'))
        clear_errors()
      }
      saved_handlers.current[mode === 'update' ? 'on_saved' : 'on_created'](profile)
    }
  }

  return <>
    {profile_header(leave, updating, !can_save, save, discard, discard_disabled, title)}
    <div className="module-settings-viewport">
      <div className={`module-settings-body${direction ? ` page-${direction}` : ''}`}>
        <div className="module-settings-preset-page">
          {form_error && <div className="form-field-error" role="alert">{form_error}</div>}
          <div className="form-name-block">
            <FormField spec={{ key: 'editor-profile-name', label: 'Profilname', type: 'text' }} value={name} disabled={read_only || saving}
              error={visible_name_error} on_change={value => { set_name(String(value)); clear_errors() }} />
          </div>
          <ProfileForm kind_fields={kind.fields} values={values}
            on_change={next => { set_values(next); clear_errors() }} errors={field_errors} read_only={read_only || saving} />
        </div>
      </div>
    </div>
  </>
}
