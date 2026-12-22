import { useEffect, useRef, useState } from 'react'
import { Button } from '../components/Button'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { FormField } from '../components/FormField'
import { PresetPanel } from '../features/presets/PresetPanel'
import { ProfilePanel } from '../features/profiles/ProfilePanel'
import { Icon } from '../components/Icon'
import { PageHeader } from '../components/PageHeader'
import { RowsField } from '../components/RowsField'
import { ShareDialog } from '../components/ShareDialog'
import { StatusTabs } from '../components/StatusTabs'
import type { ToolbarAction } from '../components/Toolbar'
import { ApiError, delete_preset, delete_profile, get_module_types, get_profile_refs, get_preset_shares, list_presets, list_profiles } from '../data/api'
import { use_auth_user } from '../data/auth'
import type { AccessShares, FieldValue, ModuleSetting, ModuleType, Preset, Profile } from '../data/types'
import { use_data } from '../data/use_data'
import { subscribe_live } from '../data/live'
import { format_datetime } from '../lib/format'
import { module_entry_matches, module_filter_counts, module_has_visible_entries, owner_label, type ModuleEntryMatch, type ModuleFilter } from '../lib/module_filters'
import { group_module_presets, preset_display_name, preset_share_label } from '../lib/module_presets'
import { module_profile_refs, profile_share_label } from '../lib/profiles'
import { to_path_ref } from '../lib/path_ref'
import { notify } from '../components/Toast'
import '../components/FormField.css'
import '../components/DataTable.css'
import './ModulesPage.css'

type DeleteEntry = { type: 'preset'; entry: Preset } | { type: 'profile'; entry: Profile }
type ShareTarget = { type: 'preset'; entry: Preset } | { type: 'profile'; entry: Profile }

const error_message = (error: unknown): string =>
  error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error)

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

function ProfilesSection({ module_type, profiles, selected, on_selection_change, on_open, on_share, can_manage }: {
  module_type: ModuleType
  profiles: Profile[]
  selected: string[]
  on_selection_change: (ids: string[]) => void
  on_open: (profile: Profile) => void
  on_share: (profile: Profile) => void
  can_manage: (profile: Profile) => boolean
}) {
  const profile_kinds = module_type.profiles ?? []
  if (profile_kinds.length === 0) return null
  const multiple_kinds = profile_kinds.length > 1
  const kind_labels = new Map(profile_kinds.map(kind => [kind.kind, kind.label]))
  const selectable_profiles = profiles.filter(can_manage)
  const selected_all = selectable_profiles.length > 0 && selectable_profiles.every(profile => selected.includes(profile.id))
  const columns = ['Name', ...(multiple_kinds ? ['Art'] : []), 'Besitzer', 'Freigabe', 'Stand', 'Geändert', '']

  return (
    <section className="modules-section">
      <h3>Profile</h3>
      <div className="data-table-frame"><div className="data-table-wrap">
        <table className="data-table">
          <thead><tr>
            <th className="data-table-check">
              {selectable_profiles.length > 0 && <input type="checkbox" aria-label="Alle Profile auswählen" checked={selected_all}
                onChange={event => {
                  const checked = event.currentTarget.checked
                  on_selection_change(checked ? selectable_profiles.map(profile => profile.id) : selected.filter(id => !selectable_profiles.some(profile => profile.id === id)))
                }} />}
            </th>
            {columns.map((label, index) => <th key={`${label}-${index}`}>{label}</th>)}
          </tr></thead>
          <tbody>{profiles.map(profile => {
            const can_select = can_manage(profile)
            const is_selected = selected.includes(profile.id)
            return (
              <tr key={profile.id} className={is_selected ? 'selected' : undefined}
                onClick={() => can_select && on_selection_change([profile.id])}
                onDoubleClick={() => on_open(profile)}>
                <td className="data-table-check" onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}>
                  {can_select && <input type="checkbox" aria-label={`Profil ${profile.name} auswählen`} checked={is_selected}
                    onChange={event => on_selection_change(event.currentTarget.checked ? [...selected, profile.id] : selected.filter(id => id !== profile.id))} />}
                </td>
                <td><button type="button" className="list-name" onClick={event => { event.stopPropagation(); on_open(profile) }} onDoubleClick={event => event.stopPropagation()}>{profile.name}</button></td>
                {multiple_kinds && <td>{kind_labels.get(profile.kind) ?? profile.kind}</td>}
                <td>{owner_label(profile.owner)}</td>
                <td>{profile_share_label(profile)}</td>
                <td>{profile.revision}</td>
                <td>{format_datetime(profile.updated_at)}</td>
                <td>{can_select && <span onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}>
                  <Button label="Teilen" icon="users" icon_only size="sm" on_click={() => on_share(profile)} />
                </span>}</td>
              </tr>
            )
          })}</tbody>
        </table>
        {profiles.length === 0 && <div className="data-table-empty">Keine passenden Profile</div>}
      </div></div>
    </section>
  )
}

