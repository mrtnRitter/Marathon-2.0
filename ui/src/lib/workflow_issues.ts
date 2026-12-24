export function split_startable<T extends { active: boolean; issues: string[] }>(workflows: T[]): { startable: T[]; blocked: T[] } {
  const blocked = workflows.filter(workflow => !workflow.active && workflow.issues.length > 0)
  return { startable: workflows.filter(workflow => !blocked.includes(workflow)), blocked }
}

export function blocked_message(blocked: { name: string }[]): string | null {
  if (blocked.length === 0) return null
  if (blocked.length === 1) return `„${blocked[0].name}“ kann nicht gestartet werden: Einstellungen prüfen`
  return `${blocked.length} Workflows können nicht gestartet werden: Einstellungen prüfen`
}

export type WorkflowNotice = { module: string; kind: 'preset' | 'profile'; id: string; name: string }

export function notice_text(notices: WorkflowNotice[]): string | null {
  const presets = new Map(notices.filter(notice => notice.kind === 'preset').map(notice => [notice.id, notice.name]))
  const profiles = new Map(notices.filter(notice => notice.kind === 'profile').map(notice => [notice.id, notice.name]))
  const preset_count = presets.size
  const profile_count = profiles.size

  if (preset_count === 1 && profile_count === 0) return `Preset „${presets.values().next().value}“ hat sich geändert`
  if (preset_count === 0 && profile_count === 1) return `Profil „${profiles.values().next().value}“ hat sich geändert`
  if (preset_count === 1 && profile_count === 1) return `Preset „${presets.values().next().value}“ und Profil „${profiles.values().next().value}“ haben sich geändert`
  if (preset_count > 0 && profile_count > 0) return 'Mehrere Presets und Profile haben sich geändert'
  if (preset_count > 0) return 'Mehrere Presets haben sich geändert'
  if (profile_count > 0) return 'Mehrere Profile haben sich geändert'
  return null
}

export function issue_title(issues: string[], notices: WorkflowNotice[] = []): string {
  const notice = notice_text(notices)
  return [
    issues.length > 0 ? `Einstellungen prüfen: ${issues.join(', ')}` : null,
    notice,
  ].filter((line): line is string => line !== null).join('\n')
}
