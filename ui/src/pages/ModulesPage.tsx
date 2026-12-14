import { useState } from 'react'
import { FormField } from '../components/FormField'
import { Icon } from '../components/Icon'
import { PageHeader } from '../components/PageHeader'
import { RowsField } from '../components/RowsField'
import { PresetPanel } from '../features/presets/PresetPanel'
import { ProfilePanel } from '../features/profiles/ProfilePanel'
import { get_module_types, get_profile_refs, get_preset_shares, list_presets, list_profiles } from '../data/api'
import { use_auth_user } from '../data/auth'
import type { AccessShares, FieldValue, ModuleSetting, ModuleType, Preset, Profile } from '../data/types'
import { use_data } from '../data/use_data'
import { format_datetime } from '../lib/format'
import { group_module_presets, preset_display_name, preset_share_label } from '../lib/module_presets'
import { module_profile_refs, profile_share_label } from '../lib/profiles'
import { to_path_ref } from '../lib/path_ref'
import '../components/FormField.css'
import '../components/DataTable.css'
import './ModulesPage.css'

function ReadOnlySettings({ module_type, preset }: { module_type: ModuleType; preset: Preset }) {
  const has_profiles = Boolean(module_type.profiles?.length)
  const references = module_profile_refs(module_type, preset.settings)
  const reference_ids = references.map(reference => reference.id)
  const reference_key = JSON.stringify(reference_ids)
  const { data: refs } = use_data(() => has_profiles && reference_ids.length ? get_profile_refs(reference_ids) : Promise.resolve({}), [module_type.id, has_profiles, reference_key], { live: ['profiles', 'object_shares'] })
  const visible_settings = module_type.settings.filter(setting => !preset.hidden_keys.includes(setting.key))
  if (visible_settings.length === 0) return <div className="data-table-empty">Keine sichtbaren Einstellungen</div>

  return (
    <section className="modules-section">
      <h3>Einstellungen</h3>
      <div className="modules-form-settings">
        {visible_settings.map((setting: ModuleSetting) => {
          const value: FieldValue | undefined = preset.settings[setting.key] ?? setting.default
          if (setting.type === 'rows') {
            return <RowsField key={setting.key} setting={setting} value={value} read_only refs={refs} on_change={() => {}} />
          }
          const display_spec = setting.type === 'path' ? { ...setting, type: 'text' as const } : setting
          const display_value = setting.type === 'path' && value !== undefined ? to_path_ref(value).path : value
          return <FormField key={setting.key} spec={display_spec} value={display_value} disabled on_change={() => {}} />
        })}
      </div>
    </section>
  )
}

function ProfilesSection({ module_type, profiles, on_create, on_open }: {
  module_type: ModuleType
  profiles: Profile[]
  on_create: () => void
  on_open: (profile: Profile) => void
}) {
  const profile_kinds = module_type.profiles ?? []
  if (profile_kinds.length === 0) return null
  const multiple_kinds = profile_kinds.length > 1
  const kind_labels = new Map(profile_kinds.map(kind => [kind.kind, kind.label]))

  return (
    <section className="modules-section">
      <div className="modules-section-heading">
        <h3>Profile</h3>
        <button type="button" className="button button-primary" onClick={on_create}>
          <Icon name="plus" size={14} /><span>Neues Profil</span>
        </button>
      </div>
      <div className="data-table-frame"><div className="data-table-wrap">
        <table className="data-table">
          <thead><tr><th>Name</th>{multiple_kinds && <th>Art</th>}<th>Besitzer</th><th>Freigabe</th><th>Stand</th><th>Geändert</th></tr></thead>
          <tbody>{profiles.map(profile => (
            <tr key={profile.id} className="modules-profile-row" onClick={() => on_open(profile)}>
              <td><button type="button" className="modules-preset-link" onClick={() => on_open(profile)}>{profile.name}</button></td>
              {multiple_kinds && <td>{kind_labels.get(profile.kind) ?? profile.kind}</td>}
              <td>{profile.owner?.display_name || profile.owner?.email || 'Admin'}</td>
              <td>{profile_share_label(profile)}</td>
              <td>{profile.revision}</td>
              <td>{format_datetime(profile.updated_at)}</td>
            </tr>
          ))}</tbody>
        </table>
        {profiles.length === 0 && <div className="data-table-empty">Noch keine Profile</div>}
      </div></div>
    </section>
  )
}

