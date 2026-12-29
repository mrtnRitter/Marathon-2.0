import type { FileServerCheckResult, FileServerSettings, FileServerSettingsInput } from '../data/types'
import type { FileServer } from './file_browser'

export const max_file_servers = 20


export function file_server_changed(
  server: FileServerSettings,
  draft: { name: string; address: string; username: string; password: string; clear_password: boolean },
): boolean {
  return draft.name.trim() !== server.name
    || draft.address.trim() !== server.address
    || draft.username.trim() !== server.username
    || draft.password !== ''
    || draft.clear_password
}

export function clean_servers(rows: { name: string; address: string }[]): FileServer[] {
  return rows
    .map(({ name, address }) => ({ name: name.trim(), address: address.trim() }))
    .filter(({ name, address }) => name !== '' || address !== '')
}

export function can_add_server(count: number): boolean {
  return count < max_file_servers
}

export function upsert_file_server(servers: FileServerSettingsInput[], original_address: string | null, entry: FileServerSettingsInput): FileServerSettingsInput[] {
  const original_index = original_address === null ? -1 : servers.findIndex(server => server.address === original_address)
  if (original_index === -1) return [...servers, entry]
  return servers.map((server, index) => index === original_index ? entry : server)
}

export function remove_file_server(servers: FileServerSettingsInput[], address: string): FileServerSettingsInput[] {
  return servers.filter(server => server.address !== address)
}

export type FileServerStatusTone = 'success' | 'danger' | 'muted'

export function file_server_status(result: FileServerCheckResult | null | 'pending'): { label: string; tone: FileServerStatusTone } {
  if (result === null) return { label: 'nicht geprüft', tone: 'muted' }
  if (result === 'pending') return { label: 'wird geprüft', tone: 'muted' }
  return result.reachable
    ? { label: 'bereit', tone: 'success' }
    : { label: 'nicht erreichbar', tone: 'danger' }
}