export function ModulesPage() {
  const auth_user = use_auth_user()
  const is_admin = auth_user?.role === 'admin'
  const me = { id: auth_user?.id ?? '', is_admin }
  const module_state = use_data(get_module_types, [], { live: ['module_types'] })
  const presets_state = use_data(list_presets, [], { live: ['presets', 'object_shares'] })
  const [filter, set_filter] = useState<ModuleFilter>('all')
  const [selected_module_id, set_selected_module_id] = useState<string | null>(null)
  const [selected_preset_id, set_selected_preset_id] = useState<string | null>(null)
  const [selected_preset_ids, set_selected_preset_ids] = useState<string[]>([])
  const [selected_profile_ids, set_selected_profile_ids] = useState<string[]>([])
  const [panel_state, set_panel_state] = useState<{ module_type: ModuleType; preset: Preset | null } | null>(null)
  const [profile_panel_state, set_profile_panel_state] = useState<{ module_type: ModuleType; profile: Profile | null } | null>(null)
  const [share_target, set_share_target] = useState<ShareTarget | null>(null)
  const [delete_confirmation, set_delete_confirmation] = useState<DeleteEntry[] | null>(null)
  const [deleting, set_deleting] = useState(false)

  const module_types = module_state.data ?? []
  const presets = presets_state.data ?? []
  const groups = group_module_presets(module_types, presets)
  const all_modules = groups.flatMap(group => group.modules)
  const profile_modules = module_types.filter(module => Boolean(module.profiles?.length))
  const profile_module_key = profile_modules.map(module => module.id).join('\0')
  const profiles_state = use_data(async () => {
    const loaded = await Promise.all(profile_modules.map(async module => [module.id, await list_profiles(module.id)] as const))
    return Object.fromEntries(loaded) as Record<string, Profile[]>
  }, [profile_module_key], { live: ['profiles', 'object_shares'] })
  const profiles_by_module = profiles_state.data ?? {}
  const all_profiles = Object.values(profiles_by_module).flat()
  const preset_key = presets.map(preset => preset.id).join('\0')
  const [share_revision, set_share_revision] = useState(0)
  const share_generation = useRef(0)
  const [shares_state, set_shares_state] = useState<{ key: string; shares: Record<string, AccessShares>; loading: boolean; error: string | null }>({
    key: '', shares: {}, loading: true, error: null,
  })
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | null = null
    const unsubscribe = subscribe_live(['presets', 'object_shares'], () => {
      share_generation.current += 1
      set_shares_state(current => ({ ...current, shares: {}, loading: true, error: null }))
      if (timer !== null) clearTimeout(timer)
      timer = setTimeout(() => set_share_revision(revision => revision + 1), 250)
    })
    return () => {
      unsubscribe()
      if (timer !== null) clearTimeout(timer)
    }
  }, [])
  useEffect(() => {
    const generation = ++share_generation.current
    let current = true
    set_shares_state({ key: preset_key, shares: {}, loading: is_admin && presets.length > 0, error: null })
    if (!is_admin || presets.length === 0) return () => { current = false }
    Promise.all(presets.map(async preset => [preset.id, await get_preset_shares(preset.id)] as const))
      .then(loaded => {
        if (current && generation === share_generation.current) set_shares_state({ key: preset_key, shares: Object.fromEntries(loaded), loading: false, error: null })
      })
      .catch(error => {
        if (current && generation === share_generation.current) set_shares_state({ key: preset_key, shares: {}, loading: false, error: error_message(error) })
      })
    return () => { current = false }
  }, [is_admin, preset_key, share_revision])
  const shares_data = shares_state.key === preset_key ? shares_state.shares : {}
  const shares_loading = is_admin && (shares_state.loading || shares_state.key !== preset_key)
  const shared_preset_ids = new Set(Object.entries(shares_data)
    .filter(([, shares]) => shares.shares.length > 0)
    .map(([id]) => id))
  const preset_entry = (preset: Preset): ModuleEntryMatch => ({ owner_id: preset.owner?.id ?? null, shared: shared_preset_ids.has(preset.id) })
  const profile_entry = (profile: Profile): ModuleEntryMatch => ({ owner_id: profile.owner?.id ?? null, shared: profile.shared !== null })
  const matches_preset = (preset: Preset, current_filter = filter) => module_entry_matches(preset_entry(preset), current_filter, me)
  const matches_profile = (profile: Profile, current_filter = filter) => module_entry_matches(profile_entry(profile), current_filter, me)
  const filter_entries = [...presets.map(preset_entry), ...all_profiles.map(profile_entry)]
  const filter_counts = module_filter_counts(filter_entries, me)
  const filter_items = [
    { id: 'all', label: 'Alle', color: 'var(--text-muted)', count: filter_counts.all },
    { id: 'own', label: 'Eigene', color: 'var(--status-done)', count: filter_counts.own },
    { id: 'shared_with_me', label: 'Mit mir geteilt', color: 'var(--accent)', count: filter_counts.shared_with_me },
    { id: 'shared_by_me', label: 'Von mir geteilt', color: 'var(--status-pending)', count: filter_counts.shared_by_me },
  ]
  const visible_modules = all_modules.filter(module => filter === 'all' || module_has_visible_entries(
    module.presets.map(preset_entry),
    (profiles_by_module[module.module_type.id] ?? []).map(profile_entry),
    filter,
    me,
  ))
  const visible_module_ids = new Set(visible_modules.map(module => module.module_type.id))
  const selected_module_entry = visible_modules.find(module => module.module_type.id === selected_module_id) ?? visible_modules[0] ?? null
  const selected_module = selected_module_entry?.module_type ?? null
  const selected_module_presets = selected_module_entry?.presets.filter(preset => matches_preset(preset)) ?? []
  const selectable_preset_ids = selected_module_presets.filter(preset => !preset.is_standard).map(preset => preset.id)
  const selected_user_preset = selected_module_presets.find(preset => preset.id === selected_preset_id) ?? selected_module_presets[0] ?? null
  const selected_module_profiles = (selected_module ? profiles_by_module[selected_module.id] ?? [] : []).filter(profile => matches_profile(profile))
  const can_manage_profile = (profile: Profile) => is_admin || profile.owner?.id === me.id
  const selected_presets = selected_preset_ids.map(id => presets.find(preset => preset.id === id)).filter((preset): preset is Preset => preset !== undefined)
  const selected_profiles = selected_profile_ids.map(id => all_profiles.find(profile => profile.id === id)).filter((profile): profile is Profile => profile !== undefined)
  const selected_count = selected_preset_ids.length + selected_profile_ids.length
  const can_delete = selected_count > 0
    && selected_presets.length + selected_profiles.length === selected_count
    && selected_presets.every(preset => is_admin && !preset.is_standard)
    && selected_profiles.every(can_manage_profile)

  const reload_shares = () => {
    share_generation.current += 1
    set_shares_state({ key: preset_key, shares: {}, loading: is_admin && presets.length > 0, error: null })
    set_share_revision(revision => revision + 1)
  }
  const clear_selection = () => {
    set_selected_preset_ids([])
    set_selected_profile_ids([])
  }
  const select_module = (module_id: string, preset_id: string | null = null) => {
    set_selected_module_id(module_id)
    set_selected_preset_id(preset_id)
    clear_selection()
  }
  const open_delete_confirmation = () => {
    if (!can_delete) return
    const entries: DeleteEntry[] = [
      ...selected_presets.map(entry => ({ type: 'preset' as const, entry })),
      ...selected_profiles.map(entry => ({ type: 'profile' as const, entry })),
    ]
    set_delete_confirmation(entries)
  }
  const confirm_delete = async () => {
    const entries = delete_confirmation
    if (!entries?.length || deleting) return
    set_deleting(true)
    let deleted = 0
    let failed = false
    let first_error: unknown
    try {
      for (const item of entries) {
        if (item.type === 'preset') await delete_preset(item.entry.id)
        else await delete_profile(item.entry.id)
        deleted += 1
      }
    } catch (error) {
      failed = true
      first_error = error
    } finally {
      set_deleting(false)
      set_delete_confirmation(null)
      clear_selection()
      presets_state.reload()
      profiles_state.reload()
      reload_shares()
    }
    if (failed) notify(error_message(first_error))
    else notify(deleted === 1 ? 'Eintrag in den Papierkorb gelegt' : `${deleted} Einträge in den Papierkorb gelegt`)
  }

  const loading = (module_state.loading && !module_state.data)
    || (presets_state.loading && !presets_state.data)
    || (profiles_state.loading && !profiles_state.data)
  const error = module_state.error ?? presets_state.error ?? profiles_state.error
  const actions: ToolbarAction[] = [
    ...(is_admin ? [{ label: 'Neues Preset', icon: 'plus', primary: true, on_click: () => selected_module && set_panel_state({ module_type: selected_module, preset: null }), disabled: !selected_module }] : []),
    ...(selected_module?.profiles?.length ? [{ label: 'Neues Profil', icon: 'plus', primary: true, on_click: () => set_profile_panel_state({ module_type: selected_module, profile: null }) }] : []),
    { label: 'Löschen', icon: 'trash', danger: true, on_click: open_delete_confirmation, disabled: !can_delete },
  ]

  return (
    <>
      <PageHeader title="Module" actions={actions} />
      <div className="page-content modules-page-content">
        <StatusTabs active={filter} on_change={id => { set_filter(id as ModuleFilter); clear_selection() }} items={filter_items} />
        {loading ? <div className="loading">Lade</div> : error ? <p className="modules-error" role="alert">{error}</p> : module_types.length === 0 ? <div className="data-table-empty">Keine Bausteine</div> : (
          <div className="modules-layout">
            <nav className="modules-list" aria-label={is_admin ? 'Bausteine' : 'Presets'}>
              {groups.map(group => {
                const items = group.modules.filter(module => visible_module_ids.has(module.module_type.id))
                if (items.length === 0) return null
                return (
                  <section className="modules-category" key={group.category}>
                    <h2>{group.category}</h2>
                    {is_admin ? items.map(({ module_type }) => (
                      <button type="button" key={module_type.id}
                        className={`modules-list-item${selected_module?.id === module_type.id ? ' selected' : ''}`}
                        aria-current={selected_module?.id === module_type.id ? 'true' : undefined}
                        onClick={() => select_module(module_type.id)}>
                        <Icon name={module_type.icon} size="md" />
                        <span>{module_type.name}</span>
                      </button>
                    )) : items.flatMap(({ module_type, presets: module_presets }) => {
                      const matching_presets = module_presets.filter(preset => matches_preset(preset))
                      if (matching_presets.length > 0) return matching_presets.map(preset => (
                        <button type="button" key={preset.id}
                          className={`modules-list-item${selected_module?.id === module_type.id && selected_user_preset?.id === preset.id ? ' selected' : ''}`}
                          aria-current={selected_module?.id === module_type.id && selected_user_preset?.id === preset.id ? 'true' : undefined}
                          onClick={() => select_module(module_type.id, preset.id)}>
                          <Icon name={module_type.icon} size="md" />
                          <span>{preset_display_name(preset, module_type.name)}</span>
                        </button>
                      ))
                      return [<button type="button" key={module_type.id}
                        className={`modules-list-item${selected_module?.id === module_type.id && !selected_user_preset ? ' selected' : ''}`}
                        aria-current={selected_module?.id === module_type.id && !selected_user_preset ? 'true' : undefined}
                        onClick={() => select_module(module_type.id)}>
                        <Icon name={module_type.icon} size="md" />
                        <span>{module_type.name}</span>
                      </button>]
                    })}
                  </section>
                )
              })}
            </nav>
            {selected_module && (
              <section className="modules-details" aria-label={selected_module.name}>
                {is_admin && (
                  <section className="modules-section">
                    <div className="modules-section-heading"><h3>Presets</h3></div>
                    {shares_state.key === preset_key && shares_state.error && <p className="modules-error" role="alert">{shares_state.error}</p>}
                    <div className="data-table-frame"><div className="data-table-wrap">
                      <table className="data-table">
                        <thead><tr>
                          <th className="data-table-check">
                            {selectable_preset_ids.length > 0 && <input type="checkbox" aria-label="Alle Presets auswählen"
                              checked={selectable_preset_ids.every(id => selected_preset_ids.includes(id))}
                              onChange={event => {
                                const checked = event.currentTarget.checked
                                set_selected_preset_ids(current => checked ? [...new Set([...current, ...selectable_preset_ids])] : current.filter(id => !selectable_preset_ids.includes(id)))
                              }} />}
                          </th>
                          <th>Name</th><th>Besitzer</th><th>Freigabe</th><th>Stand</th><th>Geändert</th><th></th>
                        </tr></thead>
                        <tbody>{selected_module_presets.map(preset => {
                          const selectable = !preset.is_standard
                          const selected = selected_preset_ids.includes(preset.id)
                          return (
                            <tr key={preset.id} className={selected ? 'selected' : undefined}
                              onClick={() => selectable && set_selected_preset_ids([preset.id])}
                              onDoubleClick={() => set_panel_state({ module_type: selected_module, preset })}>
                              <td className="data-table-check" onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}>
                                {selectable && <input type="checkbox" aria-label={`Preset ${preset.name} auswählen`} checked={selected}
                                  onChange={event => set_selected_preset_ids(event.currentTarget.checked ? [...selected_preset_ids, preset.id] : selected_preset_ids.filter(id => id !== preset.id))} />}
                              </td>
                              <td><button type="button" className="list-name" onClick={event => { event.stopPropagation(); set_panel_state({ module_type: selected_module, preset }) }} onDoubleClick={event => event.stopPropagation()}>{preset.name}</button></td>
                              <td>{owner_label(preset.owner)}</td>
                              <td>{shares_loading ? 'Lade' : preset_share_label(shares_data[preset.id]?.shares)}</td>
                              <td>{preset.revision}</td>
                              <td>{format_datetime(preset.updated_at)}</td>
                              <td><span onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}>
                                <Button label="Teilen" icon="users" icon_only size="sm" on_click={() => set_share_target({ type: 'preset', entry: preset })} />
                              </span></td>
                            </tr>
                          )
                        })}</tbody>
                      </table>
                      {!presets_state.loading && selected_module_presets.length === 0 && <div className="data-table-empty">Keine passenden Presets</div>}
                    </div></div>
                  </section>
                )}
                {is_admin ? <ProfilesSection module_type={selected_module} profiles={selected_module_profiles}
                  selected={selected_profile_ids} on_selection_change={set_selected_profile_ids}
                  on_open={profile => set_profile_panel_state({ module_type: selected_module, profile })}
                  on_share={profile => set_share_target({ type: 'profile', entry: profile })}
                  can_manage={can_manage_profile} /> : (
                  <section className="modules-section">
                    {selected_user_preset && <ReadOnlySettings module_type={selected_module} preset={selected_user_preset} />}
                    <ProfilesSection module_type={selected_module} profiles={selected_module_profiles}
                      selected={selected_profile_ids} on_selection_change={set_selected_profile_ids}
                      on_open={profile => set_profile_panel_state({ module_type: selected_module, profile })}
                      on_share={profile => set_share_target({ type: 'profile', entry: profile })}
                      can_manage={can_manage_profile} />
                  </section>
                )}
              </section>
            )}
            {!is_admin && visible_modules.length === 0 && <div className="data-table-empty">Keine passenden Presets oder Profile</div>}
          </div>
        )}
      </div>
      {is_admin && panel_state && <PresetPanel key={`${panel_state.module_type.id}-${panel_state.preset?.id ?? 'new'}`}
        module_type={panel_state.module_type} preset={panel_state.preset} on_close={() => set_panel_state(null)}
        on_changed={() => { presets_state.reload(); reload_shares() }} />}
      {profile_panel_state && <ProfilePanel key={`${profile_panel_state.module_type.id}-${profile_panel_state.profile?.id ?? 'new'}`}
        module_type={profile_panel_state.module_type} profile={profile_panel_state.profile} profiles={profiles_by_module[profile_panel_state.module_type.id] ?? []}
        on_close={() => set_profile_panel_state(null)} on_changed={() => profiles_state.reload()} />}
      {share_target?.type === 'preset' && is_admin && <ShareDialog object_type="preset" object_id={share_target.entry.id}
        on_close={() => set_share_target(null)} on_changed={reload_shares} />}
      {share_target?.type === 'profile' && can_manage_profile(share_target.entry) && <ShareDialog object_type="profile" object_id={share_target.entry.id}
        on_close={() => set_share_target(null)} on_changed={() => profiles_state.reload()} />}
      {delete_confirmation && <ConfirmDialog open title="In den Papierkorb legen?"
        text={delete_confirmation.length > 1
          ? `${delete_confirmation.length} Einträge in den Papierkorb legen? Workflows behalten ihre Werte.`
          : delete_confirmation[0].type === 'preset'
            ? `Preset „${delete_confirmation[0].entry.name}“ in den Papierkorb legen? Workflows behalten ihre Werte.`
            : `Profil „${delete_confirmation[0].entry.name}“ in den Papierkorb legen? Workflows behalten ihre Werte.`}
        confirm_label="Löschen" danger busy={deleting} on_confirm={() => { void confirm_delete() }} on_cancel={() => set_delete_confirmation(null)} />}
    </>
  )
}
