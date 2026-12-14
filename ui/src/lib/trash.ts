export function trash_item_type_label(type: string): string {
  return ({ workflow: 'Workflow', preset: 'Preset', profile: 'Profil' } as Record<string, string>)[type] ?? type
}

export function trash_purge_confirmation(items: { name: string; type: string }[]): string {
  if (!items.length) return ''
  const all_workflows = items.every(item => item.type === 'workflow')
  const assets_note = all_workflows ? ', mit allen Assets, Jobs und Logs' : ''
  if (items.length === 1) {
    return `„${items[0].name}“ wird endgültig gelöscht${assets_note}. Das lässt sich nicht rückgängig machen.`
  }
  return `${items.length} Einträge werden endgültig gelöscht${assets_note}. Das lässt sich nicht rückgängig machen.`
}
