export function dev_banner_label(role: string | null | undefined, collapsed: boolean): string | null {
  if (role !== 'dev') return null
  return collapsed ? 'Dev' : 'Dev-Server'
}
