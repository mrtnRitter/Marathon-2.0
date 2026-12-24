import type { AccessShare, ModuleType, Preset } from '../data/types'

export interface ModulePresetGroup {
  category: string
  modules: { module_type: ModuleType; presets: Preset[] }[]
}

function casefold(value: string): string {
  return value.toLowerCase().replace(/ß/g, 'ss').replace(/ς/g, 'σ')
}

function compare_text(left: string, right: string): number {
  return left < right ? -1 : left > right ? 1 : 0
}

function compare_presets(left: Preset, right: Preset): number {
  return Number(right.is_standard) - Number(left.is_standard)
    || compare_text(casefold(left.name), casefold(right.name))
    || compare_text(left.id, right.id)
}

export function group_module_presets(module_types: ModuleType[], presets: Preset[]): ModulePresetGroup[] {
  const groups = new Map<string, ModulePresetGroup>()
  const sorted_module_types = [...module_types].sort((left, right) =>
    compare_text(casefold(left.category || '–'), casefold(right.category || '–'))
      || compare_text(casefold(left.name), casefold(right.name))
      || compare_text(left.id, right.id),
  )

  for (const module_type of sorted_module_types) {
    const category = module_type.category || '–'
    let group = groups.get(category)
    if (!group) {
      group = { category, modules: [] }
      groups.set(category, group)
    }
    group.modules.push({
      module_type,
      presets: presets.filter(preset => preset.module_type_id === module_type.id).sort(compare_presets),
    })
  }

  return [...groups.values()]
}

export function preset_display_name(preset: Pick<Preset, 'is_standard' | 'name'>, _module_name: string): string {
  return preset.name
}

export function preset_share_label(shares: readonly Pick<AccessShare, 'user_id'>[] | null | undefined): string {
  if (!shares?.length) return '–'
  if (shares.some(share => share.user_id === null)) return 'Alle'
  const user_count = new Set(shares.map(share => share.user_id).filter((user_id): user_id is string => user_id !== null)).size
  return user_count ? `${user_count} Nutzer` : '–'
}


export interface SelectionEntry {
  can_edit: boolean
  can_share: boolean
  is_standard?: boolean
}

export function share_selection_state(entries: readonly SelectionEntry[]): { enabled: boolean } {
  const all_editable = entries.length > 0 && entries.every(entry => entry.can_edit)
  const none_editable = entries.every(entry => !entry.can_edit)
  return { enabled: entries.length > 0 && entries.every(entry => entry.can_share) && (all_editable || none_editable) }
}

export function deletable_entries<T extends { can_edit: boolean; is_standard?: boolean }>(entries: readonly T[]): T[] {
  return entries.filter(entry => entry.can_edit && !entry.is_standard)
}
