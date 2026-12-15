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

export function days_until_purge(purge_at: string, now: Date): string {
  const purge_date = new Date(purge_at)
  if (Number.isNaN(purge_date.getTime())) return ''
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())
  const purge_day = Date.UTC(purge_date.getFullYear(), purge_date.getMonth(), purge_date.getDate())
  const days = (purge_day - today) / 86_400_000
  if (days <= 0) return 'heute'
  if (days === 1) return '1 Tag'
  return String(days) + ' Tagen'
}