export function ModulesPage() {
  const is_admin = use_auth_user()?.role === 'admin'
  const module_state = use_data(get_module_types, [], { live: ['module_types'] })
  const presets_state = use_data(list_presets, [], { live: ['presets', 'object_shares'] })
  const [selected_module_id, set_selected_module_id] = useState<string | null>(null)
  const [selected_preset_id, set_selected_preset_id] = useState<string | null>(null)
  const [panel_state, set_panel_state] = useState<{ module_type: ModuleType; preset: Preset | null } | null>(null)
  const [profile_panel_state, set_profile_panel_state] = useState<{ module_type: ModuleType; profile: Profile | null } | null>(null)

  const module_types = module_state.data ?? []
  const presets = presets_state.data ?? []
  const groups = group_module_presets(module_types, presets)
  const all_modules = groups.flatMap(group => group.modules)
  const visible_modules = is_admin ? all_modules : all_modules.filter(module => module.presets.length > 0)
  const user_presets = visible_modules.flatMap(module => module.presets.map(preset => ({ module_type: module.module_type, preset })))
  const selected_user_preset = user_presets.find(item => item.preset.id === selected_preset_id) ?? user_presets[0] ?? null
  const selected_module_entry = is_admin
    ? visible_modules.find(module => module.module_type.id === selected_module_id) ?? visible_modules[0] ?? null
    : selected_user_preset ? visible_modules.find(module => module.module_type.id === selected_user_preset.module_type.id) ?? null : null
  const selected_module = selected_module_entry?.module_type ?? null
  const selected_module_presets = selected_module_entry?.presets ?? []
  const has_selected_profiles = Boolean(selected_module?.profiles?.length)
  const profiles_state = use_data(() => has_selected_profiles && selected_module ? list_profiles(selected_module.id) : Promise.resolve([]), [selected_module?.id, has_selected_profiles], { live: ['profiles', 'object_shares'] })
  const profiles = profiles_state.data ?? []
  const selected_module_profiles = profiles.filter(profile => profile.module_type_id === selected_module?.id)
  const selected_preset_key = selected_module_presets.map(preset => preset.id).join('\0')
  const shares_state = use_data<Record<string, AccessShares>>(
    async () => {
      if (!is_admin || !selected_module) return {}
      const loaded_shares = await Promise.all(selected_module_presets.map(async preset => [preset.id, await get_preset_shares(preset.id)] as const))
      return Object.fromEntries(loaded_shares)
    },
    [is_admin, selected_module?.id, selected_preset_key],
    { live: ['presets', 'object_shares'] },
  )

  const loading = (module_state.loading && !module_state.data) || (presets_state.loading && !presets_state.data) || (profiles_state.loading && !profiles_state.data)
  const error = module_state.error ?? presets_state.error ?? profiles_state.error

  return (
    <>
      <PageHeader title="Module" />
      <div className="page-content modules-page-content">
        {loading ? <div className="loading">Lade</div> : error ? <p className="modules-error" role="alert">{error}</p> : module_types.length === 0 ? <div className="data-table-empty">Keine Bausteine</div> : (
          <div className="modules-layout">
            <nav className="modules-list" aria-label={is_admin ? 'Bausteine' : 'Presets'}>
              {groups.map(group => {
                const items = group.modules.filter(module => visible_modules.includes(module))
                if (items.length === 0) return null
                return (
                  <section className="modules-category" key={group.category}>
                    <h2>{group.category}</h2>
                    {is_admin ? items.map(({ module_type }) => (
                      <button type="button" key={module_type.id}
                        className={`modules-list-item${selected_module?.id === module_type.id ? ' selected' : ''}`}
                        aria-current={selected_module?.id === module_type.id ? 'true' : undefined}
                        onClick={() => set_selected_module_id(module_type.id)}>
                        <Icon name={module_type.icon} size={16} />
                        <span>{module_type.name}</span>
                      </button>
                    )) : items.flatMap(({ module_type, presets: module_presets }) => module_presets.map(preset => (
                      <button type="button" key={preset.id}
                        className={`modules-list-item${selected_user_preset?.preset.id === preset.id ? ' selected' : ''}`}
                        aria-current={selected_user_preset?.preset.id === preset.id ? 'true' : undefined}
                        onClick={() => set_selected_preset_id(preset.id)}>
                        <Icon name={module_type.icon} size={16} />
                        <span>{preset_display_name(preset, module_type.name)}</span>
                      </button>
                    )))}
                  </section>
                )
              })}
            </nav>
            {selected_module && is_admin && (
              <section className="modules-details" aria-label={selected_module.name}>
                <header className="modules-details-header">
                  <div>
                    <h2><Icon name={selected_module.icon} size={18} />{selected_module.name}</h2>
                    <p>{selected_module.description}</p>
                  </div>
                </header>
                <section className="modules-section">
                  <div className="modules-section-heading">
                    <h3>Presets</h3>
                    <button type="button" className="button button-primary" onClick={() => set_panel_state({ module_type: selected_module, preset: null })}>
                      <Icon name="plus" size={14} /><span>Neues Preset</span>
                    </button>
                  </div>
                  {shares_state.error && <p className="modules-error" role="alert">{shares_state.error}</p>}
                  <div className="data-table-frame"><div className="data-table-wrap">
                    <table className="data-table">
                      <thead><tr><th>Name</th><th>Freigabe</th><th>Stand</th><th>Geändert</th></tr></thead>
                      <tbody>{selected_module_presets.map(preset => (
                        <tr key={preset.id} onClick={() => set_panel_state({ module_type: selected_module, preset })}>
                          <td><button type="button" className="modules-preset-link" onClick={() => set_panel_state({ module_type: selected_module, preset })}>{preset.name}</button></td>
                          <td>{shares_state.loading ? 'Lade' : preset_share_label(shares_state.data?.[preset.id]?.shares)}</td>
                          <td>{preset.revision}</td>
                          <td>{format_datetime(preset.updated_at)}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                    {!presets_state.loading && selected_module_presets.length === 0 && <div className="data-table-empty">Noch keine Presets</div>}
                  </div></div>
                </section>
                <ProfilesSection
                  module_type={selected_module}
                  profiles={selected_module_profiles}
                  on_create={() => set_profile_panel_state({ module_type: selected_module, profile: null })}
                  on_open={profile => set_profile_panel_state({ module_type: selected_module, profile })}
                />
              </section>
            )}
            {selected_module && !is_admin && selected_user_preset && (
              <section className="modules-details" aria-label={preset_display_name(selected_user_preset.preset, selected_module.name)}>
                <header className="modules-details-header">
                  <div>
                    <h2><Icon name={selected_module.icon} size={18} />{preset_display_name(selected_user_preset.preset, selected_module.name)}</h2>
                    <p>{selected_module.description}</p>
                  </div>
                </header>
                <section className="modules-section">
                  {selected_user_preset.preset.description && <p>{selected_user_preset.preset.description}</p>}
                  <ReadOnlySettings module_type={selected_module} preset={selected_user_preset.preset} />
                </section>
                <ProfilesSection
                  module_type={selected_module}
                  profiles={selected_module_profiles}
                  on_create={() => set_profile_panel_state({ module_type: selected_module, profile: null })}
                  on_open={profile => set_profile_panel_state({ module_type: selected_module, profile })}
                />
              </section>
            )}
            {!is_admin && user_presets.length === 0 && <div className="data-table-empty">Keine freigegebenen Presets</div>}
          </div>
        )}
      </div>
      {is_admin && panel_state && <PresetPanel key={`${panel_state.module_type.id}-${panel_state.preset?.id ?? 'new'}`}
        module_type={panel_state.module_type} preset={panel_state.preset} on_close={() => set_panel_state(null)}
        on_changed={() => { presets_state.reload(); shares_state.reload() }} />}
      {profile_panel_state && <ProfilePanel key={`${profile_panel_state.module_type.id}-${profile_panel_state.profile?.id ?? 'new'}`}
        module_type={profile_panel_state.module_type} profile={profile_panel_state.profile} profiles={profiles}
        on_close={() => set_profile_panel_state(null)} on_changed={() => profiles_state.reload()} />}
    </>
  )
}
